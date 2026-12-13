"""Typed, case-scoped dispatch of the four selectable evidence reads."""

from dataclasses import dataclass
from hashlib import sha256
import json
from string import ascii_lowercase, ascii_uppercase
from typing import Literal

from pydantic import TypeAdapter, model_validator

from . import authority, rules
from .api import CaseContext
from .contracts import (
    Action, AssetInspection, ComparisonResult, Contract, EvidenceBundle, EvidenceRecord,
    ExpandComparisonArgs, ID, InspectAssetArgs, Pair, PlayedSegmentsArgs, ReferenceResult,
    RenderRequirement, ResolveReferenceArgs, SegmentResult, SourceKey, Text, ToolResult,
)
from .creative import CreativeAccessError, CreativeReadError
from .evidence import EvidenceDenied, EvidenceIOError, EvidenceIntegrityError, evidence_disposition, evidence_rows


ToolArgs = ResolveReferenceArgs | ExpandComparisonArgs | PlayedSegmentsArgs | InspectAssetArgs
ToolPayload = ReferenceResult | ComparisonResult | SegmentResult | AssetInspection
EvidenceResult = (
    ToolResult[ReferenceResult] | ToolResult[ComparisonResult]
    | ToolResult[SegmentResult] | ToolResult[AssetInspection]
)
ReadIssue = Literal["denied", "transient_io", "integrity", "media_unavailable", "timeout", "invalid_result"]

_SCHEMAS = {
    ResolveReferenceArgs: ("resolve_reference", ReferenceResult),
    ExpandComparisonArgs: ("expand_comparison", ComparisonResult),
    PlayedSegmentsArgs: ("played_segments", SegmentResult),
    InspectAssetArgs: ("inspect_asset", AssetInspection),
}
_ACTION = TypeAdapter(Action)
_ASCII_FOLD = str.maketrans(ascii_uppercase, ascii_lowercase)


class ReadRequest(Contract):
    """One controller-selected read, before the controller assigns its action ID."""

    args: ToolArgs
    required: bool
    reason: Text
    obligation_ids: tuple[ID, ...] = ()
    prerequisite_event_ids: tuple[ID, ...] = ()
    render_requirement_id: ID | None = None

    @model_validator(mode="after")
    def validate_links(self):
        if self.render_requirement_id is not None and not isinstance(self.args, InspectAssetArgs):
            raise ValueError("only asset inspection can name a render requirement")
        if any(len(ids) != len(set(ids)) for ids in (self.obligation_ids, self.prerequisite_event_ids)):
            raise ValueError("duplicate read links")
        return self


@dataclass(frozen=True, slots=True)
class _PreparedRead:
    action: Action
    payload_type: type[ToolPayload]
    render: RenderRequirement | None = None
    peer_segments: SegmentResult | None = None
    denied: bool = False


def digest(value) -> str:
    body = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256(body.encode("utf-8")).hexdigest()


def _object_digest(value: Contract) -> str:
    return digest(value.model_dump(mode="json"))


def source_keys(keys) -> tuple[SourceKey, ...]:
    return tuple(sorted(set(keys), key=lambda key: (
        key.source, key.native_key, str(key.reported_on or ""), str(key.effective_on or ""),
    )))


def baseline_keys(raw: EvidenceBundle) -> tuple[SourceKey, ...]:
    families = (raw.scopes, raw.deliveries, raw.ads, raw.outcomes, raw.reviews, raw.limits, raw.assignments)
    return source_keys((
        SourceKey(source="request", native_key=(raw.key.case_id,)),
        SourceKey(source="brief", native_key=(raw.key.campaign_id,)),
        *(row.source_key for family in families for row in family),
    ))


def _references(raw: EvidenceBundle):
    return {item.delivery.payload.delivery_id: item for item in raw.references}


def _result_rows(payload: ToolPayload | None) -> tuple[EvidenceRecord, ...]:
    if isinstance(payload, AssetInspection):
        return payload.video.segments if payload.video is not None else ()
    return evidence_rows(payload)


def _payload_sources(payload: ToolPayload | None, render: RenderRequirement | None):
    rows = tuple(row.source_key for row in _result_rows(payload))
    if isinstance(payload, AssetInspection):
        return source_keys((*rows, *(key for item in payload.observations for key in item.sources),
                            *(render.sources if render else ())))
    return source_keys(rows)


def tool_result_digest(disposition, payload: ToolPayload | None) -> str:
    return digest({"disposition": disposition, "payload": payload.model_dump(mode="json") if payload else None})


def _result(read: _PreparedRead, event_id: str, disposition, payload: ToolPayload | None = None) -> EvidenceResult:
    action = read.action
    return ToolResult[read.payload_type](
        key=action.key, action_id=action.action_id, event_id=event_id, disposition=disposition,
        payload=payload, source_keys=_payload_sources(payload, read.render),
        digest=tool_result_digest(disposition, payload),
    )


