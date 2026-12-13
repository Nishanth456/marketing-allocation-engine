"""Inspectable case traces and in-memory run association for Gate E."""

from collections import Counter
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, model_validator

from .contracts import (
    AgentTrace, AllocationDecision, CaseFailure, CaseKey, CaseResult, Cents, Claim,
    ConstraintResult, Contract, Digest, EligibilityDecision, EvidenceCitation, FactSelection,
    ID, InspectAssetArgs, MarketingRequest, MediaInterval, MetricSet, Observation, PixelBox,
    Policy, SourceKey, Split, Text, TraceEvent, TraceValue, UsageRecord, row_digest, validate_row,
)
from .decision import CaseDecision, DecisionFailure
from .experiments import TestProgram
from .inference_safety import admitted_ids, redact_metadata
from .recommendations import (
    CaseRecommendation, Citation, ComparisonExplanation, DecisionBasis, GapExplanation, HoldExplanation,
    RecommendationFailure, _Provenance, recommend,
)
from .tools import evidence_rows, source_keys
from .writer import (
    WireError, _source_id, allocation_fields, assert_safe, cents_usd, content_digest, encode_row,
    json_text, json_value, parse_row, project,
)


class RunBinding(Contract):
    """Expected identities supplied by the run caller; no filesystem access."""

    run_id: ID
    split: Split
    release_digest: Digest
    request_file_digest: Digest
    evidence_fingerprint: Digest
    policy_digest: Digest
    inference_mode: Literal["off", "recorded"] = "off"

    @model_validator(mode="after")
    def validate_run_id(self):
        if not admitted_ids((self.run_id,)):
            raise ValueError("invalid or sensitive run identity")
        return self


class EvidenceAnchor(Contract):
    citation: Citation
    record_digest: Digest | None = None


class WireClaim(Claim):
    output_field: Literal[
        "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
        "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
    ]
    value_digest: Digest
    provenance: tuple[Citation, ...]


class CreativeTrace(Contract):
    selector: InspectAssetArgs
    view: Literal["asset", "served", "proposed"]
    scope_id: ID | None
    asset_digest: Digest | None
    card: int | None
    rendered_digest: Digest | None
    crop: PixelBox | None
    reported_intervals: tuple[MediaInterval, ...]
    inspected_intervals: tuple[MediaInterval, ...]
    observations: tuple[Observation, ...]
    limitations: tuple[Text, ...]
    citations: tuple[Citation, ...]


class ObligationTrace(Contract):
    obligation_id: ID
    kind: ID
    status: ID
    reason: Text
    event_id: ID | None
    required: bool
    citations: tuple[Citation, ...]


def _snapshot_index(anchors):
    return content_digest(tuple(anchor.model_dump(mode="python") for anchor in anchors))


