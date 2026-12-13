"""M8 Gate C automatic evidence completion and exact decision integration."""

from contextlib import closing
import csv
from dataclasses import FrozenInstanceError, replace
from datetime import timedelta
from fractions import Fraction
from pathlib import Path
import shutil
import sqlite3

import pytest

from campaign import allocation, authority, comparisons, metrics, rules
from campaign.api import evaluate_case, recommend_case, run_batch
from campaign.completion import complete_evidence
from campaign.contracts import (
    BookingProblem, InspectAssetArgs, PlayedSegmentsArgs, Policy, ReferenceResult, RunConfig,
)
from campaign.decision import CaseDecision, DecisionFailure, evaluate_frozen
from campaign.evidence import EVIDENCE_FILENAMES, Reader
from campaign.orchestration import CaseInvestigation, InvestigationLimits


DATASET = Path(__file__).resolve().parents[2] / "dataset"


def _config(place, split="scored", *, release=DATASET, policy=Policy()):
    return RunConfig(dataset=release, output=place / "unused.csv", run_dir=place / "unused",
                     split=split, policy=policy)


@pytest.fixture(scope="module")
def scored(tmp_path_factory):
    with run_batch(_config(tmp_path_factory.mktemp("gate-c-scored"))) as batch:
        yield batch


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    with run_batch(_config(tmp_path_factory.mktemp("gate-c-sample"), "sample")) as batch:
        yield batch


def _evaluate(batch, case_id, **options):
    context = batch.bind(case_id)
    return evaluate_case(context.binding.request, context=context, **options)


@pytest.mark.parametrize(("case_id", "ad", "spend", "score"), [
    ("case_145", "ad_92", 12500, 34300),
    ("case_245", "ad_33", 15000, 4500),
    ("case_291", "ad_128", 16000, 8840),
    ("case_307", "ad_42", 15100, 18),
    ("case_308", "ad_131", 11200, 12),
    ("case_343", "ad_82", 16000, 8940),
    ("case_346", "ad_93", 12500, 39685),
    ("case_518", "ad_127", 16000, 7095),
])
def test_signed_booking_context_is_bound_to_compiled_terms(scored, case_id, ad, spend, score):
    decision = _evaluate(scored, case_id)
    assert isinstance(decision, CaseDecision)
    terms = decision.problem.rules
    booking, = decision.allocation.portfolio.lines
    assert (booking.pair.ad_id, booking.spend_cents) == (ad, spend)
    assert Fraction(decision.allocation.score.numerator, decision.allocation.score.denominator) == score
    assert decision.allocation.status == "allocated"
    assert all(check.status == "pass" for check in decision.allocation.checks)
    assert any(item.disposition == "bound" for item in terms.reviews)
    assert all(option.indivisible and option.exclusive_group for option in terms.offers)


def test_signed_context_cannot_erase_a_new_approval_or_missing_quote(scored):
    decision = _evaluate(scored, "case_145")
    terms = decision.problem.rules
    review, = terms.reviews
    text = review.clause.span.text
    assert rules._quote_review_sources(terms.request, terms.offers, terms.economics, text)
    assert not rules._quote_review_sources(terms.request, (), terms.economics, text)
    assert not rules._quote_review_sources(
        terms.request, terms.offers, terms.economics, f"{text[:-1]} only if finance signs a separate clearance.",
    )
    assert not rules._quote_review_sources(
        terms.request, tuple(offer.model_copy(update={"exclusive_group": None}) for offer in terms.offers),
        terms.economics, text,
    )


def test_signed_household_replacement_outweighs_operational_dashboard(scored):
    corrected = _evaluate(scored, "case_323")
    before = _evaluate(scored, "case_164")
    fact, = (item for item in corrected.resolved.facts if item.selected and
             item.selected.native_key == ("outcome-report_2200",))
    assert fact.status == "confirmed"
    assert {"outcome-report_2197", "outcome-report_5211"} <= {item.source.native_key[0] for item in fact.excluded}
    report, = (item for item in corrected.resolved.raw.outcomes if item.source_key == fact.selected)
    assert report.payload.count == 13
    assert {item.pair.ad_id for item in corrected.allocation.portfolio.lines} == {"ad_05"}
    assert {item.pair.ad_id for item in before.allocation.portfolio.lines} == {"ad_01"}


