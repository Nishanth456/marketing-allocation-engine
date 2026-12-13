"""Gate F integration, split isolation, and manifest-last recovery."""

import csv
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from campaign import api, publication
from campaign.contracts import CaseFailure, REQUEST_FILES, RunConfig
from campaign.decision import DecisionFailure
from campaign.evidence import EVIDENCE_FILENAMES
from campaign.trace import parse_trace


CODE = Path(__file__).resolve().parents[1]
DATASET = CODE.parent / "dataset"
_GUARD = """
import sys
def guard(event, args):
    if event.startswith("socket."):
        raise AssertionError("network access is blocked")
    if event == "import" and args[0].partition(".")[0] in blocked:
        raise AssertionError("unexpected module import")
    if event == "open" and isinstance(args[0], str):
        name = args[0].replace(chr(92), "/").rsplit("/", 1)[-1].lower()
        if name in forbidden:
            raise AssertionError("excluded input was read")
sys.addaudithook(guard)
"""


@pytest.fixture(scope="module")
def release(tmp_path_factory):
    root = tmp_path_factory.mktemp("publication-release")
    for name in (*EVIDENCE_FILENAMES, "sample_output.csv", "output.csv"):
        shutil.copyfile(DATASET / name, root / name)
    for directory in ("campaign_briefs", "media"):
        shutil.copytree(DATASET / directory, root / directory)
    for filename in REQUEST_FILES.values():
        with (DATASET / filename).open(encoding="utf-8", newline="") as original:
            reader = csv.reader(original)
            records = [next(reader) for _ in range(3)]
        with (root / filename).open("w", encoding="utf-8", newline="") as selected:
            csv.writer(selected).writerows(records)
    return root


def _config(root, dataset, split="sample"):
    return RunConfig(dataset=dataset, split=split, output=root / "plan.csv", run_dir=root / "traces")


