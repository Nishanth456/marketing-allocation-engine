"""Independent identity checks and offline decision audit CLI."""

import argparse
import csv
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import io
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re


_REQUEST_HEADERS = (
    "case_id", "campaign_id", "question", "as_of", "decision_deadline",
    "budget_usd", "objective", "success_event", "outcome_value_usd",
    "incentive_cost_usd", "secondary_metric", "secondary_operator", "secondary_limit_pct",
)
_REQUEST_NAMES = {"scored": "marketing_requests.csv", "sample": "sample_marketing_requests.csv"}
_MANIFEST_FIELDS = {
    "schema_version", "run_id", "split", "request_ids", "input_files",
    "source_digest", "dependency_digest", "config_digest", "policy_digest",
    "model_versions", "prompts", "platform", "runtime", "case_count",
    "csv_digest", "cases_digest", "usage_digest", "complete",
}
_DIGEST_FIELDS = {
    "source_digest", "dependency_digest", "config_digest", "policy_digest",
    "csv_digest", "cases_digest", "usage_digest",
}


class InputAuditError(ValueError):
    """An invalid input file, identity, or run manifest."""


@dataclass(frozen=True, slots=True)
class RequestIdentity:
    case_id: str
    campaign_id: str
    as_of: date
    decision_deadline: date
    cells: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RequestInventory:
    split: str
    filename: str
    digest: str
    requests: tuple[RequestIdentity, ...]


@dataclass(frozen=True, slots=True)
class ManifestIdentity:
    run_id: str
    split: str
    request_ids: tuple[str, ...]
    input_files: tuple[tuple[str, str], ...]


def _id(value: object) -> bool:
    return isinstance(value, str) and bool(value) and all(
        char.isprintable() and not char.isspace() for char in value
    )


def _calendar_date(text: str) -> date:
    parsed = date.fromisoformat(text)
    if text != parsed.isoformat():
        raise ValueError("expected a canonical ISO date")
    return parsed


def read_request_inventory(dataset: Path, split: str) -> RequestInventory:
    """Read release identities directly from raw CSV, without planner models."""
    if not isinstance(split, str) or split not in _REQUEST_NAMES:
        raise InputAuditError("unknown request split")
    root = Path(dataset).resolve()
    source = root / _REQUEST_NAMES[split]
    requests = []
    seen = set()
    line = 1
    try:
        if source.resolve() != source:
            raise ValueError("request file redirects outside its declared path")
        raw = source.read_bytes()
        rows = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)
        if tuple(next(rows, ())) != _REQUEST_HEADERS:
            raise ValueError("unexpected request CSV header")
        while True:
            line = rows.line_num + 1
            cells = next(rows, None)
            if cells is None:
                break
            if len(cells) != len(_REQUEST_HEADERS):
                raise ValueError("incorrect request column count")
            case_id, campaign_id, question, cutoff, deadline = cells[:5]
            if not _id(case_id) or not _id(campaign_id) or not question.strip():
                raise ValueError("invalid request identity or blank question")
            if case_id in seen:
                raise ValueError(f"duplicate request identity {case_id}")
            as_of, decision_deadline = _calendar_date(cutoff), _calendar_date(deadline)
            if decision_deadline < as_of:
                raise ValueError("booking deadline precedes request cutoff")
            requests.append(RequestIdentity(case_id, campaign_id, as_of, decision_deadline, tuple(cells)))
            seen.add(case_id)
        if not requests:
            raise ValueError("empty request inventory")
    except (OSError, csv.Error, ValueError) as exc:
        raise InputAuditError(f"{source.name}:{line}: {exc}") from exc
    return RequestInventory(split, source.name, sha256(raw).hexdigest(), tuple(requests))


def _json_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key}")
        result[key] = value
    return result


def _invalid_json_constant(value: str):
    raise ValueError(f"invalid JSON constant {value}")


def _digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _file_inventory(value: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, list):
        raise ValueError("expected a manifest file list")
    files = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != {"relative_name", "digest"}:
            raise ValueError("invalid manifest file entry")
        name, digest = item["relative_name"], item["digest"]
        if not isinstance(name, str) or not name.strip() or not _digest(digest):
            raise ValueError("invalid manifest file name or digest")
        path = PurePosixPath(name)
        if (
            path.is_absolute() or PureWindowsPath(name).anchor or "\\" in name
            or ".." in path.parts or not path.parts or path.as_posix() != name
        ):
            raise ValueError("manifest requires canonical relative file names")
        if name in files:
            raise ValueError(f"duplicate manifest file {name}")
        files[name] = digest
    return tuple(files.items())