class FrozenTrace(AgentTrace):
    schema_version: Literal["m8e-1"] = "m8e-1"
    run: RunBinding
    budget_cents: Cents
    policy: Policy
    freeze_event_id: ID
    snapshot_digest: Digest
    evidence_revision: int = Field(ge=0)
    evidence_index_digest: Digest
    evidence_index: tuple[EvidenceAnchor, ...]
    obligation_details: tuple[ObligationTrace, ...]
    decisions: AllocationDecision
    basis: DecisionBasis
    metrics: MetricSet
    eligibility: tuple[EligibilityDecision, ...]
    facts: tuple[FactSelection, ...]
    hold: HoldExplanation
    historical: tuple[ComparisonExplanation, ...]
    creative_records: tuple[CreativeTrace, ...]
    tests: TestProgram
    gaps: tuple[GapExplanation, ...]
    claims: tuple[WireClaim, ...]

    @model_validator(mode="after")
    def validate_frozen_trace(self):
        events = {event.event_id: event for event in self.events}
        frozen = events.get(self.freeze_event_id)
        if (self.run.run_id != self.run_id or self.decisions.key != self.key or self.metrics.key != self.key
                or self.run.policy_digest != content_digest(self.policy.model_dump(mode="python"))
                or self.basis.objective != self.decisions.objective
                or frozen is None or frozen.event_type != "evidence_frozen" or self.events[-1] != frozen
                or frozen.content_digest != self.snapshot_digest or self.hold.held_cents != self.held_cents
                or self.hold.reason != self.decisions.reason or self.hold.decision_status != self.decisions.status
                or self.decisions.portfolio.held_cents != self.held_cents
                or self.chosen_lines != allocation_fields(self.decisions)
                or self.held_cents + sum(line.spend_cents for line in self.decisions.portfolio.lines) != self.budget_cents
                or (self.decisions.status == "allocated") != bool(self.chosen_lines)
                or not self.decisions.checks or any(check.status != "pass" for check in self.decisions.checks)):
            raise ValueError("trace identity, snapshot, or financial decision differs")
        index = {anchor.citation.source: anchor for anchor in self.evidence_index}
        read_events = tuple(event for event in self.events if event.event_type == "read_result"
                            and event.disposition in {"found", "empty", "ambiguous"})
        if (len(index) != len(self.evidence_index) or self.evidence_index_digest != _snapshot_index(self.evidence_index)
                or not {key for event in read_events for key in event.source_keys} <= index.keys()):
            raise ValueError("the admitted evidence index does not match its digest or read events")
        for key, anchor in index.items():
            link = anchor.citation
            if not link.event_ids or (key.reported_on is not None and key.reported_on > self.as_of):
                raise ValueError("unsupported or future evidence in the trace")
            parent = key
            if link.span is not None:
                case_id, brief_id = self.case_id, self.brief_id
                if (len(key.native_key) != 2 or key.source not in {"clause", "request", "document"}
                        or key.native_key[0] not in {case_id, brief_id}
                        or not key.native_key[1].startswith(f"{key.native_key[0]}:{link.span.start}:")
                        or anchor.record_digest != content_digest(link.span.model_dump(mode="python"))):
                    raise ValueError("clause provenance differs from its source coordinates")
                parent = SourceKey(source="request" if key.native_key[0] == case_id else "brief",
                                   native_key=(key.native_key[0],))
            if link.event_ids != tuple(event.event_id for event in read_events if parent in event.source_keys):
                raise ValueError("evidence provenance lacks the admitted result events")
        request = SourceKey(source="request", native_key=(self.case_id,))
        brief = SourceKey(source="brief", native_key=(self.brief_id,))
        if (request not in index or brief not in index or index[request].record_digest != self.request_digest
                or index[brief].record_digest != self.brief_digest
                or not set((*self.selected_facts, *self.rejected_facts)) <= index.keys()):
            raise ValueError("source digests or authority references differ")
        grounded = [*(citation for item in (*self.historical, *self.creative_records, *self.gaps,
                                              *self.obligation_details) for citation in item.citations),
                    *self.hold.citations, *self.basis.citations,
                    *(citation for item in self.hold.reopening_conditions for citation in item.citations)]
        grounded.extend(citation for summary in self.historical for arm in summary.arms
                        for citation in (*arm.citations, *(c for delivery in arm.deliveries for c in delivery.citations)))
        if any(link.source not in index or index[link.source].citation != link for link in grounded):
            raise ValueError("an explanation has unsupported provenance")
        checks = (*self.decisions.checks, *(check for item in self.eligibility for check in item.checks),
                  *(check for alternative in self.decisions.alternatives for check in alternative.checks),
                  *self.tests.triggers)
        exact_sources = (*self.selected_facts, *self.rejected_facts,
                         *(source for check in checks for source in check.sources),
                         *(source for line in self.decisions.lines for source in (*line.sources, *line.forecast.sources)),
                         *(source for metric in self.metrics.cohorts for result in (metric.primary, *metric.secondary)
                           for source in result.source_keys),
                         *(source for option in self.tests.options for source in
                           (*option.terms.sources, *option.terms.excluded_sources)),
                         *(source for item in self.creative_records for obs in item.observations for source in obs.sources))
        if not set(exact_sources) <= index.keys() or any(
            option.terms.key != self.key or option.feasibility.available_cents != self.held_cents
            or option.authorizes_spend for option in self.tests.options
        ):
            raise ValueError("typed decision support differs from admitted evidence")
        for claim in self.claims:
            if (not claim.provenance or any(link.source not in index or index[link.source].citation != link
                                           for link in claim.provenance)
                    or claim.event_ids != tuple(dict.fromkeys(event for link in claim.provenance for event in link.event_ids))
                    or claim.input_ids != tuple(dict.fromkeys(_source_id(link.source) for link in claim.provenance))
                    or claim.source_dates != tuple(sorted({link.source.reported_on for link in claim.provenance
                                                          if link.source.reported_on is not None}))):
                raise ValueError("claim evidence does not match admitted sources")
        if set(self.usage_ids) != {identifier for event in self.events for identifier in event.usage_ids} or (
            self.run.inference_mode == "off" and self.usage_ids
        ) or any(event.usage_ids and event.phase != "inference" for event in self.events):
            raise ValueError("usage must refer to actual case event receipts")
        return self

    @property
    def key(self) -> CaseKey:
        return CaseKey(case_id=self.case_id, campaign_id=self.campaign_id, as_of=self.as_of)


