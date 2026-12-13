"""M4 metric, cohort and constraint boundary tests."""

from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
import os
from pathlib import Path
import subprocess
import sys

import pytest

from campaign.authority import resolve
from campaign.comparisons import analyze, audit
from campaign.contracts import BookingProblem, Offer, Policy, Portfolio, PortfolioLine, QuoteLine, SourceKey
from campaign.evidence import EvidenceStore, Reader
from campaign.metrics import calculate, pool, project
from campaign.requests import build_request_index, extract_clauses
from campaign.rules import assess, check_portfolio, compile_terms, evaluate_test_triggers


DATASET = Path(__file__).resolve().parents[2] / "dataset"


@pytest.fixture(scope="module")
def release():
    with EvidenceStore(DATASET) as store:
        yield store, {split: build_request_index(DATASET, split) for split in ("scored", "sample")}


def _source(release, case_id, split="scored"):
    store, index = release
    entry = index[split].by_case_id(case_id)
    return Reader(store, entry.request.key, request=entry.request).collect(entry.request, entry.brief), entry.clauses


def _run(raw, clauses, policy=Policy()):
    resolved = resolve(raw, clauses)
    plan = audit(resolved)
    rules = compile_terms(clauses, resolved, policy=policy)
    metrics = calculate(resolved, rules, plan)
    choices = assess(rules.pairs, metrics, rules)
    return plan, BookingProblem(rules=rules, metrics=metrics, eligibility=choices)


def _case(release, case_id, *, split="scored", policy=Policy()):
    return _run(*_source(release, case_id, split), policy=policy)


def _row(problem, cohort_id):
    return next(result for result in problem.metrics.cohorts if result.cohort.cohort_id == cohort_id)


def _pair(problem, ad, scope=None):
    return next(result for result in problem.eligibility if result.pair.ad_id == ad and (
        scope is None or result.pair.scope_id == scope
    ))


def _status(checks, name):
    return [check.status for check in checks if check.constraint_id == name]


def _amount(value):
    return Fraction(value.numerator, value.denominator)


def _budget(problem):
    return int(problem.rules.request.budget_usd * 100)


def _proposed(problem, offers):
    lines = tuple(
        PortfolioLine(pair=line.pair, spend_cents=line.spend_cents, offer_id=offer.offer_id)
        for offer in offers for line in offer.lines
    )
    held = max(0, _budget(problem) - sum(line.spend_cents for line in lines))
    return Portfolio(lines=lines, held_cents=held)


def test_cpo_and_exact_ceiling_use_native_operands_and_preserve_policy_switch(release):
    _, problem = _case(release, "case_38")
    cohort = _row(problem, "delivery:delivery_814")
    assert cohort.primary.spend_cents == 100736
    assert cohort.primary.qualifying_count == 384 and cohort.primary.qualifying_status == "confirmed"
    assert _amount(cohort.primary.value) == Fraction(100736, 38400)
    assert {key.native_key for key in cohort.primary.source_keys} == {("delivery_814",), ("outcome-report_1628",)}
    secondary, = [m for m in cohort.secondary if m.name == "stock_related_cancellation_rate"]
    assert (secondary.numerator, secondary.denominator) == (82, 1025)
    assert _amount(secondary.value) == 8 and secondary.meets_limit is True
    assert _pair(problem, "ad_67", "scope_329").allowed == "yes"
    _, conservative = _case(release, "case_38", policy=Policy(scope_cap_mode="block_missing"))
    decision = _pair(conservative, "ad_67", "scope_329")
    assert decision.allowed == "unknown" and _status(decision.checks, "scope-cap") == ["unknown"]


def test_net_value_signed_contribution_incentive_and_whole_block_projection(release):
    _, problem = _case(release, "case_59")
    ad = _row(problem, "delivery:delivery_832")
    assert ad.primary.name == "net_value"
    assert _amount(ad.primary.value) == Fraction(35980, 100)
    assert ("ad-limit_737",) in {key.native_key for key in ad.primary.source_keys}
    by_offer = {offer.offer_id: offer for offer in problem.rules.offers}
    for offer_id, count, net in (("ad-limit_737", 21, 4665), ("ad-limit_739", 28, 2600)):
        offer = by_offer[offer_id]
        forecast = project(offer, problem.metrics, problem.rules.policy)
        line, = forecast.lines
        assert _amount(line.qualifying_outcomes) == count and _amount(line.net_value_cents) == net
        assert forecast.offer_id == offer_id and line.spend_cents == 13500
        checks = check_portfolio(_proposed(problem, (offer,)), problem)
        assert all(check.status == "pass" for check in checks)
    both = check_portfolio(_proposed(problem, tuple(by_offer.values())), problem)
    assert _status(both, "exclusive-offers") == ["fail"]


def test_confirmed_outcomes_objective_uses_corrected_count_and_forecast_floor(release):
    _, problem = _case(release, "case_63", policy=Policy(projection_mode="explicit_only"))
    metric = _row(problem, "delivery:delivery_837").primary
    assert metric.name == "max_confirmed_outcomes" and _amount(metric.value) == 48
    assert metric.status == "confirmed" and ("outcome-report_1682",) in {item.native_key for item in metric.source_keys}
    first, second = problem.rules.offers
    assert all(offer.indivisible and offer.capacity_included for offer in (first, second))
    assert [_amount(project(offer, problem.metrics, problem.rules.policy).lines[0].qualifying_outcomes)
            for offer in (first, second)] == [15, 9]
    correct = _proposed(problem, (first,))
    assert all(item.status == "pass" for item in check_portfolio(correct, problem))
    partial = Portfolio(lines=(correct.lines[0].model_copy(update={"spend_cents": 13099}),),
                        held_cents=correct.held_cents + 1)
    assert _status(check_portfolio(partial, problem), "whole-option") == ["fail"]