def _asset_disposition(payload: AssetInspection):
    if any(item.status == "ambiguous" for item in payload.observations):
        return "ambiguous"
    if payload.needs or any(item.status == "unavailable" and item.cue == "audio_content"
                            for item in payload.observations):
        return "empty"
    if payload.selector.cue.casefold() in {"copy", "cta"} and any(
        item.cue == payload.selector.cue.casefold() and item.status == "unavailable"
        for item in payload.observations
    ):
        return "empty"
    return "found"


def _payload_disposition(payload: ToolPayload):
    return _asset_disposition(payload) if isinstance(payload, AssetInspection) else evidence_disposition(payload)


class _InvalidResult(ValueError):
    pass


def _validate_result(read: _PreparedRead, result: EvidenceResult, event_id: str, raw: EvidenceBundle) -> None:
    action = read.action
    result.require_action(action)
    payload = result.payload
    if (result.event_id != event_id or result.usage_ids or result.next_evidence_needs
            or result.source_keys != _payload_sources(payload, read.render)
            or result.digest != tool_result_digest(result.disposition, payload)
            or any(key.reported_on is not None and key.reported_on > raw.key.as_of for key in result.source_keys)):
        raise _InvalidResult
    if payload is None:
        if result.disposition not in {"denied", "transient_error", "fatal_error"}:
            raise _InvalidResult
        return
    if type(payload) is not read.payload_type or result.disposition != _payload_disposition(payload):
        raise _InvalidResult
    rows = _result_rows(payload)
    if any(
        row.owner != raw.key
        or any(day is not None and day > raw.key.as_of for day in (
            getattr(row.payload, "reported_on", None), getattr(row.payload, "delivery_date", None),
        ))
        or row.digest != digest({"table": row.source_key.source, "row": row.payload.model_dump(mode="json")})
        for row in rows
    ):
        raise _InvalidResult
    args = action.args
    if isinstance(payload, ReferenceResult):
        if payload.purpose != args.purpose or any(
            (args.delivery_id is not None and match.delivery.payload.delivery_id != args.delivery_id)
            or (args.brand is not None and (
                match.ad.role != "peer" or match.ad.payload.brand.translate(_ASCII_FOLD) != args.brand
            ))
            for match in payload.matches
        ):
            raise _InvalidResult
    elif isinstance(payload, ComparisonResult):
        known = (*raw.assignments, *raw.deliveries, *raw.ads, *raw.outcomes, *raw.reviews)
        expected = tuple(row for row in raw.assignments if row.payload.comparison_id == args.comparison_id)
        if payload.comparison_id != args.comparison_id or payload.members != expected or any(
            row not in known for row in rows
        ):
            raise _InvalidResult
    elif isinstance(payload, SegmentResult):
        peer = _references(raw).get(args.delivery_id)
        intervals = tuple(sorted({(row.payload.segment_start_ms, row.payload.segment_end_ms) for row in rows}))
        if (payload.delivery_id != args.delivery_id or payload.intervals_ms != intervals
                or any(row.delivery_id != args.delivery_id or row.payload.delivery_id != args.delivery_id
                       or row.role != (peer.delivery.role if peer else "client") for row in rows)):
            raise _InvalidResult
    else:
        view = "proposed" if read.render else "served" if args.delivery_id is not None else "asset"
        known_rows = (*raw.ads, *raw.deliveries, *raw.scopes, *raw.segments, *(
            row for match in raw.references for row in (match.ad, match.delivery, match.scope)
        ), *(read.peer_segments.segments if read.peer_segments else ()))
        permitted = {row.source_key for row in known_rows}
        for item in payload.observations:
            for key in item.sources:
                if key not in permitted and not (
                    key.source == "visual_review" and item.recorded_by is not None and payload.asset is not None
                    and key.native_key == (payload.asset.content_digest, item.recorded_by)
                ):
                    raise _InvalidResult
        if (payload.key != raw.key or payload.selector != args or payload.view != view
                or (payload.ad_id, payload.delivery_id) != (args.ad_id, args.delivery_id)
                or (read.render is not None and payload.scope_id != read.render.pair.scope_id)):
            raise _InvalidResult


