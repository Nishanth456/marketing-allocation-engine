"""Gate D provenance, comparison limits and future-test feasibility."""

from contextlib import closing
import csv
from dataclasses import FrozenInstanceError, replace
from datetime import date, timedelta
from pathlib import Path
import shutil
import sqlite3

from pydantic import ValidationError
import pytest

from campaign import allocation, metrics, recommendations, rules
from campaign.api import evaluate_case, recommend_case, run_batch
from campaign.contracts import CaseKey, Pair, RunConfig, SourceKey
from campaign.decision import DecisionFailure, DecisionIssue
from campaign.evidence import EVIDENCE_FILENAMES, Reader
from campaign.experiments import SwitchRule, TestArm, TestTerms, assess_test
from campaign.recommendations import CaseRecommendation, RecommendationFailure


DATASET = Path(__file__).resolve().parents[2] / "dataset"


def _config(place, split="scored", release=DATASET):
    return RunConfig(dataset=release, split=split, output=place / "unused.csv", run_dir=place / "trace")


@pytest.fixture(scope="module")
def scored(tmp_path_factory):
    with run_batch(_config(tmp_path_factory.mktemp("gate-d-scored"))) as batch:
        yield batch


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    with run_batch(_config(tmp_path_factory.mktemp("gate-d-sample"), "sample")) as batch:
        yield batch


def _decision(batch, case_id):
    context = batch.bind(case_id)
    return evaluate_case(context.binding.request, context=context)


def _explain(batch, case_id):
    case = _decision(batch, case_id)
    result = recommend_case(case)
    assert isinstance(result, CaseRecommendation), result
    return case, result


def _terms(**updates):
    start = date(2026, 2, 22)
    key = CaseKey(case_id="synthetic", campaign_id="campaign_1", as_of=start)
    source = SourceKey(source="request", native_key=(key.case_id,))
    arms = (
        TestArm(label="Control", treatment="Current first line", sample=15, unique_inventory=20,
                daily_throughput=10, unit_price_cents=150),
        TestArm(label="Treatment", treatment="Proposed first line", sample=12, unique_inventory=12,
                daily_throughput=12, price_cents=2000),
    )
    switch = SwitchRule(objective="max_confirmed_outcomes", event="qualified", improvement="more_confirmed_outcomes",
                        secondary_metric="cancel_rate", secondary_operator="<=", secondary_limit_pct=8,
                        statement="Switch for more settled outcomes at matched spend, within the cancellation ceiling.")
    fields = dict(
        key=key, test_id="option", scope_id="scope_1", base=Pair(scope_id="scope_1", ad_id="ad_1"),
        arms=arms, changed_element="first line", held_fixed=("audience", "offer", "placement", "measurement window"),
        switch=switch, placement_eligible=True, slot_available=True, comparable=True,
        setup_fee_cents=500, cost_basis="exact", mode="parallel", start_on=start, earliest_on=start,
        day_zero=True, setup_days=1, reporting_days=2, delivery_deadline=date(2026, 2, 25),
        readout_deadline=date(2026, 2, 27), allowance_ceiling_cents=9000, remaining_allowance_cents=5000,
        sources=(source,),
    )
    return TestTerms(**(fields | updates))


def _check(result, name):
    return next(check for check in result.checks if check.name == name)


def test_allocation_and_held_cash_keep_m6_proof(scored):
    case, result = _explain(scored, "case_63")
    assert result.decision is case.allocation
    assert result.basis.success_event == case.resolved.raw.request.success_event
    line, = result.allocations
    assert line.proof == case.allocation.lines[0]
    assert line.proof.line.spend_cents == 13100
    assert line.placement.scope_id == line.proof.line.pair.scope_id
    assert line.proof.line.offer_id in case.allocation.chosen_offers
    assert result.hold.held_cents == 1400 and result.hold.reason == case.allocation.reason
    assert result.hold.alternatives == case.allocation.alternatives
    assert result.hold.exclusions == case.allocation.exclusions
    assert any(citation.source.source == "ad_limits" for citation in line.citations)