@pytest.mark.parametrize(("case_id", "spend", "held", "limit_id"), [
    ("case_01", 11000, 7000, "ad-limit_01"),
    ("case_636", 9000, 6000, "ad-limit_69"),
    ("case_637", 12000, 3000, "ad-limit_70"),
])
def test_scoped_rollout_clearance_enforces_exact_cap(sample, case_id, spend, held, limit_id):
    result = _evaluate(sample, case_id)
    assert isinstance(result, CaseDecision)
    assert (sum(line.spend_cents for line in result.allocation.portfolio.lines),
            result.allocation.portfolio.held_cents) == (spend, held)
    fact, = (fact for fact in result.resolved.facts if fact.selected and fact.selected.native_key == (limit_id,))
    assert fact.series[-1] == "rollout_limit"
    limit, = (item.payload for item in result.resolved.raw.limits if item.payload.limit_id == limit_id)
    scope, = (item.payload for item in result.resolved.raw.scopes if item.payload.scope_id == limit.scope_id)
    assert not authority._scope_rollout_clearance(limit, scope.model_copy(update={"region": "Different market"}))
    assert not authority._scope_rollout_clearance(limit.model_copy(update={
        "reason": f"{limit.reason[:-1]} after a different approval.",
    }), scope)
    if case_id == "case_01":
        cap, = (item for item in result.problem.rules.pair_limits if item.source == fact.selected)
        assert (cap.cap_cents, cap.capacity, cap.capacity_unit) == (5500, 12, "unknown")
        assert any("positive capacity has no verified qualifying-outcome unit" in item
                   for item in result.allocation.exclusions)
        assert not authority._scope_rollout_clearance(limit.model_copy(update={
            "max_spend_usd": limit.max_spend_usd + 1,
        }), scope)
    else:
        proposal, = recommend_case(result).test_program.options
        assert (proposal.feasibility.estimated_cost_cents, proposal.feasibility.available_cents,
                proposal.feasibility.fits_budget) == (5000, held, held >= 5000)
        assert proposal.authorizes_spend is False


def _standalone(context, policy=Policy()):
    bound = context.binding
    raw = context.collect_evidence(bound.key)
    resolved = authority.resolve(raw, bound.clauses)
    compiled = rules.compile_terms(bound.clauses, resolved, policy=policy)
    cohorts = comparisons.audit(resolved)
    calculated = metrics.calculate(resolved, compiled, cohorts)
    problem = BookingProblem(rules=compiled, metrics=calculated,
                             eligibility=rules.assess(compiled.pairs, calculated, compiled))
    return problem, allocation.solve(problem)


@pytest.mark.parametrize("case_id", (
    "case_38", "case_55", "case_59", "case_63", "case_82", "case_165", "case_189",
    "case_260", "case_293", "case_442",
))
def test_preserves_standalone_m4_and_m6_exact_results(scored, case_id):
    outcome = _evaluate(scored, case_id)
    problem, decision = _standalone(scored.bind(case_id))
    assert outcome.problem == problem
    assert outcome.allocation == decision
    assert not outcome.completion.snapshot.attempts
    assert outcome.completion.snapshot.frozen
    assert {item.obligation_id for item in outcome.completion.obligations} >= {
        "baseline:primary", "baseline:secondary", "baseline:eligibility",
    }


def test_automatic_case_71_chain_reaches_both_required_cuts_with_zero_optional_rounds(scored):
    outcome = _evaluate(scored, "case_71", limits=InvestigationLimits(optional_rounds=0))
    state = outcome.completion.snapshot
    attempts = state.attempts
    assert [record.action.tool for record in attempts] == [
        "expand_comparison", "played_segments", "played_segments", "inspect_asset", "inspect_asset",
    ]
    assert all(record.action.required for record in attempts)
    assert set((i.delivery_id, i.video.reported_intervals_ms[0][0], i.video.reported_intervals_ms[-1][-1])
               for i in outcome.completion.inspections) == {
        ("delivery_1978", 400, 4400), ("delivery_1979", 31700, 35800),
    }
    assert all(attempts[0].result.event_id in record.action.prerequisite_event_ids for record in attempts[1:])
    for inspection in attempts[3:]:
        covered, = [record.result.event_id for record in attempts[1:3]
                    if record.action.args.delivery_id == inspection.action.args.delivery_id]
        assert covered in inspection.action.prerequisite_event_ids
    assert {proof.status for proof in outcome.render_checks} == {"pass", "unknown"}
    assert outcome.treatments[0].status == "playback_only"
    assert outcome.allocation.status == "review_required" and outcome.allocation.portfolio.held_cents == 15000
    assert state.events[-1].event_type == "evidence_frozen"