@pytest.mark.parametrize(("case", "delivery", "expected", "count", "qualifying_state"), [
    ("case_55", "delivery_828", "pass", 0, "confirmed"),
    ("case_260", "delivery_1010", "unknown", None, "pending"),
])
def test_test_trigger_distinguishes_settled_zero_and_pending(release, case, delivery, expected, count, qualifying_state):
    _, problem = _case(release, case)
    row = _row(problem, f"delivery:{delivery}").primary
    assert row.value is None and row.qualifying_status == qualifying_state and row.qualifying_count == count
    trigger, = evaluate_test_triggers(problem.metrics, problem.rules)
    assert trigger.stage == "test" and trigger.status == expected


def test_control_and_overlapping_refill_are_separated_with_render_open(release):
    plan, problem = _case(release, "case_52")
    treatment = next(arm for arm in analyze(plan, problem.metrics) if arm.arm_id == "arm_02")
    assert treatment.cohort.delivery_ids == ("delivery_622",)
    assert tuple(item.delivery_id for item in treatment.cohort.excluded) == ("delivery_623",)
    assert [item.primary.qualifying_count for item in treatment.components] == [24, 57]
    assert treatment.pooled.primary.qualifying_count == 24
    decision = _pair(problem, "ad_167", "scope_191")
    assert decision.allowed == "unknown"
    assert any(item.constraint_id.startswith("render:") and item.status == "unknown" for item in decision.checks)


def test_disjoint_roster_does_not_turn_pending_publications_into_confirmed_counts(release):
    plan, problem = _case(release, "case_58")
    treatment = next(arm for arm in analyze(plan, problem.metrics) if arm.arm_id == "arm_02")
    assert treatment.cohort.pool_primary and treatment.cohort.delivery_ids == ("delivery_698", "delivery_699")
    assert treatment.pooled.primary.status == "pending" and treatment.pooled.primary.qualifying_count is None
    assert _pair(problem, "ad_184").allowed == "unknown"


def test_disjoint_pools_use_raw_spend_and_counts_once(release):
    plan, problem = _case(release, "case_107")
    treatment = next(arm for arm in analyze(plan, problem.metrics) if arm.arm_id == "arm_02")
    assert treatment.cohort.delivery_ids == ("delivery_574", "delivery_575")
    quantities = [measurement.primary for measurement in treatment.components]
    pooled = treatment.pooled.primary
    assert pooled.spend_cents == sum(metric.spend_cents for metric in quantities)
    assert pooled.qualifying_count == sum(metric.qualifying_count for metric in quantities) == 168
    assert _amount(pooled.value) == Fraction(pooled.spend_cents, 16800)
    secondary = next(m for m in treatment.pooled.secondary if m.name == problem.rules.request.secondary_metric)
    pieces = tuple(next(m for m in item.secondary if m.name == secondary.name) for item in treatment.components)
    assert secondary.numerator == sum(m.numerator for m in pieces)
    assert secondary.denominator == sum(m.denominator for m in pieces)
    assert _amount(secondary.value) == Fraction(100 * secondary.numerator, secondary.denominator)
    with pytest.raises(ValueError, match="repeats"):
        pool((pieces[0], pieces[0]), treatment.cohort)
    with pytest.raises(ValueError, match="incompatible"):
        pool((pieces[0], pieces[1].model_copy(update={"window_days": 9})), treatment.cohort)


def test_repeated_pair_without_roster_proof_has_no_pooled_primary(release):
    raw, clauses = _source(release, "case_107")
    no_roster = raw.model_copy(update={"assignments": ()})
    plan, problem = _run(no_roster, clauses)
    row = next(result for result in problem.metrics.cohorts
               if result.cohort.kind == "pair" and result.cohort.pair.ad_id == "ad_156")
    assert set(row.cohort.delivery_ids) == {"delivery_574", "delivery_575"}
    assert not row.cohort.pool_primary and row.primary.value is None and row.primary.spend_cents is None
    assert len(plan.cohorts) == len(no_roster.deliveries) + len(problem.rules.pairs)


@pytest.mark.parametrize(("case", "known", "worst", "tolerance", "expected"), [
    ("case_642", 0, 2, 2, "yes"), ("case_643", 1, 3, 1, "no"),
])
def test_bounded_pending_audit_does_not_replace_observed_numerator(release, case, known, worst, tolerance, expected):
    _, problem = _case(release, case)
    term, = problem.rules.bounded_reviews
    assert term.known_numerator == known and term.unresolved_count == 2
    row = _row(problem, "delivery:" + term.delivery_id)
    secondary, = [metric for metric in row.secondary if metric.name == "live_mode_misrouting_rate"]
    assert secondary.numerator is None and secondary.value is None and secondary.status == "pending"
    assert secondary.meets_limit is None
    assert _amount(secondary.bounds.minimum_pct) == known
    assert _amount(secondary.bounds.maximum_pct) == worst
    assert secondary.bounds.additional_tolerance == tolerance
    assert _pair(problem, "ad_191").allowed == expected
    flags = [item for item in problem.rules.reviews if item.disposition == "bound"]
    assert any("audit handoff" in item.clause.span.text.casefold() for item in flags)


def test_first_attempt_floor_and_zero_misroute_remain_separate(release):
    _, problem = _case(release, "case_429")
    decision = next(
        item for item in problem.eligibility if item.pair.ad_id == "ad_107" and
        _status(item.checks, "eligibility") == ["pass"]
    )
    assert _status(decision.checks, "secondary") == ["fail"]
    assert _status(decision.checks, "zero-misroutes") == ["pass"]
    first = next(row for row in decision.checks if row.constraint_id == "secondary")
    assert first.operator == ">=" and _amount(first.measured) == 93 and _amount(first.bound) == 94


