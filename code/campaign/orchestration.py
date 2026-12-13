"""Case-owned bounded evidence investigation. Callers supply the read obligations."""

from collections import deque
from dataclasses import dataclass, replace
from time import monotonic
from typing import Literal

from pydantic import Field, ValidationError

from .api import BoundCase, CaseContext
from .contracts import (
    Action, CaseFailure, Contract, EvidenceBundle, ReferenceResult, SegmentResult, SourceKey,
    TraceEvent, TraceValue,
)
from .evidence import EvidenceDenied, EvidenceIOError, EvidenceIntegrityError
from .tools import CaseTools, EvidenceResult, ReadIssue, ReadRequest, baseline_keys, digest, source_keys


class InvestigationLimits(Contract):
    max_reads: int = Field(default=128, ge=0, le=128)
    optional_rounds: int = Field(default=2, ge=0, le=2)
    read_timeout_seconds: float = Field(default=10.0, gt=0, le=60)


GapCode = Literal[
    "empty", "ambiguous", "segment_discontinuity", "read_limit", "optional_limit", "uninvestigated",
] | ReadIssue


@dataclass(frozen=True, slots=True)
class EvidenceGap:
    code: GapCode
    tool: str
    required: bool
    obligation_ids: tuple[str, ...]
    event_id: str
    sources: tuple[SourceKey, ...]


@dataclass(frozen=True, slots=True)
class ReadRecord:
    action: Action
    result: EvidenceResult
    issue: ReadIssue | None
    start_event_id: str


@dataclass(frozen=True, slots=True)
class InvestigationSnapshot:
    bound: BoundCase
    evidence: EvidenceBundle
    attempts: tuple[ReadRecord, ...]
    events: tuple[TraceEvent, ...]
    gaps: tuple[EvidenceGap, ...]
    segments: tuple[SegmentResult, ...]
    admitted_sources: tuple[SourceKey, ...]
    pending_required: tuple[ReadRequest, ...]
    pending_optional: tuple[ReadRequest, ...]
    reads_remaining: int
    optional_rounds_remaining: int
    revision: int
    frozen: bool
    stop_reason: str | None
    failure: CaseFailure | None


class InvestigationError(ValueError):
    """Blocked state transition or technical failure for the bound case."""

    def __init__(self, failure: CaseFailure):
        self.failure = failure
        super().__init__(failure.detail)