def test_freeze_precedes_metrics_rule_compilation_and_optimization(scored, monkeypatch):
    order = []
    snapshots = []
    original_freeze = CaseInvestigation.freeze
    original_compile = rules.compile_terms
    original_calculate = metrics.calculate
    original_solve = allocation.solve

    def freeze(self):
        snapshot = original_freeze(self)
        assert snapshot.frozen
        snapshots.append(snapshot)
        order.append("freeze")
        return snapshot

    def compile_terms(clauses, resolved, *args, **kwargs):
        assert resolved.raw == snapshots[0].evidence
        order.append("rules")
        return original_compile(clauses, resolved, *args, **kwargs)

    def calculate(resolved, compiled, cohorts):
        assert resolved.raw == snapshots[0].evidence and cohorts.key == snapshots[0].bound.key
        order.append("metrics")
        return original_calculate(resolved, compiled, cohorts)

    def solve(problem, **kwargs):
        assert problem.rules.request == snapshots[0].bound.request
        order.append("optimizer")
        return original_solve(problem, **kwargs)

    monkeypatch.setattr(CaseInvestigation, "freeze", freeze)
    monkeypatch.setattr(rules, "compile_terms", compile_terms)
    monkeypatch.setattr(metrics, "calculate", calculate)
    monkeypatch.setattr(allocation, "solve", solve)
    result = _evaluate(scored, "case_71")
    assert isinstance(result, CaseDecision)
    assert result.completion.snapshot is snapshots[0]
    assert order == ["freeze", "rules", "metrics", "optimizer"]


def test_brand_only_followup_identifies_creative_and_keeps_numeric_benchmark_unresolved(sample):
    outcome = _evaluate(sample, "case_33")
    finding, = outcome.completion.reference_findings
    assert finding.described_ad_id == "ad_91" and finding.ambiguous
    assert set(finding.ad_ids) == {"ad_88", "ad_91"} and len(finding.delivery_ids) == 6
    attempts = outcome.completion.snapshot.attempts
    assert [record.action.args.purpose for record in attempts[:2]] == ["benchmark", "inspiration"]
    assert all(not match.outcomes for match in attempts[0].result.payload.matches)
    assert attempts[0].action.required and not any(record.action.required for record in attempts[1:])
    assert isinstance(attempts[-1].action.args, InspectAssetArgs)
    assert attempts[-1].result.payload.ad_id == "ad_91" and attempts[-1].result.payload.view == "asset"
    assert "Free Delivery" in attempts[-1].result.payload.ad_copy
    assert not {pair.ad_id for pair in outcome.problem.rules.pairs} & {"ad_88", "ad_91"}
    assert any(issue.code == "unresolved_reference" for issue in outcome.issues)
    without_optional = _evaluate(sample, "case_33", limits=InvestigationLimits(optional_rounds=0))
    assert without_optional.allocation == outcome.allocation
    assert without_optional.completion.reference_findings == outcome.completion.reference_findings
    assert len(without_optional.completion.snapshot.attempts) == 1


def test_no_progress_ends_optional_branch(sample, monkeypatch):
    original = Reader.resolve_reference

    def without_inspiration(self, args):
        if args.purpose == "inspiration":
            return ReferenceResult(purpose=args.purpose, matches=(), ambiguous=False)
        return original(self, args)

    monkeypatch.setattr(Reader, "resolve_reference", without_inspiration)
    outcome = _evaluate(sample, "case_33")
    state = outcome.completion.snapshot
    assert state.stop_reason == "no_progress" and state.optional_rounds_remaining == 1
    assert len(state.attempts) == 2 and state.attempts[-1].result.disposition == "empty"
    assert state.frozen


def test_named_reference_does_not_affect_client_metrics_and_needs_no_redundant_media(scored):
    outcome = _evaluate(scored, "case_68")
    standalone, expected = _standalone(scored.bind("case_68"))
    record, = outcome.completion.snapshot.attempts
    match, = record.result.payload.matches
    assert match.delivery.payload.delivery_id == "delivery_1977" and match.delivery.role == "peer"
    assert match.delivery.owner == outcome.key and match.delivery.payload.delivery_date <= outcome.key.as_of
    assert all(report.payload.event != outcome.problem.rules.request.success_event for report in match.outcomes)
    assert outcome.problem == standalone and outcome.allocation == expected