def test_missing_zero_denominator_and_partial_window_never_grant_clearance(release):
    raw, clauses = _source(release, "case_38")
    review_id = "secondary-report_883"
    zero_reviews = tuple(
        item.model_copy(update={"payload": item.payload.model_copy(update={"numerator": 0, "denominator": 0})})
        if item.payload.report_id == review_id else item for item in raw.reviews
    )
    _, zero = _run(raw.model_copy(update={"reviews": zero_reviews}), clauses)
    rate, = [m for m in _row(zero, "delivery:delivery_814").secondary if m.name == zero.rules.request.secondary_metric]
    assert rate.denominator == 0 and rate.meets_limit is None and rate.value is None
    assert _pair(zero, "ad_67", "scope_329").allowed == "unknown"
    missing = tuple(item for item in raw.reviews if item.payload.report_id != review_id)
    _, absent = _run(raw.model_copy(update={"reviews": missing}), clauses)
    assert _status(_pair(absent, "ad_67", "scope_329").checks, "secondary") == ["unknown"]
    outcomes = tuple(
        item.model_copy(update={"payload": item.payload.model_copy(
            update={"measurement_definition": "The final day is incomplete."},
        )}) if item.payload.report_id == "outcome-report_1628" else item for item in raw.outcomes
    )
    _, partial = _run(raw.model_copy(update={"outcomes": outcomes}), clauses)
    assert _row(partial, "delivery:delivery_814").primary.status == "partial_window"
    assert _status(_pair(partial, "ad_67", "scope_329").checks, "primary") == ["unknown"]


def test_closed_current_cap_blocks_despite_visible_future_renewal(release):
    _, problem = _case(release, "case_62")
    decision = _pair(problem, "ad_135")
    assert decision.allowed == "no" and decision.local_ceiling_cents == 0
    assert _status(decision.checks, "pair-cap") == ["fail"]
    assert _status(decision.checks, "capacity") == ["fail"]
    late = Portfolio(
        lines=(PortfolioLine(pair=decision.pair, spend_cents=1),), held_cents=_budget(problem) - 1,
        booking_on=problem.rules.request.decision_deadline + timedelta(days=1),
    )
    assert _status(check_portfolio(late, problem), "booking-date") == ["fail"]


@pytest.mark.parametrize(("case", "cap", "expected"), [("case_82", 11000, "fail"), ("case_165", 12500, "pass")])
def test_dated_shared_cap_applies_to_sum_not_individual_ad(release, case, cap, expected):
    _, problem = _case(release, case)
    selected, = problem.rules.groups
    assert selected.cap_cents == cap
    lines = (
        PortfolioLine(pair=_pair(problem, "ad_135").pair, spend_cents=6000),
        PortfolioLine(pair=_pair(problem, "ad_136").pair, spend_cents=5500),
    )
    checks = check_portfolio(Portfolio(lines=lines, held_cents=_budget(problem) - 11500), problem)
    combined, = [check for check in checks if check.constraint_id.startswith("group:")]
    assert combined.status == expected and _amount(combined.measured) == 11500


@pytest.mark.parametrize(("case", "standalone_market"), [("case_293", None), ("case_442", "fail")])
def test_pooled_only_routes_survive_local_filter_and_portfolio_requires_exact_signed_counts(release, case, standalone_market):
    _, problem = _case(release, case)
    standalone = tuple(offer for offer in problem.rules.offers if len(offer.lines) == 1)
    bundle, = [offer for offer in problem.rules.offers if len(offer.lines) == 2]
    assert len(standalone) == 2 and bundle.indivisible
    for offer in standalone:
        decision = next(item for item in problem.eligibility if item.pair == offer.lines[0].pair)
        assert decision.allowed == "yes" and _status(decision.checks, "secondary") == ["deferred"]
    checked = check_portfolio(_proposed(problem, standalone), problem)
    assert _status(checked, "projected-secondary") == ["pass"]
    scopes = {rule.scope_id: rule.market for rule in problem.rules.scopes}
    observed = {scopes[check.subject_ids[0]]: check.status for check in checked
                if check.constraint_id == "market-projection"}
    assert observed == ({"Seattle": "fail", "Boston": "pass"} if standalone_market else {})
    bundled = check_portfolio(_proposed(problem, (bundle,)), problem)
    assert _status(bundled, "projected-secondary") == ["pass"]
    assert all(result.status == "pass" for result in bundled)
    quote = project(bundle, problem.metrics, problem.rules.policy)
    assert sum(_amount(line.qualifying_outcomes) for line in quote.lines) == 17
    both = check_portfolio(_proposed(problem, (*standalone, bundle)), problem)
    assert "fail" in _status(both, "offer-conflict") and _status(both, "unique-pairs") == ["fail"]


def test_unknown_funding_instruction_retains_exact_span_and_blocks_positive_portfolio(release):
    base, _ = _source(release, "case_38")
    q = "Spend only if the replacement inventory receives mercuric clearance."
    request = base.request.model_copy(update={"question": q})
    raw = base.model_copy(update={"request": request})
    clauses = extract_clauses(request, raw.brief)
    _, problem = _run(raw, clauses)
    decision = _pair(problem, "ad_67", "scope_329")
    assert decision.allowed == "unknown"
    checks = check_portfolio(Portfolio(lines=(PortfolioLine(pair=decision.pair, spend_cents=1),),
                                       held_cents=_budget(problem) - 1), problem)
    assert any(item.status == "unknown" for item in checks)
    assert any(item.clause.span.text == q and item.disposition == "blocks_rollout" for item in problem.rules.reviews)
    assert "bound" not in {item.disposition for item in problem.rules.reviews}


