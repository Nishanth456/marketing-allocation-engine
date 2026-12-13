"""Independent intake for the public CSV and the detached M8 trace format."""

from collections import Counter
import csv
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re


HEADER = (
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
)
ARRAYS = (1, 3, 4, 5, 6)
MONEY = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?\Z")


class ArtifactError(ValueError):
    pass


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ArtifactError("duplicate JSON key")
        result[key] = value
    return result


def _nonfinite(_value):
    raise ArtifactError("non-finite JSON number")


def parse_json(data):
    return json.loads(data, object_pairs_hook=_unique, parse_float=Decimal, parse_constant=_nonfinite)


def canonical(value):
    """Serialize the published canonical JSON contract without the producer."""
    if isinstance(value, dict):
        return "{" + ",".join(canonical(key) + ":" + canonical(value[key]) for key in sorted(value)) + "}"
    if isinstance(value, (tuple, list)):
        return "[" + ",".join(map(canonical, value)) + "]"
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ArtifactError("non-finite number")
        if value == 0:
            return "0"
        result = format(value, "f") if abs(value.adjusted()) <= 100 else str(value).lower()
        return result.rstrip("0").rstrip(".") if "." in result and "e" not in result else result
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def fingerprint(value):
    return file_hash(canonical(value).encode("utf-8"))


def file_hash(data):
    return sha256(data).hexdigest()


def cents(value):
    if type(value) not in (int, Decimal):
        raise ArtifactError("cash must be a JSON number")
    if not Decimal(value).is_finite():
        raise ArtifactError("non-finite cash")
    numerator, denominator = Decimal(value).as_integer_ratio()
    if numerator < 0 or numerator * 100 % denominator:
        raise ArtifactError("cash needs nonnegative exact cents")
    return numerator * 100 // denominator


@dataclass(frozen=True, slots=True)
class PublicRow:
    cells: tuple[str, ...]
    values: dict
    funding: tuple[tuple[tuple[str, str], int], ...]
    held: int


def _identifier(value):
    return isinstance(value, str) and bool(value) and all(ch.isprintable() and not ch.isspace() for ch in value)


def parse_row(cells):
    if len(cells) != len(HEADER) or not _identifier(cells[0]) or not cells[-1].strip() or not MONEY.fullmatch(cells[2]):
        raise ArtifactError("invalid case ID, money, rationale, or column count")
    fields = list(cells)
    fields[2] = Decimal(cells[2])
    for index in ARRAYS:
        value = parse_json(cells[index])
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise ArtifactError("JSON cell needs an array of objects")
        fields[index] = value
    funding = []
    for item in fields[1]:
        scope = item.get("scope")
        ad = item.get("ad_variant_id")
        if (set(item) != {"ad_variant_id", "scope", "allocation_usd"} or not isinstance(scope, dict)
                or set(scope) != {"scope_id"} or not _identifier(ad) or not _identifier(scope["scope_id"])):
            raise ArtifactError("invalid funded placement")
        amount = cents(item["allocation_usd"])
        if amount == 0:
            raise ArtifactError("funded placement has zero cash")
        funding.append(((scope["scope_id"], ad), amount))
    if len({pair for pair, _ in funding}) != len(funding):
        raise ArtifactError("repeated funded placement")
    return PublicRow(tuple(cells), dict(zip(HEADER, fields, strict=True)), tuple(funding), cents(fields[2]))


def load_csv(data):
    if data.startswith(b"\xef\xbb\xbf") or not data.endswith(b"\n"):
        raise ArtifactError("CSV must be UTF-8 with a final LF")
    rows = csv.reader(StringIO(data.decode("utf-8"), newline=""), strict=True)
    if tuple(next(rows, ())) != HEADER:
        raise ArtifactError("unexpected CSV header")
    result, bad = {}, set()
    for cells in rows:
        case_id = cells[0] if cells else ""
        if case_id in result or case_id in bad:
            bad.add(case_id)
            continue
        try:
            result[case_id] = parse_row(cells)
        except (ValueError, ArithmeticError):
            bad.add(case_id)
    return result, bad


def load_traces(data):
    result, bad = {}, set()
    if data and not data.endswith(b"\n"):
        raise ArtifactError("trace must end with LF")
    for line in data.split(b"\n")[:-1]:
        value = parse_json(line)
        if not isinstance(value, dict):
            raise ArtifactError("trace line is not an object")
        if value.get("kind") == "case":
            body = value.get("trace")
        elif value.get("kind") == "failure":
            failure = value.get("failure")
            body = failure.get("key") if isinstance(failure, dict) else None
        else:
            body = None
        if not isinstance(body, dict) or not _identifier(body.get("case_id")):
            raise ArtifactError("trace line has no attributable case")
        identifier = body["case_id"]
        if identifier in result:
            bad.add(identifier)
        result.setdefault(identifier, value)
    return result, bad


