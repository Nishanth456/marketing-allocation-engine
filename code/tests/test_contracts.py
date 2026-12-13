"""Campaign contract and request-ingestion tests."""

from collections import Counter
import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, localcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from pydantic import TypeAdapter, ValidationError
import pytest

import main
from campaign.contracts import (
    Action, AgentTrace, CalendarDay, CampaignBrief, CaseFailure, CaseKey, CaseResult,
    ClauseSet, ClauseSource, ID,
    InterpretationResult, MarketingRequest, Metric, OUTPUT_HEADER, PlanRow,
    PlayedSegmentsArgs, REQUEST_HEADER, RunConfig, RunManifest,
    SecondaryMetric, ToolResult, UsageRecord, decimal_from_text, row_digest,
    validate_request_ids, validate_row,
)
from campaign.requests import build_request_index, extract_clauses, read_brief, read_requests, RequestInputError


DIGEST = "a" * 64


@pytest.fixture
def request_data():
    return {
        "case_id": "case_1", "campaign_id": "campaign_2", "question": " Fund it?\n",
        "as_of": "2026-02-28", "decision_deadline": "2026-03-02",
        "budget_usd": Decimal("1.25"), "objective": "max_confirmed_outcomes",
        "success_event": "order", "outcome_value_usd": None, "incentive_cost_usd": 0,
        "secondary_metric": "return_rate", "secondary_operator": "<=",
        "secondary_limit_pct": Decimal("8.25"),
    }


@pytest.fixture
def row_data():
    return {
        "case_id": "case_1",
        "allocations_json": ({
            "ad_variant_id": "ad_1", "scope": {"scope_id": "scope_1"},
            "allocation_usd": Decimal("1.20"),
        },),
        "unallocated_budget_usd": Decimal("0.05"),
        "decision_metrics_json": ({
            "ad_variant_id": "ad_1", "scope": {"scope_id": "scope_1"},
            "primary": {"name": "cost_per_outcome", "unit": "USD", "value": None, "status": "unavailable"},
            "secondary": {
                "name": "return_rate", "unit": "percent", "value": 0, "status": "confirmed",
                "operator": "<=", "limit": 8, "meets_limit": True,
            },
            "qualifying_outcomes": 0,
        },),
        "creative_recommendations_json": ({
            "ad_variant_id": None, "element": "headline", "proposed_change": "Try a product benefit",
        },),
        "comparisons_json": (),
        "evidence_refs_json": ({"source_id": "delivery_1", "detail": "Identifies ad."},),
        "rationale": "Evidence supports this placement.",
    }


def test_published_headers():
    assert tuple(PlanRow.model_fields) == OUTPUT_HEADER
    assert set(MarketingRequest.model_fields) == set(REQUEST_HEADER)
    for name in ("marketing_requests.csv", "sample_marketing_requests.csv", "output.csv", "sample_output.csv"):
        expected = OUTPUT_HEADER if "output" in name else REQUEST_HEADER
        with (main.DATASET / name).open(encoding="utf-8", newline="") as source:
            assert tuple(next(csv.reader(source))) == expected


def test_worked_rows_match_contract():
    def immutable_arrays(value):
        if isinstance(value, list):
            return tuple(immutable_arrays(item) for item in value)
        if isinstance(value, dict):
            return {key: immutable_arrays(item) for key, item in value.items()}
        return value

    with (main.DATASET / "sample_output.csv").open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    for row in rows:
        parsed = row | {
            name: immutable_arrays(json.loads(cell, parse_float=Decimal))
            for name, cell in row.items() if name.endswith("_json")
        }
        parsed["unallocated_budget_usd"] = decimal_from_text(row["unallocated_budget_usd"])
        assert PlanRow.model_validate(parsed).case_id == row["case_id"]
    assert len(rows) == 37


def test_request_normalizes_date_but_preserves_text_and_zero(request_data):
    request = MarketingRequest.model_validate(request_data)
    assert request.key == CaseKey(case_id="case_1", campaign_id="campaign_2", as_of=date(2026, 2, 28))
    assert request.question == " Fund it?\n"
    assert request.outcome_value_usd is None
    assert request.incentive_cost_usd == Decimal(0)
    with pytest.raises(ValidationError, match="frozen"):
        request.case_id = "case_2"
    with pytest.raises(ValueError, match="duplicate"):
        validate_request_ids((request, request))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("case_id", ""), ("campaign_id", " campaign_1"), ("success_event", "a\tb"),
        ("case_id", 1), ("question", " "), ("as_of", "2026-02-29"),
        ("as_of", "20260228"), ("as_of", "2026-02-28T00:00:00"),
        ("as_of", datetime(2026, 2, 28)), ("decision_deadline", "2026-02-27"),
        ("budget_usd", True), ("budget_usd", 1.25), ("budget_usd", "1.25"),
        ("budget_usd", -1), ("budget_usd", Decimal("0.001")),
        ("budget_usd", Decimal("NaN")), ("budget_usd", Decimal("Infinity")),
        ("outcome_value_usd", -1), ("incentive_cost_usd", Decimal("0.0001")),
        ("objective", "clicks"), ("secondary_operator", ">"), ("secondary_limit_pct", 101),
        ("secondary_limit_pct", -1), ("extra_setting", 0),
    ],
)
def test_invalid_requests(request_data, field, value):
    with pytest.raises(ValidationError):
        MarketingRequest.model_validate(request_data | {field: value})