def test_explicit_market_closure_is_applied_to_the_named_scope(release):
    base, _ = _source(release, "case_38")
    selected = next(record.payload for record in base.scopes if record.payload.scope_id == "scope_329")
    assert selected.region and selected.eligible
    request = base.request.model_copy(update={"question": f"{selected.region} is closed for this buy."})
    raw = base.model_copy(update={"request": request})
    _, problem = _run(raw, extract_clauses(request, raw.brief))
    decision = _pair(problem, "ad_67", "scope_329")
    assert decision.allowed == "no"
    assert any(item.constraint_id.startswith("closure:") and item.status == "fail" for item in decision.checks)


def test_projection_policy_controls_only_the_declared_divisible_yield(release):
    _, problem = _case(release, "case_38")
    pair = _pair(problem, "ad_67", "scope_329").pair
    offer = Offer(
        offer_id="fixture-divisible", lines=(QuoteLine(pair=pair, spend_cents=100),), indivisible=False,
        projection="linear_when_supported",
        sources=(SourceKey(source="fixture", native_key=("declared-linear-yield",)),),
    )
    enabled = project(offer, problem.metrics, Policy(projection_mode="linear_when_supported"))
    disabled = project(offer, problem.metrics, Policy(projection_mode="explicit_only"))
    assert _amount(enabled.lines[0].qualifying_outcomes) == Fraction(100 * 384, 100736)
    assert disabled.status == "unavailable" and disabled.lines[0].qualifying_outcomes is None


def test_positive_capacity_without_matching_unit_stays_unresolved(release):
    _, problem = _case(release, "case_01", split="sample")
    capacity = next(item for item in problem.rules.pair_limits
                    if item.source.native_key == ("ad-limit_01",))
    line = PortfolioLine(pair=capacity.pair, spend_cents=5500)
    checked = check_portfolio(Portfolio(lines=(line,), held_cents=_budget(problem) - 5500), problem)
    assert capacity.capacity == 12 and capacity.capacity_unit == "unknown"
    assert _status(checked, "capacity") == ["unknown"]
    assert _status(checked, "pair-cap") == ["pass"]


def test_signed_per_ad_request_values_bind_after_their_published_date(release):
    _, problem = _case(release, "case_36")
    terms = [item for item in problem.rules.economics if item.pair.ad_id in {"ad_09", "ad_11"}
             and item.contribution_cents is not None]
    assert {item.pair.ad_id: item.contribution_cents for item in terms} == {"ad_09": 2200, "ad_11": 2500}
    assert all(any(source.reported_on is not None and source.reported_on <= problem.rules.key.as_of
                   and source.effective_on <= problem.rules.key.as_of for source in item.sources)
               for item in terms)
    eligible = tuple(item for item in problem.eligibility if _status(item.checks, "eligibility") == ["pass"])
    assert eligible and all(
        any(check.constraint_id.startswith("fixed-option:") and check.status == "unknown" for check in item.checks)
        for item in eligible
    )


def test_m4_modules_import_offline_and_without_evidence_reads():
    code = DATASET.parent / "code"
    program = """
import sys
def block(event, args):
    if event.startswith("socket.") or event == "sqlite3.connect":
        raise AssertionError("Unexpected IO on import")
sys.addaudithook(block)
sys.path.insert(0,sys.argv[1])
import campaign.comparisons, campaign.metrics, campaign.rules
import evaluation.checks
"""
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    result = subprocess.run(
        [sys.executable, "-IB", "-c", program, str(code)], capture_output=True,
        text=True, env=env, check=False, timeout=15,
    )
    assert result.returncode == 0, result.stderr