def request_payload(request):
    names = (
        "case_id", "campaign_id", "question", "as_of", "decision_deadline", "budget_usd", "objective",
        "success_event", "outcome_value_usd", "incentive_cost_usd", "secondary_metric",
        "secondary_operator", "secondary_limit_pct",
    )
    fields = dict(zip(names, request.cells, strict=True))
    for name in ("budget_usd", "outcome_value_usd", "incentive_cost_usd", "secondary_limit_pct"):
        fields[name] = Decimal(fields[name]) if fields[name] else None
    return fields


def source_identity(source):
    names = source["native_key"]
    if not isinstance(names, list) or not names or any(not _identifier(name) for name in names):
        raise ArtifactError("invalid native source key")
    return source["source"], tuple(names), source.get("reported_on"), source.get("effective_on")


def audit_usage(data, envelopes, manifest):
    """Reconcile run-scoped receipts, separating counted spend from unknowns."""
    faults = set()
    if data and not data.endswith(b"\n"):
        raise ArtifactError("usage must end with LF")
    records = {}
    references = Counter()
    owners = {}
    for identifier, envelope in envelopes.items():
        ids = envelope.get("usage_ids", [])
        body = envelope.get("trace", {}) if envelope.get("kind") == "case" else envelope
        events = body.get("events", []) if envelope.get("kind") == "case" else body.get("usage_events", [])
        event_ids = {key for event in events for key in event.get("usage_ids", ())}
        if len(set(ids)) != len(ids) or set(ids) != event_ids or ids != body.get("usage_ids", []):
            faults.add("usage_reference")
        for key in ids:
            references[key] += 1
            owners.setdefault(key, set()).add(identifier)
        if body.get("run", {}).get("inference_mode") == "off" and ids:
            faults.add("offline_receipt")
    totals = Counter()
    prices = {"estimated_usd": Decimal(0), "billed_usd": Decimal(0)}
    models = {}
    for line in data.split(b"\n")[:-1]:
        record = parse_json(line)
        if not isinstance(record, dict) or not _identifier(record.get("attempt_id")):
            raise ArtifactError("usage record has no identity")
        key = record["attempt_id"]
        if key in records:
            faults.add("duplicate_receipt")
            continue
        records[key] = record
        if record.get("run_id") != manifest["run_id"] or bool(record.get("case_id")) == bool(record.get("shared_task_id")):
            faults.add("usage_owner")
        if record.get("case_id") and (owners.get(key) != {record["case_id"]} or references[key] != 1):
            faults.add("usage_owner")
        if record.get("status") == "cached":
            if not record.get("cache_reference"):
                faults.add("usage_cache_reference")
            if any(record.get(name) not in (None, 0) for name in (*prices, "total_tokens")):
                faults.add("usage_cache_charge")
            totals["cache_hits"] += 1
            continue
        totals["calls"] += 1
        label = f'{record.get("provider")}/{record.get("requested_model")}'
        model = models.setdefault(label, Counter())
        model["calls"] += 1
        for name in ("input_tokens", "output_tokens", "total_tokens", "cached_tokens", "reasoning_tokens"):
            count = record.get(name)
            if count is None:
                totals[f"unknown_{name}"] += 1
            elif type(count) is not int or count < 0:
                faults.add("invalid_usage_count")
            else:
                totals[name] += count
                model[name] += count
        operands = tuple(record.get(name) for name in ("input_tokens", "output_tokens", "total_tokens"))
        if all(type(x) is int for x in operands) and operands[0] + operands[1] != operands[2]:
            faults.add("token_total")
        for name in prices:
            value = record.get(name)
            if value is None:
                totals[f"unknown_{name}"] += 1
            elif type(value) not in (Decimal, int) or not Decimal(value).is_finite() or value < 0:
                faults.add("invalid_usage_cost")
            else:
                prices[name] += value
                model[name] += value
        if record.get("status") == "unreconciled":
            faults.add("usage_unreconciled")
    if records.keys() != references.keys():
        faults.add("usage_reference")
    for key, record in records.items():
        for field in ("parent_attempt_id", "cache_reference"):
            parent_id = record.get(field)
            if parent_id is None:
                continue
            parent = records.get(parent_id)
            if (parent is None or parent_id == key or
                    tuple(parent.get(name) for name in ("case_id", "shared_task_id")) !=
                    tuple(record.get(name) for name in ("case_id", "shared_task_id"))):
                faults.add("usage_lineage")
    if data and not manifest["model_versions"]:
        faults.add("offline_receipt")
    return dict(totals) | prices | {"models": models, "case_count": manifest["case_count"]}, tuple(sorted(faults))


def read_release_file(root: Path, name: str):
    base = root.resolve()
    path = base / name
    if (path.resolve() != path or not path.is_relative_to(base) or not path.is_file()
            or path.stat().st_nlink != 1):
        raise ArtifactError("missing or redirected release input")
    return path.read_bytes()
