"""Build evidence-linked explanations of the immutable Gate C decision."""

from dataclasses import dataclass
from fractions import Fraction
import re
from typing import Literal

from .contracts import (
    AllocationAlternative, AllocationDecision, AllocationLineEvidence, ArmResult, AssetInspection, Assignment,
    CaseFailure, CaseKey, Cents, CohortMetrics, ConstraintResult, Contract, Delivery, ID, Objective, Operator,
    Pair, Pct, ReferenceResult, Scope, SourceKey, Span, Text, TreatmentAudit,
)
from .decision import CaseDecision, DecisionFailure, DecisionOutcome, IssueCode, _verify_snapshot
from .experiments import ProposedTest, TestProgram, proposed_tests
from .tools import source_keys


class Citation(Contract):
    source: SourceKey
    event_ids: tuple[ID, ...]
    span: Span | None = None


class DecisionBasis(Contract):
    objective: Objective
    primary_metric: Text
    success_event: ID
    brief_qualifying_definition: Text
    request_definitions: tuple[Span, ...]
    secondary_metric: ID
    secondary_operator: Operator
    secondary_limit_pct: Pct
    citations: tuple[Citation, ...]


class AllocationExplanation(Contract):
    proof: AllocationLineEvidence
    placement: Scope
    measurement: CohortMetrics | None
    checks: tuple[ConstraintResult, ...]
    reason: Text
    citations: tuple[Citation, ...]


class ReopeningCondition(Contract):
    check: ConstraintResult
    requirement: Text
    citations: tuple[Citation, ...]


class HoldExplanation(Contract):
    held_cents: Cents
    decision_status: Literal["allocated", "infeasible", "no_beneficial_allocation", "review_required"]
    reason: Text
    exclusions: tuple[Text, ...]
    limiting_checks: tuple[ConstraintResult, ...]
    alternatives: tuple[AllocationAlternative, ...]
    reopening_conditions: tuple[ReopeningCondition, ...]
    citations: tuple[Citation, ...]


class ArmContext(Contract):
    delivery: Delivery
    placement: Scope
    citations: tuple[Citation, ...]


class ArmExplanation(Contract):
    result: ArmResult
    assignments: tuple[Assignment, ...]
    deliveries: tuple[ArmContext, ...]
    measured_summary: Text
    citations: tuple[Citation, ...]


class ComparisonExplanation(Contract):
    comparison_id: ID | None
    status: Literal["observed", "incomplete", "confounded", "conflicting", "unverified", "unavailable"]
    scope_of_claim: Literal["recorded_arms_only", "no_usable_readout"]
    arms: tuple[ArmExplanation, ...]
    treatment: TreatmentAudit | None = None
    matching_booked_pairs: tuple[Pair, ...] = ()
    supports: Text
    limitations: tuple[Text, ...]
    citations: tuple[Citation, ...]


class CreativeExplanation(Contract):
    inspection: AssetInspection
    render_checks: tuple[ConstraintResult, ...]
    finding: Text
    limitations: tuple[Text, ...]
    citations: tuple[Citation, ...]


class ReferenceExplanation(Contract):
    selector: Text
    described_ad_id: ID | None
    candidate_deliveries: tuple[ID, ...]
    benchmark: Literal["ambiguous", "unverified", "unavailable"]
    limitation: Text
    catalog_copy: Text | None = None
    proposed_change: Text | None = None
    citations: tuple[Citation, ...]


class GapExplanation(Contract):
    code: IssueCode
    subject: tuple[ID, ...]
    blocks_rollout: bool
    detail: Text
    citations: tuple[Citation, ...]


class TestExplanation(Contract):
    __test__ = False

    proposal: ProposedTest
    citations: tuple[Citation, ...]


@dataclass(frozen=True, slots=True)
class CaseRecommendation:
    key: CaseKey
    decision: AllocationDecision
    basis: DecisionBasis
    allocations: tuple[AllocationExplanation, ...]
    hold: HoldExplanation
    comparisons: tuple[ComparisonExplanation, ...]
    creative: tuple[CreativeExplanation, ...]
    references: tuple[ReferenceExplanation, ...]
    gaps: tuple[GapExplanation, ...]
    test_program: TestProgram
    tests: tuple[TestExplanation, ...]
    trigger_citations: tuple[Citation, ...]