@pytest.mark.parametrize("percent", [0, 100, Decimal("99.9999")])
def test_request_boundaries(request_data, percent):
    request = MarketingRequest.model_validate(request_data | {
        "as_of": "2024-02-29", "decision_deadline": "2024-02-29",
        "budget_usd": decimal_from_text("0.000"), "secondary_limit_pct": percent,
    })
    assert request.budget_usd == 0
    assert request.secondary_limit_pct == percent


@pytest.mark.parametrize("cell", ["", "1,000", "1e2", "Infinity", "$1", " 1"])
def test_decimal_transport_rejects_bad_strings(cell):
    with pytest.raises(ValueError):
        decimal_from_text(cell)


@pytest.mark.parametrize("bad", ["", "two words", "a\x00b", "a\u200bb", 7])
def test_exact_identifiers(bad):
    with pytest.raises(ValidationError):
        TypeAdapter(ID).validate_python(bad)


def test_row_validates_cash_and_case_and_keeps_null_vs_zero(row_data, request_data):
    row = PlanRow.model_validate(row_data)
    request = MarketingRequest.model_validate(request_data)
    assert validate_row(row, request) == ()
    assert row.decision_metrics_json[0].primary.value is None
    assert row.decision_metrics_json[0].secondary.value == 0
    assert row.decision_metrics_json[0].qualifying_outcomes == 0
    assert row.creative_recommendations_json[0].ad_variant_id is None
    assert row.comparisons_json == ()
    assert validate_row(row, MarketingRequest.model_validate(
        request_data | {"case_id": "case_2", "budget_usd": 0},
    )) == ("case ID mismatch", "allocated and unallocated cash do not reconcile with request budget")


def test_cash_reconciliation_is_exact_under_low_decimal_precision(row_data, request_data):
    row = PlanRow.model_validate(row_data)
    request = MarketingRequest.model_validate(request_data)
    with localcontext() as context:
        context.prec = 1
        assert validate_row(row, request) == ()


@pytest.mark.parametrize("key", OUTPUT_HEADER)
def test_all_output_columns_required(row_data, key):
    del row_data[key]
    with pytest.raises(ValidationError, match="Field required"):
        PlanRow.model_validate(row_data)


@pytest.mark.parametrize("kind", ["extra_top", "extra_scope", "extra_metric", "duplicate_pair", "cash_zero", "array_object"])
def test_bad_rows(row_data, kind):
    allocation = row_data["allocations_json"][0]
    if kind == "extra_top":
        row_data["new_column"] = "wrong"
    elif kind == "extra_scope":
        allocation["scope"]["country"] = "unexpected"
    elif kind == "extra_metric":
        row_data["decision_metrics_json"][0]["primary"]["limit"] = 8
    elif kind == "duplicate_pair":
        row_data["allocations_json"] *= 2
    elif kind == "cash_zero":
        allocation["allocation_usd"] = 0
    else:
        row_data["evidence_refs_json"] = {"source_id": "x", "detail": "x"}
    with pytest.raises(ValidationError):
        PlanRow.model_validate(row_data)


@pytest.mark.parametrize(
    ("unit", "status", "value"),
    [
        ("percent", "verified", 0), ("percent", "confirmed", 101),
        ("percent", "confirmed", -1), ("percent", "confirmed", None),
        ("percent", "pending", 0), ("percent", "unavailable", 0),
        ("percent", "partial_window", None), ("percent", "projected", None),
        ("count", "confirmed", Decimal("0.5")), ("count", "confirmed", -1),
        ("dollars", "confirmed", 5), ("USD", "confirmed", Decimal("sNaN")),
    ],
)
def test_bad_metrics(unit, status, value):
    with pytest.raises(ValidationError):
        Metric(name="metric", unit=unit, status=status, value=value)


def test_rounded_display_is_independent_of_guardrail():
    metric = SecondaryMetric(
        name="rate", unit="percent", status="confirmed", value=Decimal("8.00"),
        operator="<=", limit=8, meets_limit=False,
    )
    assert metric.meets_limit is False
    assert Metric(name="net_value", unit="USD", status="projected", value=-2).value == -2
    assert Metric(name="count", unit="count", status="partial_window", value=0).value == 0


@pytest.fixture
def comparison():
    return {"arms": ("arm_1", "arm_2"), "varied": ("copy",), "held_fixed": ("offer",)}