def _cells_with_claims(row):
    fields = row.model_dump(mode="python", exclude_unset=True)
    return {(field, position): value for field, items in fields.items()
            for position, value in (enumerate(items) if isinstance(items, tuple) else ((None, items),))}


class CaseEnvelope(CaseResult):
    kind: Literal["case"] = "case"
    trace: FrozenTrace
    integrity: Digest

    @model_validator(mode="after")
    def validate_envelope(self):
        if self.encoded != encode_row(self.row) or self.encoded != encode_row(parse_row(self.encoded)):
            raise ValueError("typed row and eight encoded cells do not round trip")
        if (self.row.comparisons_json != self.trace.comparisons
                or tuple((item.source_id, item.detail) for item in self.trace.citations)
                != tuple((item.source_id, item.detail) for item in self.row.evidence_refs_json)):
            raise ValueError("public comparison or evidence references differ from the trace")
        expected = _cells_with_claims(self.row)
        seen = set()
        for claim in self.trace.claims:
            address = (claim.output_field, claim.array_position)
            if (address in seen or address not in expected or claim.value_digest != content_digest(expected[address])
                    or (claim.output_field == "rationale" and claim.statement != expected[address])):
                raise ValueError("a displayed field differs from its bound material claim")
            seen.add(address)
        if seen != set(expected):
            raise ValueError("row has missing material claims")
        if self.integrity != _envelope_digest(self):
            raise ValueError("case envelope integrity check failed")
        assert_safe(_dump(self))
        return self


class FailureEnvelope(Contract):
    kind: Literal["failure"] = "failure"
    schema_version: Literal["m8e-1"] = "m8e-1"
    run: RunBinding
    request_digest: Digest
    failure: CaseFailure
    usage_events: tuple[TraceEvent, ...] = ()
    usage_ids: tuple[ID, ...] = ()
    integrity: Digest

    @model_validator(mode="after")
    def validate_envelope(self):
        if (len(self.usage_ids) != len(set(self.usage_ids))
                or len(self.usage_events) != len({event.event_id for event in self.usage_events})
                or any(event.phase != "inference" or not event.usage_ids for event in self.usage_events)
                or self.run.inference_mode == "off" and self.usage_ids
                or set(self.usage_ids) != {identifier for event in self.usage_events for identifier in event.usage_ids}):
            raise ValueError("failure usage must refer to observed inference events")
        if self.integrity != _envelope_digest(self):
            raise ValueError("failure envelope integrity check failed")
        assert_safe(_dump(self))
        return self


Envelope = Annotated[CaseEnvelope | FailureEnvelope, Field(discriminator="kind")]
_ENVELOPE = TypeAdapter(Envelope)


def _dump(model):
    return model.model_dump(mode="python", exclude_unset=True)


def _envelope_digest(envelope):
    return content_digest(envelope.model_dump(mode="python", exclude_unset=True, exclude={"integrity"}))


def request_digest(request: MarketingRequest) -> str:
    return content_digest(request.model_dump(mode="python"))


def policy_digest(policy: Policy) -> str:
    return content_digest(policy.model_dump(mode="python"))