def read_manifest_identity(path: Path) -> ManifestIdentity:
    """Check the manifest envelope. M2 audits only its request binding."""
    try:
        data = json.loads(
            Path(path).read_text(encoding="utf-8"),
            object_pairs_hook=_json_object, parse_constant=_invalid_json_constant,
        )
        if not isinstance(data, dict) or data.keys() != _MANIFEST_FIELDS:
            raise ValueError("unexpected manifest fields")
        if not all(_id(data[field]) for field in ("schema_version", "run_id", "split")):
            raise ValueError("invalid manifest identity")
        if data["split"] not in _REQUEST_NAMES:
            raise ValueError("unknown manifest split")
        if data["complete"] is not True:
            raise ValueError("manifest is incomplete")
        if any(not _digest(data[field]) for field in _DIGEST_FIELDS):
            raise ValueError("invalid manifest digest")
        if any(not isinstance(data[field], str) or not data[field].strip() for field in ("platform", "runtime")):
            raise ValueError("invalid manifest platform or runtime")
        if not isinstance(data["model_versions"], list) or not all(_id(item) for item in data["model_versions"]):
            raise ValueError("invalid manifest model versions")
        request_ids = data["request_ids"]
        if not isinstance(request_ids, list) or not all(_id(case_id) for case_id in request_ids):
            raise ValueError("invalid manifest request IDs")
        if len(set(request_ids)) != len(request_ids):
            raise ValueError("duplicate manifest request ID")
        count = data["case_count"]
        if type(count) is not int or count != len(request_ids) or not request_ids:
            raise ValueError("manifest count does not match request IDs")
        _file_inventory(data["prompts"])
        files = _file_inventory(data["input_files"])
        return ManifestIdentity(data["run_id"], data["split"], tuple(request_ids), files)
    except (OSError, ValueError) as exc:
        raise InputAuditError(f"{Path(path).name}: {exc}") from exc


def verify_manifest_requests(inventory: RequestInventory, manifest: ManifestIdentity) -> None:
    if manifest.split != inventory.split:
        raise InputAuditError("manifest and request splits differ")
    expected = tuple(item.case_id for item in inventory.requests)
    if manifest.request_ids != expected:
        missing = sorted(set(expected) - set(manifest.request_ids))
        unexpected = sorted(set(manifest.request_ids) - set(expected))
        if missing or unexpected:
            raise InputAuditError(f"manifest request coverage differs (missing {missing}, unexpected {unexpected})")
        raise InputAuditError("manifest request order differs")
    files = dict(manifest.input_files)
    if files.get(inventory.filename) != inventory.digest:
        raise InputAuditError("manifest request CSV digest differs")
    disallowed = {name for name in _REQUEST_NAMES.values() if name != inventory.filename}
    disallowed.update({"sample_output.csv", "output.csv"})
    if any(PurePosixPath(name).name in disallowed for name in files):
        raise InputAuditError("manifest declares an answer file or a request file from the other split")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit request identities or independently judge a produced run.")
    parser.add_argument("--dataset", type=Path, default=Path(__file__).resolve().parents[2] / "dataset")
    parser.add_argument("--split", choices=tuple(_REQUEST_NAMES), default="scored")
    parser.add_argument("--run-dir", type=Path, help="Optional directory containing an existing manifest.json")
    parser.add_argument("--output", type=Path, help="Existing plan CSV to audit")
    parser.add_argument("--report-dir", type=Path, help="Fresh destination for the independent reports")
    args = parser.parse_args(argv)
    if args.output is not None:
        if args.run_dir is None or args.report_dir is None:
            parser.error("--output requires --run-dir and --report-dir")
        if not __package__:
            import sys

            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from evaluation.runner import audit_and_write

        try:
            summary = audit_and_write(args.dataset, args.split, args.output, args.run_dir, args.report_dir)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        verdicts = summary["verdicts"]
        print(f"Audited {summary['cases']} {args.split} cases. "
              f"PASS {verdicts['PASS']}, FAIL {verdicts['FAIL']}, REVIEW {verdicts['REVIEW']}.")
        return int(bool(verdicts["FAIL"] or verdicts["REVIEW"] or summary["run_findings"]))
    if args.report_dir is not None:
        parser.error("--report-dir requires --output")
    try:
        inventory = read_request_inventory(args.dataset, args.split)
        if args.run_dir is not None:
            verify_manifest_requests(inventory, read_manifest_identity(args.run_dir / "manifest.json"))
    except InputAuditError as exc:
        parser.error(str(exc))
    print(f"Verified {len(inventory.requests)} {inventory.split} request identities.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