@pytest.mark.parametrize(
    "values",
    [
        {"status": "completed", "comparison_id": "ab-test_01", "finding": "X"},
        {"status": "analyzed", "comparison_id": None, "finding": "X"},
        {"status": "analyzed", "comparison_id": "ab-test_01", "decision_rule": "X"},
        {"status": "proposed", "comparison_id": "ab-test_01", "decision_rule": "X"},
        {"status": "proposed", "comparison_id": None, "finding": "X"},
        {"status": "proposed", "comparison_id": None, "decision_rule": "X", "estimated_cost_usd": 0},
        {"status": "proposed", "comparison_id": None, "decision_rule": "X", "arms": ("same", "same")},
        {"status": "proposed", "comparison_id": None, "decision_rule": "X", "arms": ("single",)},
    ],
)
def test_bad_comparisons(row_data, comparison, values):
    row_data["comparisons_json"] = (comparison | values,)
    with pytest.raises(ValidationError):
        PlanRow.model_validate(row_data)


def test_comparison_variants(row_data, comparison):
    row_data["comparisons_json"] = (
        comparison | {"status": "analyzed", "comparison_id": "ab-test_01", "finding": "Settled results."},
        comparison | {"status": "proposed", "comparison_id": None, "decision_rule": "Check both metrics.",
                      "estimated_cost_usd": 0, "available_for_test_usd": 0, "fits_budget": True},
    )
    completed, proposed = PlanRow.model_validate(row_data).comparisons_json
    assert completed.finding
    assert proposed.estimated_cost_usd == 0


@pytest.fixture
def placement_action():
    return {
        "key": {"case_id": "case_1", "campaign_id": "campaign_2", "as_of": "2026-02-28"},
        "action_id": "action_1", "version": "1", "obligation_ids": (),
        "prerequisite_event_ids": (), "reason": "Verify window.", "required": True, "attempt": 1,
    }


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("resolve_reference", {"brand": "Shop", "purpose": "inspiration"}),
        ("expand_comparison", {"comparison_id": "ab-test_1"}),
        ("played_segments", {"delivery_id": "delivery_1"}),
        ("inspect_asset", {"ad_id": "ad_1", "cue": "Opening product", "interval_ms": (0, 49)}),
    ],
)
def test_tool_union(placement_action, tool, args):
    action = TypeAdapter(Action).validate_python(placement_action | {"tool": tool, "args": args})
    assert action.tool == tool


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("run_sql", {}),
        ("resolve_reference", {"purpose": "benchmark"}),
        ("resolve_reference", {"purpose": "benchmark", "brand": "A", "delivery_id": "delivery_1"}),
        ("expand_comparison", {"comparison_id": "ab-test_1", "sql": "bad"}),
        ("played_segments", {"delivery_id": "delivery_1", "ad_id": "ad_1"}),
        ("inspect_asset", {"ad_id": "ad_1", "cue": "Opening", "interval_ms": (10, 10)}),
        ("inspect_asset", {"ad_id": "ad_1", "cue": "Opening", "card": 0}),
    ],
)
def test_bad_tool_actions(placement_action, tool, args):
    with pytest.raises(ValidationError):
        TypeAdapter(Action).validate_python(placement_action | {"tool": tool, "args": args})


def test_tool_result_binds_case_cutoff_and_action(placement_action):
    action = TypeAdapter(Action).validate_python(placement_action | {
        "tool": "played_segments", "args": {"delivery_id": "delivery_1"},
    })
    result_fields = {
        "key": action.key, "action_id": action.action_id, "disposition": "found",
        "payload": action.args, "source_keys": (), "digest": DIGEST, "event_id": "event_1",
    }
    contract = ToolResult[PlayedSegmentsArgs]
    contract.model_validate(result_fields).require_action(action)
    for fields in ({"disposition": "denied"}, {"payload": None}, {"disposition": "success"}):
        with pytest.raises(ValidationError):
            contract.model_validate(result_fields | fields)
    for fields in ({"action_id": "action_2"}, {"key": CaseKey(**(action.key.model_dump() | {"as_of": "2026-02-27"}))}):
        with pytest.raises(ValueError, match="identity"):
            contract.model_validate(result_fields | fields).require_action(action)


def test_brief_span_and_relative_path():
    data = {
        "campaign_id": "campaign_2", "path": "campaign_briefs/brief.md", "digest": DIGEST,
        "raw_text": "Goal", "goal": "Goal", "audience": "Adults", "qualifying_definition": "Orders",
        "primary": "count", "total_budget_usd": 20, "test_allowance_text": None, "deadline_text": None,
        "source_spans": ({"start": 0, "end": 4, "text": "Goal"},),
    }
    assert CampaignBrief.model_validate(data).source_spans[0].text == "Goal"
    for change in ({"path": "../brief.md"}, {"source_spans": ({"start": 0, "end": 4, "text": "Fake"},)}):
        with pytest.raises(ValidationError):
            CampaignBrief.model_validate(data | change)


@pytest.fixture
def trace_data():
    return {
        "case_id": "case_1", "campaign_id": "campaign_2", "as_of": "2026-02-28",
        "run_id": "run_1", "request_digest": DIGEST, "brief_id": "campaign_2", "brief_digest": DIGEST,
        "obligations": (), "events": (), "selected_facts": (), "rejected_facts": (), "comparisons": (),
        "portfolio_candidates": (), "chosen_lines": (), "held_cents": 5, "checks": (),
        "citations": (), "claims": (), "usage_ids": (), "outstanding_issues": (), "row_digest": DIGEST,
    }