def _admissions(case: CaseDecision):
    provenance = _Provenance(case)
    snapshot = case.completion.snapshot
    raw = snapshot.evidence
    keys = {source for event in snapshot.events if event.event_type == "read_result"
            and event.disposition in {"found", "empty", "ambiguous"} for source in event.source_keys}
    for clause in snapshot.bound.clauses.clauses:
        if clause.reported_on is not None and clause.reported_on > raw.key.as_of:
            continue
        for name in ("clause", "request" if clause.source_id == raw.key.case_id else "document"):
            keys.add(SourceKey(source=name, native_key=(clause.source_id, clause.clause_id),
                               reported_on=clause.reported_on, effective_on=clause.effective_on))
    links = provenance.cite(keys)
    rows = (*raw.scopes, *raw.deliveries, *raw.ads, *raw.outcomes, *raw.reviews, *raw.limits,
            *raw.assignments, *raw.segments,
            *(row for record in snapshot.attempts if record.issue is None
              for row in evidence_rows(record.result.payload)))
    digests = {row.source_key: row.digest for row in rows}
    digests[provenance.request] = request_digest(raw.request)
    digests[provenance.brief] = raw.brief.digest
    return tuple(EvidenceAnchor(
        citation=link, record_digest=content_digest(link.span.model_dump(mode="python")) if link.span is not None
        else digests.get(link.source),
    ) for link in links)


def _creative_records(recommendation):
    for item in recommendation.creative:
        inspection = item.inspection
        image, video, asset = inspection.image, inspection.video, inspection.asset
        yield CreativeTrace(
            selector=inspection.selector, view=inspection.view, scope_id=inspection.scope_id,
            asset_digest=asset.content_digest if asset else None, card=asset.card if asset else None,
            rendered_digest=image.rendered_digest if image else None, crop=image.crop_pixels if image else None,
            reported_intervals=video.reported_intervals_ms if video else (),
            inspected_intervals=video.inspected_intervals_ms if video else (),
            observations=tuple(obs for obs in inspection.observations if obs.modality not in {"text", "ocr"}),
            limitations=item.limitations, citations=item.citations,
        )


def _wire_claims(projection):
    values = _cells_with_claims(projection.row)
    return tuple(WireClaim(
        claim_id=f"claim_{index}", output_field=item.field, array_position=item.position,
        statement=item.statement, input_ids=tuple(dict.fromkeys(_source_id(link.source) for link in item.citations)),
        operation=item.operation,
        source_dates=tuple(sorted({link.source.reported_on for link in item.citations if link.source.reported_on})),
        event_ids=tuple(dict.fromkeys(event for link in item.citations for event in link.event_ids)),
        creative=item.creative, provenance=item.citations, value_digest=content_digest(values[item.field, item.position]),
    ) for index, item in enumerate(projection.support, start=1))


def _referenced_spans(case, recommendation, claims):
    # Raw events already bind native evidence. Keep the clause fragments used
    # in the decision and wire explanations, without copying whole documents.
    keys = {link.source for claim in claims for link in claim.provenance}
    for item in (*recommendation.comparisons, *recommendation.creative, *recommendation.gaps,
                 recommendation.hold, recommendation.basis, *recommendation.hold.reopening_conditions):
        keys.update(link.source for link in item.citations)
    for item in recommendation.comparisons:
        keys.update(link.source for arm in item.arms for link in arm.citations)
    checks = (*case.allocation.checks, *case.test_triggers,
              *(check for entry in case.problem.eligibility for check in entry.checks),
              *(check for item in case.allocation.alternatives for check in item.checks))
    keys.update(source for check in checks for source in check.sources)
    keys.update(source for item in case.completion.obligations for source in item.sources)
    keys.update(source for line in case.allocation.lines for source in (*line.sources, *line.forecast.sources))
    keys.update(source for row in case.problem.metrics.cohorts for metric in (row.primary, *row.secondary)
                for source in metric.source_keys)
    keys.update(source for option in recommendation.test_program.options
                for source in (*option.terms.sources, *option.terms.excluded_sources))
    keys.update(fact.selected for fact in case.resolved.facts if fact.selected is not None)
    keys.update(rejected.source for fact in case.resolved.facts for rejected in fact.excluded)
    return keys


