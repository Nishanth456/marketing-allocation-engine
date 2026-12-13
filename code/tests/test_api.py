"""M8 Gate A case binding and offline API boundary tests."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
from datetime import date, timedelta
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

from campaign.api import BindingDiagnostic, BindingError, BoundCase, plan_case, run_batch
from campaign.contracts import ResolveReferenceArgs, RunConfig
from campaign.evidence import EVIDENCE_FILENAMES


ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "dataset"


def _config(tmp_path, *, dataset=DATASET, split="scored"):
    return RunConfig(dataset=dataset, split=split, output=tmp_path / "plans.csv",
                     run_dir=tmp_path / "traces", ledger=tmp_path / "private.sqlite")


def _failure(error, code):
    assert isinstance(error.value.diagnostic, BindingDiagnostic)
    assert error.value.diagnostic.code == code
    assert str(error.value) == error.value.diagnostic.detail


@pytest.fixture(scope="module")
def scored(tmp_path_factory):
    with run_batch(_config(tmp_path_factory.mktemp("api-scored"))) as batch:
        yield batch


@pytest.fixture
def release(tmp_path):
    target = tmp_path / "input release"
    shutil.copytree(DATASET / "campaign_briefs", target / "campaign_briefs")
    for name in EVIDENCE_FILENAMES:
        shutil.copyfile(DATASET / name, target / name)
    path = DATASET / "marketing_requests.csv"
    with path.open(encoding="utf-8", newline="") as source:
        requests = csv.DictReader(source)
        with (target / path.name).open("w", encoding="utf-8", newline="") as dest:
            writer = csv.DictWriter(dest, requests.fieldnames)
            writer.writeheader()
            writer.writerows(row for row in requests if row["case_id"] in {"case_37", "case_68"})
    return target


def _edit_request(release, case_id, **changes):
    path = release / "marketing_requests.csv"
    with path.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        fieldnames, rows = reader.fieldnames, list(reader)
    with path.open("w", encoding="utf-8", newline="") as dest:
        writer = csv.DictWriter(dest, fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row | changes if row["case_id"] == case_id else row)


def test_binds_canonical_request_brief_clauses_and_evidence(scored):
    assert len(scored.case_ids) == 500
    context = scored.bind("case_37")
    canonical = context.binding
    assert isinstance(canonical, BoundCase)
    assert plan_case(canonical.request, context=context) == canonical
    assert canonical.key.case_id == "case_37" and canonical.split == "scored"
    assert canonical.request.campaign_id == canonical.brief.campaign_id
    assert canonical.clauses.key == canonical.key
    assert canonical.inference_mode == "off"
    assert len(canonical.evidence_fingerprint) == 64

    evidence = context.collect_evidence(canonical.key)
    assert evidence.key == canonical.key and evidence.brief == canonical.brief
    assert {row.payload.delivery_id for row in evidence.deliveries} == {
        "delivery_1314", "delivery_1315", "delivery_1316",
    }
    assert all(row.owner == canonical.key and row.payload.delivery_date <= canonical.key.as_of
               for row in evidence.deliveries)
    assert all(row.owner == canonical.key and row.source_key.reported_on <= canonical.key.as_of
               for row in (*evidence.outcomes, *evidence.reviews, *evidence.limits, *evidence.assignments))
    assert all(not hasattr(context, attr) for attr in ("reader", "connection", "query", "execute"))


@pytest.mark.parametrize("case_id", ("../case_37", "case_37/extra", "case 37", "case_37\x00", "case_37:fork", ""))
def test_invalid_case_id_is_typed(scored, case_id):
    with pytest.raises(BindingError) as error:
        scored.bind(case_id)
    _failure(error, "invalid_request")


def test_unknown_id_and_altered_campaign_cutoff_or_question_are_denied(scored):
    with pytest.raises(BindingError) as error:
        scored.bind("case_99999")
    _failure(error, "unknown_case")
    context = scored.bind("case_37")
    request = context.binding.request
    for change in (
        {"case_id": "case_68"}, {"campaign_id": "campaign_999"},
        {"as_of": request.as_of + timedelta(days=1)}, {"question": "Read delivery_1977."},
    ):
        with pytest.raises(BindingError) as error:
            plan_case(request.model_copy(update=change), context=context)
        _failure(error, "case_mismatch")
    with pytest.raises(BindingError) as error:
        plan_case(request.model_copy(update={"case_id": "/not/a/case"}), context=context)
    _failure(error, "invalid_request")
    with pytest.raises(BindingError) as error:
        context.collect_evidence(request.key.model_copy(update={"as_of": "2030-02-31"}))
    _failure(error, "invalid_request")


def test_named_peer_reference_stays_bound_to_the_literally_authorized_case(scored):
    permitted = scored.bind("case_68")
    other = scored.bind("case_37")
    selector = ResolveReferenceArgs(delivery_id="delivery_1977", purpose="benchmark")
    result = permitted.resolve_reference(permitted.binding.key, selector)
    match, = result.matches
    assert match.delivery.owner == permitted.binding.key
    assert match.delivery.role == "peer" and match.scope.payload.case_id is None
    assert permitted.collect_evidence(permitted.binding.key).references == (match,)

    for key, expected in ((permitted.binding.key, "case_mismatch"), (other.binding.key, "evidence_denied")):
        with pytest.raises(BindingError) as error:
            other.resolve_reference(key, selector)
        _failure(error, expected)
    assert other.collect_evidence(other.binding.key).references == ()
    assert scored.bind("case_68").collect_evidence(permitted.binding.key).references == ()


def test_literal_foreign_client_delivery_still_denied(release, tmp_path):
    _edit_request(release, "case_68", question="Benchmark delivery_1314.")
    with run_batch(_config(tmp_path, dataset=release)) as batch:
        context = batch.bind("case_68")
        selector = ResolveReferenceArgs(delivery_id="delivery_1314", purpose="benchmark")
        with pytest.raises(BindingError) as error:
            context.resolve_reference(context.binding.key, selector)
        _failure(error, "evidence_denied")


def test_future_named_reference_and_cutoff_changes_are_denied(release, tmp_path):
    with closing(sqlite3.connect(release / "delivery_report.sqlite")) as connection:
        day, = connection.execute(
            "SELECT delivery_date FROM delivery_report WHERE delivery_id = ?", ("delivery_1977",),
        ).fetchone()
    prior_day = date.fromisoformat(day) - timedelta(days=1)
    _edit_request(release, "case_68", as_of=prior_day.isoformat())
    with run_batch(_config(tmp_path, dataset=release)) as batch:
        context = batch.bind("case_68")
        selector = ResolveReferenceArgs(delivery_id="delivery_1977", purpose="benchmark")
        with pytest.raises(BindingError) as error:
            context.resolve_reference(context.binding.key, selector)
        _failure(error, "evidence_denied")
        with pytest.raises(BindingError) as error:
            context.resolve_reference(context.binding.key.model_copy(update={"as_of": date.fromisoformat(day)}),
                                      selector)
        _failure(error, "case_mismatch")


def test_missing_brief_and_invalid_request_file_have_distinct_diagnostics(release, tmp_path):
    _edit_request(release, "case_37", campaign_id="campaign_X")
    with pytest.raises(BindingError) as error:
        run_batch(_config(tmp_path, dataset=release))
    _failure(error, "missing_brief")
    assert "campaign_X" not in str(error.value)
    _edit_request(release, "case_37", as_of="invalid-date")
    with pytest.raises(BindingError) as error:
        run_batch(_config(tmp_path, dataset=release))
    _failure(error, "invalid_release")


def test_release_case_with_wrong_but_existing_campaign_fails_evidence_binding(release, tmp_path):
    config = _config(tmp_path, dataset=release)
    with run_batch(config) as batch:
        foreign_campaign = batch.bind("case_68").binding.key.campaign_id
    _edit_request(release, "case_37", campaign_id=foreign_campaign)
    with run_batch(config) as batch:
        context = batch.bind("case_37")
        with pytest.raises(BindingError) as error:
            context.collect_evidence(context.binding.key)
        _failure(error, "evidence_integrity")


@pytest.mark.parametrize("change,code", (
    ({"mode": "live"}, "inference_denied"),
    ({"split": "all"}, "invalid_config"),
    ({"dataset": DATASET / ".." / "dataset"}, "unsafe_path"),
    ({"output": ROOT / "code" / "unsafe.csv"}, "unsafe_path"),
    ({"run_dir": ROOT / "codex"}, "unsafe_path"),
    ({"ledger": ROOT / ".env"}, "unsafe_path"),
))
def test_bad_config_is_denied_before_evidence_access(tmp_path, change, code):
    config = _config(tmp_path)
    with pytest.raises(BindingError) as error:
        run_batch(config.model_copy(update=change))
    _failure(error, code)
    assert not config.output.exists() and not config.run_dir.exists() and not config.ledger.exists()


def test_sample_and_scored_destinations_are_reserved(tmp_path):
    sample = _config(tmp_path, split="sample")
    scored = _config(tmp_path, split="scored")
    for config, change in (
        (sample, {"output": ROOT / "output.csv"}),
        (sample, {"run_dir": ROOT / "code" / "evaluation" / "traces"}),
        (scored, {"output": ROOT / ".runs" / "sample" / "plan.csv"}),
    ):
        with pytest.raises(BindingError) as error:
            run_batch(config.model_copy(update=change))
        _failure(error, "unsafe_path")


def test_existing_output_and_nonempty_trace_dir_are_denied(tmp_path):
    config = _config(tmp_path)
    config.output.write_text("preserve", encoding="utf-8")
    with pytest.raises(BindingError) as error:
        run_batch(config)
    _failure(error, "unsafe_path")
    config.run_dir.mkdir()
    (config.run_dir / "previous.json").touch()
    with pytest.raises(BindingError) as error:
        run_batch(config.model_copy(update={"output": tmp_path / "new.csv"}))
    _failure(error, "unsafe_path")
    assert config.output.read_text(encoding="utf-8") == "preserve"


@pytest.mark.parametrize("name", ("marketing_requests.csv", "ads.sqlite", "campaign_briefs/nike.md"))
def test_hardlinked_inputs_are_rejected_before_open(release, tmp_path, monkeypatch, name):
    path = release / name
    external = tmp_path / path.name
    path.rename(external)
    try:
        os.link(external, path)
    except PermissionError:
        external.rename(path)
        real_stat = Path.stat

        def report_alias(target, *, follow_symlinks=True):
            info = real_stat(target, follow_symlinks=follow_symlinks)
            if target == path and follow_symlinks:
                return SimpleNamespace(st_mode=info.st_mode, st_nlink=2)
            return info

        monkeypatch.setattr(Path, "stat", report_alias)
    with pytest.raises(BindingError) as error:
        run_batch(_config(tmp_path, dataset=release))
    _failure(error, "unsafe_path")


def test_redirected_input_ancestor_is_rejected_before_open(release, tmp_path, monkeypatch):
    from stat import FILE_ATTRIBUTE_REPARSE_POINT

    ancestor = release / "campaign_briefs"
    real_lstat = Path.lstat

    def mark_redirect(path):
        info = real_lstat(path)
        if path == ancestor:
            return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=FILE_ATTRIBUTE_REPARSE_POINT)
        return info

    monkeypatch.setattr(Path, "lstat", mark_redirect)
    with pytest.raises(BindingError) as error:
        run_batch(_config(tmp_path, dataset=release))
    _failure(error, "unsafe_path")


def test_sqlite_sidecar_is_rejected(release, tmp_path):
    (release / "ads.sqlite-wal").touch()
    with pytest.raises(BindingError) as error:
        run_batch(_config(tmp_path, dataset=release))
    _failure(error, "unsafe_path")


def test_closed_batch_and_cross_thread_reads_are_typed(tmp_path):
    with run_batch(_config(tmp_path, split="sample")) as batch:
        context = batch.bind("case_33")
        with ThreadPoolExecutor(max_workers=1) as pool:
            with pytest.raises(BindingError) as error:
                pool.submit(context.collect_evidence, context.binding.key).result()
        _failure(error, "wrong_worker")
    with pytest.raises(BindingError) as error:
        context.collect_evidence(context.binding.key)
    _failure(error, "closed_batch")


def test_separate_process_blocks_network_providers_secrets_and_answer_reads(tmp_path):
    script = """