def test_case_trace_hash_and_identity(trace_data, request_data):
    encoded = ("case_1", "[]", "0.05", "[]", "[]", "[]", "[]", "café")
    expect = '["case_1","[]","0.05","[]","[]","[]","[]","café"]'
    assert row_digest(encoded) == sha256(expect.encode("utf-8")).hexdigest()
    row = PlanRow(
        case_id="case_1", allocations_json=(), unallocated_budget_usd=Decimal("0.05"),
        decision_metrics_json=(), creative_recommendations_json=(), comparisons_json=(),
        evidence_refs_json=(), rationale="café",
    )
    trace_data["row_digest"] = row_digest(encoded)
    result = {"row": row, "encoded": encoded, "trace": trace_data, "usage_ids": ()}
    validated = CaseResult.model_validate(result)
    validated.require_request(MarketingRequest.model_validate(request_data))
    assert validated.encoded == encoded
    with pytest.raises(ValueError, match="identity"):
        validated.require_request(MarketingRequest.model_validate(
            request_data | {"campaign_id": "campaign_3"},
        ))
    with pytest.raises(ValidationError, match="identity"):
        CaseResult.model_validate(result | {"row": row.model_dump() | {"case_id": "case_2"}})
    with pytest.raises(ValidationError, match="digest"):
        CaseResult.model_validate(result | {"encoded": encoded[:-1] + ("changed",)})
    with pytest.raises(ValidationError, match="usage"):
        CaseResult.model_validate(result | {"usage_ids": ("attempt_1",)})
    with pytest.raises(ValidationError, match="hold"):
        CaseResult.model_validate(result | {"trace": trace_data | {"held_cents": 6}})


def test_trace_link_validation(trace_data):
    event = {
        "event_id": "event_1", "sequence": 1, "phase": "read", "event_type": "result",
        "operation": "scopes", "purpose": "Read scopes.", "disposition": "empty", "reason": "No match.",
    }
    AgentTrace.model_validate(trace_data | {"events": (event,)})
    for changes in (
        {"brief_id": "campaign_3"}, {"events": (event, event)},
        {"events": (event | {"parent_event_ids": ("event_2",)},)},
        {"events": (event | {"usage_ids": ("missing-attempt",)},)}, {"row_digest": "bad"},
    ):
        with pytest.raises(ValidationError):
            AgentTrace.model_validate(trace_data | changes)


def test_manifest_coverage():
    data = dict(
        schema_version="1", run_id="run_1", split="sample", request_ids=("case_1",), input_files=(),
        source_digest=DIGEST, dependency_digest=DIGEST, config_digest=DIGEST, policy_digest=DIGEST,
        model_versions=(), prompts=(), platform="Windows", runtime="3.12.1", case_count=1,
        csv_digest=DIGEST, cases_digest=DIGEST, usage_digest=DIGEST, complete=True,
    )
    assert RunManifest.model_validate(data).complete
    for change in (
        {"complete": False}, {"complete": 1}, {"case_count": 2},
        {"request_ids": ("case_1", "case_1"), "case_count": 2},
    ):
        with pytest.raises(ValidationError):
            RunManifest.model_validate(data | change)


def test_usage_keeps_unknown_different_from_zero_and_rejects_xhigh():
    data = dict(
        run_id="run_1", attempt_id="attempt_1", reservation_id="reservation_1", case_id="case_1",
        provider="fixture", requested_model="model", route="fixture", effort="high", prompt_digest=DIGEST,
        schema_digest=DIGEST, status="unreconciled", price_version="1", reserved_usd=Decimal("0.001"),
        input_tokens=0,
    )
    receipt = UsageRecord.model_validate(data)
    assert receipt.input_tokens == 0
    assert receipt.output_tokens is None
    assert receipt.billed_usd is None
    for change in ({"effort": "xhigh"}, {"status": "maybe"}, {"output_tokens": -1}, {"case_id": None}):
        with pytest.raises(ValidationError):
            UsageRecord.model_validate(data | change)


def test_disabled_interpretation_and_failure():
    assert InterpretationResult().disposition == "disabled"
    assert InterpretationResult().usage_ids == ()
    with pytest.raises(ValidationError):
        InterpretationResult(disposition="found")
    with pytest.raises(ValidationError):
        InterpretationResult(usage_ids=("attempt_1",))
    with pytest.raises(ValidationError):
        CaseFailure(
            key={"case_id": "case_1", "campaign_id": "campaign_2", "as_of": "2026-02-28"},
            phase="read", code="ok", detail="Improper diagnostic",
        )


@dataclass
class Paths:
    dataset: Path
    output: Path
    traces: Path

    def cli(self):
        return ["--dataset", str(self.dataset), "--output", str(self.output), "--run-dir", str(self.traces)]