@dataclass(frozen=True, slots=True)
class RecommendationFailure:
    failure: CaseFailure


RecommendationOutcome = CaseRecommendation | RecommendationFailure | DecisionFailure


class _Provenance:
    def __init__(self, case: CaseDecision):
        snapshot = case.completion.snapshot
        self.key = snapshot.bound.key
        self.request = SourceKey(source="request", native_key=(self.key.case_id,))
        self.brief = SourceKey(source="brief", native_key=(self.key.campaign_id,))
        self._events: dict[SourceKey, list[str]] = {}
        self._spans: dict[SourceKey, Span] = {}
        for event in snapshot.events:
            if event.event_type != "read_result" or event.disposition not in {"found", "empty", "ambiguous"}:
                continue
            for key in event.source_keys:
                if key.reported_on is not None and key.reported_on > self.key.as_of:
                    raise ValueError("a future publication appeared in a frozen evidence event")
                self._events.setdefault(key, []).append(event.event_id)
        for clause in snapshot.bound.clauses.clauses:
            if clause.reported_on is not None and clause.reported_on > self.key.as_of:
                continue
            is_request = clause.source_id == self.key.case_id
            owner = self.request if is_request else self.brief
            for namespace in ("clause", "request" if is_request else "document"):
                label = SourceKey(source=namespace, native_key=(clause.source_id, clause.clause_id),
                                  reported_on=clause.reported_on, effective_on=clause.effective_on)
                self._events[label] = self._events[owner]
                self._spans[label] = clause.span

    def cite(self, keys=(), *, request_context=False) -> tuple[Citation, ...]:
        sources = source_keys((*keys, *((self.request,) if request_context else ())))
        if not sources or any(key not in self._events for key in sources):
            raise ValueError("a recommendation source is outside the admitted frozen evidence")
        return tuple(Citation(source=key, event_ids=tuple(self._events[key]),
                              span=self._spans.get(key)) for key in sources)


def _checks_sources(checks):
    return tuple(source for check in checks for source in check.sources)


def _cohort_sources(metrics):
    return (*metrics.cohort.sources, *metrics.primary.source_keys,
            *(source for result in metrics.secondary for source in result.source_keys))


def _validate_case(case: CaseDecision) -> None:
    _verify_snapshot(case.completion)
    raw = case.completion.snapshot.evidence
    allocation = case.allocation
    treatment_ids = tuple(item.comparison_id for item in case.treatments)
    if (case.resolved.raw != raw or case.key != raw.key or case.problem.rules.key != raw.key
            or case.problem.rules.clauses != case.completion.snapshot.bound.clauses
            or case.problem.rules.request != raw.request or case.problem.metrics.key != raw.key
            or case.cohorts.key != raw.key or allocation.objective != raw.request.objective
            or tuple(item.line for item in allocation.lines) != allocation.portfolio.lines
            or any(line.line.pair not in case.problem.rules.pairs or line.forecast.pair != line.line.pair
                   or line.forecast.spend_cents != line.line.spend_cents for line in allocation.lines)
            or allocation.portfolio.held_cents + sum(item.spend_cents for item in allocation.portfolio.lines)
            != Fraction(raw.request.budget_usd) * 100
            or (allocation.status == "allocated") != bool(allocation.lines)
            or treatment_ids != case.completion.treatment_comparison_ids
            or any(set(item.delivery_ids) != {row.payload.delivery_id for row in raw.assignments
                                              if row.payload.comparison_id == item.comparison_id}
                   for item in case.treatments)
            or not allocation.checks or any(item.status != "pass" for item in allocation.checks)):
        raise ValueError("the frozen case and Gate C decision do not reconcile")