def _synthetic_booking(objective, bounds, routes, fixed=(), *, local=("<=", Decimal(40)),
                       pooled=None, market_limit=None, single=False, policy=Policy()):
    """Turn independently described tiny inputs into the production contracts."""
    from hashlib import sha256

    from campaign.contracts import (
        Clause, ClauseSet, ClauseSource, Cohort, CohortMetrics, ConstraintResult, ExactRatio, GroupCap, MarketingRequest,
        MetricResult, MetricSet, Pair, PairLimit, RuleSet, ScopeRule, Span, UnitEconomics,
    )

    subject_pairs = sorted({route.pair for route in routes} | {edge.pair for offer in fixed for edge in offer.lines})
    scope_ids = sorted({key[0] for key in subject_pairs})
    by_pair = {key: Pair(scope_id=key[0], ad_id=key[1]) for key in subject_pairs}
    raw = "Synthetic booking fixture. " + " ".join(f"Group {i} applies." for i in range(len(bounds.group_caps)))
    op, percentage = pooled or local
    request = MarketingRequest(
        case_id="synthetic", campaign_id="campaign_fixture", question=raw,
        as_of="2026-02-20", decision_deadline="2026-02-21", budget_usd=Decimal(bounds.budget_cents).scaleb(-2),
        objective=objective, success_event="qualifies", outcome_value_usd=None, incentive_cost_usd=None,
        secondary_metric="audit_rate", secondary_operator=op, secondary_limit_pct=percentage,
    )
    request_source = SourceKey(source="request", native_key=(request.case_id,))
    scope_caps = dict(bounds.scope_caps)
    base_cash = dict(bounds.pair_caps)
    route_by_key = {item.pair: item for item in routes}
    edge_by_key = {edge.pair: edge for offer in fixed for edge in offer.lines}
    fixed_contributions = {
        edge.pair: (edge.value_cents + edge.price) // edge.outcomes
        for offer in fixed for edge in offer.lines if edge.value_cents is not None and edge.outcomes
    }
    economics, cohorts, pair_limits = [], [], []
    for key, pair in by_pair.items():
        route = route_by_key.get(key)
        edge = edge_by_key.get(key)
        local_scope = SourceKey(source="observed", native_key=(pair.scope_id, pair.ad_id))
        counts = route.review_counts if route else edge.review_counts
        spend = route.observed_cents if route else None
        actual = route.outcomes if route else None
        contribution = route.contribution_cents if route else fixed_contributions.get(
            key, 0 if edge.value_cents is not None else None,
        )
        incentive = route.incentive_cents if route else (0 if contribution is not None else None)
        economics.append(UnitEconomics(pair=pair, contribution_cents=contribution, incentive_cents=incentive,
                                       sources=(local_scope,), reason="Fixture economics."))
        metrics_value = None
        if actual is not None:
            if objective == "max_confirmed_outcomes":
                metrics_value = Fraction(actual)
            elif objective == "cost_per_outcome" and actual and spend:
                metrics_value = Fraction(spend, 100 * actual)
            elif objective == "net_value" and contribution is not None and incentive is not None:
                metrics_value = Fraction(actual * (contribution - incentive) - spend, 100)
        did = f"delivery-{pair.ad_id}"
        cohort = Cohort(cohort_id=f"pair:{pair.scope_id}:{pair.ad_id}", kind="pair", pair=pair,
                        delivery_ids=(did,), pool_primary=True, pool_secondary=True, reason="Fixture cohort.")
        primary = MetricResult(
            pair=pair, delivery_ids=(did,), name=objective,
            value=None if metrics_value is None else ExactRatio(numerator=metrics_value.numerator,
                                                               denominator=metrics_value.denominator),
            unit="count" if objective == "max_confirmed_outcomes" else "USD",
            status="pending" if actual is None else "unavailable" if metrics_value is None else "confirmed",
            qualifying_status="pending" if actual is None else "confirmed", qualifying_count=actual,
            spend_cents=spend, source_keys=(local_scope,), reason="Fixture observed primary.",
        )
        rate = None
        n, d = counts or (None, None)
        if n is not None and d:
            rate = Fraction(100 * n, d)
        cleared = None if rate is None else (rate <= percentage if op == "<=" else rate >= percentage)
        secondary = MetricResult(
            pair=pair, delivery_ids=(did,), name="audit_rate", window_days=7,
            value=None if rate is None else ExactRatio(numerator=rate.numerator, denominator=rate.denominator),
            unit="percent", status="pending" if rate is None else "confirmed",
            numerator=n, denominator=d, operator=op, limit=percentage, meets_limit=cleared,
            source_keys=(local_scope,), reason="Fixture native review.",
        )
        cohorts.append(CohortMetrics(cohort=cohort, primary=primary, secondary=(secondary,)))
        cap = base_cash.get(key)
        if route:
            cap = min(cap, route.ceiling) if cap is not None else route.ceiling
        units = route.outcome_capacity if route else edge.outcome_capacity
        pair_limits.append(PairLimit(pair=pair, cap_cents=cap, capacity=units,
                                     capacity_unit=None if units is None else "qualifying_outcome",
                                     source=(SourceKey(source="fixture_quote", native_key=(next(
                                         offer.name for offer in fixed if edge in offer.lines
                                     ),)) if edge and edge.includes_capacity else local_scope)))

    clauses, groups = [], []
    for index, (members, ceiling) in enumerate(bounds.group_caps):
        snippet = f"Group {index} applies."
        start = raw.index(snippet)
        clause = Clause(
            clause_id=f"group_{index}", kind="shared_cap", source_id=request.case_id,
            span=Span(start=start, end=start + len(snippet), text=snippet),
            level="group", force="required", disposition="parsed", member_ids=tuple(sorted(pair[1] for pair in members)),
        )
        clauses.append(clause)
        groups.append(GroupCap(clause=clause, cap_cents=ceiling, source=request_source))
    source = ClauseSource(source_id=request.case_id, source_type="request", raw_text=raw,
                          digest=sha256(raw.encode()).hexdigest())
    quotes = tuple(
        Offer(offer_id=offer.name, lines=tuple(
            QuoteLine(pair=by_pair[line.pair], spend_cents=line.price, outcomes=line.outcomes,
                      numerator=line.projected_review[0] if line.projected_review else None,
                      denominator=line.projected_review[1] if line.projected_review else None)
            for line in offer.lines
        ), indivisible=True, projection="explicit",
        sources=(SourceKey(source="fixture_quote", native_key=(offer.name,)),),
        conflicts=tuple(sorted(offer.conflicts)), exclusive_group=offer.exclusive_group,
        capacity_included=all(line.includes_capacity for line in offer.lines))
        for offer in fixed
    )
    rules = RuleSet(
        key=request.key, request=request, clauses=ClauseSet(key=request.key, sources=(source,), clauses=tuple(clauses)),
        policy=policy, scopes=tuple(
            ScopeRule(scope_id=scope, eligible=any(key[0] == scope for key in bounds.eligible),
                      cap_cents=scope_caps.get(scope), source=request_source, market=scope)
            for scope in scope_ids
        ), pairs=tuple(by_pair.values()), pair_limits=tuple(pair_limits), groups=tuple(groups),
        economics=tuple(economics), offers=quotes, bounded_reviews=(), projected_secondary=pooled is not None,
        projected_market_limit=market_limit, single_pair=single,
        reviews=(), open_checks=tuple(
            ConstraintResult(constraint_id=f"ineligible-{key[1]}", subject_ids=key, stage="local",
                             status="fail", reason="Fixture forbids this pair.", sources=(request_source,))
            for key in subject_pairs if key not in bounds.eligible
        ),
    )
    basis = MetricSet(key=request.key, cohorts=tuple(cohorts), economics=tuple(economics))
    return BookingProblem(rules=rules, metrics=basis, eligibility=assess(rules.pairs, basis, rules))


