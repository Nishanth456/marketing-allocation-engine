"""Discover authorized evidence dependencies and close them before evaluation."""

from dataclasses import dataclass, replace
import re
from typing import Literal

from . import authority, rules
from .api import CaseContext
from .contracts import (
    Ad, AssetInspection, ComparisonResult, EvidenceBundle, ExpandComparisonArgs, InspectAssetArgs,
    PlayedSegmentsArgs, Policy, ReferenceResult, RenderRequirement, ResolveReferenceArgs, SegmentResult, SourceKey,
)
from .orchestration import CaseInvestigation, InvestigationLimits, InvestigationSnapshot, ReadRecord
from .tools import ReadRequest, ToolArgs, source_keys


_COMPLETED = re.compile(
    r"\b(?:both (?:completed )?arms|(?:completed|historical|finished|recorded) (?:test|trial|readout|comparison|A/B)"
    r"|comparison actually establish|assigned-arm readout)\b", re.I,
)
_CHANGE = re.compile(r"\b(?:caption|copy|creative|CTA|video|playback|image|asset|translation|attachment)\b", re.I)
_VISIBLE = re.compile(
    r"\b(?:look at (?:the framing|actual)|check (?:what played|the address visible|the actual)|"
    r"inspect (?:the )?(?:actual |delivered |served )?(?:image|video|creative|copy|asset)|"
    r"visible (?:address|cue)|actual (?:creative|clips?|product image))\b", re.I,
)
_PEER_ASK = re.compile(r"\b(?:actual peer creative|peer creative|borrow that angle)\b", re.I)
_BRAND_CREATIVE = re.compile(
    r"^([A-Z][\w.-]*(?: [A-Z][\w.-]*)*)['’]s ([^.!?]+?) ad mentions ([^.!?,]+?)(?: alongside|[.!?,])",
    re.M,
)


@dataclass(frozen=True, slots=True)
class EvidenceObligation:
    obligation_id: str
    kind: Literal["baseline", "comparison", "reference", "playback", "creative"]
    status: Literal["satisfied", "unavailable", "unresolved", "skipped", "failed"]
    reason: str
    sources: tuple[SourceKey, ...]
    selector: ToolArgs | None = None
    event_id: str | None = None
    required: bool = True


@dataclass(frozen=True, slots=True)
class ReferenceFinding:
    selector: str
    ad_ids: tuple[str, ...]
    delivery_ids: tuple[str, ...]
    described_ad_id: str | None
    ambiguous: bool
    sources: tuple[SourceKey, ...]


@dataclass(frozen=True, slots=True)
class EvidenceCompletion:
    snapshot: InvestigationSnapshot
    policy: Policy
    obligations: tuple[EvidenceObligation, ...]
    reference_findings: tuple[ReferenceFinding, ...]
    comparison_ids: tuple[str, ...]
    treatment_comparison_ids: tuple[str, ...]
    limits: InvestigationLimits

    @property
    def inspections(self) -> tuple[AssetInspection, ...]:
        return tuple(record.result.payload for record in self.snapshot.attempts
                     if record.issue is None and isinstance(record.result.payload, AssetInspection))


@dataclass(frozen=True, slots=True)
class _Target:
    ad_id: str
    delivery_id: str | None
    cue: str
    reason: str
    sources: tuple[SourceKey, ...]
    parents: tuple[str, ...] = ()
    render: RenderRequirement | None = None


def _clause_source(clause) -> SourceKey:
    return SourceKey(source="clause", native_key=(clause.source_id, clause.clause_id),
                     reported_on=clause.reported_on, effective_on=clause.effective_on)


def _visible_clause(clause, raw: EvidenceBundle) -> bool:
    return all(day is None or day <= raw.key.as_of for day in (clause.reported_on, clause.effective_on)) and (
        clause.effective_until is None or raw.key.as_of <= clause.effective_until
    )


