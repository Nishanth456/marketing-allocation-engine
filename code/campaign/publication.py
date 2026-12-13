"""Single-writer publication and detached intake for a complete offline run."""

from contextlib import ExitStack, contextmanager
from hashlib import file_digest, sha256
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import platform
import sys
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

from . import api
from .contracts import Contract, FileDigest, ID, REQUEST_FILES, RunConfig, RunManifest
from .creative import _catalog_path
from .decision import CaseDecision, DecisionFailure
from .evidence import EVIDENCE_FILENAMES
from .inference_safety import admitted_ids
from .trace import (
    CaseEnvelope, RunBinding, build_case, build_failure, parse_trace, policy_digest,
    trace_text, usage_bytes, verify_case,
)
from .writer import WireError, assert_safe, content_digest, csv_bytes, encode_row, json_text, json_value, parse_csv


SCHEMA = "m8f-1"
CASES = "cases.jsonl"
USAGE = "usage.jsonl"
MANIFEST = "manifest.json"
_CODE = Path(__file__).resolve().parents[1]
_PROMPTS = ("prompts/clauses.md", "prompts/visual.md")
_REQUIREMENTS = ("requirements-inference.txt", "requirements.txt")
_EMPTY_USAGE = usage_bytes(())

Stage = Literal["preflight", "evaluation", "verification", "publication", "intake"]
FailureCode = Literal[
    "invalid_run_id", "binding_denied", "destination_claimed", "case_failed",
    "invalid_artifacts", "input_changed", "io_failure", "interrupted", "internal_failure",
]
_MESSAGES: dict[FailureCode, str] = {
    "invalid_run_id": "Expected a safe run identifier.",
    "binding_denied": "The run configuration, release or destinations failed validation.",
    "destination_claimed": "A writer already owns a destination.",
    "case_failed": "A case failed before the run could be published.",
    "invalid_artifacts": "The artifacts are incomplete or failed integrity verification.",
    "input_changed": "A producing input changed during the run.",
    "io_failure": "A run file could not be read or written.",
    "interrupted": "The run was interrupted.",
    "internal_failure": "An unexpected run failure blocked publication.",
}


class PublicationDiagnostic(Contract):
    stage: Stage
    code: FailureCode
    detail: str
    case_id: ID | None = None
    cause_code: ID | None = None


class PublicationError(ValueError):
    """A safe, typed failure shared by the API and the CLI."""

    def __init__(self, stage: Stage, code: FailureCode, *, case_id=None, cause_code=None):
        self.diagnostic = PublicationDiagnostic(stage=stage, code=code, detail=_MESSAGES[code],
                                                case_id=_safe_id(case_id), cause_code=_safe_id(cause_code))
        super().__init__(self.diagnostic.detail)


def _safe_id(value) -> str | None:
    return value if isinstance(value, str) and admitted_ids((value,)) else None


def _sha(path: Path) -> str:
    api._input_file(path)
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _inventory(root: Path, names) -> tuple[FileDigest, ...]:
    return tuple(FileDigest(relative_name=name, digest=_sha(root / name)) for name in sorted(names))


def _inventory_digest(files: tuple[FileDigest, ...]) -> str:
    return content_digest({item.relative_name: item.digest for item in files})


def _source_inventory() -> tuple[FileDigest, ...]:
    modules = (f"campaign/{path.name}" for path in (_CODE / "campaign").glob("*.py"))
    return _inventory(_CODE, ("main.py", "campaign/creative_annotations.json", *modules))


def _config_digest(config: RunConfig) -> str:
    values = config.model_dump(mode="python", exclude={"dataset", "output", "run_dir", "ledger"})
    for name in ("cumulative_ceiling_usd", "planned_ceiling_usd"):
        values[name] = int(values[name] * 100)
    return content_digest(values | {"request_file": config.request_file.name,
                                    "output": "plan.csv", "run_dir": "artifacts"})


def _file_map(files: tuple[FileDigest, ...]) -> dict[str, str]:
    names = tuple(item.relative_name for item in files)
    if names != tuple(sorted(set(names))):
        raise WireError("file inventory is not canonical")
    for name in names:
        path = PurePosixPath(name)
        if (not path.parts or path.anchor or PureWindowsPath(name).anchor or "\\" in name or ":" in name
                or ".." in path.parts or path.as_posix() != name):
            raise WireError("invalid inventory path")
    return {item.relative_name: item.digest for item in files}


def _run_binding(manifest: RunManifest) -> RunBinding:
    files = _file_map(manifest.input_files)
    request_file = REQUEST_FILES[manifest.split]
    databases = {name: files[name] for name in EVIDENCE_FILENAMES}
    base = databases | {request_file: files[request_file]}
    for name, digest in files.items():
        path = PurePosixPath(name)
        if len(path.parts) == 2 and path.parts[0] == "campaign_briefs" and path.suffix == ".md":
            base[name] = digest
        elif name not in base and not (len(path.parts) > 1 and path.parts[0] == "media"):
            raise WireError("undeclared release input type")
    if tuple(_file_map(manifest.prompts)) != _PROMPTS:
        raise WireError("incorrect prompt inventory")
    return RunBinding(run_id=manifest.run_id, split=manifest.split, release_digest=content_digest(base),
                      request_file_digest=files[request_file], evidence_fingerprint=content_digest(databases),
                      policy_digest=manifest.policy_digest)