def _assert_oracle(bounds, objective, routes, offers, *, local=("<=", Decimal(40)), pooled=None,
                   market_limit=None, single=False):
    from campaign.allocation import solve
    from evaluation.checks import exhaustive_booking_oracle

    markets = tuple((frozenset((s,)), "<=", market_limit) for s in {key[0] for key in bounds.eligible}) \
        if market_limit is not None else ()
    expected = exhaustive_booking_oracle(
        bounds, objective, routes, offers, pooled_limit=pooled, market_limits=markets, single_pair=single,
        local_limit=local if pooled is None else None,
    )
    problem = _synthetic_booking(objective, bounds, routes, offers,
                                 local=local, pooled=pooled, market_limit=market_limit, single=single)
    actual = solve(problem)
    assert _amount(actual.score) == expected.best_score
    actual_lines = tuple(sorted(
        (((line.pair.scope_id, line.pair.ad_id), line.spend_cents, line.offer_id) for line in actual.portfolio.lines),
        key=lambda item: (item[0], item[2] or "", item[1]),
    ))
    assert actual_lines in expected.optimal_lines
    assert all(item.status == "pass" for item in check_portfolio(actual.portfolio, problem))
    assert sum(line.spend_cents for line in actual.portfolio.lines) + actual.portfolio.held_cents == bounds.budget_cents
    assert all(proof.sources and proof.forecast.spend_cents == proof.line.spend_cents for proof in actual.lines)
    assert (actual.status == "no_beneficial_allocation") == (expected.feasible_positive and expected.best_score == 0)
    return actual, problem


@pytest.mark.parametrize("objective", ("cost_per_outcome", "max_confirmed_outcomes", "net_value"))
def test_m6_seeded_divisible_properties(objective):
    import random
    from evaluation.checks import BookingBounds, OracleRoute

    rng = random.Random(20261212)
    a, b, c = ("s0", "a"), ("s0", "b"), ("s1", "c")
    pairs = (a, b, c)
    for i in range(32):
        budget = rng.randint(1, 7)
        live = frozenset(pair for pair in pairs if rng.randrange(5))
        regions = (("s0", rng.randint(1, budget)), ("s1", rng.randint(1, budget)))
        groups = ((frozenset((a, c)), rng.randint(0, budget)), (frozenset((b, c)), rng.randint(0, budget))) if i % 2 else ()
        bounds = BookingBounds(budget, live, scope_caps=regions, group_caps=groups)
        routes = tuple(OracleRoute(
            pair, rng.randint(0, budget), rng.randint(1, 6), rng.choice((None, 0, 1, 2, 4, 6)),
            rng.choice((0, 1, 2, 4)), rng.choice((0, 1)),
            rng.choice(((None, 5), (0, 0), (0, 4), (1, 4), (2, 4))), rng.choice((None, None, 0, 1, 3)),
        ) for pair in pairs)
        _assert_oracle(bounds, objective, routes, (), single=i % 5 == 0)


@pytest.mark.parametrize("objective", ("cost_per_outcome", "max_confirmed_outcomes", "net_value"))
def test_m6_seeded_mixed_fixed_and_divisible_properties(objective):
    import random
    from evaluation.checks import BookingBounds, OracleOffer, OracleQuoteLine, OracleRoute

    rng = random.Random(6238)
    a, b, c, d = ("s0", "a"), ("s1", "b"), ("s0", "c"), ("s2", "d")
    pairs = (a, b, c, d)
    for i in range(16):
        budget = rng.randint(3, 7)
        live = frozenset(pair for pair in pairs if rng.randrange(5))
        bounds = BookingBounds(budget, live, scope_caps=(("s0", rng.randint(1, budget)),),
                               group_caps=((frozenset((b, c)), rng.randint(1, budget)),))
        routes = tuple(OracleRoute(
            pair, budget, rng.randint(1, 4), rng.choice((None, 0, 3, 5)),
            contribution_cents=3, incentive_cents=1, review_counts=(1, 5),
        ) for pair in (a, b))
        fixed = []
        for name, pair in (("first", c), ("second", d), ("alternate", c)):
            price, outcomes = rng.randint(1, 5), rng.randint(0, 7)
            fixed.append(OracleOffer(name, (
                OracleQuoteLine(pair, price, outcomes, outcomes * 2 - price, review_counts=(1, 5)),
            ), exclusive_group="single" if i % 3 == 0 else None))
        _assert_oracle(bounds, objective, routes, tuple(fixed))


@pytest.mark.parametrize("objective", ("cost_per_outcome", "max_confirmed_outcomes", "net_value"))
def test_m6_seeded_pooled_secondary_and_explicit_signed_counts(objective):
    import random
    from evaluation.checks import BookingBounds, OracleOffer, OracleQuoteLine

    rng = random.Random(449)
    pairs = (("s0", "a"), ("s1", "b"), ("s2", "c"))
    for i in range(12):
        budget = rng.randint(2, 7)
        bounds = BookingBounds(budget, frozenset(pairs), group_caps=((frozenset(pairs[:2]), budget - 1),))
        offers = []
        for j, pair in enumerate(pairs):
            price, outcomes, numerator = rng.randint(1, 4), rng.randint(0, 8), rng.randint(0, 5)
            offers.append(OracleOffer(f"o{j}", (OracleQuoteLine(
                pair, price, outcomes, 2 * outcomes - price, projected_review=(numerator, 5),
            ),)))
        _assert_oracle(bounds, objective, (), tuple(offers), pooled=("<=", Decimal(45)),
                       market_limit=Decimal(60) if i % 2 == 0 else None)


