"""Gate E CSV, detached trace, and run usage contracts."""

import csv
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal, localcontext
from hashlib import sha256
from io import StringIO
from pathlib import Path
import subprocess
import sys

from pydantic import SecretStr
import pytest

from campaign.api import evaluate_case, run_batch
from campaign.contracts import (
    Allocation, CaseFailure, CreativeRecommendation, DecisionMetrics, EvidenceRef, Forecast, Metric,
    OUTPUT_HEADER, PlanRow, ProposedComparison, RunConfig, ScopeRef, SecondaryMetric, TraceEvent, UsageRecord,
    row_digest,
)
from campaign.decision import DecisionFailure
from campaign.trace import (
    CaseEnvelope, FailureEnvelope, RunBinding, associate_run, association_text, build_case, build_failure,
    parse_association, parse_trace, policy_digest, trace_text, usage_bytes, verify_association, verify_case,
)
from campaign.writer import WireError, content_digest, csv_bytes, encode_row, json_text, json_value, parse_csv, parse_row


DATASET = Path(__file__).resolve().parents[2] / "dataset"
TOKEN = "sk-proj-synthetic-GateEsample12345"


@pytest.fixture(scope="module")
def batches(tmp_path_factory):
    root = tmp_path_factory.mktemp("wire-fixtures")
    with run_batch(RunConfig(dataset=DATASET, split="sample", output=root / "sample.csv", run_dir=root / "sample")) as sample:
        with run_batch(RunConfig(dataset=DATASET, split="scored", output=root / "scored.csv", run_dir=root / "scored")) as scored:
            yield {"sample": sample, "scored": scored}


def _case(batches, case_id, split="scored"):
    batch = batches[split]
    context = batch.bind(case_id)
    request = context.binding.request
    request_file_digest = sha256(batch.config.request_file.read_bytes()).hexdigest()
    fingerprint = context.binding.evidence_fingerprint
    run = RunBinding(run_id=f"wire-{split}", split=split, release_digest=content_digest((request_file_digest, fingerprint)),
                     request_file_digest=request_file_digest, evidence_fingerprint=fingerprint,
                     policy_digest=policy_digest(batch.config.policy))
    return evaluate_case(request, context=context), request, run


def _artifact(batches, case_id, split="scored"):
    decision, request, run = _case(batches, case_id, split)
    return build_case(decision, run), request, run


def _row():
    scope = ScopeRef(scope_id="scope_1")
    return PlanRow(
        case_id="case_1", allocations_json=(Allocation(ad_variant_id="ad_1", scope=scope,
                                                        allocation_usd=Decimal("12345678901234567890.01")),),
        unallocated_budget_usd=Decimal("12345678901234567890.09"),
        decision_metrics_json=(DecisionMetrics(
            ad_variant_id="ad_1", scope=scope, qualifying_outcomes=0, delivery_ids=(),
            primary=Metric(name="cost_per_outcome", value=None, unit="USD", status="unavailable"),
            secondary=SecondaryMetric(name="uninstall_rate", unit="percent", value=0, status="confirmed",
                                      operator="<=", limit=8, meets_limit=True, numerator=0, denominator=12),
            forecast=Forecast(offer_id="offer_1", projected_count=None),
        ),),
        creative_recommendations_json=(CreativeRecommendation(
            ad_variant_id=None, element="new headline", proposed_change='A "quoted" dial, ₹ and café',
            reference=None,
        ),),
        comparisons_json=(ProposedComparison(
            status="proposed", comparison_id=None, arms=("A", "B"), varied=("line",), held_fixed=(),
            decision_rule="Retain the limit.\nWait for settled results.", estimated_cost_usd=Decimal("10.10"),
            available_for_test_usd=Decimal("90.25"), fits_budget=True,
        ),),
        evidence_refs_json=(EvidenceRef(source_id="report_1", detail="Use this report."),),
        rationale='A "quote", bare CR follows\rsecond line\r\nthird line\nlast.',
    )