@pytest.fixture
def paths(tmp_path):
    result = Paths(tmp_path / "dataset", tmp_path / "run/result.csv", tmp_path / "run/traces")
    result.dataset.mkdir()
    for filename in ("marketing_requests.csv", "sample_marketing_requests.csv"):
        (result.dataset / filename).write_text(",".join(REQUEST_HEADER) + "\n", encoding="utf-8")
    return result


def test_validation_only_creates_no_destinations(paths, capsys):
    assert main.main(["--validate-config", *paths.cli()]) == 0
    assert "inference off" in capsys.readouterr().out
    assert not paths.output.parent.exists()


def test_working_directory_independent_defaults(paths, monkeypatch):
    monkeypatch.chdir(paths.dataset)
    monkeypatch.setattr(main, "validate_destinations", lambda config: None)
    parser = main._parser()
    scored = main.load_config(parser.parse_args([]))
    sample = main.load_config(parser.parse_args(["--split", "sample"]))
    assert scored.request_file == main.DATASET / "marketing_requests.csv"
    assert sample.request_file == main.DATASET / "sample_marketing_requests.csv"
    assert scored.output != sample.output and scored.run_dir != sample.run_dir


@pytest.mark.parametrize(
    "settings",
    [
        {"effort": "xhigh"}, {"effort": "max"}, {"mode": "live"}, {"mode": "on"},
        {"split": "both"}, {"cumulative_ceiling_usd": 101}, {"planned_ceiling_usd": 96},
        {"planned_ceiling_usd": 40, "cumulative_ceiling_usd": 39},
        {"policy": {"scope_cap_mode": "assume_zero"}}, {"policy": {"projection_mode": "always"}},
        {"policy": {"enable_network": True}}, {"api_key": "unused"},
        {"approved_model_ids": ("same", "same")}, {"policy_version": ""},
    ],
)
def test_invalid_config(paths, settings):
    with pytest.raises(ValidationError):
        RunConfig.model_validate({
            "dataset": paths.dataset, "output": paths.output, "run_dir": paths.traces,
        } | settings)


def test_toml_config_and_cli_overrides(paths, capsys, tmp_path):
    config = tmp_path / "custom.toml"
    config.write_text(
        'split="scored"\nmode="off"\neffort="high"\napproved_model_ids=[]\n'
        'cumulative_ceiling_usd=49.90\nplanned_ceiling_usd=45\n[policy]\nscope_cap_mode="block_missing"\n'
        'projection_mode="explicit_only"\n', encoding="utf-8",
    )
    parsed = main._parser().parse_args(["--config", str(config), "--split", "sample", *paths.cli()])
    validated = main.load_config(parsed)
    assert validated.split == "sample" and validated.effort == "high"
    assert validated.cumulative_ceiling_usd == Decimal("49.90")
    assert validated.policy.projection_mode == "explicit_only"
    assert main.main(["--config", str(config), "--validate-config", *paths.cli()]) == 0
    assert "inference off" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["special-secret", "", "1"])