def test_m6_crossing_caps_exact_counterexample_and_exhaustion():
    from campaign.allocation import AllocationSearchIncomplete, solve
    from evaluation.checks import BookingBounds, OracleRoute

    a, b, c = ("s0", "a"), ("s1", "b"), ("s2", "c")
    bounds = BookingBounds(2, frozenset((a, b, c)), group_caps=((frozenset((a, b)), 1), (frozenset((a, c)), 1)))
    routes = tuple(OracleRoute(pair, 1, 1, gain, review_counts=(0, 1)) for pair, gain in zip((a, b, c), (4, 3, 3)))
    decision, case = _assert_oracle(bounds, "max_confirmed_outcomes", routes, ())
    assert {entry.pair.ad_id for entry in decision.portfolio.lines} == {"b", "c"}
    assert decision.search.bounded_nodes > 0 and decision.search.greedy_branches == 0
    with pytest.raises(AllocationSearchIncomplete, match="prove optimality"):
        solve(case, node_limit=1)


def test_m6_no_benefit_infeasibility_and_ambiguity_are_distinct():
    from campaign.allocation import solve
    from evaluation.checks import BookingBounds, OracleRoute

    pair = ("s0", "a")
    bounds = BookingBounds(4, frozenset((pair,)))
    zero = OracleRoute(pair, 4, 3, 0, contribution_cents=0, incentive_cents=0, review_counts=(0, 3))
    for objective in ("cost_per_outcome", "max_confirmed_outcomes", "net_value"):
        decision, _ = _assert_oracle(bounds, objective, (zero,), ())
        assert decision.status == "no_beneficial_allocation" and decision.portfolio.held_cents == 4
    absent = BookingBounds(4, frozenset())
    decision, _ = _assert_oracle(absent, "max_confirmed_outcomes", (zero,), ())
    assert decision.status == "infeasible"
    pending = OracleRoute(pair, 4, 3, None, review_counts=(0, 3))
    decision, _ = _assert_oracle(bounds, "max_confirmed_outcomes", (pending,), ())
    assert decision.status == "review_required"
    explicit_only = _synthetic_booking("max_confirmed_outcomes", bounds, (
        OracleRoute(pair, 4, 1, 2, review_counts=(0, 1)),
    ), policy=Policy(projection_mode="explicit_only"))
    assert solve(explicit_only).status == "review_required"


def test_m6_known_capacity_and_specific_capacity_inclusive_quote():
    from evaluation.checks import BookingBounds, OracleOffer, OracleQuoteLine, OracleRoute

    pair = ("s0", "a")
    bounds = BookingBounds(10, frozenset((pair,)))
    route = OracleRoute(pair, 10, 2, 3, review_counts=(0, 3), outcome_capacity=4)
    decision, _ = _assert_oracle(bounds, "max_confirmed_outcomes", (route,), ())
    assert decision.portfolio.lines[0].spend_cents == 2
    for signed in (False, True):
        fixed = OracleOffer("whole", (OracleQuoteLine(
            pair, 5, 8, review_counts=(0, 3), outcome_capacity=4, includes_capacity=signed,
        ),))
        decision, _ = _assert_oracle(bounds, "max_confirmed_outcomes", (), (fixed,))
        assert decision.status == ("allocated" if signed else "infeasible")
        if signed:
            assert _status(decision.checks, "capacity") == ["pass"]


def test_m6_divisible_quote_respects_price_caps_and_exclusive_options():
    from campaign.allocation import solve
    from evaluation.checks import BookingBounds, OracleRoute

    a, b = ("s0", "a"), ("s1", "b")
    bounds = BookingBounds(10, frozenset((a, b)))
    problem = _synthetic_booking("max_confirmed_outcomes", bounds, (
        OracleRoute(a, 10, 1, 5, review_counts=(0, 3)),
        OracleRoute(b, 10, 1, 4, review_counts=(0, 3)),
    ))
    by_ad = {pair.ad_id: pair for pair in problem.rules.pairs}
    quotes = tuple(Offer(
        offer_id=f"quote-{ad}", lines=(QuoteLine(pair=by_ad[ad], spend_cents=amount),),
        indivisible=False, projection="linear_when_supported",
        sources=(SourceKey(source="quote", native_key=(f"quote-{ad}",)),),
        exclusive_group="choose-one",
    ) for ad, amount in (("a", 3), ("b", 7)))
    updated = problem.model_copy(update={"rules": problem.rules.model_copy(update={"offers": quotes})})
    result = solve(updated)
    assert _amount(result.score) == 28
    line, = result.portfolio.lines
    assert (line.offer_id, line.spend_cents) == ("quote-b", 7)
    assert result.search.bounded_nodes > 0


def test_m6_single_pair_cost_objective_avoids_token_cent():
    from evaluation.checks import BookingBounds, OracleRoute

    a, b = ("s0", "a"), ("s1", "b")
    budget = BookingBounds(8, frozenset((a, b)))
    first = OracleRoute(a, 3, 1, 2, review_counts=(0, 1))
    second = OracleRoute(b, 8, 1, 1, review_counts=(0, 1))
    picked, _ = _assert_oracle(budget, "cost_per_outcome", (first, second), (), single=True)
    assert picked.score_unit == "outcomes_per_cent"
    assert [(line.pair.ad_id, line.spend_cents) for line in picked.portfolio.lines] == [("a", 3)]
    assert picked.portfolio.held_cents == 5


