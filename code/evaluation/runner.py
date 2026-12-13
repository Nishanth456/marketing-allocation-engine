"""Run the audit with the original release as the request and evidence authority."""

import csv
from pathlib import PurePosixPath

from .artifacts import (
    ArtifactError, audit_usage, file_hash, fingerprint, load_csv, load_traces, parse_json, read_release_file,
)
from .main import InputAuditError, read_manifest_identity, read_request_inventory, verify_manifest_requests
from .replay import ReplayInputError, ReplayInputs, _FILES, read_brief_texts
from .reports import summarize, write_reports
from .verdicts import Finding, Verdict, judge


def _verified_inputs(dataset, identity, inventory, manifest, faults):
    files = dict(identity.input_files)
    required = {f"{name}.sqlite" for name in _FILES} | {inventory.filename}
    if not required <= files.keys():
        raise ArtifactError("manifest omits required original inputs")
    databases = {}
    base = {}
    for name, digest in files.items():
        path = PurePosixPath(name)
        if name in required or len(path.parts) == 2 and path.parts[0] == "campaign_briefs" and path.suffix == ".md":
            base[name] = digest
            if name.endswith(".sqlite"):
                databases[name] = digest
        elif len(path.parts) < 2 or path.parts[0] != "media":
            raise ArtifactError("manifest file is outside the approved dataset inventory")
        if file_hash(read_release_file(dataset, name)) != digest:
            faults.append("input_digest: " + name)
    return {
        "run_id": identity.run_id, "split": identity.split, "release_digest": fingerprint(base),
        "request_file_digest": inventory.digest, "evidence_fingerprint": fingerprint(databases),
        "policy_digest": manifest["policy_digest"], "inference_mode": "off" if not manifest["model_versions"] else "recorded",
    }


def _unavailable(case_id, code, reason):
    return Verdict(case_id, "FAIL", "technical_failure", None, None,
                   (Finding(code, "integrity", "FAIL", reason),))


def audit(dataset, split, output, run_dir):
    inventory = read_request_inventory(dataset, split)
    ids = tuple(item.case_id for item in inventory.requests)
    faults = []
    try:
        manifest_path = run_dir / "manifest.json"
        identity = read_manifest_identity(manifest_path)
        manifest = parse_json(manifest_path.read_bytes())
        verify_manifest_requests(inventory, identity)
        run = _verified_inputs(dataset.resolve(), identity, inventory, manifest, faults)
    except (InputAuditError, ArtifactError, OSError, ValueError):
        faults.append("manifest_identity_or_input_inventory")
        verdicts = tuple(_unavailable(key, "unbound_run", "No trustworthy manifest binds this run to the original requests.") for key in ids)
        return verdicts, summarize(verdicts, faults, split, "unbound"), {"findings": ("unbound_run",)}

    artifacts = {}
    for name, path, digest in (
        ("csv", output, manifest["csv_digest"]),
        ("cases", run_dir / "cases.jsonl", manifest["cases_digest"]),
        ("usage", run_dir / "usage.jsonl", manifest["usage_digest"]),
    ):
        try:
            artifacts[name] = path.read_bytes()
            if file_hash(artifacts[name]) != digest:
                faults.append(f"{name}_digest")
        except OSError:
            faults.append(f"missing_{name}")
    rows, bad_rows, traces, bad_traces = {}, set(), {}, set()
    try:
        rows, bad_rows = load_csv(artifacts.get("csv", b""))
    except (ValueError, csv.Error, RecursionError):
        faults.append("csv_parse")
    try:
        traces, bad_traces = load_traces(artifacts.get("cases", b""))
    except (ValueError, RecursionError):
        faults.append("trace_parse")
    for records, label in ((rows, "csv"), (traces, "trace")):
        expected_order = tuple(identifier for identifier in ids if identifier in records)
        if tuple(records) != expected_order:
            faults.append(f"{label}_extra_or_out_of_order")
    try:
        usage, usage_faults = audit_usage(artifacts.get("usage", b""), traces, manifest)
    except (ValueError, AttributeError, TypeError, KeyError, RecursionError):
        usage, usage_faults = {}, ("usage_parse",)
    if "missing_usage" in faults or "usage_digest" in faults:
        usage_faults = (*usage_faults, "usage_file_integrity")
    faults.extend(usage_faults)
    usage["findings"] = usage_faults

    try:
        reader = ReplayInputs(dataset)
        briefs = read_brief_texts(dataset.resolve())
    except (ReplayInputError, OSError, ValueError):
        faults.append("original_evidence_unreadable")
        verdicts = tuple(_unavailable(key, "evidence_intake", "Independent replay could not open the original evidence.") for key in ids)
        return verdicts, summarize(verdicts, faults, split, identity.run_id), usage
    verdict_list = []
    declared_briefs = {digest for name, digest in identity.input_files if name.startswith("campaign_briefs/")}
    for request in inventory.requests:
        identifier = request.case_id
        if identifier in bad_rows or identifier in bad_traces:
            result = _unavailable(identifier, "duplicate_or_malformed_case", "A duplicate or malformed case record prevents verification.")
        elif faults and any(code.startswith("input_digest") for code in faults):
            result = _unavailable(identifier, "unbound_evidence", "An original input differs from the producing manifest.")
        elif identifier not in traces:
            result = _unavailable(identifier, "missing_trace", "No attributable case or failure trace was supplied.")
        else:
            try:
                case = reader.reconstruct(request)
                brief = briefs[request.campaign_id]
                if brief[1] not in declared_briefs:
                    result = _unavailable(identifier, "brief_manifest_coverage", "The case brief is absent from the run inventory.")
                else:
                    result = judge(dataset, case, rows.get(identifier), traces[identifier], run, brief, reader)
            except (ReplayInputError, OSError, KeyError, RecursionError):
                result = _unavailable(identifier, "evidence_intake", "Could not reconstruct case evidence from the original release.")
        verdict_list.append(result)
    verdicts = tuple(verdict_list)
    return verdicts, summarize(verdicts, faults, split, identity.run_id), usage


def audit_and_write(dataset, split, output, run_dir, report_dir):
    destination = report_dir.resolve()
    protected = (dataset.resolve(), run_dir.resolve(), output.resolve())
    if any(destination.is_relative_to(path) or path.is_relative_to(destination) for path in protected):
        raise ValueError("report destination overlaps an original input or producing artifact")
    verdicts, summary, usage = audit(dataset, split, output, run_dir)
    write_reports(destination, verdicts, summary, usage)
    return summary