def _trace(case, recommendation, run, projection, anchors, encoded, *, credential=None):
    snapshot = case.completion.snapshot
    bound, raw, allocation = snapshot.bound, snapshot.evidence, case.allocation
    if (run.split != bound.split or run.evidence_fingerprint != bound.evidence_fingerprint
            or run.policy_digest != policy_digest(case.completion.policy)):
        raise WireError("run binding does not match the producing case")
    claims = _wire_claims(projection)
    used = _referenced_spans(case, recommendation, claims)
    anchors = tuple(item for item in anchors if item.citation.span is None or item.citation.source in used)
    index = {item.citation.source: item.citation for item in anchors}
    cita = tuple(EvidenceCitation(
        source_id=ref.source_id, detail=ref.detail,
        claim_ids=tuple(claim.claim_id for claim in claims if ref.source_id in claim.input_ids),
        source_keys=tuple(sorted({"/".join((key.source, *key.native_key)) for key in index if _source_id(key) == ref.source_id})),
    ) for ref in projection.row.evidence_refs_json)
    events = tuple(event.model_copy(update={"reason": redact_metadata(event.reason, credential),
                                           "purpose": redact_metadata(event.purpose, credential)}) for event in snapshot.events)
    usage_ids = tuple(sorted({identifier for event in events for identifier in event.usage_ids}))
    obligations = case.completion.obligations
    return FrozenTrace(
        **raw.key.model_dump(), schema_version="m8e-1", run_id=run.run_id, run=run, request_digest=request_digest(raw.request),
        brief_id=raw.key.campaign_id, brief_digest=raw.brief.digest, budget_cents=(
            allocation.portfolio.held_cents + sum(line.spend_cents for line in allocation.portfolio.lines)
        ), policy=case.completion.policy, freeze_event_id=events[-1].event_id,
        snapshot_digest=events[-1].content_digest, evidence_revision=snapshot.revision, evidence_index=anchors,
        evidence_index_digest=_snapshot_index(anchors), events=events, obligations=tuple(item.obligation_id for item in obligations),
        obligation_details=tuple(ObligationTrace(
            obligation_id=item.obligation_id, kind=item.kind, status=item.status, reason=item.reason,
            event_id=item.event_id, required=item.required, citations=tuple(index[key] for key in item.sources),
        ) for item in obligations),
        selected_facts=source_keys(fact.selected for fact in case.resolved.facts if fact.selected is not None),
        rejected_facts=source_keys(rejected.source for fact in case.resolved.facts for rejected in fact.excluded),
        comparisons=projection.row.comparisons_json, portfolio_candidates=tuple(
            TraceValue(name=f"alternative_{i}", value=item.score)
            for i, item in enumerate(allocation.alternatives, start=1)
        ),
        chosen_lines=projection.row.allocations_json, held_cents=allocation.portfolio.held_cents,
        checks=tuple(TraceValue(name=check.constraint_id, value=check.status) for check in allocation.checks),
        citations=cita, claims=claims, usage_ids=usage_ids,
        outstanding_issues=tuple(item.detail for item in recommendation.gaps), row_digest=row_digest(encoded),
        decisions=allocation, basis=recommendation.basis, metrics=case.problem.metrics, eligibility=case.problem.eligibility,
        facts=case.resolved.facts, hold=recommendation.hold, historical=recommendation.comparisons,
        creative_records=tuple(_creative_records(recommendation)), tests=recommendation.test_program, gaps=recommendation.gaps,
    )


def build_case(case: CaseDecision, run: RunBinding, *, credential=None) -> CaseEnvelope:
    """Compose a verified artifact from the frozen case, with zero I/O."""
    try:
        run = RunBinding.model_validate(run)
        recommendation = recommend(case)
        if not isinstance(recommendation, CaseRecommendation):
            raise WireError("a failed case cannot produce a CSV row")
        anchors = _admissions(case)
        projection = project(case, recommendation, {item.citation.source: item.citation for item in anchors})
        encoded = encode_row(projection.row)
        trace = _trace(case, recommendation, run, projection, anchors, encoded, credential=credential)
        fields = dict(kind="case", row=projection.row, encoded=encoded, trace=trace, usage_ids=trace.usage_ids)
        unstamped = CaseEnvelope.model_construct(**fields)
        envelope = CaseEnvelope(**fields, integrity=_envelope_digest(unstamped))
        if validate_row(projection.row, case.resolved.raw.request):
            raise WireError("projected row does not reconcile with the request")
        assert_safe(_dump(envelope), credential=credential)
        return envelope
    except WireError:
        raise
    except (KeyError, ValueError, ArithmeticError):
        raise WireError("case trace or wire projection is invalid") from None