def test_hold_links_governing_caps_and_a_reopening_condition(scored):
    case, result = _explain(scored, "case_82")
    assert case.allocation.portfolio.held_cents == result.hold.held_cents == 1500
    tight = [check for check in result.hold.limiting_checks if check.constraint_id.startswith("group:")]
    assert len(tight) == 1
    assert tight[0].bound.numerator == tight[0].measured.numerator == 11000
    release = next(condition for condition in result.hold.reopening_conditions if condition.check == tight[0])
    assert "additional room" in release.requirement
    assert any(citation.span and "$110" in citation.span.text for citation in release.citations)


def test_snapshot_provenance_and_unknown_source_rejection(scored):
    case, result = _explain(scored, "case_638")
    snapshot = case.completion.snapshot
    by_id = {event.event_id: event for event in snapshot.events}
    citations = (*result.basis.citations, *result.hold.citations,
                 *(link for record in (*result.allocations, *result.comparisons, *result.creative, *result.gaps)
                   for link in record.citations))
    assert citations
    for link in citations:
        assert link.event_ids and all(by_id[event].event_type == "read_result" for event in link.event_ids)
        assert link.source.reported_on is None or link.source.reported_on <= case.key.as_of
        if link.span is None:
            assert all(link.source in by_id[event].source_keys for event in link.event_ids)
        else:
            text = (snapshot.bound.request.question if link.source.native_key[0] == case.key.case_id
                    else snapshot.bound.brief.raw_text)
            assert text[link.span.start:link.span.end] == link.span.text
    forged = replace(case, issues=(*case.issues, DecisionIssue(
        "unresolved_evidence", ("unbound",), "A forged detail.",
        (SourceKey(source="outcome_reports", native_key=("not-admitted",)),),
    )))
    assert isinstance(recommend_case(forged), RecommendationFailure)


@pytest.mark.parametrize("case_id,comparison_status,treatment", [
    ("case_640", "observed", "language_only"),
    ("case_641", "confounded", "package"),
    ("case_71", "conflicting", "playback_only"),
])
def test_both_arms_measurements_and_comparison_limits(scored, case_id, comparison_status, treatment):
    case, result = _explain(scored, case_id)
    summary, = result.comparisons
    assert summary.status == comparison_status and summary.treatment.status == treatment
    assert tuple(arm.result for arm in summary.arms) == case.arms
    assert len(summary.arms) == 2 and all(arm.assignments for arm in summary.arms)
    assert all(scope.delivery.delivery_date <= case.key.as_of
               for arm in summary.arms for scope in arm.deliveries)
    assert all(arm.measured_summary for arm in summary.arms)
    assert any("does not establish causation" in line for line in summary.limitations)
    if case_id == "case_641":
        assert summary.treatment.observed_differences == ("copy_language", "cta")
        assert result.decision.status == "allocated"


def test_mismatched_arm_and_treatment_cannot_be_reused(scored):
    left = _decision(scored, "case_640")
    right = _decision(scored, "case_641")
    assert isinstance(recommend_case(replace(left, arms=right.arms)), RecommendationFailure)
    assert isinstance(recommend_case(replace(left, arms=left.arms[:1])), RecommendationFailure)
    assert isinstance(recommend_case(replace(left, treatments=right.treatments)), RecommendationFailure)


def _copy_case(place, case_id, *, edit=lambda row: row):
    release = place / "release"
    shutil.copytree(DATASET / "campaign_briefs", release / "campaign_briefs")
    for name in EVIDENCE_FILENAMES:
        shutil.copyfile(DATASET / name, release / name)
    with (DATASET / "marketing_requests.csv").open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        with (release / "marketing_requests.csv").open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, reader.fieldnames)
            writer.writeheader()
            writer.writerows(edit(row) for row in reader if row["case_id"] == case_id)
    return release