def test_exact_hold_and_settled_zero_are_distinct_from_pending(scored):
    first, later = (_evaluate(scored, case) for case in ("case_55", "case_260"))
    confirmed, = first.test_triggers
    pending, = later.test_triggers
    assert confirmed.status == "pass" and confirmed.measured.numerator == 0
    assert pending.status == "unknown" and pending.measured is None
    assert not first.completion.snapshot.attempts and not later.completion.snapshot.attempts
    positive_with_hold = _evaluate(scored, "case_63")
    assert positive_with_hold.allocation.status == "allocated"
    assert positive_with_hold.allocation.portfolio.held_cents == 1400
    assert positive_with_hold.allocation.score.numerator == 15


@pytest.mark.parametrize("case_id,status,held,proof,crop", [
    ("case_638", "allocated", 0, "pass", 456),
    ("case_639", "infeasible", 15000, "fail", 600),
])
def test_prospective_storefront_and_historical_comparison_are_separate(scored, case_id, status, held, proof, crop):
    outcome = _evaluate(scored, case_id)
    assert outcome.allocation.status == status and outcome.allocation.portfolio.held_cents == held
    assert {check.status for check in outcome.render_checks} == {proof}
    past = [item for item in outcome.completion.inspections if item.view == "served"]
    proposed = [item for item in outcome.completion.inspections if item.view == "proposed"]
    assert past and proposed and all(item.image.crop_pixels[-1] == 600 for item in past)
    assert all(item.image.crop_pixels[-1] == crop for item in proposed)
    assert outcome.treatments[0].status == "language_only"


@pytest.mark.parametrize("case_id,status,differences", [
    ("case_640", "language_only", ("copy_language",)),
    ("case_641", "package", ("copy_language", "cta")),
])
def test_copy_translation_vs_cta_confound(scored, case_id, status, differences):
    outcome = _evaluate(scored, case_id)
    treatment, = outcome.treatments
    assert treatment.status == status and treatment.observed_differences == differences
    assert len(outcome.arms) == 2
    assert all(row.pooled is not None for row in outcome.arms)


@pytest.mark.parametrize("case_id,minimum,maximum,chosen", [
    ("case_642", 0, 2, "ad_191"), ("case_643", 1, 3, "ad_107"),
])
def test_pending_bounded_routing_keeps_exact_range_and_does_not_impute(scored, case_id, minimum, maximum, chosen):
    outcome = _evaluate(scored, case_id)
    bounded = [metric for row in outcome.problem.metrics.cohorts if row.cohort.kind == "delivery"
               for metric in row.secondary if metric.bounds is not None]
    assert len(bounded) == 1
    audit = bounded[0]
    assert audit.status == "pending" and audit.numerator is None
    assert Fraction(audit.bounds.minimum_pct.numerator, audit.bounds.minimum_pct.denominator) == minimum
    assert Fraction(audit.bounds.maximum_pct.numerator, audit.bounds.maximum_pct.denominator) == maximum
    assert {line.pair.ad_id for line in outcome.allocation.portfolio.lines} == {chosen}


def test_cutoff_tampering_and_stale_tool_digests_fail_typed(scored):
    context = scored.bind("case_71")
    request = context.binding.request
    altered = request.model_copy(update={"as_of": request.as_of - timedelta(days=1)})
    failure = evaluate_case(altered, context=context)
    assert isinstance(failure, DecisionFailure) and failure.kind == "invalid_input"
    frozen = complete_evidence(context)
    attempts = frozen.snapshot.attempts
    record = attempts[-1]
    altered_asset = record.result.payload.model_copy(update={"cta": "Tampered CTA"})
    tampered = replace(record, result=record.result.model_copy(update={"payload": altered_asset}))
    replaced = replace(frozen, snapshot=replace(frozen.snapshot, attempts=(*attempts[:-1], tampered)))
    for candidate in (replaced, replace(frozen, snapshot=replace(frozen.snapshot, frozen=False))):
        failure = evaluate_frozen(candidate)
        assert failure.kind == "decision_failure" and failure.failure.code == "invalid_result"
    with pytest.raises(FrozenInstanceError):
        frozen.snapshot.frozen = False
    assert evaluate_frozen(frozen) == _evaluate(scored, "case_71")


def test_required_read_bound_is_a_technical_failure(scored, monkeypatch):
    def impossible(*args, **kwargs):
        pytest.fail("Downstream deterministic evaluation ran after a required read failure")

    monkeypatch.setattr(metrics, "calculate", impossible)
    monkeypatch.setattr(allocation, "solve", impossible)
    failure = _evaluate(scored, "case_71", limits=InvestigationLimits(max_reads=1, optional_rounds=0))
    assert isinstance(failure, DecisionFailure)
    assert failure.kind == "evidence_failure" and failure.failure.code == "incomplete"
    assert failure.failure.phase == "evidence" and not hasattr(failure, "allocation")


