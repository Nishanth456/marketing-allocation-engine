"""Regression coverage for separating current booking from follow-up work."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from campaign.api import evaluate_case, run_batch
from campaign.authority import _literal_pair_cap
from campaign.contracts import Pair, Portfolio, PortfolioLine
from campaign.decision import CaseDecision
from campaign.rules import _request_role, check_portfolio
from test_publication import DATASET, _config


@pytest.mark.parametrize("split,case_id,funded,held", [
    ("sample", "case_01", (("ad_13", 11000),), 7000),
    ("sample", "case_09", (("ad_38", 6600), ("ad_38", 9800)), 3600),
    ("sample", "case_25", (("ad_113", 6500),), 10600),
    ("sample", "case_35", (("ad_76", 5000),), 2000),
    ("scored", "case_50", (("ad_01", 4700), ("ad_05", 6800)), 5100),
    ("scored", "case_138", (("ad_21", 5800), ("ad_23", 7700)), 4600),
    ("scored", "case_189", (("ad_139", 13000),), 0),
    ("scored", "case_429", (), 14000),
    ("scored", "case_639", (), 15000),
])
def test_targeted_m10_books_only_supported_routes(tmp_path, split, case_id, funded, held):
    with run_batch(_config(tmp_path, DATASET, split)) as batch:
        context = batch.bind(case_id)
        outcome = evaluate_case(context.binding.request, context=context)
    assert isinstance(outcome, CaseDecision)
    portfolio = outcome.allocation.portfolio
    assert tuple(sorted((line.pair.ad_id, line.spend_cents) for line in portfolio.lines)) == funded
    assert portfolio.held_cents == held
    assert all(check.status == "pass" for check in check_portfolio(portfolio, outcome.problem))
    if case_id == "case_09":
        alternate = Portfolio(lines=(
            PortfolioLine(pair=Pair(scope_id="scope_118", ad_id="ad_38"), spend_cents=9800),
            PortfolioLine(pair=Pair(scope_id="scope_90", ad_id="ad_40"), spend_cents=6600),
        ), held_cents=3600)
        assert any(check.constraint_id == "common-creative" and check.status == "fail"
                   for check in check_portfolio(alternate, outcome.problem))


@pytest.mark.parametrize("sentence", [
    "Choose the larger sample if both fit.",
    "Preserve the PDF, CTA and placement.",
])
def test_test_context_requires_separate_test_request(sentence):
    request = SimpleNamespace(question=f"Book the existing campaign. {sentence}",
                              success_event="sale", secondary_metric="failure_rate")
    assert _request_role(request, sentence) is None
    request.question += " Plan a follow-up A/B test."
    assert _request_role(request, sentence)[0] == "test_only"
    assert _request_role(request, sentence[:-1] + " before authorizing spend.") is None


@pytest.mark.parametrize("cap,capacity,qualifier,accepted", [
    ("50", None, ".", True),
    ("55", None, ".", False),
    ("50", 12, ".", False),
    ("50", None, " only after clearance.", False),
])
def test_pair_note_needs_exact_matching_cash_without_unparsed_conditions(cap, capacity, qualifier, accepted):
    limit = SimpleNamespace(max_spend_usd=Decimal(cap), remaining_capacity=capacity,
                            reason="The dealer can support $50 of additional spend in this window" + qualifier)
    assert _literal_pair_cap(limit) is accepted


def _solve_with_overrides(tmp_path, *, first_attempt_num=None, misroute_num=None, extra_sentence=None):
    from campaign import allocation, authority, comparisons, metrics, rules
    from campaign.contracts import BookingProblem
    from campaign.requests import extract_clauses

    with run_batch(_config(tmp_path, DATASET, "scored")) as batch:
        context = batch.bind("case_382")
        bundle = context.collect_evidence(context.binding.key)
        request = context.binding.request
        brief = context.binding.brief

    if extra_sentence:
        request = request.model_copy(update={"question": f"{request.question} {extra_sentence}"})
        bundle = bundle.model_copy(update={"request": request})
    if first_attempt_num is not None or misroute_num is not None:
        updated_reviews = []
        for record in bundle.reviews:
            payload = record.payload
            if first_attempt_num is not None and payload.report_id == "secondary-report_2522":
                payload = payload.model_copy(update={"numerator": first_attempt_num})
                record = record.model_copy(update={"payload": payload})
            elif misroute_num is not None and payload.report_id == "secondary-report_1182":
                payload = payload.model_copy(update={"numerator": misroute_num})
                record = record.model_copy(update={"payload": payload})
            updated_reviews.append(record)
        bundle = bundle.model_copy(update={"reviews": tuple(updated_reviews)})

    clauses = extract_clauses(request, brief)
    resolved = authority.resolve(bundle, clauses)
    compiled = rules.compile_terms(clauses, resolved)
    cohorts = comparisons.audit(resolved)
    measurements = metrics.calculate(resolved, compiled, cohorts)
    eligibility = rules.assess(compiled.pairs, measurements, compiled)
    problem = BookingProblem(rules=compiled, metrics=measurements, eligibility=eligibility)
    return compiled, eligibility, allocation.solve(problem)


def test_case_382_binds_restatements_and_funds_passing_stripe_route(tmp_path):
    with run_batch(_config(tmp_path, DATASET, "scored")) as batch:
        context = batch.bind("case_382")
        outcome = evaluate_case(context.binding.request, context=context)
    assert isinstance(outcome, CaseDecision)
    portfolio = outcome.allocation.portfolio
    assert tuple((line.pair.scope_id, line.pair.ad_id, line.spend_cents) for line in portfolio.lines) == (
        ("scope_525", "ad_107", 14000),
    )
    assert portfolio.held_cents == 0
    assert not any(
        check.constraint_id.startswith("review:")
        for entry in outcome.problem.eligibility
        for check in entry.checks
    )
    assert all(check.status == "pass" for check in check_portfolio(portfolio, outcome.problem))


@pytest.mark.parametrize("first_attempt_num,misroute_num,expected_fails", [
    (94, None, {"secondary"}),
    (None, 1, {"zero-misroutes"}),
    (94, 1, {"secondary", "zero-misroutes"}),
])
def test_stripe_audit_failures_still_block_spending(tmp_path, first_attempt_num, misroute_num, expected_fails):
    _, eligibility, decision = _solve_with_overrides(
        tmp_path, first_attempt_num=first_attempt_num, misroute_num=misroute_num,
    )
    assert decision.portfolio.lines == ()
    assert decision.portfolio.held_cents == 14000
    ad107 = next(entry for entry in eligibility if entry.pair.scope_id == "scope_525" and entry.pair.ad_id == "ad_107")
    assert ad107.allowed == "no"
    failed = {check.constraint_id for check in ad107.checks if check.status == "fail"}
    assert expected_fails <= failed


def test_stripe_genuine_extra_condition_still_blocks_spending(tmp_path):
    _, eligibility, decision = _solve_with_overrides(
        tmp_path, extra_sentence="Manual finance sign-off is still needed.",
    )
    assert decision.portfolio.lines == ()
    assert decision.portfolio.held_cents == 14000
    ad107 = next(entry for entry in eligibility if entry.pair.scope_id == "scope_525" and entry.pair.ad_id == "ad_107")
    assert ad107.allowed == "unknown"
    assert any(check.constraint_id.startswith("review:") and check.status == "unknown" for check in ad107.checks)