def _word_phrase(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _described_ad(result: ReferenceResult, descriptors: tuple[str, str]) -> str | None:
    phrases = tuple(f" {_word_phrase(part)} " for part in descriptors)
    ids = {match.ad.payload.ad_id for match in result.matches
           if all(phrase in f" {_word_phrase(match.ad.payload.ad_copy or '')} " for phrase in phrases)}
    return next(iter(ids)) if len(ids) == 1 else None


def _video(ad: Ad) -> bool:
    return any(path.strip().lower().endswith(".mp4") for path in ad.media_path.splitlines())


def _cue(question: str) -> str:
    if re.search(r"\b(?:cup composition|featured flavor)\b", question, re.I):
        return "cup composition"
    if re.search(r"\b(?:store address|address visible)\b", question, re.I):
        return "other store address"
    return "metadata"


class _Completion:
    def __init__(self, context: CaseContext, limits: InvestigationLimits):
        self.state = CaseInvestigation(context, limits)
        self.limits = limits
        self.binding = context.binding
        self.policy = context._batch.config.policy
        self.raw = self.state.snapshot.evidence
        self.baseline = self.state.snapshot.events[-1]
        self.clauses = tuple(clause for clause in self.binding.clauses.clauses
                             if clause.source_id == self.raw.key.case_id and _visible_clause(clause, self.raw))
        self.obligations: list[EvidenceObligation] = []
        self.references: list[ReferenceFinding] = []
        self.targets: dict[tuple[str, str | None, str | None], _Target] = {}
        self.comparisons: list[str] = []
        self.treatments: list[str] = []
        self.request_key = SourceKey(source="request", native_key=(self.raw.key.case_id,))
        self.brief_key = SourceKey(source="brief", native_key=(self.raw.key.campaign_id,))
        self.ads = {row.payload.ad_id: row.payload for row in self.raw.ads}
        self.deliveries = {row.payload.delivery_id: row for row in self.raw.deliveries}

    def _note(self, identifier, kind, status, reason, sources, *, selector=None, event_id=None, required=True):
        self.obligations.append(EvidenceObligation(
            identifier, kind, status, reason, source_keys(sources), selector, event_id, required,
        ))

    def _baseline(self) -> None:
        request = self.raw.request
        for name, reason, kinds in (
            ("primary", f"Read the brief and delivery reports for {request.objective} on {request.success_event}.",
             {"goal", "qualifying_definition", "economics", "minimum_outcomes"}),
            ("secondary", f"Read the qualifying series for {request.secondary_metric} and the request limit.",
             {"secondary_limit", "condition"}),
            ("eligibility", "Read case scopes, applicable placement limits and stated approval conditions.",
             {"eligibility", "offer", "authority", "shared_cap", "allocation"}),
        ):
            self._note(f"baseline:{name}", "baseline", "satisfied", reason, (
                self.request_key, self.brief_key, *(_clause_source(c) for c in self.clauses if c.kind in kinds),
            ), event_id=self.baseline.event_id)
        for clause in self.clauses:
            if clause.kind == "test_trigger":
                self._note(f"trigger:{clause.clause_id}", "baseline", "satisfied",
                           "Collect the observed series for the stated test trigger; evaluate it after freezing.",
                           (_clause_source(clause),), event_id=self.baseline.event_id)

    def _read(self, identifier, kind, args, reason, sources, *, parents=(), render=None, required=True):
        self.state.enqueue(ReadRequest(
            args=args, required=required, reason=reason, obligation_ids=(identifier,),
            prerequisite_event_ids=tuple(dict.fromkeys(parents)),
            render_requirement_id=render.requirement_id if render else None,
        ))
        if not required and not self.state.begin_optional_round():
            self._note(identifier, kind, "skipped", reason, sources, selector=args, required=False)
            return None
        record = self.state.step()
        if self.state.snapshot.failure is not None:
            self.state.freeze()  # Raises the typed technical failure.
        if record is None:
            self._note(identifier, kind, "skipped", reason, sources, selector=args, required=required)
            return None
        disposition = record.result.disposition
        status = {
            "found": "satisfied", "empty": "unavailable", "ambiguous": "unresolved",
            "denied": "unresolved", "transient_error": "failed", "fatal_error": "failed",
        }[disposition]
        self._note(identifier, kind, status, reason, (*sources, *record.result.source_keys), selector=args,
                   event_id=record.result.event_id, required=required)
        return record

    def _target(self, target: _Target) -> None:
        identity = (target.ad_id, target.delivery_id, target.render.requirement_id if target.render else None)
        old = self.targets.get(identity)
        if old is not None:
            if old.cue == "metadata" and target.cue != "metadata":
                old = replace(old, cue=target.cue)
            target = replace(old, reason=" ".join(dict.fromkeys((old.reason, target.reason))),
                             sources=source_keys((*old.sources, *target.sources)),
                             parents=tuple(dict.fromkeys((*old.parents, *target.parents))))
        self.targets[identity] = target

    def _references(self) -> tuple[ReadRecord, ReferenceFinding, str] | None:
        question = self.raw.request.question
        clauses = tuple(clause for clause in self.clauses if clause.kind == "reference")
        by_delivery = {}
        for clause in clauses:
            for identifier in clause.member_ids:
                if identifier.startswith("delivery_"):
                    by_delivery.setdefault(identifier, []).append(_clause_source(clause))
        for identifier, sources in sorted(by_delivery.items()):
            if identifier in self.deliveries:
                self._note(f"reference:{identifier}", "reference", "satisfied", "Use the named visible client delivery.",
                           (*sources, self.deliveries[identifier].source_key), event_id=self.baseline.event_id)
                continue
            record = self._read(f"reference:{identifier}", "reference",
                                ResolveReferenceArgs(delivery_id=identifier, purpose="benchmark"),
                                "Retrieve the exact reference named in the request.", sources)
            payload = record.result.payload
            if isinstance(payload, ReferenceResult):
                ad_ids = tuple(sorted({match.ad.payload.ad_id for match in payload.matches}))
                self.references.append(ReferenceFinding(
                    identifier, ad_ids, tuple(match.delivery.payload.delivery_id for match in payload.matches),
                    None, payload.ambiguous, record.result.source_keys,
                ))
                if _PEER_ASK.search(question):
                    for match in payload.matches:
                        # Literal copy already supports a text observation. Read media for explicitly
                        # requested visual facts or where the catalog supplies no usable copy.
                        ad = match.ad.payload
                        if ad.media_path and (_VISIBLE.search(question) or not (ad.ad_copy or "").strip()):
                            self.ads[ad.ad_id] = ad
                            self.deliveries[match.delivery.payload.delivery_id] = match.delivery
                            self._target(_Target(ad.ad_id, match.delivery.payload.delivery_id, _cue(question),
                                                 "Inspect the admitted peer creative for the requested detail.",
                                                 (*sources, match.ad.source_key), (record.result.event_id,)))
        description = _BRAND_CREATIVE.search(question) if _PEER_ASK.search(question) and not by_delivery else None
        if description is None:
            if not by_delivery and any("benchmark" in clause.span.text.casefold() for clause in clauses):
                self._note("reference:unbound", "reference", "unresolved",
                           "No exact reference selector could be bound from the request.",
                           tuple(_clause_source(clause) for clause in clauses))
            return None
        brand, theme, hook = description.groups()
        sources = (self.request_key, *(_clause_source(clause) for clause in clauses))
        record = self._read(f"reference:{brand}", "reference", ResolveReferenceArgs(brand=brand, purpose="benchmark"),
                            "Look up the named peer to establish the available benchmark identities.", sources)
        if not isinstance(record.result.payload, ReferenceResult):
            return None
        payload = record.result.payload
        finding = ReferenceFinding(
            brand, tuple(sorted({match.ad.payload.ad_id for match in payload.matches})),
            tuple(match.delivery.payload.delivery_id for match in payload.matches),
            _described_ad(payload, (theme, hook)), payload.ambiguous, record.result.source_keys,
        )
        self.references.append(finding)
        return record, finding, brand

    def _comparison_reads(self) -> None:
        groups = {}
        for row in self.raw.assignments:
            groups.setdefault(row.payload.comparison_id, []).append(row)
        named = {identifier for clause in self.clauses if clause.kind == "comparison"
                 for identifier in clause.member_ids if identifier.startswith("ab-test_")}
        explicit = bool(_COMPLETED.search(self.raw.request.question))
        clauses = tuple(_clause_source(clause) for clause in self.clauses if clause.kind == "comparison")
        for identifier in sorted(named - groups.keys()):
            self._note(f"comparison:{identifier}", "comparison", "unavailable",
                       "The named comparison has no admitted assignments at the cutoff.", clauses or (self.request_key,))
        if explicit and not groups and not named:
            self._note("comparison:absent", "comparison", "unavailable",
                       "The requested completed comparison has no visible assignments.", clauses or (self.request_key,))
        for identifier, rows in sorted(groups.items()):
            if named and identifier not in named:
                continue
            self.comparisons.append(identifier)
            sources = (*clauses, *(row.source_key for row in rows))
            creative = any(_CHANGE.search(row.payload.changed_element) for row in rows)
            if len({row.payload.arm_id for row in rows}) < 2:
                self._note(f"comparison:{identifier}", "comparison", "unavailable",
                           "Visible assignment evidence does not establish two arms.", sources)
                continue
            if not creative and not explicit and identifier not in named:
                self._note(f"comparison:{identifier}", "comparison", "satisfied",
                           "The baseline contains the scoped assignment and performance records.", sources,
                           event_id=self.baseline.event_id)
                continue
            record = self._read(f"comparison:{identifier}", "comparison", ExpandComparisonArgs(comparison_id=identifier),
                                "Bind the recorded completed design and both arm memberships.", sources)
            payload = record.result.payload
            if not creative or not isinstance(payload, ComparisonResult) or not payload.complete:
                continue
            self.treatments.append(identifier)
            for row in payload.deliveries:
                self._target(_Target(row.payload.ad_id, row.payload.delivery_id, _cue(self.raw.request.question),
                                     "Inspect the served creative for the recorded comparison arm.",
                                     (row.source_key, *sources), (record.result.event_id,)))

    def _render_and_named_reads(self) -> None:
        selected = authority.resolve(self.raw, self.binding.clauses)
        eligible = {row.payload.scope_id for row in self.raw.scopes if row.payload.eligible}
        for term in rules.creative_requirements(self.binding.clauses, selected):
            if term.pair.scope_id not in eligible:
                self._note(term.requirement_id, "creative", "skipped", "The placement scope is ineligible.", term.sources)
                continue
            rows = tuple(row for row in self.raw.deliveries if
                         (row.payload.scope_id, row.payload.ad_id) == (term.pair.scope_id, term.pair.ad_id))
            if not rows or term.mode == "unresolved":
                self._note(term.requirement_id, "creative", "unresolved",
                           "The current creative term lacks an exact supported selector or render.", term.sources)
                continue
            for row in rows if term.mode == "video" else rows[:1]:
                ad, delivery = row.payload.ad_id, row.payload.delivery_id
                cue = term.required_cue or "other store address"
                if term.mode == "video":
                    current = self.targets.get((ad, delivery, None))
                    if current is not None:
                        self.targets[ad, delivery, None] = replace(current, cue=cue)
                self._target(_Target(ad, delivery, cue, "Inspect the render required by the governing placement term.",
                                     (*term.sources, row.source_key), (), term if term.mode != "video" else None))
        visual = tuple(clause for clause in self.clauses if _VISIBLE.search(clause.span.text)
                       and not _PEER_ASK.search(clause.span.text))
        if visual:
            named = {value for clause in visual for value in clause.member_ids if value.startswith(("ad_", "delivery_"))}
            sources = tuple(_clause_source(clause) for clause in visual)
            rows = tuple(row for row in self.raw.deliveries if (
                row.payload.ad_id in named or row.payload.delivery_id in named if named
                else row.payload.scope_id in eligible
            ))
            if not rows:
                self._note("creative:unbound", "creative", "unresolved",
                           "The requested creative cannot be linked to an admitted delivery.", sources)
            for row in rows:
                self._target(_Target(row.payload.ad_id, row.payload.delivery_id, _cue(self.raw.request.question),
                                     "Check the actual creative detail named in the request.", (row.source_key, *sources)))

    def _inspect_targets(self) -> None:
        windows = {}
        for target in self.targets.values():
            identifier = target.delivery_id
            if (identifier is not None and target.render is None and _video(self.ads[target.ad_id])
                    and identifier not in windows):
                record = self._read(f"playback:{identifier}", "playback", PlayedSegmentsArgs(delivery_id=identifier),
                                    "Establish the exact original-file intervals served for this delivery.",
                                    target.sources, parents=target.parents)
                if isinstance(record.result.payload, SegmentResult):
                    windows[identifier] = record.result.event_id
        for target in self.targets.values():
            parents = target.parents
            if target.render is None and target.delivery_id in windows:
                parents = (*parents, windows[target.delivery_id])
            identifier = target.render.requirement_id if target.render else f"creative:{target.ad_id}:{target.delivery_id}"
            self._read(identifier, "creative", InspectAssetArgs(
                ad_id=target.ad_id, delivery_id=target.delivery_id, cue=target.cue,
            ), target.reason, target.sources, parents=parents, render=target.render)

    def _optional_peer(self, branch) -> None:
        if branch is None:
            return
        origin, finding, brand = branch
        if not finding.ambiguous or finding.described_ad_id is None:
            return
        # The literal description has one creative match but several observed deliveries.
        # An inspiration lookup admits that catalog for local verification without picking a benchmark.
        record = self._read(f"peer-creative:{brand}", "reference", ResolveReferenceArgs(brand=brand, purpose="inspiration"),
                            "Admit the creative identified by the literal peer description for local verification.",
                            finding.sources, parents=(origin.result.event_id,), required=False)
        if record is None or not isinstance(record.result.payload, ReferenceResult):
            return
        if any(match.ad.payload.ad_id == finding.described_ad_id for match in record.result.payload.matches):
            self._read(f"peer-asset:{finding.described_ad_id}", "creative", InspectAssetArgs(
                ad_id=finding.described_ad_id, cue="copy",
            ), "Verify the uniquely described peer copy at the catalog level.", finding.sources,
                       parents=(record.result.event_id,), required=False)

    def run(self) -> EvidenceCompletion:
        self._baseline()
        branch = self._references()
        self._comparison_reads()
        self._render_and_named_reads()
        self._inspect_targets()
        self._optional_peer(branch)
        return EvidenceCompletion(self.state.freeze(), self.policy, tuple(self.obligations), tuple(self.references),
                                  tuple(self.comparisons), tuple(self.treatments), self.limits)


def complete_evidence(context: CaseContext, limits: InvestigationLimits = InvestigationLimits()) -> EvidenceCompletion:
    """Close the supported evidence graph using the existing bounded reader."""
    return _Completion(context, limits).run()