def build_failure(outcome: DecisionFailure | RecommendationFailure, request: MarketingRequest,
                  run: RunBinding, *, credential=None) -> FailureEnvelope:
    if not isinstance(outcome, (DecisionFailure, RecommendationFailure)) or outcome.failure.key != request.key:
        raise WireError("failure and request identity differ")
    # Diagnostics may carry sensitive upstream text or opaque IDs. A failure
    # carries no CSV row, and protected event identifiers are omitted.
    failure = outcome.failure.model_copy(update={
        "detail": redact_metadata(outcome.failure.detail, credential),
        "event_ids": tuple(value for value in outcome.failure.event_ids if admitted_ids((value,), credential)),
    })
    try:
        events = ()
        if isinstance(outcome, DecisionFailure) and outcome.completion is not None:
            snapshot = outcome.completion.snapshot
            if (snapshot.bound.request != request or snapshot.bound.split != run.split
                    or snapshot.bound.evidence_fingerprint != run.evidence_fingerprint
                    or policy_digest(outcome.completion.policy) != run.policy_digest):
                raise WireError("failure snapshot does not match the request and run")
            events = tuple(event.model_copy(update={
                "reason": redact_metadata(event.reason, credential), "purpose": redact_metadata(event.purpose, credential),
            }) for event in snapshot.events if event.usage_ids)
        usage_ids = tuple(sorted({identifier for event in events for identifier in event.usage_ids}))
        fields = dict(kind="failure", schema_version="m8e-1", run=run, request_digest=request_digest(request),
                      failure=failure, usage_events=events, usage_ids=usage_ids)
        envelope = FailureEnvelope(**fields, integrity=_envelope_digest(FailureEnvelope.model_construct(**fields)))
        assert_safe(_dump(envelope), credential=credential)
        return envelope
    except ValueError:
        raise WireError("invalid failure trace") from None


def trace_text(envelope: Envelope, *, credential=None) -> str:
    try:
        envelope = _ENVELOPE.validate_python(envelope)
        fields = _dump(envelope)
        assert_safe(fields, credential=credential)
        return json_text(fields)
    except WireError:
        raise
    except ValueError:
        raise WireError("invalid case envelope") from None


def parse_trace(text: str, *, credential=None) -> Envelope:
    try:
        data = json_value(text)
        assert_safe(data, credential=credential)
        return _ENVELOPE.validate_python(data)
    except WireError:
        raise
    except ValueError:
        raise WireError("invalid case envelope") from None


def verify_case(envelope: CaseEnvelope, cells, request: MarketingRequest, run: RunBinding, *,
                snapshot_digest: str | None = None, envelope_digest: str | None = None) -> None:
    """Check an envelope against independent row, request, run and optional snapshot anchors."""
    try:
        envelope = CaseEnvelope.model_validate(envelope)
        row = parse_row(cells)
        trace = envelope.trace
        envelope.require_request(request)
        if (trace.run != run or trace.request_digest != request_digest(request)
                or trace.decisions.objective != request.objective or validate_row(row, request)
                or (trace.basis.success_event, trace.basis.secondary_metric, trace.basis.secondary_operator,
                    trace.basis.secondary_limit_pct) != (request.success_event, request.secondary_metric,
                                                          request.secondary_operator, request.secondary_limit_pct)
                or tuple(cells) != envelope.encoded or row_digest(tuple(cells)) != trace.row_digest
                or envelope_digest is not None and envelope.integrity != envelope_digest
                or snapshot_digest is not None and trace.snapshot_digest != snapshot_digest):
            raise WireError("case trace and external row, request, run or snapshot anchors differ")
    except WireError:
        raise
    except ValueError:
        raise WireError("case trace verification failed") from None


class RunCaseLink(Contract):
    case_id: ID
    request_digest: Digest
    envelope_digest: Digest
    row_digest: Digest | None
    usage_ids: tuple[ID, ...]


def usage_bytes(receipts: tuple[UsageRecord, ...]) -> bytes:
    """Canonical sanitized M7 receipt records. Empty offline usage is zero bytes."""
    try:
        records = tuple(UsageRecord.model_validate(record) for record in receipts)
        payload = tuple(record.model_dump(mode="python") for record in sorted(records, key=lambda item: item.attempt_id))
        assert_safe(payload)
        return "".join(json_text(item) + "\n" for item in payload).encode("utf-8")
    except WireError:
        raise
    except ValueError:
        raise WireError("invalid M7 usage record") from None