@pytest.mark.parametrize("remaining", (0, 1))
def test_absent_and_incomplete_comparison_get_no_usable_readout(scored, tmp_path, remaining):
    release = _copy_case(tmp_path, "case_71")
    context = scored.bind("case_71")
    cutoff = context.binding.key.as_of
    raw = context.collect_evidence(context.binding.key)
    for row in raw.ads:
        for media in row.payload.media_path.splitlines():
            path = release / media
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(DATASET / media, path)
    with closing(sqlite3.connect(release / "ab_tests.sqlite")) as connection:
        connection.execute(
            "UPDATE ab_tests SET reported_on = ? WHERE comparison_id = 'ab-test_71' AND delivery_id != ?",
            ((cutoff + timedelta(days=1)).isoformat(), "delivery_1978" if remaining else "none"),
        )
        connection.commit()
    with run_batch(_config(tmp_path, release=release)) as batch:
        _, result = _explain(batch, "case_71")
    comparison, = result.comparisons
    assert comparison.scope_of_claim == "no_usable_readout" and len(comparison.arms) == remaining
    assert comparison.status in {"unavailable", "incomplete", "conflicting"}
    if remaining:
        assert comparison.arms[0].assignments[0].delivery_id == "delivery_1978"


def test_creative_preserves_verified_view_assets_and_frame_times(scored):
    _, result = _explain(scored, "case_71")
    clips = {item.inspection.delivery_id: item for item in result.creative}
    early, late = clips["delivery_1978"].inspection, clips["delivery_1979"].inspection
    assert early.asset.content_digest == late.asset.content_digest
    assert (early.video.inspected_intervals_ms[0][0], late.video.inspected_intervals_ms[0][0]) == (400, 31700)
    assert any(obs.presentation_time and obs.status == "verified" for obs in early.observations)
    assert clips["delivery_1978"].render_checks[0].status == "pass"
    assert clips["delivery_1979"].render_checks[0].status == "unknown"
    assert result.tests[0].proposal.terms.base.ad_id == "ad_200"
    _, cropped = _explain(scored, "case_638")
    variants = [item.inspection for item in cropped.creative if item.inspection.ad_id == "ad_188"]
    assert {item.image.crop_pixels[-1] for item in variants if item.view == "served"} == {600}
    assert {item.image.crop_pixels[-1] for item in variants if item.view == "proposed"} == {456}


def test_peer_inspiration_preserves_admitted_copy_and_limits_benchmark(sample, scored):
    _, result = _explain(sample, "case_33")
    reference, = result.references
    assert reference.described_ad_id == "ad_91" and reference.benchmark == "ambiguous"
    assert "Free Delivery" in reference.catalog_copy and "client delivery message" in reference.proposed_change
    assert "No numerical benchmark" in reference.limitation
    assert any(citation.source.native_key == ("ad_91",) for citation in reference.citations)
    _, named = _explain(scored, "case_68")
    assert "different event" in named.references[0].limitation


def test_feasibility_exact_cash_inventory_and_parallel_vs_sequential_dates():
    report = assess_test(_terms(), 5000)
    assert report.status == "feasible"
    assert report.estimated_cost_cents == 4750 and report.cash_after_estimate_cents == 250
    assert report.arm_delivery_days == (2, 1)
    assert report.delivery_end_on == date(2026, 2, 25)
    assert report.readout_on == date(2026, 2, 27) and report.fits_deadline is True
    sequential = assess_test(_terms(mode="sequential"), 5000)
    assert sequential.status == "infeasible" and sequential.fits_budget is True
    assert sequential.delivery_end_on == date(2026, 2, 26) and sequential.readout_on == date(2026, 2, 28)
    assert sequential.fits_deadline is False and _check(sequential, "delivery_window").status == "fail"
    underfunded = assess_test(_terms(), 4749)
    assert underfunded.fits_budget is False and underfunded.cash_after_estimate_cents == -1