@pytest.mark.parametrize("error,kind,code", [
    (allocation.AllocationSearchIncomplete("bound"), "optimizer_failure", "incomplete"),
    (RuntimeError("failure"), "optimizer_failure", "invalid_result"),
    (KeyboardInterrupt(), "interrupted", "incomplete"),
])
def test_optimizer_errors_do_not_return_a_hold(scored, monkeypatch, error, kind, code):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(allocation, "solve", fail)
    decision = _evaluate(scored, "case_38")
    assert isinstance(decision, DecisionFailure) and decision.completion.snapshot.frozen
    assert (decision.kind, decision.failure.code, decision.failure.phase) == (kind, code, "optimizer")
    assert not hasattr(decision, "allocation")


def test_configured_null_cap_policy_still_controls_integration(tmp_path):
    policy = Policy(scope_cap_mode="block_missing")
    with run_batch(_config(tmp_path, policy=policy)) as batch:
        actual = _evaluate(batch, "case_38")
        _, expected = _standalone(batch.bind("case_38"), policy)
    assert actual.allocation == expected
    assert actual.allocation.status == "review_required" and actual.allocation.portfolio.held_cents == 14500
    assert any(issue.code == "unverified_constraint" and issue.subject[-1] == "scope-cap" for issue in actual.issues)


def test_future_membership_cannot_authorize_completed_comparison(scored, tmp_path):
    release = tmp_path / "release"
    shutil.copytree(DATASET / "campaign_briefs", release / "campaign_briefs")
    for name in EVIDENCE_FILENAMES:
        shutil.copyfile(DATASET / name, release / name)
    context = scored.bind("case_71")
    cutoff = context.binding.key.as_of
    with (DATASET / "marketing_requests.csv").open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        with (release / "marketing_requests.csv").open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, reader.fieldnames)
            writer.writeheader()
            writer.writerows(row for row in reader if row["case_id"] == "case_71")
    with closing(sqlite3.connect(release / "ab_tests.sqlite")) as connection:
        connection.execute("UPDATE ab_tests SET reported_on = ? WHERE comparison_id = ? AND delivery_id = ?",
                           ((cutoff + timedelta(days=1)).isoformat(), "ab-test_71", "delivery_1979"))
        connection.commit()
    for row in context.collect_evidence(context.binding.key).ads:
        for name in row.payload.media_path.splitlines():
            file = release / name
            file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(DATASET / name, file)
    with run_batch(_config(tmp_path, release=release)) as batch:
        outcome = _evaluate(batch, "case_71")
    assert all(row.payload.delivery_id != "delivery_1979" for row in outcome.resolved.raw.assignments)
    assert not any(record.action.tool == "expand_comparison" for record in outcome.completion.snapshot.attempts)
    assert any(issue.code == "unavailable_comparison" for issue in outcome.issues)
    assert len(outcome.arms) == 1


@pytest.mark.parametrize(("split", "count"), [("sample", 37), ("scored", 500)])
def test_complete_offline_coverage_both_splits(tmp_path, split, count):
    config = _config(tmp_path, split)
    visited = set()
    with run_batch(config) as batch:
        assert len(batch.case_ids) == count
        for case_id in batch.case_ids:
            outcome = _evaluate(batch, case_id)
            assert isinstance(outcome, CaseDecision), (case_id, outcome)
            snapshot = outcome.completion.snapshot
            raw = snapshot.evidence
            assert case_id not in visited and outcome.key == snapshot.bound.key == raw.key
            visited.add(case_id)
            assert snapshot.frozen and snapshot.failure is None
            assert 0 <= snapshot.reads_remaining <= 128 and 0 <= snapshot.optional_rounds_remaining <= 2
            assert all(check.status == "pass" for check in outcome.allocation.checks)
            assert {line.pair for line in outcome.allocation.portfolio.lines} <= set(outcome.problem.rules.pairs)
            assert (outcome.allocation.portfolio.held_cents + sum(line.spend_cents for line in outcome.allocation.portfolio.lines)
                    == Fraction(raw.request.budget_usd) * 100)
            assert all(row.owner == raw.key and row.source_key.reported_on <= raw.key.as_of
                       for row in (*raw.outcomes, *raw.reviews, *raw.limits, *raw.assignments, *raw.segments))
    assert len(visited) == count
    assert not config.output.exists() and not config.run_dir.exists()