def test_all_eight_fields_exact_csv_round_trip_and_presence():
    row = _row()
    with localcontext() as ctx:
        ctx.prec = 6
        wire = csv_bytes((row,), expected_case_ids=("case_1",))
    assert not wire.startswith(b"\xef\xbb\xbf")
    assert wire.split(b"\n", 1)[0].decode() == ",".join(OUTPUT_HEADER)
    assert wire.endswith(b"\n") and not wire.endswith(b"\r\n")
    assert b"12345678901234567890.01" in wire and b"12345678901234567890.09" in wire
    decoded, = parse_csv(wire)
    assert decoded == row and csv_bytes((decoded,)) == wire
    first = decoded.decision_metrics_json[0]
    assert first.primary.value is None and first.secondary.value == 0
    assert first.secondary.numerator == 0 and first.qualifying_outcomes == 0
    assert first.delivery_ids == () and "delivery_ids" in first.model_fields_set
    assert "projected_count" in first.forecast.model_fields_set and first.forecast.projected_count is None
    assert "cost_usd" not in first.forecast.model_fields_set
    assert decoded.creative_recommendations_json[0].ad_variant_id is None
    assert "reference" in decoded.creative_recommendations_json[0].model_fields_set
    assert "fits_deadline" not in decoded.comparisons_json[0].model_fields_set


@pytest.mark.parametrize(("field", "replacement"), [
    (1, '{"ad_variant_id":"ad_1"}'), (1, "[null]"), (1, '[{"ad_variant_id":"a","ad_variant_id":"b"}]'),
    (1, '[{"ad_variant_id":"a","scope":{"scope_id":"s"},"allocation_usd":NaN}]'),
    (1, '[{"ad_variant_id":"a","scope":{"scope_id":"s"},"allocation_usd":"2.00"}]'),
    (1, '[{"ad_variant_id":"a","scope":{"scope_id":"s"},"allocation_usd":1.001}]'),
    (1, '[{"ad_variant_id":"a","scope":{"scope_id":"s"},"allocation_usd":1,"extra":true}]'),
    (2, "1.005"), (2, "-0.01"), (3, "null"), (4, ""), (7, " "),
])
def test_invalid_csv_cells_are_rejected(field, replacement):
    cells = list(encode_row(_row()))
    cells[field] = replacement
    with pytest.raises(WireError):
        parse_row(tuple(cells))


def test_invalid_headers_duplicate_cases_or_pairs_and_coverage():
    row = _row()
    wire = csv_bytes((row,))
    for invalid in (
        wire.replace(b"case_id,allocations_json", b"allocations_json,case_id", 1),
        wire.replace(b",rationale\n", b",rationale,extra\n", 1),
        b"\xef\xbb\xbf" + wire, wire.split(b"\n", 1)[0] + b'\ncase_1,"unterminated',
        wire + wire.split(b"\n", 1)[1],
    ):
        with pytest.raises(WireError):
            parse_csv(invalid)
    with pytest.raises(WireError, match="duplicate"):
        csv_bytes((row, row))
    with pytest.raises(WireError):
        encode_row(row.model_copy(update={"allocations_json": row.allocations_json * 2}))
    with pytest.raises(WireError, match="order"):
        parse_csv(csv_bytes((row, row.model_copy(update={"case_id": "case_2"}))),
                  expected_case_ids=("case_2", "case_1"))
    with pytest.raises(WireError, match="coverage"):
        parse_csv(wire, expected_case_ids=("case_1", "case_2"))