class CaseTools:
    """One case reader. Admit changes only after validating an on-time result."""

    def __init__(self, context: CaseContext):
        self._context = context
        self._reader = context._new_reader()
        bound = context.binding
        policy = context._batch.config
        self._binding_digest = digest({
            "request": _object_digest(bound.request), "brief": bound.brief.digest,
            "release": bound.evidence_fingerprint, "split": bound.split,
            "config_version": policy.config_version, "policy_version": policy.policy_version,
            "policy": _object_digest(policy.policy),
        })

    @property
    def binding_digest(self) -> str:
        return self._binding_digest

    def baseline(self, deadline, clock) -> EvidenceBundle:
        trial = self._reader.fork()
        bound = self._context.binding
        self._context._require_key(bound.key)
        with trial.read_deadline(deadline, clock):
            raw = trial.collect(bound.request, bound.brief)
        raw = EvidenceBundle.model_validate(raw)
        if (raw.key != bound.key or raw.request != bound.request or raw.brief != bound.brief
                or raw.references or raw.segments):
            raise EvidenceIntegrityError("baseline differs from the bound case")
        if clock() >= deadline:
            raise TimeoutError
        self._reader = trial
        return raw

    def prepare(self, request: ReadRequest, raw: EvidenceBundle, segments: dict[str, SegmentResult]) -> _PreparedRead:
        self._context._require_key(raw.key)
        bound = self._context.binding
        args = request.args
        tool, payload_type = _SCHEMAS[type(args)]
        relevant = ()
        requirement = peer_segments = None
        denied = False
        references = _references(raw)
        if isinstance(args, ResolveReferenceArgs) and args.brand is not None:
            # SQLite NOCASE folds ASCII only. Keep the application's lookup semantics.
            args = args.model_copy(update={"brand": args.brand.translate(_ASCII_FOLD)})
        elif isinstance(args, ExpandComparisonArgs):
            members = tuple(row.digest for row in raw.assignments if row.payload.comparison_id == args.comparison_id)
            relevant = members
            denied = not members
        elif isinstance(args, (PlayedSegmentsArgs, InspectAssetArgs)):
            peer = references.get(args.delivery_id)
            delivery = next((row for row in raw.deliveries if row.delivery_id == args.delivery_id), None)
            if delivery is None and peer is not None:
                delivery = peer.delivery
            relevant = (delivery.digest,) if delivery else ()
            if isinstance(args, PlayedSegmentsArgs):
                denied = delivery is None
            else:
                ads = (*raw.ads, *(match.ad for match in references.values()))
                ad = next((row for row in ads if row.payload.ad_id == args.ad_id), None)
                denied = ad is None or args.delivery_id is not None and (
                    delivery is None or delivery.payload.ad_id != args.ad_id
                )
                segment_result = segments.get(args.delivery_id)
                if ad is not None:
                    relevant += (ad.digest,)
                if segment_result is not None:
                    relevant += (_object_digest(segment_result),)
                    if delivery is not None and delivery.role == "peer":
                        peer_segments = segment_result
                if request.render_requirement_id is not None and not denied:
                    if delivery is not None and delivery.role == "client":
                        pair = Pair(scope_id=delivery.payload.scope_id, ad_id=args.ad_id)
                        requirements = rules.creative_requirements(bound.clauses, authority.resolve(raw, bound.clauses))
                        requirement = next((item for item in requirements
                                            if item.requirement_id == request.render_requirement_id
                                            and item.pair == pair and item.mode in {"crop", "full"}), None)
                    denied = requirement is None
        identity = digest({
            "binding": self._binding_digest, "tool": tool, "version": "1",
            "args": args.model_dump(mode="json"), "relevant": relevant,
            "render_id": request.render_requirement_id,
            "render": _object_digest(requirement) if requirement else None,
        })
        action = _ACTION.validate_python({
            "key": bound.key, "tool": tool, "args": args, "action_id": identity, "version": "1",
            "required": request.required, "reason": request.reason,
            "obligation_ids": request.obligation_ids, "prerequisite_event_ids": request.prerequisite_event_ids,
            "attempt": 1,
        })
        return _PreparedRead(action, payload_type, requirement, peer_segments, denied)

    def dispatch(self, read: _PreparedRead, raw: EvidenceBundle, *, event_id: str,
                 deadline, clock) -> tuple[EvidenceResult, ReadIssue | None]:
        self._context._require_key(read.action.key)
        self._context._require_key(raw.key)
        if clock() >= deadline:
            return _result(read, event_id, "fatal_error"), "timeout"
        if read.denied:
            return _result(read, event_id, "denied"), "denied"
        trial = self._reader.fork()
        issue = None
        try:
            action = read.action
            if isinstance(action.args, InspectAssetArgs):
                def check_deadline():
                    if clock() >= deadline:
                        raise TimeoutError

                inspection = self._context._asset_inspector().inspect_asset(
                    action.args, raw, prospective=read.render, peer_segments=read.peer_segments,
                    check_deadline=check_deadline,
                )
                result = _result(read, event_id, _asset_disposition(inspection), inspection)
            else:
                with trial.read_deadline(deadline, clock):
                    result = trial.run_tool(action, event_id=event_id)
                result = ToolResult[read.payload_type].model_validate(result)
            _validate_result(read, result, event_id, raw)
        except TimeoutError:
            issue = "timeout"
        except (EvidenceDenied, CreativeAccessError):
            issue = "denied"
        except CreativeReadError:
            issue = "media_unavailable"
        except EvidenceIntegrityError:
            issue = "integrity"
        except EvidenceIOError as exc:
            issue = "transient_io" if exc.transient else "integrity"
        except ValueError:
            issue = "invalid_result"
        if clock() >= deadline:
            issue = "timeout"
        if issue:
            disposition = {"denied": "denied", "transient_io": "transient_error"}.get(issue, "fatal_error")
            return _result(read, event_id, disposition), issue
        if result.disposition in {"found", "empty", "ambiguous"}:
            self._reader = trial
        elif result.disposition == "transient_error":
            issue = "transient_io"
        elif result.disposition == "denied":
            issue = "denied"
        else:
            issue = "integrity"
        return result, issue