def test_missing_inputs_and_known_inventory_failures_are_distinct():
    unmatched = assess_test(_terms(comparable=False), 5000)
    assert unmatched.status == "infeasible" and _check(unmatched, "design").status == "fail"
    unresolved = assess_test(_terms(start_on=None, reporting_days=None, remaining_allowance_cents=None,
                                    setup_fee_cents=None, readout_deadline=None, readout_deadline_stated=True), 5000)
    assert unresolved.status == "unresolved" and unresolved.readout_on is None and unresolved.fits_deadline is None
    assert _check(unresolved, "readout_deadline").status == "unknown"
    assert _check(unresolved, "price_completeness").status == "unknown"
    arms = _terms().arms
    shortage = assess_test(_terms(arms=(arms[0], arms[1].model_copy(update={"unique_inventory": 11}))), 5000)
    assert shortage.status == "infeasible" and _check(shortage, "arm_2_roster").status == "fail"
    assert shortage.fits_budget is True
    blocked = assess_test(_terms(arms=(arms[0].model_copy(update={"daily_throughput": 0}), arms[1])), 5000)
    assert blocked.status == "infeasible" and _check(blocked, "arm_1_throughput").status == "fail"


@pytest.mark.parametrize("case_id,cost,readout,timely", [
    ("case_50", 5000, date(2026, 1, 31), True),
    ("case_138", 4600, date(2026, 12, 13), True),
    ("case_426", 4600, date(2026, 12, 14), False),
])
def test_signed_test_quotes_date_and_cash_do_not_change_decision(scored, case_id, cost, readout, timely):
    case, result = _explain(scored, case_id)
    explanation, = result.tests
    test = explanation.proposal
    assert test.feasibility.estimated_cost_cents == cost and test.feasibility.fits_budget is True
    assert test.feasibility.readout_on == readout and test.feasibility.fits_deadline is timely
    assert test.feasibility.status == ("unresolved" if timely else "infeasible")
    assert _check(test.feasibility, "allowance_remaining").status == "unknown"
    assert test.feasibility.available_cents == case.allocation.portfolio.held_cents == result.hold.held_cents
    assert test.authorizes_spend is False
    assert any(citation.source.source == "ad_limits" for citation in explanation.citations)
    assert not result.comparisons  # The quote's proposed arms have no historical readout.


def test_current_roster_wins_over_explicitly_provisional_and_preserves_exclusivity(scored):
    _, timely = _explain(scored, "case_433")
    standard, accelerated = [item.proposal for item in timely.tests]
    assert standard.feasibility.estimated_cost_cents == 2800
    assert standard.feasibility.fits_deadline is False and standard.feasibility.readout_on == date(2026, 2, 26)
    assert accelerated.feasibility.estimated_cost_cents == 2200
    assert accelerated.feasibility.fits_deadline is True and accelerated.feasibility.readout_on == date(2026, 2, 25)
    assert all(arm.unique_inventory == 17 and arm.sample == 16 for arm in accelerated.terms.arms)
    assert accelerated.terms.exclusive_group == standard.terms.exclusive_group
    assert accelerated.terms.excluded_sources[0].native_key == ("ad-limit_697",)
    assert timely.test_program.selected_test_id is None  # Remaining allowance is unknown.
    _, short = _explain(scored, "case_459")
    candidate = short.tests[1].proposal
    assert candidate.feasibility.status == "infeasible"
    assert candidate.feasibility.fits_budget is True and candidate.feasibility.fits_deadline is True
    assert _check(candidate.feasibility, "arm_1_roster").status == "fail"
    assert all(arm.unique_inventory == 13 for arm in candidate.terms.arms)


def test_verified_remaining_allowance_allows_only_the_timely_quote(tmp_path):
    release = _copy_case(tmp_path, "case_433", edit=lambda row: row | {
        "question": row["question"] + " The verified remaining test allowance is $50.",
    })
    with run_batch(_config(tmp_path, release=release)) as batch:
        case, result = _explain(batch, "case_433")
    assert result.test_program.selected_test_id == "ad-limit_698:accelerated"
    assert [item.proposal.feasibility.status for item in result.tests] == ["infeasible", "feasible"]
    assert result.hold.held_cents == case.allocation.portfolio.held_cents


def test_future_and_provisional_rosters_cannot_supply_a_price(tmp_path):
    release = _copy_case(tmp_path, "case_433")
    with closing(sqlite3.connect(release / "ad_limits.sqlite")) as connection:
        connection.execute("UPDATE ad_limits SET reported_on = '2026-02-23' WHERE limit_id = 'ad-limit_698'")
        connection.commit()
    with run_batch(_config(tmp_path, release=release)) as batch:
        _, result = _explain(batch, "case_433")
    proposal, = result.tests
    assert proposal.proposal.feasibility.estimated_cost_cents is None
    assert result.test_program.selected_test_id is None
    assert all(citation.source.native_key != ("ad-limit_698",) for citation in proposal.citations)