def test_exact_cells_and_trace_reproducible_with_external_anchors(batches):
    case, request, run = _case(batches, "case_433")
    first, again = build_case(case, run), build_case(case, run)
    assert trace_text(first) == trace_text(again)
    assert csv_bytes((first.row,)) == csv_bytes((again.row,))
    detached = parse_trace(trace_text(first))
    assert detached == first and detached.trace.schema_version == "m8e-1"
    assert detached.trace.row_digest == row_digest(detached.encoded)
    assert detached.trace.tests.options[1].feasibility.readout_on.isoformat() == "2026-02-25"
    assert detached.trace.decisions == case.allocation
    verify_case(detached, first.encoded, request, run, snapshot_digest=first.trace.snapshot_digest,
                envelope_digest=first.integrity)


def test_wrong_case_request_cutoff_release_or_protected_anchor_fails(batches):
    case, request, run = _case(batches, "case_38")
    envelope = build_case(case, run)
    for changes in ({"case_id": "case_59"}, {"as_of": request.as_of - timedelta(days=1)}, {"question": "Other question."}):
        with pytest.raises(WireError):
            verify_case(envelope, envelope.encoded, request.model_copy(update=changes), run)
    for changes in ({"release_digest": "a" * 64}, {"run_id": "different-run"}, {"request_file_digest": "b" * 64}):
        with pytest.raises(WireError):
            verify_case(envelope, envelope.encoded, request, run.model_copy(update=changes))
    with pytest.raises(WireError, match="snapshot"):
        verify_case(envelope, envelope.encoded, request, run, snapshot_digest="c" * 64)
    with pytest.raises(WireError):
        verify_case(envelope, envelope.encoded, request, run, envelope_digest="c" * 64)
    with pytest.raises(WireError, match="run binding"):
        build_case(case, run.model_copy(update={"evidence_fingerprint": "c" * 64}))


def _rehashed(payload):
    return json_text(dict(payload, integrity=content_digest({key: value for key, value in payload.items()
                                                            if key != "integrity"})))


def test_changing_displayed_explanation_and_rehashing_row_does_not_pass(batches):
    envelope, request, run = _artifact(batches, "case_63")
    data = json_value(trace_text(envelope))
    edited = envelope.row.model_copy(update={"rationale": "A different explanation."})
    cells = encode_row(edited)
    with pytest.raises(WireError):
        verify_case(envelope, cells, request, run)
    data["row"]["rationale"] = edited.rationale
    data["encoded"] = cells
    data["trace"]["row_digest"] = row_digest(cells)
    with pytest.raises(WireError):
        parse_trace(_rehashed(data))
    unedited = json_value(trace_text(envelope))
    unedited["row"]["decision_metrics_json"][0]["primary"]["value"] = 987
    with pytest.raises(WireError):
        parse_trace(_rehashed(unedited))


@pytest.mark.parametrize("fragment", ("evidence_digest", "missing_claim", "broken_parent", "forged_provenance"))
def test_trace_rejects_tampering_even_after_rehashing_envelope(batches, fragment):
    envelope, _, _ = _artifact(batches, "case_71")
    data = json_value(trace_text(envelope))
    trace = data["trace"]
    if fragment == "evidence_digest":
        trace["evidence_index"][0]["record_digest"] = "b" * 64
    if fragment == "missing_claim":
        trace["claims"] = trace["claims"][:-1]
    if fragment == "broken_parent":
        trace["events"][-1]["parent_event_ids"] = ("absent",)
    if fragment == "forged_provenance":
        trace["claims"][0]["provenance"][0]["source"]["native_key"] = ("foreign",)
    with pytest.raises(WireError):
        parse_trace(_rehashed(data))


def test_trace_keeps_authority_and_asset_provenance(batches):
    envelope, _, _ = _artifact(batches, "case_71")
    trace = envelope.trace
    index = {anchor.citation.source: anchor for anchor in trace.evidence_index}
    assert {item.selector.delivery_id for item in trace.creative_records} == {"delivery_1978", "delivery_1979"}
    windows = {item.selector.delivery_id: item.reported_intervals[0][0] for item in trace.creative_records}
    assert windows == {"delivery_1978": 400, "delivery_1979": 31700}
    assert any(key.source == "video_segment_metrics" and item.record_digest is not None for key, item in index.items())
    assert any(item.citation.span is not None for item in index.values())
    assert all(index[link.source].citation == link for claim in trace.claims for link in claim.provenance)
    assert trace.historical[0].treatment.status == "playback_only"