def _allocation_explanations(case, provenance):
    raw = case.resolved.raw
    scopes = {row.payload.scope_id: row for row in raw.scopes}
    ads = {row.payload.ad_id: row for row in raw.ads}
    basis = {row.cohort.pair: row for row in case.problem.metrics.cohorts if row.cohort.kind == "pair"}
    explanations = []
    for item in case.allocation.lines:
        line = item.line
        pair = line.pair
        scope, catalog = scopes[pair.scope_id], ads[pair.ad_id]
        measurement = basis.get(pair)
        checks = tuple(dict.fromkeys((*item.local_checks, *(
            check for check in case.allocation.checks if set(check.subject_ids) & {pair.ad_id, pair.scope_id}
        ))))
        sources = (scope.source_key, catalog.source_key, *item.sources, *item.forecast.sources, *_checks_sources(checks),
                   *(_cohort_sources(measurement) if measurement is not None else ()))
        reason = (f"Selected the verified booking {line.offer_id} for the {case.allocation.objective} objective."
                  if line.offer_id else f"Selected the supported divisible amount for the {case.allocation.objective} objective.")
        if item.forecast.qualifying_outcomes is not None:
            value = item.forecast.qualifying_outcomes
            exact = str(Fraction(value.numerator, value.denominator))
            reason += f" The verified projection is {exact} qualifying outcomes using {item.projection}."
        explanations.append(AllocationExplanation(
            proof=item, placement=scope.payload, measurement=measurement, checks=checks,
            reason=reason, citations=provenance.cite(sources, request_context=True),
        ))
    return tuple(explanations)


def _hold_explanation(case, provenance):
    allocation = case.allocation
    held = allocation.portfolio.held_cents
    booked = {line.pair for line in allocation.portfolio.lines}
    open_checks = tuple(dict.fromkeys((
        *(check for entry in case.problem.eligibility if entry.pair not in booked for check in entry.checks
          if check.status in {"unknown", "fail"}),
        *(check for item in allocation.alternatives if item.status == "rejected" for check in item.checks
          if check.status in {"unknown", "fail"}),
    ))) if held else ()
    tight = tuple(check for check in allocation.checks if held and check.bound is not None
                  and check.measured == check.bound and check.unit == "cents")
    reopen = tuple(ReopeningCondition(
        check=check,
        requirement=(f"Verify that {check.constraint_id} can pass under current authority before reconsidering this option."
                     if check.status != "pass" else
                     f"Verify a revised {check.constraint_id} with additional room before increasing this spend."),
        citations=provenance.cite(check.sources, request_context=True),
    ) for check in (*open_checks, *tight))
    all_checks = (*allocation.checks, *open_checks, *(check for item in allocation.alternatives for check in item.checks))
    sources = (*_checks_sources(all_checks), *(key for line in allocation.lines for key in line.sources))
    return HoldExplanation(
        held_cents=held, decision_status=allocation.status, reason=allocation.reason, exclusions=allocation.exclusions,
        limiting_checks=(*tight, *open_checks), alternatives=allocation.alternatives,
        reopening_conditions=reopen, citations=provenance.cite(sources, request_context=True),
    )


