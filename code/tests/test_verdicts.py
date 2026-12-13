"""M9 mutations exercise the independent judge without modifying the release."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import shutil
import sqlite3

import pytest

from evaluation import artifacts, replay
from evaluation.main import read_request_inventory
from evaluation.verdicts import judge
from test_publication import DATASET, _cli, _config, _process, release


@pytest.fixture(scope="module")
def audited(tmp_path_factory):
    from campaign.api import evaluate_case, run_batch
    from campaign.trace import RunBinding, build_case, policy_digest, trace_text

    reader = replay.ReplayInputs(DATASET)
    briefs = replay.read_brief_texts(DATASET)
    targets = {
        "sample": ("case_01", "case_33"),
        "scored": ("case_38", "case_59", "case_63", "case_82", "case_164", "case_260", "case_293",
                   "case_323", "case_442", "case_639", "case_641", "case_643"),
    }
    examples = {}
    root = tmp_path_factory.mktemp("m9cases")
    for split, keys in targets.items():
        config = _config(root / split, DATASET, split=split)
        independent = {item.case_id: item for item in read_request_inventory(DATASET, split).requests}
        with run_batch(config) as batch:
            for identifier in keys:
                context = batch.bind(identifier)
                request = context.binding.request
                run = RunBinding(run_id="m9_seed", split=split, release_digest="a" * 64,
                                 request_file_digest=sha256(config.request_file.read_bytes()).hexdigest(),
                                 evidence_fingerprint=context.binding.evidence_fingerprint,
                                 policy_digest=policy_digest(config.policy))
                envelope = artifacts.parse_json(trace_text(build_case(evaluate_case(request, context=context), run)))
                expected_run = {"inference_mode": "off"} | envelope["trace"]["run"]
                examples[identifier] = (reader.reconstruct(independent[identifier]), envelope, expected_run,
                                        briefs[request.campaign_id])
    return reader, examples


def _seal(envelope):
    envelope["integrity"] = artifacts.fingerprint({key: val for key, val in envelope.items() if key != "integrity"})


def _wire_change(envelope, field, value):
    public = envelope["row"]
    public[field] = value
    index = artifacts.HEADER.index(field)
    envelope["encoded"][index] = artifacts.canonical(value)
    trace = envelope["trace"]
    trace["row_digest"] = artifacts.fingerprint(envelope["encoded"])
    for claim in trace["claims"]:
        if claim["output_field"] == field:
            address = claim["array_position"]
            if address is None:
                claim["value_digest"] = artifacts.fingerprint(value)
            elif address < len(value):
                claim["value_digest"] = artifacts.fingerprint(value[address])
    _seal(envelope)


def _evaluate(audited, case_id, edit=lambda envelope: None):
    reader, cases = audited
    case, envelope, run, brief = cases[case_id]
    envelope = deepcopy(envelope)
    edit(envelope)
    _seal(envelope)
    row = artifacts.parse_row(envelope["encoded"])
    return judge(DATASET, case, row, envelope, run, brief, reader)


def test_m9_unmodified_clear_allocation_pending_hold_and_stale_authority_mutation(audited):
    assert _evaluate(audited, "case_38").verdict == "PASS"
    assert _evaluate(audited, "case_59").verdict == "PASS"
    assert _evaluate(audited, "case_63").verdict == "PASS"
    assert _evaluate(audited, "case_33").verdict == "REVIEW"
    assert _evaluate(audited, "case_323").verdict != "FAIL"

    def superseded_report(envelope):
        trace = envelope["trace"]
        original, = (item["citation"]["source"] for item in trace["evidence_index"]
                     if item["citation"]["source"]["native_key"] == ["outcome-report_2197"])
        fact, = (item for item in trace["facts"] if item.get("selected") and
                 item["selected"]["native_key"] == ["outcome-report_2200"])
        fact["selected"] = original

    mismatch = _evaluate(audited, "case_323", superseded_report)
    assert ("wrong_authority", ("outcome-report_2197", "outcome-report_2200")) in {
        (item.code, item.source_ids) for item in mismatch.findings if item.level == "FAIL"
    }


@pytest.mark.parametrize(("identifier", "change", "code"), [
    ("case_38", lambda e: e["trace"]["run"].update(run_id="foreign_run"), "run_binding"),
    ("case_38", lambda e: _wire_change(e, "unallocated_budget_usd", 1), "budget_reconciliation"),
    ("case_38", lambda e: e["trace"]["evidence_index"].pop(0), "index_digest"),
    ("case_38", lambda e: e["trace"]["claims"].pop(), "missing_claim"),
    ("case_38", lambda e: e["trace"]["events"][1]["parent_event_ids"].append("missing_event"), "event_sequence"),
    ("case_38", lambda e: _wire_change(e, "allocations_json", [
        {"ad_variant_id": "ad_68", "scope": {"scope_id": "scope_330"}, "allocation_usd": 145},
    ]), "ineligible_placement"),
    ("case_63", lambda e: _wire_change(e, "allocations_json", [
        {"ad_variant_id": "ad_28", "scope": {"scope_id": "scope_345"}, "allocation_usd": 130},
    ]), "partial_signed_booking"),
    ("case_59", lambda e: e["trace"]["decisions"]["lines"][0]["forecast"]["net_value_cents"].update(numerator=4245),
     "signed_projection"),
    ("case_442", lambda e: e["trace"]["decisions"]["lines"][0]["forecast"].update(denominator=20),
     "fixed_option_counts"),
    ("case_82", lambda e: _wire_change(e, "allocations_json", [
        e["row"]["allocations_json"][0] | {"allocation_usd": e["row"]["allocations_json"][0]["allocation_usd"] + 1},
        *e["row"]["allocations_json"][1:],
    ]), "shared_cap"),
    ("case_639", lambda e: next(item for item in e["trace"]["creative_records"] if item["view"] == "proposed")
     .update(crop=[0, 0, 480, 456]), "creative_asset_or_bounds"),
    ("case_01", lambda e: e["row"]["comparisons_json"][0]["arms"].pop(), "comparison_contract"),
])
def test_m9_rehashed_semantic_mutations(audited, identifier, change, code):
    def alter(envelope):
        change(envelope)
        if identifier == "case_01":
            _wire_change(envelope, "comparisons_json", envelope["row"]["comparisons_json"])

    verdict = _evaluate(audited, identifier, alter)
    assert verdict.verdict == "FAIL"
    assert code in {item.code for item in verdict.findings if item.level == "FAIL"}


def test_m9_fixed_options_reject_wrong_market_and_preserve_pooled_case(audited):
    assert _evaluate(audited, "case_293").verdict != "FAIL"
    assert _evaluate(audited, "case_442").verdict != "FAIL"

    def overspend_seattle(envelope):
        funded = envelope["row"]["allocations_json"]
        seattle = next(item for item in funded if item["ad_variant_id"] == "ad_13")
        _wire_change(envelope, "allocations_json", [seattle | {"allocation_usd": 60}])
        _wire_change(envelope, "unallocated_budget_usd", 60)

    verdict = _evaluate(audited, "case_442", overspend_seattle)
    assert verdict.verdict == "FAIL"
    assert "fixed_option_limits" in {item.code for item in verdict.findings}


def test_m9_pending_audit_rejects_funding_the_pending_variant(audited):
    assert _evaluate(audited, "case_643").verdict != "FAIL"

    def switch_to_pending(envelope):
        actual, = envelope["row"]["allocations_json"]
        _wire_change(envelope, "allocations_json", [actual | {"ad_variant_id": "ad_191"}])

    verdict = _evaluate(audited, "case_643", switch_to_pending)
    assert "pending_worst_case" in {item.code for item in verdict.findings}


def test_m9_invariant_to_future_rows_and_table_iteration_order(tmp_path, monkeypatch):
    from evaluation import decision_review

    current = next(row for row in read_request_inventory(DATASET, "scored").requests if row.case_id == "case_38")
    original = replay.ReplayInputs(DATASET).reconstruct(current)
    for stem in replay._FILES:
        shutil.copyfile(DATASET / f"{stem}.sqlite", tmp_path / f"{stem}.sqlite")
    with sqlite3.connect(tmp_path / "outcome_reports.sqlite") as connection:
        connection.execute(
            "INSERT INTO outcome_reports SELECT ?, delivery_id, event, stage, ?, ?, NULL, measurement_definition "
            "FROM outcome_reports WHERE report_id = ?",
            ("future-mutated", 10000, "2099-01-01", "outcome-report_1628"),
        )
    original_loader = replay._file_rows
    monkeypatch.setattr(replay, "_file_rows", lambda path, table: tuple(reversed(original_loader(path, table))))
    changed = replay.ReplayInputs(tmp_path).reconstruct(current)
    assert original == changed
    assert decision_review._pairs(original) == decision_review._pairs(changed)


def test_m9_usage_keeps_shared_cache_unknown_billing_and_case_denominator_separate():
    source = {
        "run_id": "seed_run", "attempt_id": "attempt_a", "shared_task_id": "shared", "provider": "fixture",
        "requested_model": "synthetic", "status": "unreconciled", "input_tokens": 7, "output_tokens": 3,
        "total_tokens": 10, "estimated_usd": 1, "billed_usd": None,
    }
    cache = source | {"attempt_id": "attempt_b", "status": "cached", "cache_reference": "attempt_a",
                      "estimated_usd": 0, "total_tokens": 0, "input_tokens": 0, "output_tokens": 0}
    manifests = {"run_id": "seed_run", "case_count": 500, "model_versions": ["synthetic"]}
    envelopes = {
        key: {"kind": "case", "usage_ids": ids, "trace": {
            "usage_ids": ids, "events": [{"usage_ids": ids}], "run": {"inference_mode": "recorded"},
        }} for key, ids in (("case_a", ["attempt_a"]), ("case_b", ["attempt_a", "attempt_b"]))
    }

    def stream(items):
        return "".join(artifacts.canonical(item) + "\n" for item in items).encode()

    summary, errors = artifacts.audit_usage(stream((source, cache)), envelopes, manifests)
    assert (summary["calls"], summary["total_tokens"], summary["unknown_billed_usd"], summary["case_count"]) == (1, 10, 1, 500)
    assert errors == ("usage_unreconciled",)
    assert "duplicate_receipt" in artifacts.audit_usage(stream((source, source, cache)), envelopes, manifests)[1]
    assert "usage_reference" in artifacts.audit_usage(stream((cache,)), envelopes, manifests)[1]


def test_m9_cli_produces_offline_verdicts_with_planner_imports_blocked(tmp_path, release):
    config = _config(tmp_path / "producer", release)
    produced = _cli(config, run_id="m9_fixture")
    assert produced.returncode == 0, produced.stderr
    reports = tmp_path / "audit"
    script = """
import sys
from evaluation.main import main
raise SystemExit(main(sys.argv[1:]))
"""
    result = _process(script, ["--split", "sample", "--dataset", release, "--output", config.output,
                               "--run-dir", config.run_dir, "--report-dir", reports],
                      blocked={"campaign", "openai"}, forbidden={".env", "output.csv", "sample_output.csv"})
    assert result.returncode == 1, result.stderr
    summary = artifacts.parse_json((reports / "summary.json").read_bytes())
    assert summary["run_findings"] == [] and summary["cases"] == 2
    assert summary["verdicts"]["FAIL"] == 0
    assert (reports / "evaluation.md").read_text(encoding="utf-8").count("\n## case_") == 2
    assert "Provider calls 0" in (reports / "usage_report.md").read_text(encoding="utf-8")


def test_m9_csv_rejects_duplicate_keys_and_extra_cells():
    row = ["case_one", "[]", "10.00", '[{"a":0,"a":1}]', "[]", "[]", "[]", "Hold."]
    with pytest.raises(artifacts.ArtifactError, match="duplicate JSON key"):
        artifacts.parse_row(row)
    with pytest.raises(artifacts.ArtifactError, match="column count"):
        artifacts.parse_row([*row, "unexpected"])