def test_fractional_forecasts_stay_exact_and_measured_zero_stays_zero(batches):
    fraction, _, _ = _artifact(batches, "case_38")
    exact, = [proof.forecast.qualifying_outcomes for proof in fraction.trace.decisions.lines
              if proof.forecast.qualifying_outcomes and proof.forecast.qualifying_outcomes.denominator != 1]
    assert f"{exact.numerator}/{exact.denominator}" in fraction.row.rationale
    assert not any(row.forecast is not None for row in fraction.row.decision_metrics_json)
    fixed, _, _ = _artifact(batches, "case_63")
    forecast, = [row.forecast for row in fixed.row.decision_metrics_json if row.forecast is not None]
    assert forecast.projected_count == 15
    zero, _, _ = _artifact(batches, "case_55")
    assert any(row.qualifying_outcomes == 0 for row in zero.row.decision_metrics_json)
    pending, _, _ = _artifact(batches, "case_260")
    assert any(row.qualifying_outcomes is None and row.primary.status == "pending"
               for row in pending.row.decision_metrics_json)


def test_hold_infeasible_unresolved_and_failure_remain_distinct(batches):
    partial, req, run = _artifact(batches, "case_63")
    assert partial.trace.decisions.status == "allocated" and partial.trace.held_cents == 1400
    review, _, _ = _artifact(batches, "case_71")
    infeasible, _, _ = _artifact(batches, "case_639")
    assert review.trace.decisions.status == "review_required" and not review.row.allocations_json
    assert infeasible.trace.decisions.status == "infeasible" and not infeasible.row.allocations_json
    failure = DecisionFailure("optimizer_failure", CaseFailure(
        key=req.key, phase="optimizer", code="incomplete", detail=f"A secret is {TOKEN}.",
        event_ids=(TOKEN,),
    ))
    diagnostic = build_failure(failure, req, run)
    assert isinstance(parse_trace(trace_text(diagnostic)), FailureEnvelope)
    assert TOKEN not in trace_text(diagnostic) and diagnostic.failure.detail == "[redacted]"
    assert not hasattr(diagnostic, "row")


def test_secret_protection_can_reject_claims_and_redact_operational_metadata(batches):
    with pytest.raises(WireError, match="secret-like") as error:
        encode_row(_row().model_copy(update={"rationale": TOKEN}))
    assert TOKEN not in str(error.value)
    case, _, run = _case(batches, "case_38")
    credential = SecretStr("synthetic-known-but-not-key-shaped")
    snapshot = case.completion.snapshot
    event = snapshot.events[0].model_copy(update={"purpose": "Internal " + credential.get_secret_value()})
    amended = replace(case, completion=replace(case.completion, snapshot=replace(snapshot, events=(event, *snapshot.events[1:]))))
    artifact = build_case(amended, run, credential=credential)
    assert artifact.trace.events[0].purpose == "[redacted]"
    assert credential.get_secret_value() not in trace_text(artifact, credential=credential)


def test_offline_case_and_run_usage_association(batches):
    left, request1, run = _artifact(batches, "case_38")
    right, request2, same = _artifact(batches, "case_59")
    assert same == run
    assoc = associate_run(run, (left, right), (request1, request2))
    assert assoc.usage == () and usage_bytes(assoc.usage) == b""
    assert assoc.usage_digest == sha256(b"").hexdigest()
    assert tuple(item.row_digest for item in assoc.cases) == (left.trace.row_digest, right.trace.row_digest)
    assert parse_association(association_text(assoc)) == assoc
    verify_association(assoc, run, (left, right), (request1, request2))
    with pytest.raises(WireError):
        associate_run(run, (right, left), (request1, request2))
    failed = build_failure(DecisionFailure("interrupted", CaseFailure(
        key=request2.key, phase="evidence", code="incomplete", detail="Interrupted."
    )), request2, run)
    mixed = associate_run(run, (left, failed), (request1, request2))
    assert mixed.cases[-1].row_digest is None and mixed.cases[-1].envelope_digest == failed.integrity