def _arm_explanations(case, provenance, identifier, results):
    raw = case.resolved.raw
    deliveries = {row.payload.delivery_id: row for row in raw.deliveries}
    scopes = {row.payload.scope_id: row for row in raw.scopes}
    measured = {row.cohort.cohort_id: row for row in case.problem.metrics.cohorts}
    explanations = []
    for result in results:
        rows = tuple(row for row in raw.assignments if row.payload.comparison_id == identifier
                     and row.payload.arm_id == result.arm_id)
        cohort = result.cohort
        visited = (*cohort.delivery_ids, *(item.delivery_id for item in cohort.excluded))
        if (set(visited) != {row.payload.delivery_id for row in rows} or result.comparison_id != cohort.comparison_id
                or result.arm_id != cohort.arm_id or tuple(row.cohort.cohort_id for row in result.components)
                != tuple(f"delivery:{delivery}" for delivery in visited)
                or (result.pooled is not None) != (cohort.pool_primary or cohort.pool_secondary)
                or any(measured.get(item.cohort.cohort_id) != item
                       for item in (*result.components, *((result.pooled,) if result.pooled is not None else ())))):
            raise ValueError("the arm would change frozen assignment or metric facts")
        contexts = []
        context_keys = []
        for identifier_in_arm in visited:
            row = deliveries[identifier_in_arm]
            scope = scopes[row.payload.scope_id]
            keys = (row.source_key, scope.source_key)
            context_keys.extend(keys)
            contexts.append(ArmContext(delivery=row.payload, placement=scope.payload, citations=provenance.cite(keys)))
        metrics = (*result.components, *((result.pooled,) if result.pooled is not None else ()))
        keys = (*(row.source_key for row in rows), *context_keys,
                *(key for row in metrics for key in _cohort_sources(row)))
        summary = "No compatible pooled arm result. Use the individual delivery measurements."
        if result.pooled is not None:
            primary = result.pooled.primary
            count = primary.qualifying_count
            confirmed = f"{count} qualifying outcomes" if count is not None else "no settled qualifying count"
            summary = f"{confirmed} ({primary.qualifying_status or primary.status})"
            if primary.spend_cents is not None:
                summary += f" on {primary.spend_cents} cents of recorded spend"
            secondary = next((metric for metric in result.pooled.secondary
                              if metric.name == raw.request.secondary_metric), None)
            if secondary is not None:
                observed = (f"{secondary.numerator}/{secondary.denominator}"
                            if secondary.numerator is not None and secondary.denominator is not None
                            else "no settled rate numerator and denominator")
                summary += f". {secondary.name} is {observed} ({secondary.status})"
            summary += "."
        explanations.append(ArmExplanation(
            result=result, assignments=tuple(row.payload for row in rows), deliveries=tuple(contexts),
            measured_summary=summary,
            citations=provenance.cite(keys, request_context=True),
        ))
    return tuple(explanations)


def _comparisons(case, provenance):
    raw = case.resolved.raw
    results = []
    ids = tuple(dict.fromkeys((*case.completion.comparison_ids, *(row.comparison_id for row in case.arms))))
    booked = {line.pair for line in case.allocation.portfolio.lines}
    for identifier in ids:
        arms = _arm_explanations(case, provenance, identifier, tuple(row for row in case.arms
                                                                   if row.comparison_id == identifier))
        if {arm.result.arm_id for arm in arms} != {
            row.payload.arm_id for row in raw.assignments if row.payload.comparison_id == identifier
        }:
            raise ValueError("a comparison would omit a recorded arm")
        treatment = next((item for item in case.treatments if item.comparison_id == identifier), None)
        deliveries = {row.delivery.delivery_id for arm in arms for row in arm.deliveries}
        conflict = tuple(fact for fact in case.resolved.facts if fact.status == "unresolved"
                         and set(fact.series[1:]) & deliveries)
        limits = [
            "These results describe the recorded audiences, creatives and delivery windows. "
            "The comparison does not establish causation or predict results in a different context."
        ]
        missing_arms = len(arms) < 2
        incomplete = missing_arms or any(arm.result.pooled is None for arm in arms)
        unsettled = any(
            (arm.result.pooled.primary.qualifying_status != "confirmed"
             or any(row.status != "confirmed" for row in arm.result.pooled.secondary
                    if row.name == raw.request.secondary_metric))
            for arm in arms if arm.result.pooled is not None
        )
        if missing_arms:
            limits.append("The admitted evidence lacks a second completed arm.")
        if incomplete and not missing_arms:
            limits.append("Some arm results could not be pooled. Component results remain separate.")
        if unsettled:
            limits.append("At least one arm has pending or unavailable evidence for the requested measurements.")
        if conflict:
            limits.append("Competing evidence affects the recorded comparison. Contested measurements remain unresolved.")
        if treatment is not None:
            limits.append(treatment.reason)
            if treatment.status == "package":
                limits.append("The recorded controls do not establish a single-change comparison.")
        status = ("unavailable" if not arms else "conflicting" if conflict else "incomplete" if incomplete or unsettled
                  else "confounded" if treatment is not None and treatment.status == "package"
                  else "unverified" if treatment is None or treatment.status == "unverified" else "observed")
        scope_only = "no_usable_readout" if missing_arms or not any(item.result.pooled for item in arms) else "recorded_arms_only"
        overlap = {Pair(scope_id=row.delivery.scope_id, ad_id=row.delivery.ad_id)
                   for arm in arms for row in arm.deliveries} & booked
        sources = (*(citation.source for arm in arms for citation in arm.citations),
                   *(treatment.sources if treatment else ()),
                   *(item.source for fact in conflict for item in fact.excluded))
        supported = ("Individual recorded measurements only." if scope_only == "no_usable_readout" else
                     "Use the available recorded measurements descriptively and retain the stated gaps."
                     if conflict or incomplete or unsettled else
                     "A descriptive comparison of the delivered packages and their measured outcomes.")
        results.append(ComparisonExplanation(
            comparison_id=identifier, status=status, scope_of_claim=scope_only, arms=arms, treatment=treatment,
            matching_booked_pairs=tuple(sorted(overlap, key=lambda pair: (pair.scope_id, pair.ad_id))),
            supports=supported,
            limitations=tuple(limits), citations=provenance.cite(sources, request_context=True),
        ))
    seen = set(ids)
    for obligation in case.completion.obligations:
        if obligation.kind != "comparison" or obligation.status != "unavailable":
            continue
        identifier = obligation.obligation_id.removeprefix("comparison:")
        if identifier == "absent" and not re.search(
            r"\b(?:completed|finished|historical|recorded|prior) (?:comparison|arms|trial|A/B|test)\b",
            raw.request.question, re.I,
        ):
            continue
        if identifier not in seen:
            results.append(ComparisonExplanation(
                comparison_id=None if identifier == "absent" else identifier, status="unavailable",
                scope_of_claim="no_usable_readout", arms=(), supports="No completed comparison was established.",
                limitations=(obligation.reason,), citations=provenance.cite(obligation.sources, request_context=True),
            ))
            seen.add(identifier)
    return tuple(results)