class CaseInvestigation:
    """Own the read queue, attempt history and admitted evidence for one context."""

    def __init__(self, context: CaseContext, limits: InvestigationLimits = InvestigationLimits(), *,
                 clock=monotonic):
        self._context = context
        self._limits = InvestigationLimits.model_validate(limits)
        self._clock = clock
        self._tools = CaseTools(context)
        self._required: deque[ReadRequest] = deque()
        self._optional: deque[ReadRequest] = deque()
        self._active_optional = 0
        self._rounds = 0
        self._round_revision = 0
        self._no_progress = False
        self._attempts: list[ReadRecord] = []
        self._events: list[TraceEvent] = []
        self._known_events: set[str] = set()
        self._gaps: list[EvidenceGap] = []
        self._completed: dict[str, ReadRecord] = {}
        self._segments: dict[str, SegmentResult] = {}
        self._facts: set[str] = set()
        self._sources: set[SourceKey] = set()
        self._revision = 0
        self._used = 0
        self._stop_reason = None
        self._failure = None
        self._frozen = None
        self._raw = self._load_baseline()
        self._baseline_event = self._events[-1].event_id

    def _event_id(self, operation, event_type, identity, parents) -> str:
        return digest((self._tools.binding_digest, len(self._events) + 1, operation, event_type, identity, parents))

    def _event(self, operation, event_type, disposition, *, purpose, reason, parents=(), sources=(),
               content_digest=None, arguments=(), issue=None, identity=None) -> TraceEvent:
        event = TraceEvent(
            event_id=self._event_id(operation, event_type, identity, parents),
            sequence=len(self._events) + 1, phase="evidence", event_type=event_type,
            operation=operation, purpose=purpose, reason=reason, disposition=disposition,
            parent_event_ids=parents, source_keys=sources, content_digest=content_digest,
            error_class=issue, arguments=arguments,
        )
        self._events.append(event)
        return event

    def _error(self, code, detail, event_ids=()) -> InvestigationError:
        return InvestigationError(CaseFailure(
            key=self._context.binding.key, phase="evidence", code=code, detail=detail, event_ids=event_ids,
        ))

    def _load_baseline(self) -> EvidenceBundle:
        deadline = self._clock() + self._limits.read_timeout_seconds
        parent = ()
        purpose = "Collect the bound case's mandatory evidence."
        for attempt in (1, 2):
            started = self._event("collect", "read_start", "started", purpose=purpose,
                                  reason="Read the fixed M3 evidence families.", parents=parent,
                                  arguments=(TraceValue(name="attempt", value=attempt),))
            try:
                raw = self._tools.baseline(deadline, self._clock)
            except TimeoutError:
                issue = "timeout"
            except EvidenceIOError as exc:
                issue = "transient_io" if exc.transient else "integrity"
            except (EvidenceDenied, EvidenceIntegrityError, ValidationError):
                issue = "integrity"
            else:
                sources = baseline_keys(raw)
                finished = self._event(
                    "collect", "read_result", "found", purpose=purpose, reason="Baseline evidence admitted.",
                    parents=(started.event_id,), sources=sources, content_digest=digest(raw.model_dump(mode="json")),
                    arguments=(TraceValue(name="families", value=(
                        "scopes", "deliveries", "ads", "outcomes", "reviews", "limits", "assignments",
                    )),),
                )
                self._sources.update(sources)
                self._known_events.add(finished.event_id)
                self._revision = 1
                return raw
            if self._clock() >= deadline:
                issue = "timeout"
            disposition = "transient_error" if issue == "transient_io" else "fatal_error"
            finished = self._event("collect", "read_result", disposition, purpose=purpose,
                                   reason="Baseline evidence was not admitted.", parents=(started.event_id,),
                                   issue=issue)
            parent = (finished.event_id,)
            if issue != "transient_io" or attempt == 2:
                raise self._error("required_read", f"Baseline evidence failed with {issue}.", parent) from None
        raise AssertionError("baseline attempt bound")

    def _require_mutable(self) -> None:
        self._context._require_key(self._context.binding.key)
        if self._frozen is not None:
            raise self._error("incomplete", "The evidence snapshot is frozen.")
        if self._failure is not None:
            raise InvestigationError(self._failure)

    def enqueue(self, request: ReadRequest) -> None:
        self._require_mutable()
        try:
            request = ReadRequest.model_validate(request)
        except ValidationError:
            raise self._error("invalid_input", "Invalid read request.") from None
        if any(parent not in self._known_events for parent in request.prerequisite_event_ids):
            raise self._error("unauthorized", "A prerequisite has no admitted result in this investigation.")
        queue = self._required if request.required else self._optional
        queue.append(request)

    def begin_optional_round(self) -> bool:
        """Admit the currently queued optional candidates to one bounded round."""
        self._require_mutable()
        if self._required or self._active_optional:
            raise self._error("incomplete", "Complete pending required reads and the active round first.")
        if self._no_progress:
            return False
        if self._used == self._limits.max_reads and self._optional:
            self._stop_reason = "read_limit"
            return False
        if self._rounds == self._limits.optional_rounds:
            if self._optional:
                self._stop_reason = "optional_limit"
            return False
        if not self._optional:
            return False
        self._rounds += 1
        self._round_revision = self._revision
        self._active_optional = len(self._optional)
        return True

    def next_read(self) -> ReadRequest | None:
        if self._frozen is not None or self._failure is not None:
            return None
        if self._required:
            return self._required[0]
        return self._optional[0] if self._active_optional else None

    def _parents(self, request: ReadRequest) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self._baseline_event, *request.prerequisite_event_ids)))

    def _issue_gap(self, request, code, operation, event) -> None:
        self._gaps.append(EvidenceGap(code, operation, request.required, request.obligation_ids,
                                      event.event_id, event.source_keys))

    def _observe(self, result: EvidenceResult) -> None:
        payload = result.payload
        self._sources.update(result.source_keys)
        if isinstance(payload, ReferenceResult) and not payload.ambiguous and payload.matches:
            references = {match.delivery.payload.delivery_id: match for match in self._raw.references}
            references.update((match.delivery.payload.delivery_id, match) for match in payload.matches)
            self._raw = EvidenceBundle.model_validate(self._raw.model_copy(update={
                "references": tuple(references[key] for key in sorted(references)),
            }))
        elif isinstance(payload, SegmentResult):
            self._segments[payload.delivery_id] = payload
            client_rows = (row for series in self._segments.values() for row in series.segments if row.role == "client")
            self._raw = EvidenceBundle.model_validate(self._raw.model_copy(update={
                "segments": tuple(sorted(client_rows, key=lambda row: row.source_key.native_key)),
            }))
        if result.disposition in {"found", "ambiguous"} and result.digest not in self._facts:
            self._facts.add(result.digest)
            self._revision += 1

    def _run_read(self, request: ReadRequest) -> ReadRecord | None:
        deadline = self._clock() + self._limits.read_timeout_seconds
        read = self._tools.prepare(request, self._raw, self._segments)
        action = read.action
        parents = self._parents(request)
        links = (
            TraceValue(name="action_id", value=action.action_id),
            TraceValue(name="required", value=action.required),
            TraceValue(name="obligation_ids", value=action.obligation_ids),
        )
        previous = self._completed.get(action.action_id)
        if previous is not None:
            event = self._event(action.tool, "read_reuse", previous.result.disposition, purpose=request.reason,
                                reason="Reused the original result for this logical read.",
                                parents=tuple(dict.fromkeys((*parents, previous.result.event_id))),
                                sources=previous.result.source_keys, content_digest=previous.result.digest,
                                issue=previous.issue, identity=action.action_id, arguments=links)
            self._finish_read(request, previous, event)
            return previous
        if self._used == self._limits.max_reads:
            self._stop_reason = "read_limit"
            event = self._event(action.tool, "read_skipped", "read_limit", purpose=request.reason,
                                reason="The distinct read budget is exhausted.", parents=parents, arguments=links)
            self._issue_gap(request, "read_limit", action.tool, event)
            if request.required:
                self._failure = self._error("incomplete", "Required evidence exhausted the read budget.",
                                            (event.event_id,)).failure
            return None

        self._used += 1
        record = event = None
        for attempt in (1, 2):
            action = action.model_copy(update={"attempt": attempt})
            prepared = replace(read, action=action)
            start = self._event(
                action.tool, "read_start", "started", purpose=action.reason,
                reason="Check and dispatch the case-scoped selector.", parents=parents, identity=action.action_id,
                arguments=(*links,
                    TraceValue(name="selector", value=action.args.model_dump_json()),
                    TraceValue(name="attempt", value=attempt),
                    *((TraceValue(name="render_requirement", value=request.render_requirement_id),)
                      if request.render_requirement_id is not None else ()),
                ),
            )
            result_id = self._event_id(action.tool, "read_result", action.action_id, (start.event_id,))
            result, issue = self._tools.dispatch(prepared, self._raw, event_id=result_id, deadline=deadline,
                                                 clock=self._clock)
            event = self._event(
                action.tool, "read_result", result.disposition, purpose=action.reason,
                reason="Evidence response recorded." if issue is None else "The read did not admit evidence.",
                parents=(start.event_id,), sources=result.source_keys, content_digest=result.digest, issue=issue,
                identity=action.action_id,
            )
            record = ReadRecord(action, result, issue, start.event_id)
            self._attempts.append(record)
            parents = (event.event_id,)
            if issue != "transient_io" or attempt == 2 or self._clock() >= deadline:
                break
        self._completed[action.action_id] = record
        if record.issue is None:
            self._observe(record.result)
        self._finish_read(request, record, event)
        return record

    def _finish_read(self, request: ReadRequest, record: ReadRecord, event: TraceEvent) -> None:
        if record.issue is not None:
            self._issue_gap(request, record.issue, record.action.tool, event)
            if request.required or record.issue in {"invalid_result", "integrity"}:
                code = "invalid_result" if record.issue == "invalid_result" else "required_read"
                self._failure = self._error(code, f"Evidence read failed with {record.issue}.",
                                            (event.event_id,)).failure
                self._stop_reason = "technical_failure"
            return
        self._known_events.add(event.event_id)
        if record.result.disposition in {"empty", "ambiguous"}:
            self._issue_gap(request, record.result.disposition, record.action.tool, event)
        payload = record.result.payload
        if isinstance(payload, SegmentResult) and (payload.gaps_ms or payload.overlaps_ms):
            self._issue_gap(request, "segment_discontinuity", record.action.tool, event)

    def step(self) -> ReadRecord | None:
        """Process the next declared read. Required work preempts optional work."""
        self._require_mutable()
        request = self.next_read()
        if request is None:
            return None
        if request.required:
            self._required.popleft()
        else:
            self._optional.popleft()
            self._active_optional -= 1
        record = self._run_read(request)
        if not request.required and self._active_optional == 0 and self._revision == self._round_revision:
            self._no_progress = True
            if self._stop_reason is None:
                self._stop_reason = "no_progress"
        return record

    @property
    def snapshot(self) -> InvestigationSnapshot:
        if self._frozen is not None:
            return self._frozen
        return InvestigationSnapshot(
            bound=self._context.binding, evidence=self._raw, attempts=tuple(self._attempts),
            events=tuple(self._events), gaps=tuple(self._gaps), segments=tuple(self._segments.values()),
            admitted_sources=source_keys(self._sources), pending_required=tuple(self._required),
            pending_optional=tuple(self._optional), reads_remaining=self._limits.max_reads - self._used,
            optional_rounds_remaining=self._limits.optional_rounds - self._rounds, revision=self._revision,
            frozen=False, stop_reason=self._stop_reason, failure=self._failure,
        )

    def freeze(self) -> InvestigationSnapshot:
        if self._frozen is not None:
            return self._frozen
        self._require_mutable()
        if self._required:
            raise self._error("incomplete", "Required evidence reads remain queued.")
        for request in self._optional:
            code = self._stop_reason if self._stop_reason in {"optional_limit", "read_limit"} else "uninvestigated"
            event = self._event("optional", "read_skipped", code, purpose=request.reason,
                                reason="This optional read remained unresolved at freeze.", parents=self._parents(request))
            self._issue_gap(request, code, "optional", event)
        self._optional.clear()
        self._active_optional = 0
        self._stop_reason = self._stop_reason or "frozen"
        self._event("freeze", "evidence_frozen", "found", purpose="Close evidence admission.",
                    reason="Freeze the observed evidence and unresolved gaps.",
                    parents=tuple(event.event_id for event in self._events if event.event_id in self._known_events),
                    content_digest=digest(self._raw.model_dump(mode="json")))
        self._frozen = replace(self.snapshot, frozen=True)
        return self._frozen
