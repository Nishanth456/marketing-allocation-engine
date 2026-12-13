"""Evaluate a completed, frozen case using the existing deterministic engines."""

from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from . import allocation, authority, comparisons, creative, metrics, rules
from .api import BindingError, CaseContext, plan_case
from .completion import EvidenceCompletion, complete_evidence
from .contracts import (
    AllocationDecision, ArmResult, AssetInspection, BookingProblem, CaseFailure, CaseKey,
    CohortPlan, ConstraintResult, MarketingRequest, ResolvedEvidence, SourceKey, TreatmentAudit,
)
from .orchestration import InvestigationError, InvestigationLimits
from .tools import digest, tool_result_digest


IssueCode = Literal[
    "insufficient_evidence", "conflicting_authority", "unresolved_authority", "ineligible_option",
    "unavailable_comparison", "unverified_constraint", "unverified_treatment", "unresolved_reference",
    "unresolved_evidence",
]


@dataclass(frozen=True, slots=True)
class DecisionIssue:
    code: IssueCode
    subject: tuple[str, ...]
    detail: str
    sources: tuple[SourceKey, ...] = ()


@dataclass(frozen=True, slots=True)
class CaseDecision:
    completion: EvidenceCompletion
    resolved: ResolvedEvidence
    cohorts: CohortPlan
    problem: BookingProblem
    arms: tuple[ArmResult, ...]
    treatments: tuple[TreatmentAudit, ...]
    render_checks: tuple[ConstraintResult, ...]
    test_triggers: tuple[ConstraintResult, ...]
    allocation: AllocationDecision
    issues: tuple[DecisionIssue, ...]

    @property
    def key(self) -> CaseKey:
        return self.allocation.key


@dataclass(frozen=True, slots=True)
class DecisionFailure:
    kind: Literal["invalid_input", "evidence_failure", "decision_failure", "optimizer_failure", "interrupted"]
    failure: CaseFailure
    completion: EvidenceCompletion | None = None


DecisionOutcome = CaseDecision | DecisionFailure


def _failed(key, kind, phase, code, detail, completion=None) -> DecisionFailure:
    event_ids = (completion.snapshot.events[-1].event_id,) if completion and completion.snapshot.events else ()
    return DecisionFailure(kind, CaseFailure(key=key, phase=phase, code=code, detail=detail,
                                             event_ids=event_ids), completion)


def _verify_snapshot(completion: EvidenceCompletion) -> None:
    snapshot = completion.snapshot
    raw, bound = snapshot.evidence, snapshot.bound
    if (
        not snapshot.frozen or snapshot.failure is not None or snapshot.pending_required or not snapshot.events
        or snapshot.events[-1].event_type != "evidence_frozen" or raw.key != bound.key
        or raw.request != bound.request or raw.brief != bound.brief
        or snapshot.events[-1].content_digest != digest(raw.model_dump(mode="json"))
    ):
        raise ValueError("a verified frozen case snapshot is required")
    events = {event.event_id: event for event in snapshot.events}
    for record in snapshot.attempts:
        result = record.result
        event = events.get(result.event_id)
        if (record.action.key != raw.key or result.key != raw.key or record.action.action_id != result.action_id
                or result.digest != tool_result_digest(result.disposition, result.payload) or event is None
                or event.disposition != result.disposition or event.source_keys != result.source_keys
                or event.content_digest != result.digest or event.parent_event_ids != (record.start_event_id,)):
            raise ValueError("attempt and evidence event identities differ")
        if isinstance(result.payload, AssetInspection) and result.payload.key != raw.key:
            raise ValueError("creative inspection refers to another case")


def _render_checks(completion: EvidenceCompletion, resolved: ResolvedEvidence):
    result = []
    for term in rules.creative_requirements(completion.snapshot.bound.clauses, resolved):
        if term.mode == "unresolved":
            continue
        proof = []
        for record in completion.snapshot.attempts:
            item = record.result.payload
            if (record.issue is not None or not isinstance(item, AssetInspection)
                    or (item.scope_id, item.ad_id) != (term.pair.scope_id, term.pair.ad_id)):
                continue
            if term.mode == "video" and item.view == "served":
                proof.append(item)
            elif term.mode in {"full", "crop"} and item.view == "proposed" and (
                term.requirement_id in record.action.obligation_ids
            ):
                proof.append(item)
        if len(proof) == 1:
            result.extend(creative.check_render(proof[0], (term,)))
        # Several different served deliveries do not establish one rollout render.
        # Leave that requirement open through the existing rule compiler.
    return tuple(result)


def _treatments(completion: EvidenceCompletion, resolved: ResolvedEvidence):
    reports = []
    for identifier in completion.treatment_comparison_ids:
        members = {row.payload.delivery_id for row in resolved.raw.assignments
                   if row.payload.comparison_id == identifier}
        inspections = tuple(item for item in completion.inspections
                            if item.view == "served" and item.delivery_id in members)
        reports.append(comparisons.compare_treatments(resolved, identifier, inspections))
    return tuple(reports)