def _creative(case, provenance):
    results = []
    for record in case.completion.snapshot.attempts:
        item = record.result.payload
        if record.issue is not None or not isinstance(item, AssetInspection):
            continue
        checks = tuple(check for check in case.render_checks if check.subject_ids == (item.scope_id, item.ad_id) and (
            item.view == "served" and item.video is not None
            or item.view == "proposed" and check.constraint_id in record.action.obligation_ids
        ))
        limits = []
        if item.view == "proposed":
            limits.append("This is the scoped prospective render. Historical delivery is recorded separately.")
        if item.video is not None:
            limits.append("Observations cover the inspected frames in the listed original-file intervals.")
            if not item.video.reported_intervals_ms:
                limits.append("No verified played window is available for this video.")
            if item.video.stream_end_gap:
                limits.append("The recorded interval extends beyond the video stream's end.")
        limits.extend(need.reason for need in item.needs)
        limits.extend(obs.uncertainty for obs in item.observations if obs.uncertainty is not None)
        finding = ("Preserve the verified requirements of this placement's approved render."
                   if checks and all(check.status == "pass" for check in checks) else
                   "Use the cited inspection and recorded limits to assess this creative package.")
        results.append(CreativeExplanation(
            inspection=item, render_checks=checks, finding=finding, limitations=tuple(dict.fromkeys(limits)),
            citations=provenance.cite((*record.result.source_keys, *_checks_sources(checks)), request_context=True),
        ))
    return tuple(results)


def _references(case, provenance):
    raw = case.resolved.raw
    questions_want_idea = re.search(r"\b(?:borrow that angle|peer creative)\b", raw.request.question, re.I)
    results = []
    for item in case.completion.reference_findings:
        matches = tuple(match for record in case.completion.snapshot.attempts
                        if record.issue is None and isinstance(record.result.payload, ReferenceResult)
                        for match in record.result.payload.matches
                        if match.delivery.payload.delivery_id in item.delivery_ids)
        candidate = item.described_ad_id or (item.ad_ids[0] if len(item.ad_ids) == 1 else None)
        ad = next((match.ad for match in matches if match.ad.payload.ad_id == candidate), None)
        options = tuple(report for match in matches for report in match.outcomes
                        if report.payload.stage == "outcome")
        limitation = "No numerical benchmark is established for the client."
        sources = item.sources
        if options and all(report.payload.event != raw.request.success_event for report in options):
            limitation = f"The visible peer outcomes measure a different event from {raw.request.success_event}. {limitation}"
            sources += tuple(report.source_key for report in options)
        copy = ad.payload.ad_copy if questions_want_idea and ad is not None else None
        idea = None
        if copy:
            idea = ("Test greater prominence for a verified client delivery message, keeping the existing offer and CTA fixed."
                    if item.described_ad_id is not None and "free delivery" in copy.casefold() else
                    "Test presenting one approved client benefit earlier in the creative while keeping the client offer "
                    "and CTA fixed.")
            sources += (ad.source_key,)
        results.append(ReferenceExplanation(
            selector=item.selector, described_ad_id=item.described_ad_id, candidate_deliveries=item.delivery_ids,
            benchmark="ambiguous" if item.ambiguous else "unverified" if item.delivery_ids else "unavailable",
            limitation=limitation, catalog_copy=copy, proposed_change=idea,
            citations=provenance.cite(sources, request_context=True),
        ))
    return tuple(results)