class RunAssociation(Contract):
    run: RunBinding
    cases: tuple[RunCaseLink, ...]
    usage: tuple[UsageRecord, ...]
    usage_digest: Digest

    @model_validator(mode="after")
    def validate_links(self):
        case_ids = tuple(link.case_id for link in self.cases)
        records = {record.attempt_id: record for record in self.usage}
        references = Counter(identifier for link in self.cases for identifier in link.usage_ids)
        if (len(case_ids) != len(set(case_ids)) or len(records) != len(self.usage)
                or set(references) != records.keys() or self.run.inference_mode == "off" and records
                or self.usage_digest != sha256(usage_bytes(self.usage)).hexdigest()):
            raise ValueError("run case coverage or M7 usage association is invalid")
        for link in self.cases:
            if len(link.usage_ids) != len(set(link.usage_ids)):
                raise ValueError("usage references must be unique within a case")
            for identifier in link.usage_ids:
                receipt = records[identifier]
                if receipt.run_id != self.run.run_id or (
                    receipt.case_id is not None and (receipt.case_id != link.case_id or references[identifier] != 1)
                ):
                    raise ValueError("a usage receipt belongs to a different run or case")
        for record in self.usage:
            if record.parent_attempt_id is not None:
                parent = records.get(record.parent_attempt_id)
                if (parent is None or (parent.case_id, parent.shared_task_id) != (record.case_id, record.shared_task_id)
                        or parent.retry_index >= record.retry_index):
                    raise ValueError("retry must refer to an earlier M7 receipt with the same owner")
            if record.cache_reference is not None:
                original = records.get(record.cache_reference)
                if (original is None or original.attempt_id == record.attempt_id
                        or (original.case_id, original.shared_task_id) != (record.case_id, record.shared_task_id)):
                    raise ValueError("cache hit must refer to an attributed receipt with the same owner")
        return self


def associate_run(run: RunBinding, cases: tuple[Envelope, ...], requests: tuple[MarketingRequest, ...], *,
                  usage: tuple[UsageRecord, ...] = ()) -> RunAssociation:
    """Associate ordered cases and receipts without publishing any files."""
    links = []
    if len(cases) != len(requests):
        raise WireError("run does not cover its expected requests")
    try:
        for case, request in zip(cases, requests, strict=True):
            if isinstance(case, CaseEnvelope):
                verify_case(case, case.encoded, request, run)
                links.append(RunCaseLink(case_id=request.case_id, request_digest=case.trace.request_digest,
                                         envelope_digest=case.integrity, row_digest=case.trace.row_digest,
                                         usage_ids=case.usage_ids))
            else:
                case = FailureEnvelope.model_validate(case)
                if case.run != run or case.failure.key != request.key or case.request_digest != request_digest(request):
                    raise WireError("failure trace does not match its expected request and run")
                links.append(RunCaseLink(case_id=request.case_id, request_digest=case.request_digest,
                                         envelope_digest=case.integrity, row_digest=None, usage_ids=case.usage_ids))
        return RunAssociation(run=run, cases=tuple(links), usage=tuple(sorted(usage, key=lambda record: record.attempt_id)),
                              usage_digest=sha256(usage_bytes(usage)).hexdigest())
    except WireError:
        raise
    except ValueError:
        raise WireError("invalid run association") from None


def association_text(association: RunAssociation) -> str:
    try:
        return json_text(_dump(RunAssociation.model_validate(association)))
    except ValueError:
        raise WireError("invalid run association") from None


def parse_association(text: str) -> RunAssociation:
    try:
        data = json_value(text)
        assert_safe(data)
        return RunAssociation.model_validate(data)
    except ValueError:
        raise WireError("invalid run association") from None


def verify_association(association: RunAssociation, run: RunBinding, cases: tuple[Envelope, ...],
                       requests: tuple[MarketingRequest, ...]) -> None:
    computed = associate_run(run, cases, requests, usage=association.usage)
    if computed != association:
        raise WireError("run association does not match the supplied cases and request order")