def test_unexpected_toml_values_not_echoed(paths, capsys, tmp_path, value):
    config = tmp_path / "custom.toml"
    config.write_text(f"api_key={json.dumps(value)}\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main.main(["--config", str(config), "--validate-config", *paths.cli()])
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "api_key: Extra inputs are not permitted" in error
    assert "special-secret" not in error


@pytest.mark.parametrize(
    ("split", "kind"),
    [
        ("sample", "scored_csv"), ("sample", "scored_trace"), ("scored", "sample_csv"),
        ("scored", "dataset_csv"), ("scored", "output_in_traces"), ("sample", "traces_in_dataset"),
        ("scored", "non_csv"), ("sample", "existing_csv"), ("sample", "nonempty_run"),
        ("scored", "file_parent"), ("scored", "ledger_overlap"),
    ],
)
def test_path_rejections(paths, split, kind):
    settings = dict(split=split, dataset=paths.dataset, output=paths.output, run_dir=paths.traces)
    if kind == "scored_csv":
        settings["output"] = main.SCORED_OUTPUT
    elif kind == "scored_trace":
        settings["run_dir"] = main.SCORED_RUN_DIR
    elif kind == "sample_csv":
        settings["output"] = main.SAMPLE_ROOT / "sample_output.csv"
    elif kind == "dataset_csv":
        settings["output"] = paths.dataset / "result.csv"
    elif kind == "output_in_traces":
        settings["output"] = paths.traces / "result.csv"
    elif kind == "traces_in_dataset":
        settings["run_dir"] = paths.dataset / "traces"
    elif kind == "non_csv":
        settings["output"] = paths.output.with_suffix(".json")
    elif kind == "existing_csv":
        paths.output.parent.mkdir()
        paths.output.write_text("existing", encoding="utf-8")
    elif kind == "nonempty_run":
        paths.traces.mkdir(parents=True)
        (paths.traces / "manifest.json").touch()
    elif kind == "file_parent":
        paths.output.parent.touch()
    else:
        settings["ledger"] = paths.traces / "ledger.sqlite"
    with pytest.raises((ValueError, ValidationError)):
        main.validate_destinations(RunConfig.model_validate(settings))


def test_cli_no_batch_or_bad_split(paths):
    for args in (paths.cli(), ["--split", "both", *paths.cli()]):
        with pytest.raises(SystemExit) as exc:
            main.main(args)
        assert exc.value.code == 2
    assert not paths.output.parent.exists()


def _write_requests(path, data, header=REQUEST_HEADER):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(tuple(row[name] for name in header) for row in data)


def _brief_file(path, campaign_id):
    path.write_text(
        "# Fixture campaign\n\n"
        f"- **Campaign ID** \x60{campaign_id}\x60\n\n"
        "## What the campaign is about\n\n"
        "Help eligible merchants in California complete a first order.\n\n"
        "## Success criteria\n\n"
        "- **Primary metric** Cost per fulfilled order.\n"
        "- **Qualifying outcome** First paid and fulfilled order.\n\n"
        "## Budget\n\n"
        "- **Total budget** USD 1,250.25.\n"
        "- **Testing allowance** Up to USD 200 of the total.\n"
        "- **Decision deadline** Within four days of the reporting cutoff.\n",
        encoding="utf-8",
    )


@pytest.fixture
def request_release(tmp_path, request_data):
    briefs = tmp_path / "campaign_briefs"
    briefs.mkdir()
    _brief_file(briefs / "unrelated-filename.md", request_data["campaign_id"])
    _write_requests(tmp_path / "marketing_requests.csv", [request_data])
    _write_requests(tmp_path / "sample_marketing_requests.csv", [request_data | {"case_id": "case_2"}])
    return tmp_path


def _question_clauses(entry, kind=None):
    return tuple(
        clause for clause in entry.clauses.clauses
        if clause.source_id == entry.request.case_id and (kind is None or clause.kind == kind)
    )


@pytest.fixture(scope="module")
def release_indexes():
    return tuple(build_request_index(main.DATASET, split) for split in ("scored", "sample"))


def test_release_complete_with_one_matching_brief_and_sentence_disposition(release_indexes):
    scored, sample = release_indexes
    assert (len(scored.entries), len(sample.entries)) == (500, 37)
    assert len({entry.request.case_id for index in release_indexes for entry in index.entries}) == 537
    assert Counter(entry.request.objective for entry in scored.entries) == {
        "cost_per_outcome": 418, "net_value": 52, "max_confirmed_outcomes": 30,
    }
    for index in release_indexes:
        assert len({entry.brief.campaign_id for entry in index.entries}) == 30
        for entry in index.entries:
            assert entry.brief.campaign_id == entry.request.campaign_id
            assert entry.request.key == entry.clauses.key
            covered = set()
            for clause in _question_clauses(entry):
                covered.update(range(clause.span.start, clause.span.end))
                assert (clause.issue is not None) == (clause.disposition == "unresolved")
            assert all(n in covered for n, char in enumerate(entry.request.question) if not char.isspace())


def test_pair_of_dated_shared_cap_revisions_does_not_reuse_operands(release_indexes):
    scored, _ = release_indexes
    for case_id, second_cap in (("case_82", 110), ("case_165", 125)):
        declaration, first, second = _question_clauses(scored.by_case_id(case_id), "shared_cap")
        assert declaration.member_ids == first.member_ids == second.member_ids == ("ad_135", "ad_136")
        assert (first.operands[0].value, second.operands[0].value) == (133, second_cap)
        assert (first.effective_on, second.effective_on) == (date(2026, 9, 29), date(2026, 10, 5))
        assert second.reported_on == second.effective_on
        assert first.depends_on == second.depends_on == (declaration.clause_id,)
        assert first.operator == second.operator == "<="


def test_release_signed_terms_and_test_deadline_are_literal(release_indexes):
    scored, _ = release_indexes
    signed, = _question_clauses(scored.by_case_id("case_36"), "signed_contribution")
    assert signed.reported_on == signed.effective_on == date(2026, 12, 15)
    assert [(operand.member_id, operand.value, operand.unit) for operand in signed.operands] == [
        ("ad_09", 22, "USD_per_qualifying_unit"), ("ad_11", 25, "USD_per_qualifying_unit"),
    ]
    test_entry = scored.by_case_id("case_50")
    readout, = _question_clauses(test_entry, "test_deadline")
    assert readout.deadline == CalendarDay(month=1, day=31)
    assert test_entry.request.decision_deadline == date(2026, 1, 30)
    prices, = _question_clauses(scored.by_case_id("case_121"), "test_price")
    assert [(operand.unit, operand.value) for operand in prices.operands] == [
        ("USD_per_arm", 27), ("USD_setup_fee", 6),
    ]


def test_booking_offer_and_separate_safety_conditions_keep_their_units(release_indexes):
    scored, _ = release_indexes
    offers = _question_clauses(scored.by_case_id("case_293"), "offer")
    seattle = next(offer for offer in offers if offer.span.text.startswith("Seattle video:"))
    assert [(operand.unit, operand.value) for operand in seattle.operands] == [
        ("USD", 60), ("count", 12), ("count", 20), ("count", 3),
    ]
    assert seattle.operands[0].member_id == "ad_13"
    rules = _question_clauses(scored.by_case_id("case_429"))
    floor = next(clause for clause in rules if clause.kind == "secondary_limit")
    assert floor.operator == ">=" and floor.operands[0].value == 94
    zero = next(clause for clause in rules if clause.kind == "eligibility"
                and clause.span.text.startswith("Require zero"))
    assert zero.operands[0].value == 0 and zero.operands[0].unit == "count"


def test_settled_zero_is_a_predicate_and_pending_is_not_zero(release_indexes):
    scored, _ = release_indexes
    first = scored.by_case_id("case_55")
    repeated = scored.by_case_id("case_260")
    for entry in (first, repeated):
        clause, = _question_clauses(entry, "test_trigger")
        assert clause.condition.evidence_status == "settled"
        assert clause.condition.operator == "="
        assert clause.condition.operand.value == 0
        assert clause.condition.span.text == "the current cohort has a settled count of zero"
        assert clause.source_id == entry.request.case_id
        assert clause.force == "conditional"
    assert first.request.question == repeated.request.question
    assert first.request.key != repeated.request.key


def test_request_budget_and_objective_win_with_literal_brief_context(request_release, request_data):
    q = 'Work on net value. Maximize the contribution on "this offer?"; then explain what changed.\n'
    _write_requests(request_release / "marketing_requests.csv", [request_data | {
        "question": q, "objective": "net_value", "budget_usd": 0,
        "outcome_value_usd": "0.00", "incentive_cost_usd": None,
    }])
    entry, = build_request_index(request_release, "scored").entries
    assert entry.request.budget_usd == entry.request.outcome_value_usd == 0
    assert entry.request.incentive_cost_usd is None
    assert entry.request.question == q
    assert entry.request.objective == "net_value"
    assert entry.brief.primary == "Cost per fulfilled order."
    assert entry.brief.total_budget_usd == Decimal("1250.25")
    assert entry.brief.path.name == "unrelated-filename.md"
    goal, = _question_clauses(entry, "goal")
    assert goal.objective == "net_value"
    assert goal.span.text == 'Maximize the contribution on "this offer?";'


def test_split_and_answer_files_are_never_read_by_the_other_ingestion_path(request_release, monkeypatch):
    disallowed = {"sample_marketing_requests.csv", "sample_output.csv", "output.csv"}
    real_open = Path.open

    def guarded_open(path, *args, **kwargs):
        assert path.name not in disallowed
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded_open)
    assert build_request_index(request_release, "scored").entries[0].request.case_id == "case_1"
    disallowed.remove("sample_marketing_requests.csv")
    disallowed.add("marketing_requests.csv")
    assert build_request_index(request_release, "sample").entries[0].request.case_id == "case_2"


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"budget_usd": "1.201"}, "whole cents"),
        ({"budget_usd": "USD 1"}, "budget_usd"),
        ({"outcome_value_usd": " "}, "outcome_value_usd"),
        ({"as_of": "20260228"}, "ISO"),
        ({"secondary_limit_pct": "101"}, "secondary_limit_pct"),
        ({"objective": "clicks"}, "objective"),
        ({"case_id": "case 1"}, "identifier"),
    ],
)
def test_csv_transport_reports_source_and_error(request_release, request_data, change, error):
    _write_requests(request_release / "marketing_requests.csv", [request_data | change])
    with pytest.raises(RequestInputError, match=rf"marketing_requests\.csv:2:.*{error}"):
        read_requests(request_release, "scored")