def test_m6_divisible_spend_cannot_substitute_for_required_signed_net_proof():
    from campaign.allocation import solve
    from evaluation.checks import BookingBounds, OracleRoute

    pair = ("s0", "a")
    budget = BookingBounds(1_000_000, frozenset((pair,)))
    route = OracleRoute(pair, budget.budget_cents, 1, 2, contribution_cents=3, incentive_cents=0,
                        review_counts=(0, 1))
    problem = _synthetic_booking("net_value", budget, (route,))
    problem = problem.model_copy(update={"rules": problem.rules.model_copy(update={"require_positive_net": True})})
    result = solve(problem, node_limit=1)
    assert result.status == "review_required" and result.portfolio.held_cents == budget.budget_cents
    assert result.search.bounded_nodes == 0
    assert any(_status(option.checks, "positive-net") == ["unknown"] for option in result.alternatives)


@pytest.mark.parametrize(("case", "funded", "hold"), [
    ("case_38", {"ad_67": 14500}, 0),
    ("case_59", {"ad_101": 13500}, 0),
    ("case_63", {"ad_28": 13100}, 1400),
    ("case_82", {"ad_135": 7200, "ad_136": 3800}, 1500),
    ("case_165", {"ad_135": 7200, "ad_136": 5300}, 0),
    ("case_293", {"ad_13": 6000, "ad_12": 6000}, 0),
    ("case_442", {"ad_13": 4200, "ad_12": 5800}, 2000),
    ("case_429", {}, 14000),
    ("case_55", {"ad_47": 6000}, 6000),
    ("case_260", {"ad_47": 6000}, 6000),
    ("case_642", {"ad_191": 14000}, 0),
    ("case_643", {"ad_107": 14000}, 0),
])
def test_m6_documented_release_cases(release, case, funded, hold):
    from campaign.allocation import solve

    _, problem = _case(release, case)
    decision = solve(problem)
    assert {line.pair.ad_id: line.spend_cents for line in decision.portfolio.lines} == funded
    assert decision.portfolio.held_cents == hold and all(check.status == "pass" for check in decision.checks)
    assert sum(line.spend_cents for line in decision.portfolio.lines) + hold == _budget(problem)
    if case == "case_59":
        assert _amount(decision.score) == 4665
    if case == "case_63":
        assert _amount(decision.score) == 15
    if case == "case_442":
        assert _amount(decision.score) == 17
        assert any(item.status == "rejected" and "fail" in _status(item.checks, "market-projection")
                   for item in decision.alternatives)


def test_m6_null_policy_and_unresolved_creative_do_not_grant_spend(release):
    from campaign.allocation import solve
    from campaign.creative import CreativeInspector, check_render
    from campaign.contracts import InspectAssetArgs, PlayedSegmentsArgs
    from campaign.rules import creative_requirements

    _, denied = _case(release, "case_38", policy=Policy(scope_cap_mode="block_missing"))
    assert solve(denied).status == "review_required"
    store, indexes = release
    entry = indexes["scored"].by_case_id("case_71")
    reader = Reader(store, entry.request.key, request=entry.request)
    reader.played_segments(PlayedSegmentsArgs(delivery_id="delivery_1978"))
    raw = reader.collect(entry.request, entry.brief)
    resolved = resolve(raw, entry.clauses)
    unproved_rules = compile_terms(entry.clauses, resolved)
    original = calculate(resolved, unproved_rules, audit(resolved))
    assert not solve(BookingProblem(rules=unproved_rules, metrics=original, eligibility=())).portfolio.lines
    term = next(item for item in creative_requirements(entry.clauses, resolved) if item.pair.ad_id == "ad_200")
    proof = CreativeInspector(DATASET).inspect_asset(
        InspectAssetArgs(ad_id="ad_200", delivery_id="delivery_1978", cue="training_story"), raw,
    )
    render_checks = check_render(proof, (term,))
    assert tuple(check.status for check in render_checks) == ("pass",)
    rules = compile_terms(entry.clauses, resolved, render_checks)
    final = calculate(resolved, rules, audit(resolved))
    approved = solve(BookingProblem(rules=rules, metrics=final, eligibility=()))
    assert approved.status == "review_required" and not approved.portfolio.lines
    assert any("ad_200" in item and "primary" in item for item in approved.exclusions)
    assert any("ad_201" in item and "creative proof" in item for item in approved.exclusions)


def test_m6_repeat_input_order_and_offline_import():
    from campaign.allocation import solve
    from evaluation.checks import BookingBounds, OracleRoute

    a, b = ("s0", "a"), ("s0", "b")
    bounds = BookingBounds(5, frozenset((a, b)))
    routes = (OracleRoute(a, 5, 1, 2, review_counts=(0, 1)), OracleRoute(b, 5, 1, 2, review_counts=(0, 1)))
    first = solve(_synthetic_booking("max_confirmed_outcomes", bounds, routes))
    second = solve(_synthetic_booking("max_confirmed_outcomes", bounds, tuple(reversed(routes))))
    assert first.portfolio == second.portfolio and first.score == second.score
    assert first.portfolio.lines[0].pair.ad_id == "a"
    program = """
import sys
def deny(event,args):
    if event.startswith("socket.") or event == "sqlite3.connect":
        raise AssertionError("IO during import")
sys.addaudithook(deny)
sys.path.insert(0,sys.argv[1])
import campaign.allocation, evaluation.checks
"""
    env = {name: os.environ[name] for name in ("SystemRoot", "WINDIR", "TEMP", "TMP") if name in os.environ}
    proc = subprocess.run(
        [sys.executable, "-IB", "-c", program, str(DATASET.parent / "code")],
        capture_output=True, text=True, check=False, env=env, timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