def _issues(completion, resolved, problem, treatments) -> tuple[DecisionIssue, ...]:
    issues = []
    for fact in resolved.facts:
        if fact.status == "unresolved":
            conflict = len(fact.excluded) >= 2
            issues.append(DecisionIssue("conflicting_authority" if conflict else "unresolved_authority",
                                        fact.series, fact.reason, tuple(item.source for item in fact.excluded)))
    for reason in resolved.issues:
        if not any(issue.detail == reason for issue in issues):
            issues.append(DecisionIssue("unresolved_authority", (), reason))
    for entry in problem.eligibility:
        subject = (entry.pair.scope_id, entry.pair.ad_id)
        local = tuple(check for check in entry.checks if check.constraint_id == "eligibility" and check.status == "fail")
        if local:
            issues.extend(DecisionIssue("ineligible_option", subject, check.reason, check.sources) for check in local)
            continue
        for check in entry.checks:
            if check.status == "unknown":
                code = "insufficient_evidence" if check.constraint_id in {"primary", "secondary"} else "unverified_constraint"
                issues.append(DecisionIssue(code, (*subject, check.constraint_id), check.reason, check.sources))
    for obligation in completion.obligations:
        if obligation.status not in {"unavailable", "unresolved", "failed"}:
            continue
        if obligation.kind == "comparison":
            code = "unavailable_comparison"
        elif obligation.kind == "reference":
            code = "unresolved_reference"
        else:
            code = "unresolved_evidence"
        issues.append(DecisionIssue(code, (obligation.obligation_id,), obligation.reason, obligation.sources))
    for report in treatments:
        if report.status == "unverified":
            issues.append(DecisionIssue("unverified_treatment", (report.comparison_id,), report.reason, report.sources))
    return tuple(dict.fromkeys(issues))


def evaluate_frozen(completion: EvidenceCompletion, *, node_limit: int | None = None) -> DecisionOutcome:
    """Run M3–M6 against the same frozen case. Technical failures have no allocation."""
    key = completion.snapshot.bound.key
    try:
        _verify_snapshot(completion)
        raw, clauses = completion.snapshot.evidence, completion.snapshot.bound.clauses
        resolved = authority.resolve(raw, clauses)
        render_checks = _render_checks(completion, resolved)
        compiled = rules.compile_terms(clauses, resolved, render_checks, policy=completion.policy)
        cohorts = comparisons.audit(resolved)
        measurements = metrics.calculate(resolved, compiled, cohorts)
        problem = BookingProblem(rules=compiled, metrics=measurements,
                                 eligibility=rules.assess(compiled.pairs, measurements, compiled))
        arms = comparisons.analyze(cohorts, measurements)
        treatments = _treatments(completion, resolved)
        triggers = rules.evaluate_test_triggers(measurements, compiled)
        issues = _issues(completion, resolved, problem, treatments)
    except KeyboardInterrupt:
        return _failed(key, "interrupted", "decision", "incomplete", "Deterministic evaluation was interrupted.", completion)
    except (ValueError, RuntimeError, OSError, ArithmeticError):
        return _failed(key, "decision_failure", "decision", "invalid_result",
                       "The frozen case or deterministic evidence evaluation failed validation.", completion)

    try:
        decision = allocation.solve(problem, node_limit=node_limit)
        budget = Fraction(raw.request.budget_usd) * 100
        accounted = decision.portfolio.held_cents + sum(line.spend_cents for line in decision.portfolio.lines)
        if (decision.key != key or decision.objective != raw.request.objective or accounted != budget
                or any(check.status != "pass" for check in decision.checks)):
            raise ValueError("the selected portfolio does not reconcile to the verified case")
    except KeyboardInterrupt:
        return _failed(key, "interrupted", "optimizer", "incomplete", "The allocation search was interrupted.", completion)
    except allocation.AllocationSearchIncomplete:
        return _failed(key, "optimizer_failure", "optimizer", "incomplete",
                       "The optimizer could not complete its search within the configured bound.", completion)
    except (ValueError, RuntimeError, OSError, ArithmeticError):
        return _failed(key, "optimizer_failure", "optimizer", "invalid_result",
                       "The optimizer or portfolio verification failed.", completion)
    return CaseDecision(completion, resolved, cohorts, problem, arms, treatments,
                        render_checks, triggers, decision, issues)


def evaluate_bound(request: MarketingRequest, *, context: CaseContext, limits: InvestigationLimits,
                   node_limit: int | None = None) -> DecisionOutcome:
    key = context.binding.key
    try:
        plan_case(request, context=context)
    except BindingError as exc:
        return _failed(key, "invalid_input", "binding", "invalid_input", exc.diagnostic.detail)
    try:
        completion = complete_evidence(context, limits)
    except InvestigationError as exc:
        return DecisionFailure("evidence_failure", exc.failure)
    except KeyboardInterrupt:
        return _failed(key, "interrupted", "evidence", "incomplete", "Evidence completion was interrupted.")
    except (ValueError, OSError, RuntimeError):
        return _failed(key, "evidence_failure", "evidence", "invalid_result",
                       "Evidence discovery or case validation failed.")
    return evaluate_frozen(completion, node_limit=node_limit)