@pytest.mark.parametrize(
    ("change", "error"),
    [("header", "header"), ("short", "columns"), ("long", "columns"),
     ("broken quote", "unexpected end of data"), ("duplicate", "duplicate case ID"),
     ("empty", "no requests"), ("non-utf8", "utf-8")],
)
def test_csv_structure_validation(request_release, request_data, change, error):
    path = request_release / "marketing_requests.csv"
    text = path.read_text(encoding="utf-8")
    first_line, _, remainder = text.partition("\n")
    if change == "header":
        path.write_text(text.replace("case_id,campaign_id", "campaign_id,case_id", 1), encoding="utf-8")
    elif change == "short":
        path.write_text(first_line + "\ncase_1\n", encoding="utf-8")
    elif change == "long":
        path.write_text(first_line + "\n" + ",".join("field" for _ in range(14)), encoding="utf-8")
    elif change == "broken quote":
        path.write_text(first_line + '\n"unterminated', encoding="utf-8")
    elif change == "duplicate":
        _write_requests(path, [request_data, request_data])
    elif change == "empty":
        path.write_text(first_line + "\n", encoding="utf-8")
    else:
        path.write_bytes((first_line + "\n" + remainder).encode("utf-8") + b"\xff")
    with pytest.raises(RequestInputError, match=error):
        read_requests(request_release, "scored")