def _synthetic_receipt(run, request, attempt="attempt_1", *, retry=0, parent=None):
    return UsageRecord(
        run_id=run.run_id, case_id=request.case_id, attempt_id=attempt, parent_attempt_id=parent,
        reservation_id=f"reservation_{attempt}", provider="fixture", requested_model="fixture-model",
        route="clause", effort="minimal", prompt_digest="a" * 64, schema_digest="b" * 64,
        status="unreconciled" if retry == 0 else "succeeded", price_version="fixture",
        reserved_usd=Decimal("0.000012345"), input_tokens=None if retry == 0 else 3,
        output_tokens=None if retry == 0 else 2, total_tokens=None if retry == 0 else 5,
        retry_index=retry,
    )


def test_recorded_usage_requires_m7_receipts_attributed_to_a_case_and_run(batches):
    case, request, offline = _case(batches, "case_38")
    run = offline.model_copy(update={"inference_mode": "recorded"})
    receipt = _synthetic_receipt(run, request)
    retry = _synthetic_receipt(run, request, "attempt_2", retry=1, parent=receipt.attempt_id)
    snap = case.completion.snapshot
    before, freeze = snap.events[:-1], snap.events[-1]
    advisory = TraceEvent(
        event_id="advisory_result", sequence=freeze.sequence, phase="inference", event_type="advisory_result",
        operation="interpret", purpose="Fixture only.", reason="Use the linked fixture receipts.",
        disposition="found", usage_ids=(receipt.attempt_id, retry.attempt_id),
    )
    patched = replace(case, completion=replace(case.completion, snapshot=replace(
        snap, events=(*before, advisory, freeze.model_copy(update={"sequence": freeze.sequence + 1})),
    )))
    envelope = build_case(patched, run)
    with pytest.raises(WireError):
        build_case(patched, offline)
    for missing in ((), (retry,), (receipt, retry.model_copy(update={"case_id": "case_59"}))):
        with pytest.raises(WireError):
            associate_run(run, (envelope,), (request,), usage=missing)
    association = associate_run(run, (envelope,), (request,), usage=(retry, receipt))
    assert association.usage == (receipt, retry)
    assert association.usage[0].input_tokens is None and association.usage[0].billed_usd is None
    assert parse_association(association_text(association)) == association
    failure = build_failure(DecisionFailure("optimizer_failure", CaseFailure(
        key=request.key, phase="optimizer", code="incomplete", detail="Incomplete search."
    ), patched.completion), request, run)
    failed_run = associate_run(run, (failure,), (request,), usage=(receipt, retry))
    assert failed_run.cases[0].row_digest is None
    assert failed_run.cases[0].usage_ids == (receipt.attempt_id, retry.attempt_id)


def test_artifact_can_be_inspected_with_standard_library_alone(batches):
    envelope, _, _ = _artifact(batches, "case_38")
    program = """
import hashlib
import json
import sys
artifact = json.load(sys.stdin)
assert artifact["kind"] == "case"
trace = artifact["trace"]
row = artifact["encoded"]
raw = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()
assert hashlib.sha256(raw).hexdigest() == trace["row_digest"]
assert len(row) == 8 and row[0] == trace["case_id"]
assert trace["freeze_event_id"] == trace["events"][-1]["event_id"]
assert trace["snapshot_digest"] == trace["events"][-1]["content_digest"]
assert "campaign" not in sys.modules and "evaluation" not in sys.modules
"""
    result = subprocess.run([sys.executable, "-IB", "-c", program], input=trace_text(envelope),
                            capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert result.returncode == 0, result.stderr