def test_settled_zero_and_pending_produce_different_test_results(scored):
    _, settled = _explain(scored, "case_55")
    case, pending = _explain(scored, "case_260")
    assert settled.test_program.status == "proposed" and settled.tests[0].proposal.terms.base.ad_id == "ad_46"
    assert pending.test_program.status == "trigger_pending" and not pending.tests
    assert pending.trigger_citations
    trigger, = pending.test_program.triggers
    assert trigger.status == "unknown" and trigger.measured is None
    assert pending.decision == case.allocation


def test_switch_rule_uses_real_outcome_and_limit_and_preserves_unpriced_cash(scored, sample):
    case, result = _explain(scored, "case_121")
    terms = result.tests[0].proposal.terms
    feasibility = result.tests[0].proposal.feasibility
    assert feasibility.estimated_cost_cents == 6000 and terms.setup_fee_cents == 600
    assert terms.switch.event == case.resolved.raw.request.success_event
    assert terms.switch.secondary_limit_pct == case.resolved.raw.request.secondary_limit_pct
    assert terms.switch.require_settled
    assert "than the control" in terms.switch.statement and "destination" in terms.held_fixed
    _, unpriced = _explain(sample, "case_33")
    assert unpriced.tests[0].proposal.feasibility.fits_budget is None
    assert unpriced.tests[0].proposal.feasibility.status == "unresolved"


def test_nonblocking_gaps_do_not_override_booking(scored):
    case, result = _explain(scored, "case_642")
    gap = next(item for item in result.gaps if item.code == "unverified_treatment")
    assert gap.blocks_rollout is False
    assert result.decision is case.allocation and result.decision.status == "allocated"
    assert {item.proof.line.pair.ad_id for item in result.allocations} == {"ad_191"}


def test_recommendation_reproducible_without_reads_or_financial_recalculation(scored, monkeypatch):
    case, first = _explain(scored, "case_638")

    def forbidden(*args, **kwargs):
        pytest.fail("Gate D tried a new evidence read or recomputed the financial decision")

    monkeypatch.setattr(Reader, "collect", forbidden)
    monkeypatch.setattr(Reader, "run_tool", forbidden)
    monkeypatch.setattr(allocation, "solve", forbidden)
    monkeypatch.setattr(rules, "compile_terms", forbidden)
    monkeypatch.setattr(metrics, "calculate", forbidden)
    assert recommend_case(case) == first
    with pytest.raises(FrozenInstanceError):
        first.decision = None
    with pytest.raises(ValidationError):
        first.allocations[0].proof.line.spend_cents = 0
    assert recommend_case(case).decision is case.allocation


def test_technical_failures_produce_diagnostics_only(scored, monkeypatch):
    case = _decision(scored, "case_71")

    def fail(*args, **kwargs):
        raise RuntimeError("injected composition fault")

    monkeypatch.setattr(recommendations, "_comparisons", fail)
    failure = recommend_case(case)
    assert isinstance(failure, RecommendationFailure) and failure.failure.phase == "recommendation"
    assert not hasattr(failure, "decision")
    monkeypatch.setattr(allocation, "solve", fail)
    upstream = _decision(scored, "case_71")
    assert isinstance(upstream, DecisionFailure)
    assert recommend_case(upstream) is upstream


@pytest.mark.parametrize(("split", "count"), (("sample", 37), ("scored", 500)))
def test_recommendation_coverage_both_splits(tmp_path, split, count):
    config = _config(tmp_path, split)
    with run_batch(config) as batch:
        assert len(batch.case_ids) == count
        for cid in batch.case_ids:
            case, result = _explain(batch, cid)
            assert result.key == case.key and result.decision is case.allocation
            assert result.hold.held_cents == case.allocation.portfolio.held_cents
            assert all(not option.proposal.authorizes_spend for option in result.tests)
    assert not config.output.exists() and not config.run_dir.exists()