def _gaps(case, provenance):
    blocked = {(entry.pair.scope_id, entry.pair.ad_id): entry.allowed != "yes" for entry in case.problem.eligibility}
    deliveries = {row.payload.delivery_id: (row.payload.scope_id, row.payload.ad_id)
                  for row in case.resolved.raw.deliveries}
    result = []
    for item in case.issues:
        impact = False
        if item.code in {"insufficient_evidence", "unverified_constraint", "ineligible_option"}:
            impact = blocked.get(item.subject[:2], False)
        elif item.code in {"conflicting_authority", "unresolved_authority"}:
            if item.subject[:1] == ("limit",):
                impact = blocked.get(item.subject[1:3], False)
            if item.subject[:1] in {("outcome",), ("secondary",)} and len(item.subject) > 1:
                impact = blocked.get(deliveries.get(item.subject[1]), False)
        result.append(GapExplanation(
            code=item.code, subject=item.subject, blocks_rollout=impact, detail=item.detail,
            citations=provenance.cite(item.sources, request_context=True),
        ))
    return tuple(result)


def recommend(decision: DecisionOutcome) -> RecommendationOutcome:
    """Explain a verified case without reading new inputs or changing its decision."""
    if isinstance(decision, DecisionFailure):
        return decision
    try:
        _validate_case(decision)
        provenance = _Provenance(decision)
        raw = decision.resolved.raw
        req, brief = raw.request, raw.brief
        basis = DecisionBasis(
            objective=req.objective, primary_metric=req.objective, success_event=req.success_event,
            brief_qualifying_definition=brief.qualifying_definition,
            request_definitions=tuple(clause.span for clause in decision.completion.snapshot.bound.clauses.clauses
                                      if clause.kind == "qualifying_definition" and clause.source_id == req.case_id),
            secondary_metric=req.secondary_metric, secondary_operator=req.secondary_operator,
            secondary_limit_pct=req.secondary_limit_pct, citations=provenance.cite((provenance.request, provenance.brief)),
        )
        tests = proposed_tests(decision)
        hold = _hold_explanation(decision, provenance)
        return CaseRecommendation(
            key=decision.key, decision=decision.allocation, basis=basis,
            allocations=_allocation_explanations(decision, provenance), hold=hold,
            comparisons=_comparisons(decision, provenance), creative=_creative(decision, provenance),
            references=_references(decision, provenance), gaps=_gaps(decision, provenance), test_program=tests,
            tests=tuple(TestExplanation(proposal=test, citations=provenance.cite(
                (*test.terms.sources, *test.terms.excluded_sources, *_checks_sources(tests.triggers),
                 *(citation.source for citation in hold.citations))
            )) for test in tests.options),
            trigger_citations=provenance.cite(_checks_sources(tests.triggers), request_context=True) if tests.triggers else (),
        )
    except KeyboardInterrupt:
        detail, code = "Recommendation composition was interrupted.", "incomplete"
    except (ValueError, KeyError, RuntimeError, OSError, ArithmeticError):
        detail, code = "Recommendation composition failed frozen decision or evidence validation.", "invalid_result"
    snapshot = decision.completion.snapshot
    return RecommendationFailure(CaseFailure(
        key=snapshot.bound.key, phase="recommendation", code=code, detail=detail,
        event_ids=(snapshot.events[-1].event_id,) if snapshot.events else (),
    ))