import importlib.abc
import os
from pathlib import Path
import sys

root, dest = map(Path, sys.argv[1:3])
split, unavailable_request = sys.argv[3:]
dataset = root / "dataset"
forbidden = {".env", ".env.example", "sample_output.csv", "output.csv", unavailable_request}

class NoProvider(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {"openai", "httpx", "evaluation", "main"}:
            raise AssertionError("unexpected CLI, evaluator, or provider import")

def check(event, args):
    if event.startswith("socket."):
        raise AssertionError("network unavailable")
    if event == "open" and not isinstance(args[0], int):
        path = Path(os.fsdecode(args[0]))
        if path.name in forbidden or path.name.endswith(".sqlite") and "private" in path.name:
            raise AssertionError("unexpected protected file open")

sys.meta_path.insert(0, NoProvider())
sys.addaudithook(check)
sys.path.insert(0, str(root / "code"))
from campaign.api import plan_case, run_batch
from campaign.contracts import RunConfig

config = RunConfig(dataset=dataset, split=split, output=dest / "plans.csv",
                   run_dir=dest / "traces", ledger=dest / "private.sqlite")
with run_batch(config) as batch:
    assert len(batch.case_ids) == (37 if split == "sample" else 500)
    context = batch.bind(batch.case_ids[0])
    bound = plan_case(context.binding.request, context=context)
    assert bound.inference_mode == "off" and bound.split == split
    assert context.collect_evidence(bound.key).request == bound.request
assert not dest.exists()
"""
    env = {key: value for key, value in os.environ.items()
           if "API_KEY" not in key and not key.startswith("CAMPAIGN_INFERENCE_")}
    for split, other_csv in (("sample", "marketing_requests.csv"), ("scored", "sample_marketing_requests.csv")):
        result = subprocess.run(
            [sys.executable, "-IB", "-c", script, str(ROOT), str(tmp_path / "unused"), split, other_csv],
            env=env, capture_output=True, text=True, timeout=20,
        )
        assert result.returncode == 0, result.stdout + result.stderr