def _write(path: Path, data: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _install(staged: Path, target: Path) -> None:
    # Claim the name exclusively even when a different process ignores our locks.
    if api._local_path(target) != target:
        raise WireError("destination changed during publication")
    with target.open("xb") as claim:
        identity = os.fstat(claim.fileno())
    if api._local_path(target) != target or not os.path.samestat(identity, target.lstat()):
        raise WireError("destination claim changed")
    # The staging directory is on the target volume. Replace only our own empty claim.
    staged.replace(target)


@contextmanager
def _reserve(destination: Path):
    api._local_path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Windows compares path components case-insensitively, including lock names.
    lock = destination.with_name(f".{destination.name}.campaign-reservation")
    api._local_path(lock)
    try:
        with lock.open("xb") as stream:
            identity = os.fstat(stream.fileno())
    except FileExistsError:
        raise PublicationError("preflight", "destination_claimed") from None
    try:
        yield
    finally:
        if lock.exists() and os.path.samestat(identity, lock.lstat()):
            lock.unlink()


def _verify_files(manifest: RunManifest, output: Path, run_dir: Path, *, requests=None) -> None:
    """Bind detached Gate E records to the actual CSV and this run's receipt stream."""
    run = _run_binding(manifest)
    data = output.read_bytes()
    rows = parse_csv(data, expected_case_ids=manifest.request_ids)
    if (manifest.schema_version != SCHEMA or not rows or manifest.model_versions
            or sha256(data).hexdigest() != manifest.csv_digest
            or csv_bytes(rows, expected_case_ids=manifest.request_ids) != data
            or _sha(run_dir / USAGE) != manifest.usage_digest
            or (run_dir / USAGE).read_bytes() != _EMPTY_USAGE):
        raise WireError("published CSV or offline usage does not match the manifest")
    brief_digests = {item.digest for item in manifest.input_files if item.relative_name.startswith("campaign_briefs/")}
    media_digests = {item.digest for item in manifest.input_files if item.relative_name.startswith("media/")}
    observed_briefs, observed_media = set(), set()
    digest = sha256()
    api._input_file(run_dir / CASES)
    with (run_dir / CASES).open("rb") as stream:
        for index, (row, line) in enumerate(zip(rows, stream, strict=True)):
            if not line.endswith(b"\n") or line.endswith(b"\r\n"):
                raise WireError("expected one LF-terminated trace per case")
            digest.update(line)
            envelope = parse_trace(line[:-1].decode("utf-8"))
            cells = encode_row(row)
            if (not isinstance(envelope, CaseEnvelope) or envelope.trace.run != run
                    or envelope.encoded != cells or envelope.usage_ids):
                raise WireError("trace does not bind the output row and offline run")
            observed_briefs.add(envelope.trace.brief_digest)
            observed_media.update(item.asset_digest for item in envelope.trace.creative_records if item.asset_digest)
            if requests is not None:
                verify_case(envelope, cells, requests[index], run)
    if (digest.hexdigest() != manifest.cases_digest or observed_briefs != brief_digests
            or not observed_media <= media_digests):
        raise WireError("trace coverage, evidence inventory or file digest differs")


def read_publication(output: Path, run_dir: Path) -> RunManifest:
    """Require a complete, internally consistent run before accepting its output."""
    try:
        output, run_dir = api._local_path(output), api._local_path(run_dir)
        marker = run_dir / MANIFEST
        api._input_file(marker)
        api._input_file(output)
        value = json_value(marker.read_bytes().decode("utf-8"))
        assert_safe(value)
        manifest = RunManifest.model_validate(value)
        _verify_files(manifest, output, run_dir)
        return manifest
    except (ValueError, OSError, KeyError):
        raise PublicationError("intake", "invalid_artifacts") from None


def publish(config: RunConfig, *, run_id: str | None = None) -> RunManifest:
    stage: Stage = "preflight"
    case_id = None
    try:
        config = api._validated_config(config)
        run_id = f"run_{uuid4().hex}" if run_id is None else run_id
        if _safe_id(run_id) is None:
            raise PublicationError(stage, "invalid_run_id")
        with ExitStack() as stack:
            for destination in sorted((config.output, config.run_dir)):
                stack.enter_context(_reserve(destination))
            api._validated_config(config)
            sources = _source_inventory()
            dependencies = _inventory(_CODE, _REQUIREMENTS)
            prompts = _inventory(_CODE, _PROMPTS)
            raw_inputs = _inventory(config.dataset, (*EVIDENCE_FILENAMES, config.request_file.name))
            evidence_digest = _inventory_digest(tuple(item for item in raw_inputs
                                                      if item.relative_name in EVIDENCE_FILENAMES))
            csv_dir, staged_run = (
                Path(stack.enter_context(TemporaryDirectory(prefix=".campaign-stage-", dir=path.parent)))
                for path in (config.output, config.run_dir)
            )
            staged_csv = csv_dir / config.output.name
            rows, requests = [], []
            used_media = {}
            with api.run_batch(config) as batch:
                expected_ids = batch.case_ids
                if not expected_ids:
                    raise PublicationError(stage, "binding_denied", cause_code="invalid_release")
                base = tuple(sorted((*raw_inputs, *batch.brief_digests), key=lambda item: item.relative_name))
                run = RunBinding(run_id=run_id, split=config.split, release_digest=_inventory_digest(base),
                                 request_file_digest=_file_map(raw_inputs)[config.request_file.name],
                                 evidence_fingerprint=evidence_digest, policy_digest=policy_digest(config.policy))
                stage = "evaluation"
                with (staged_run / CASES).open("xb") as stream:
                    for identifier in expected_ids:
                        case_id = identifier
                        context = batch.bind(identifier)
                        request = context.binding.request
                        decision = api.evaluate_case(request, context=context)
                        if isinstance(decision, DecisionFailure):
                            failure = build_failure(decision, request, run).failure
                            raise PublicationError(stage, "case_failed", case_id=case_id, cause_code=failure.code)
                        if not isinstance(decision, CaseDecision):
                            raise WireError("unexpected case outcome")
                        envelope = build_case(decision, run)
                        for inspection in decision.completion.inspections:
                            asset = inspection.asset
                            if asset is None:
                                continue
                            name = _catalog_path(asset.relative_path).as_posix()
                            if used_media.setdefault(name, asset.content_digest) != asset.content_digest:
                                raise PublicationError(stage, "input_changed", case_id=case_id)
                        stream.write((trace_text(envelope) + "\n").encode("utf-8"))
                        requests.append(request)
                        rows.append(envelope.row)
                    stream.flush()
                    os.fsync(stream.fileno())
            stage, case_id = "verification", None
            _write(staged_csv, csv_bytes(rows, expected_case_ids=expected_ids))
            _write(staged_run / USAGE, _EMPTY_USAGE)
            used_inputs = _file_map(base) | used_media
            inventory = _inventory(config.dataset, used_inputs)
            if (_file_map(inventory) != used_inputs or _source_inventory() != sources
                    or _inventory(_CODE, _REQUIREMENTS) != dependencies or _inventory(_CODE, _PROMPTS) != prompts):
                raise PublicationError(stage, "input_changed")
            manifest = RunManifest(
                schema_version=SCHEMA, run_id=run.run_id, split=config.split, request_ids=expected_ids,
                input_files=inventory, source_digest=_inventory_digest(sources),
                dependency_digest=_inventory_digest(dependencies), config_digest=_config_digest(config),
                policy_digest=run.policy_digest, model_versions=(), prompts=prompts, platform=sys.platform,
                runtime=f"{platform.python_implementation()} {platform.python_version()}", case_count=len(requests),
                csv_digest=_sha(staged_csv), cases_digest=_sha(staged_run / CASES),
                usage_digest=_sha(staged_run / USAGE), complete=True,
            )
            _verify_files(manifest, staged_csv, staged_run, requests=requests)
            marker = manifest.model_dump(mode="python")
            assert_safe(marker)
            _write(staged_run / MANIFEST, (json_text(marker) + "\n").encode("utf-8"))
            stage = "publication"
            api._validated_config(config)
            config.run_dir.mkdir(exist_ok=True)
            if api._local_path(config.run_dir) != config.run_dir or any(config.run_dir.iterdir()):
                raise WireError("run destination changed during publication")
            _install(staged_csv, config.output)
            for name, digest in ((CASES, manifest.cases_digest), (USAGE, manifest.usage_digest)):
                _install(staged_run / name, config.run_dir / name)
                if _sha(config.run_dir / name) != digest:
                    raise WireError("published artifact differs from its staged digest")
            if _sha(config.output) != manifest.csv_digest:
                raise WireError("published CSV differs from its staged digest")
            _install(staged_run / MANIFEST, config.run_dir / MANIFEST)
            return manifest
    except PublicationError:
        raise
    except api.BindingError as exc:
        raise PublicationError(stage, "binding_denied", case_id=case_id, cause_code=exc.diagnostic.code) from None
    except KeyboardInterrupt:
        raise PublicationError(stage, "interrupted", case_id=case_id) from None
    except (WireError, ValueError, KeyError):
        raise PublicationError(stage, "invalid_artifacts", case_id=case_id) from None
    except OSError:
        raise PublicationError(stage, "io_failure", case_id=case_id) from None
    except Exception:
        raise PublicationError(stage, "internal_failure", case_id=case_id) from None