def test_missing_split_and_missing_brief(request_release):
    with pytest.raises(RequestInputError, match="split"):
        read_requests(request_release, "all")
    with pytest.raises(RequestInputError, match="no brief"):
        read_brief(request_release, "campaign_99")
    (request_release / "campaign_briefs/unrelated-filename.md").unlink()
    with pytest.raises(RequestInputError, match="case_1: no brief"):
        build_request_index(request_release, "scored")


@pytest.mark.parametrize("defect", ["duplicate-file-id", "duplicate-field", "wrong-field", "invalid-budget"])
def test_invalid_briefs_fail_closed(request_release, defect):
    parent = request_release / "campaign_briefs"
    path = parent / "unrelated-filename.md"
    raw = path.read_text(encoding="utf-8")
    if defect == "duplicate-file-id":
        (parent / "another.md").write_text(raw, encoding="utf-8")
        expected = "duplicate Campaign ID"
    elif defect == "duplicate-field":
        path.write_text(raw + "- **Campaign ID** \x60campaign_99\x60\n", encoding="utf-8")
        expected = "duplicate Campaign ID field"
    elif defect == "wrong-field":
        path.write_text(raw.replace("Campaign ID", "Campaign code"), encoding="utf-8")
        expected = "missing brief fields"
    else:
        path.write_text(raw.replace("1,250.25", "12,50"), encoding="utf-8")
        expected = "invalid USD total budget"
    with pytest.raises(RequestInputError, match=expected):
        build_request_index(request_release, "sample")


def test_unknown_and_negated_conditions_preserve_source_without_inference(request_release, request_data):
    question = (
        "Use the flickernorm when the widget changes. Do not fund if the latest audit is pending. "
        "Recommend a creative test only if the cohort has not settled at zero. "
        "Use the monetary cap of $one thousand. Funds are due by 2026-02-30."
    )
    request = MarketingRequest.model_validate(request_data | {"question": question})
    brief = read_brief(request_release, request.campaign_id)
    clauses = extract_clauses(request, brief)
    by_question = [clause for clause in clauses.clauses if clause.source_id == request.case_id]
    assert any(clause.disposition == "unresolved" and "flickernorm" in clause.span.text for clause in by_question)
    assert any(clause.force == "forbidden" and clause.condition.evidence_status == "pending"
               for clause in by_question if clause.condition)
    assert any(clause.kind == "test_trigger" and clause.disposition == "unresolved"
               and clause.condition.operand is None for clause in by_question)
    assert any(clause.issue and "Monetary text" in clause.issue for clause in by_question)


def test_additional_visible_source_and_span_integrity(request_release, request_data):
    request = MarketingRequest.model_validate(request_data)
    brief = read_brief(request_release, request.campaign_id)
    raw = "The shared cap covers ad_1 and ad_2 together. The shared cap was reported on 2026-02-20 " \
          "and effective from 2026-02-21 through 2026-03-01 at $12.50."
    source = ClauseSource(source_id="limit_1", source_type="visible", raw_text=raw,
                          digest=sha256(raw.encode("utf-8")).hexdigest())
    result = extract_clauses(request, brief, (source,))
    assert result.sources[-1] == source
    cap = result.clauses[-1]
    assert cap.member_ids == ("ad_1", "ad_2")
    assert cap.operands[0].value == Decimal("12.50")
    assert cap.reported_on == date(2026, 2, 20)
    assert cap.effective_on == date(2026, 2, 21)
    assert cap.effective_until == date(2026, 3, 1)
    data = result.model_dump()
    data["clauses"][-1]["span"]["text"] = "x" * len(cap.span.text)
    with pytest.raises(ValidationError, match="span does not match"):
        ClauseSet.model_validate(data)
    with pytest.raises(RequestInputError, match="does not match"):
        extract_clauses(MarketingRequest.model_validate(request_data | {"campaign_id": "campaign_99"}), brief)


def test_import_help_and_config_with_network_and_provider_blocked(paths):
    program = """
import sys

class NoProvider:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.partition(".")[0] in {"openai", "anthropic", "google", "httpx", "requests", "boto3"}:
            raise AssertionError("Provider or HTTP SDK import attempted")

def prohibit_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}:
        raise AssertionError("Network call attempted")

sys.meta_path.insert(0, NoProvider())
sys.addaudithook(prohibit_network)
sys.path.insert(0, sys.argv[1])
import campaign
import campaign.contracts
import campaign.requests
import main
main.main(sys.argv[2:])
"""
    exec_env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    for args, expected in (
        (["--help"], "--validate-config"),
        (["--validate-config", *paths.cli()], "Configuration valid (scored, inference off)."),
    ):
        result = subprocess.run(
            [sys.executable, "-IB", "-c", program, str(main.CODE_ROOT), *args],
            capture_output=True, text=True, check=False, env=exec_env, cwd=paths.dataset, timeout=15,
        )
        assert result.returncode == 0, result.stderr
        assert expected in result.stdout
    assert not paths.output.parent.exists()