def _process(script, args, *, blocked, forbidden, timeout=180):
    env = {name: value for name, value in os.environ.items()
           if not name.upper().startswith("CAMPAIGN_INFERENCE_")
           and name.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY"}}
    prefix = f"blocked = {blocked!r}\nforbidden = {forbidden!r}\n"
    return subprocess.run([sys.executable, "-B", "-c", prefix + _GUARD + script, *map(str, args)],
                          cwd=CODE, env=env, capture_output=True, text=True, timeout=timeout)


def _cli_args(config, run_id="gate_f_parity"):
    return ["--run", "--run-id", run_id, "--dataset", config.dataset, "--split", config.split,
            "--output", config.output, "--run-dir", config.run_dir]


def _cli(config, *, bootstrap="", run_id="gate_f_parity", timeout=180):
    other = "scored" if config.split == "sample" else "sample"
    return _process(bootstrap + "\nimport main\nraise SystemExit(main.main(sys.argv[1:]))",
                    _cli_args(config, run_id), blocked={"openai", "evaluation"},
                    forbidden={REQUEST_FILES[other], "output.csv", "sample_output.csv", ".env"}, timeout=timeout)


def _audit(config, split=None):
    script = """
import runpy
from pathlib import Path
entry = Path.cwd() / "evaluation" / "main.py"
runpy.run_path(str(entry), run_name="__main__")
"""
    return _process(script, ["--dataset", config.dataset, "--split", split or config.split,
                            "--run-dir", config.run_dir], blocked={"openai", "campaign"}, forbidden={".env"})


@pytest.mark.parametrize("split", ["sample", "scored"])
def test_api_cli_exact_products_and_split_scope(tmp_path, release, split):
    config = _config(tmp_path / "api", release, split)
    cli = _config(tmp_path / "cli", release, split)
    with api.run_batch(config) as batch:
        expected_ids = batch.case_ids
    manifest = api.publish_batch(config, run_id="gate_f_parity")
    result = _cli(cli)
    assert result.returncode == 0, result.stderr
    assert f"Published 2 {split} cases (gate_f_parity, inference off)." in result.stdout
    assert manifest.request_ids == expected_ids
    assert manifest == publication.read_publication(config.output, config.run_dir)
    assert cli.output.read_bytes() == config.output.read_bytes()
    for name in (publication.MANIFEST, publication.CASES, publication.USAGE):
        assert (cli.run_dir / name).read_bytes() == (config.run_dir / name).read_bytes()
    files = {item.relative_name for item in manifest.input_files}
    assert files.intersection(REQUEST_FILES.values()) == {REQUEST_FILES[split]}
    assert files.isdisjoint({"output.csv", "sample_output.csv", ".env"})
    assert (config.run_dir / publication.USAGE).read_bytes() == b""
    assert not manifest.model_versions
    other = "scored" if split == "sample" else "sample"
    assert _audit(config, other).returncode == 2


def test_real_sample_manifest_passes_independent_intake(tmp_path):
    config = _config(tmp_path, DATASET)
    manifest = api.publish_batch(config, run_id="gate_f_full_sample")
    assert manifest.case_count == 37
    hashes = {item.relative_name: item.digest for item in manifest.input_files}
    assert set(EVIDENCE_FILENAMES) <= hashes.keys()
    assert any(name.startswith("media/") for name in hashes)
    assert all(sha256((DATASET / name).read_bytes()).hexdigest() == digest for name, digest in hashes.items())
    assert manifest.csv_digest == sha256(config.output.read_bytes()).hexdigest()
    assert manifest.cases_digest == sha256((config.run_dir / publication.CASES).read_bytes()).hexdigest()
    assert manifest.usage_digest == sha256(b"").hexdigest()
    audit = _audit(config)
    assert audit.returncode == 0, audit.stderr
    assert "Verified 37 sample request identities." in audit.stdout


@pytest.mark.parametrize("destination", ["csv", "traces"])
def test_duplicate_destinations_preserve_completed_run(tmp_path, release, destination):
    prior = _config(tmp_path / "good", release)
    manifest = api.publish_batch(prior)
    later = _config(tmp_path / "later", release)
    if destination == "csv":
        later = later.model_copy(update={"output": prior.output})
    else:
        later = later.model_copy(update={"run_dir": prior.run_dir})
    with pytest.raises(publication.PublicationError) as error:
        api.publish_batch(later)
    assert error.value.diagnostic.code == "binding_denied"
    assert publication.read_publication(prior.output, prior.run_dir) == manifest
    assert not (tmp_path / "later").exists()


@pytest.mark.parametrize("destination", ["output", "run_dir"])
def test_competing_reservation_blocks_before_case_reads(tmp_path, release, monkeypatch, destination):
    config = _config(tmp_path, release)

    def should_not_run(_config):
        pytest.fail("opened a batch after destination was claimed")

    monkeypatch.setattr(api, "run_batch", should_not_run)
    with publication._reserve(getattr(config, destination)):
        with pytest.raises(publication.PublicationError) as error:
            api.publish_batch(config)
        assert error.value.diagnostic.code == "destination_claimed"
        assert not config.output.exists() and not config.run_dir.exists()
    assert not list(tmp_path.iterdir())


def test_case_failure_after_first_success_keeps_run_unpublished(tmp_path, release, monkeypatch):
    config = _config(tmp_path, release)
    evaluate = api.evaluate_case
    seen = []
    synthetic_secret = "sk-proj-syntheticCredentialNotForDisplay123456"

    def fail_second(request, *, context):
        seen.append(request.case_id)
        if len(seen) == 2:
            return DecisionFailure("optimizer_failure", CaseFailure(
                key=request.key, phase="allocation", code="internal", detail=synthetic_secret,
            ))
        return evaluate(request, context=context)

    monkeypatch.setattr(api, "evaluate_case", fail_second)
    with pytest.raises(publication.PublicationError) as error:
        api.publish_batch(config)
    diagnostic = error.value.diagnostic
    assert (diagnostic.stage, diagnostic.code, diagnostic.case_id, diagnostic.cause_code) == (
        "evaluation", "case_failed", seen[1], "internal",
    )
    assert synthetic_secret not in repr(diagnostic)
    assert not list(tmp_path.iterdir())
    assert _audit(config).returncode == 2


def test_real_process_crash_before_manifest_is_incomplete_and_requires_fresh_paths(tmp_path, release):
    config = _config(tmp_path / "interrupted", release)
    crashed = _cli(config, bootstrap="""
import os
from campaign import publication
install = publication._install
def stop_at_marker(staged, target):
    if target.name == publication.MANIFEST:
        os._exit(77)
    install(staged, target)
publication._install = stop_at_marker
""")
    assert crashed.returncode == 77, crashed.stderr
    assert config.output.is_file()
    assert (config.run_dir / publication.CASES).is_file()
    assert (config.run_dir / publication.USAGE).is_file()
    assert not (config.run_dir / publication.MANIFEST).exists()
    with pytest.raises(publication.PublicationError) as error:
        publication.read_publication(config.output, config.run_dir)
    assert error.value.diagnostic.code == "invalid_artifacts"
    assert _audit(config).returncode == 2
    original = config.output.read_bytes()
    with pytest.raises(publication.PublicationError):
        api.publish_batch(config)
    assert config.output.read_bytes() == original
    fresh = _config(tmp_path / "recovered", release)
    assert api.publish_batch(fresh).complete
    assert fresh.output.read_bytes() == original
    assert _audit(fresh).returncode == 0


@pytest.mark.parametrize("artifact", ["csv", publication.CASES, publication.USAGE, publication.MANIFEST])
def test_detached_intake_rejects_altered_files(tmp_path, release, artifact):
    config = _config(tmp_path, release)
    api.publish_batch(config)
    path = config.output if artifact == "csv" else config.run_dir / artifact
    with path.open("ab") as file:
        file.write(b"corrupt\n")
    with pytest.raises(publication.PublicationError) as error:
        publication.read_publication(config.output, config.run_dir)
    assert error.value.diagnostic.code == "invalid_artifacts"


def test_staged_trace_tampering_is_caught_before_install(tmp_path, release, monkeypatch):
    config = _config(tmp_path, release)
    serialize = publication.trace_text

    def corrupt(envelope):
        return serialize(envelope).replace('"kind":"case"', '"kind":"failure"')

    monkeypatch.setattr(publication, "trace_text", corrupt)
    with pytest.raises(publication.PublicationError) as error:
        api.publish_batch(config)
    assert error.value.diagnostic.stage == "verification"
    assert error.value.diagnostic.code == "invalid_artifacts"
    assert not list(tmp_path.iterdir())


def test_selected_request_drift_blocks_publication(tmp_path, tmp_path_factory, release, monkeypatch):
    copied = tmp_path_factory.mktemp("changed")
    shutil.copytree(release, copied, dirs_exist_ok=True)
    config = _config(tmp_path / "run", copied)
    evaluate = api.evaluate_case

    def edit_selected_input(request, *, context):
        decision = evaluate(request, context=context)
        with config.request_file.open("ab") as stream:
            stream.write(b"changed during evaluation\n")
        return decision

    monkeypatch.setattr(api, "evaluate_case", edit_selected_input)
    with pytest.raises(publication.PublicationError) as error:
        api.publish_batch(config)
    assert error.value.diagnostic.stage == "verification"
    assert error.value.diagnostic.code == "input_changed"
    assert not config.output.exists() and not config.run_dir.exists()


def test_programmatic_live_configuration_is_denied_before_destination_reservation(tmp_path, release):
    config = _config(tmp_path, release).model_copy(update={"mode": "live"})
    with pytest.raises(publication.PublicationError) as error:
        api.publish_batch(config)
    assert error.value.diagnostic.cause_code == "inference_denied"
    assert not list(tmp_path.iterdir())


def test_unsafe_run_id_is_not_echoed_by_cli(tmp_path, release):
    config = _config(tmp_path, release)
    synthetic_secret = "sk-proj-syntheticCredentialNotForDisplay123456"
    result = _cli(config, run_id=synthetic_secret)
    assert result.returncode == 1
    assert "invalid_run_id" in result.stderr
    assert synthetic_secret not in result.stdout + result.stderr
    assert not list(tmp_path.iterdir())


def test_producing_run_and_trace_identities(tmp_path, release):
    config = _config(tmp_path, release)
    manifest = api.publish_batch(config, run_id="run_gate_f_ident")
    with (config.run_dir / publication.CASES).open(encoding="utf-8") as source:
        traces = [parse_trace(line) for line in source]
    assert tuple(item.trace.case_id for item in traces) == manifest.request_ids
    assert all(item.trace.run.run_id == manifest.run_id and item.trace.run.split == manifest.split
               and item.trace.run.policy_digest == manifest.policy_digest and not item.usage_ids for item in traces)
