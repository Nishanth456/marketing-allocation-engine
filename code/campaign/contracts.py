"""Strict, immutable messages for the campaign agent.

Adapters parse CSV and JSON transport values before validating these models.
"""

from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)


REQUEST_HEADER = (
    "case_id", "campaign_id", "question", "as_of", "decision_deadline",
    "budget_usd", "objective", "success_event", "outcome_value_usd",
    "incentive_cost_usd", "secondary_metric", "secondary_operator",
    "secondary_limit_pct",
)
OUTPUT_HEADER = (
    "case_id", "allocations_json", "unallocated_budget_usd",
    "decision_metrics_json", "creative_recommendations_json", "comparisons_json",
    "evidence_refs_json", "rationale",
)
REQUEST_FILES = {
    "scored": "marketing_requests.csv",
    "sample": "sample_marketing_requests.csv",
}
PROJECT_API_CEILING_USD = Decimal("100")
PLANNED_API_CEILING_USD = Decimal("95")


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, validate_default=True,
        revalidate_instances="always", allow_inf_nan=False,
    )


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not value or any(
        ch.isspace() or not ch.isprintable() for ch in value
    ):
        raise ValueError("expected an exact, nonblank identifier")
    return value


def _nonblank(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected nonblank text")
    return value


def _date(value: object) -> date:
    if type(value) is date:
        return value
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("expected an ISO calendar date (YYYY-MM-DD)")
    return date.fromisoformat(value)


def _decimal(value: object) -> Decimal:
    if type(value) is int:
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("expected a finite Decimal or integer")
    return value


def decimal_from_text(value: str) -> Decimal:
    """Parse a required decimal CSV cell. The caller handles an absent value."""
    if not isinstance(value, str) or not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("expected a decimal number")
    try:
        return _decimal(Decimal(value))
    except InvalidOperation as exc:
        raise ValueError("invalid decimal number") from exc


def _cash(value: object) -> Decimal:
    number = _decimal(value)
    if number and number.as_tuple().exponent < -2:
        digits = number.as_tuple().digits
        excess = -number.as_tuple().exponent - 2
        if excess >= len(digits) or any(digits[-excess:]):
            raise ValueError("USD cash must be representable in whole cents")
    return number


def _path(value: object) -> Path:
    if isinstance(value, Path):
        return value
    return Path(_nonblank(value))


ID = Annotated[str, BeforeValidator(_identifier)]
Text = Annotated[str, BeforeValidator(_nonblank)]
Date = Annotated[date, BeforeValidator(_date)]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$", min_length=64, max_length=64)]
PathValue = Annotated[Path, BeforeValidator(_path)]
Count = Annotated[int, Field(ge=0)]
Cents = Count
Positive = Annotated[int, Field(gt=0)]
Number = Annotated[Decimal, BeforeValidator(_decimal)]
NonnegativeNumber = Annotated[Number, Field(ge=0)]
SignedUSD = Annotated[Decimal, BeforeValidator(_cash)]
USD = Annotated[SignedUSD, Field(ge=0)]
Pct = Annotated[Number, Field(ge=0, le=100)]
Operator = Literal["<=", ">="]
Objective = Literal["cost_per_outcome", "max_confirmed_outcomes", "net_value"]
Split = Literal["scored", "sample"]
Effort = Literal["minimal", "low", "medium", "high"]


class Policy(Contract):
    scope_cap_mode: Literal["omit_missing", "block_missing"] = "omit_missing"
    projection_mode: Literal["linear_when_supported", "explicit_only"] = "linear_when_supported"


class RunConfig(Contract):
    dataset: PathValue
    output: PathValue
    run_dir: PathValue
    split: Split = "scored"
    config_version: ID = "1"
    policy_version: ID = "1"
    policy: Policy = Policy()
    mode: Literal["off", "live"] = "off"
    approved_model_ids: tuple[ID, ...] = ()
    effort: Effort = "minimal"
    ledger: PathValue | None = None
    cumulative_ceiling_usd: USD = PROJECT_API_CEILING_USD
    planned_ceiling_usd: USD = PLANNED_API_CEILING_USD

    @model_validator(mode="after")
    def validate_config(self):
        if self.mode != "off":
            raise ValueError("live inference is disabled")
        if self.planned_ceiling_usd > min(PLANNED_API_CEILING_USD, self.cumulative_ceiling_usd):
            raise ValueError(f"planned ceiling exceeds the configured limit or USD {PLANNED_API_CEILING_USD}")
        if self.cumulative_ceiling_usd > PROJECT_API_CEILING_USD:
            raise ValueError(f"cumulative ceiling cannot exceed USD {PROJECT_API_CEILING_USD}")
        _unique(self.approved_model_ids, "approved model IDs")
        if self.output.suffix.lower() != ".csv":
            raise ValueError("output must be a CSV file")
        dataset, output, run_dir = (
            path.resolve() for path in (self.dataset, self.output, self.run_dir)
        )
        if output.suffix.lower() != ".csv":
            raise ValueError("resolved output must be a CSV file")
        paths = (dataset, output, run_dir)
        if self.ledger is not None:
            paths += (self.ledger.resolve(),)
        for i, left in enumerate(paths):
            for right in paths[i + 1:]:
                if paths_overlap(left, right):
                    raise ValueError("dataset, output, run directory and ledger must be disjoint")
        return self

    @property
    def request_file(self) -> Path:
        return self.dataset / REQUEST_FILES[self.split]


def paths_overlap(left: Path, right: Path) -> bool:
    return left.is_relative_to(right) or right.is_relative_to(left)


T = TypeVar("T")


def _unique(values: tuple[T, ...], label: str) -> None:
    if len(set(values)) != len(values):
        raise ValueError(f"duplicate {label}")


class CaseKey(Contract):
    case_id: ID
    campaign_id: ID
    as_of: Date


class Pair(Contract):
    scope_id: ID
    ad_id: ID


class CandidatePair(Contract):
    key: CaseKey
    pair: Pair
    role: Literal["client"] = "client"


class MarketingRequest(CaseKey):
    question: Text
    decision_deadline: Date
    budget_usd: USD
    objective: Objective
    success_event: ID
    outcome_value_usd: USD | None
    incentive_cost_usd: USD | None
    secondary_metric: ID
    secondary_operator: Operator
    secondary_limit_pct: Pct

    @model_validator(mode="after")
    def validate_deadline(self):
        if self.decision_deadline < self.as_of:
            raise ValueError("decision_deadline precedes as_of")
        return self

    @property
    def key(self) -> CaseKey:
        return CaseKey(case_id=self.case_id, campaign_id=self.campaign_id, as_of=self.as_of)


def validate_request_ids(requests: tuple[MarketingRequest, ...]) -> None:
    _unique(tuple(request.case_id for request in requests), "case IDs")


class Span(Contract):
    start: Count
    end: Positive
    text: Text

    @model_validator(mode="after")
    def validate_span(self):
        if self.end - self.start != len(self.text):
            raise ValueError("span length disagrees with its text")
        return self


class CampaignBrief(Contract):
    campaign_id: ID
    path: PathValue
    digest: Digest
    raw_text: Text
    goal: Text
    audience: Text
    qualifying_definition: Text
    primary: Text
    total_budget_usd: USD
    test_allowance_text: Text | None
    deadline_text: Text | None
    source_spans: tuple[Span, ...]

    @model_validator(mode="after")
    def validate_source(self):
        if self.path.anchor or ".." in self.path.parts or self.path == Path("."):
            raise ValueError("brief path must be relative to the dataset")
        if any(self.raw_text[span.start:span.end] != span.text for span in self.source_spans):
            raise ValueError("brief span disagrees with raw text")
        return self


class ClauseSource(Contract):
    source_id: ID
    source_type: Literal["request", "brief", "visible"]
    digest: Digest
    raw_text: Text

    @model_validator(mode="after")
    def validate_digest(self):
        if sha256(self.raw_text.encode("utf-8")).hexdigest() != self.digest:
            raise ValueError("clause source digest disagrees with raw text")
        return self


class ClauseOperand(Contract):
    span: Span
    unit: Literal["USD", "USD_per_qualifying_unit", "USD_per_arm", "USD_setup_fee",
                  "percent", "count", "days", "number"]
    value: Number
    member_id: ID | None = None

    @model_validator(mode="after")
    def validate_unit(self):
        if self.unit.startswith("USD"):
            _cash(self.value)
        if self.unit == "percent" and not 0 <= self.value <= 100:
            raise ValueError("percentage is out of range")
        if self.unit in {"count", "days"} and (
            self.value < 0 or self.value != self.value.to_integral_value()
        ):
            raise ValueError("expected a nonnegative whole count")
        return self


class ClauseCondition(Contract):
    span: Span
    connector: Literal["if", "only if", "unless", "when", "after", "before"]
    operator: Literal["<=", ">=", "=", "<", ">"] | None = None
    operand: ClauseOperand | None = None
    evidence_status: Literal["settled", "pending"] | None = None

    @model_validator(mode="after")
    def validate_comparison(self):
        if (self.operator is None) != (self.operand is None):
            raise ValueError("a predicate comparison needs both an operator and an operand")
        return self


class CalendarDay(Contract):
    month: Annotated[int, Field(ge=1, le=12)]
    day: Annotated[int, Field(ge=1, le=31)]

    @model_validator(mode="after")
    def validate_day(self):
        date(2000, self.month, self.day)
        return self


class Clause(Contract):
    clause_id: ID
    source_id: ID
    span: Span
    kind: Literal["goal", "qualifying_definition", "budget", "secondary_limit", "minimum_outcomes",
                  "eligibility", "signed_contribution", "shared_cap", "offer", "economics",
                  "timing", "test_price", "test_deadline", "test_trigger", "test_design",
                  "allocation", "comparison", "creative", "reference", "authority",
                  "answer", "condition", "brief_term", "context", "unknown"]
    level: Literal["pair", "arm", "scope", "group", "portfolio", "test", "audience", "campaign"]
    force: Literal["required", "allowed", "forbidden", "conditional", "explanatory"]
    disposition: Literal["parsed", "context", "unresolved"]
    member_ids: tuple[ID, ...] = ()
    objective: Objective | None = None
    operator: Literal["<=", ">=", "=", "<", ">"] | None = None
    operands: tuple[ClauseOperand, ...] = ()
    condition: ClauseCondition | None = None
    reported_on: Date | None = None
    effective_on: Date | None = None
    effective_until: Date | None = None
    deadline: Date | CalendarDay | None = None
    depends_on: tuple[ID, ...] = ()
    issue: Text | None = None

    @model_validator(mode="after")
    def validate_disposition(self):
        if (self.disposition == "unresolved") != (self.issue is not None):
            raise ValueError("unresolved clauses require an explicit issue")
        return self


class ClauseSet(Contract):
    key: CaseKey
    sources: tuple[ClauseSource, ...]
    clauses: tuple[Clause, ...]

    @model_validator(mode="after")
    def validate_provenance(self):
        _unique(tuple(source.source_id for source in self.sources), "clause source IDs")
        _unique(tuple(clause.clause_id for clause in self.clauses), "clause IDs")
        sources = {source.source_id: source.raw_text for source in self.sources}
        seen: set[str] = set()
        for clause in self.clauses:
            raw = sources.get(clause.source_id)
            spans = [clause.span, *(operand.span for operand in clause.operands)]
            if clause.condition is not None:
                spans.append(clause.condition.span)
                if clause.condition.operand is not None:
                    spans.append(clause.condition.operand.span)
            if raw is None or any(
                span.start < clause.span.start or span.end > clause.span.end
                or raw[span.start:span.end] != span.text for span in spans
            ):
                raise ValueError("clause span does not match source text")
            if not set(clause.depends_on) <= seen:
                raise ValueError("clause dependency must name a preceding clause")
            seen.add(clause.clause_id)
        return self


class ExactRatio(Contract):
    numerator: int
    denominator: Positive


class ScopeRef(Contract):
    scope_id: ID


class Allocation(Contract):
    ad_variant_id: ID
    scope: ScopeRef
    allocation_usd: Annotated[USD, Field(gt=0)]


MetricStatus = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]


class Metric(Contract):
    name: ID
    value: Number | None
    unit: Literal["USD", "count", "percent"]
    status: MetricStatus

    @model_validator(mode="after")
    def validate_value(self):
        if self.value is None:
            if self.status in {"confirmed", "partial_window", "projected"}:
                raise ValueError("metric status requires a numeric value")
            return self
        if self.status in {"pending", "unavailable"}:
            raise ValueError("pending and unavailable metric points must be null")
        if self.unit == "percent" and not 0 <= self.value <= 100:
            raise ValueError("percentage must be between 0 and 100")
        if self.unit == "count" and (self.value < 0 or self.value != self.value.to_integral_value()):
            raise ValueError("count must be a nonnegative integer")
        if self.name == "cost_per_outcome" and self.value < 0:
            raise ValueError("cost per outcome cannot be negative")
        return self


class SecondaryMetric(Metric):
    unit: Literal["percent"]
    operator: Operator
    limit: Pct
    meets_limit: bool | None
    numerator: Count | None = None
    denominator: Count | None = None


class Forecast(Contract):
    offer_id: ID
    projected_count: Count | None = None
    cost_usd: SignedUSD | None = None
    secondary_numerator: Count | None = None
    secondary_denominator: Count | None = None


class Bounds(Contract):
    best_case_pct: Pct | None = None
    worst_case_pct: Pct | None = None
    max_additional_adverse_events: Count | None = None


class DecisionMetrics(Contract):
    ad_variant_id: ID
    scope: ScopeRef
    primary: Metric
    secondary: SecondaryMetric
    spend_usd: USD | None = None
    qualifying_outcomes: Count | None = None
    window: Text | None = None
    delivery_ids: tuple[ID, ...] = ()
    forecast: Forecast | None = None
    bounds: Bounds | None = None


class CreativeRecommendation(Contract):
    ad_variant_id: ID | None
    element: Text
    proposed_change: Text
    reference: Text | None = None
    reason: Text | None = None
    source_id: ID | None = None


class ComparisonBase(Contract):
    arms: Annotated[tuple[Text, ...], Field(min_length=2)]
    varied: tuple[Text, ...]
    held_fixed: tuple[Text, ...]

    @model_validator(mode="after")
    def validate_arms(self):
        _unique(self.arms, "comparison arms")
        return self


class AnalyzedComparison(ComparisonBase):
    status: Literal["analyzed"]
    comparison_id: ID
    arms: Annotated[tuple[ID, ...], Field(min_length=2)]
    finding: Text


class ProposedComparison(ComparisonBase):
    status: Literal["proposed"]
    comparison_id: None
    decision_rule: Text
    estimated_cost_usd: USD | None = None
    available_for_test_usd: USD | None = None
    fits_budget: bool | None = None
    fits_deadline: bool | None = None
    sample_per_arm: Positive | None = None
    readout_date: Date | None = None

    @model_validator(mode="after")
    def validate_cost_fields(self):
        cost_fields = (self.estimated_cost_usd, self.available_for_test_usd, self.fits_budget)
        if any(value is not None for value in cost_fields) and any(value is None for value in cost_fields):
            raise ValueError("priced tests require estimated cost, available budget and budget check")
        return self


Comparison = Annotated[AnalyzedComparison | ProposedComparison, Field(discriminator="status")]


class EvidenceRef(Contract):
    source_id: ID
    detail: Text


class EvidenceCitation(EvidenceRef):
    claim_ids: tuple[ID, ...]
    source_keys: tuple[ID, ...]


class PlanRow(Contract):
    case_id: ID
    allocations_json: tuple[Allocation, ...]
    unallocated_budget_usd: USD
    decision_metrics_json: tuple[DecisionMetrics, ...]
    creative_recommendations_json: tuple[CreativeRecommendation, ...]
    comparisons_json: tuple[Comparison, ...]
    evidence_refs_json: tuple[EvidenceRef, ...]
    rationale: Text

    @model_validator(mode="after")
    def validate_pairs(self):
        _unique(
            tuple((item.scope.scope_id, item.ad_variant_id) for item in self.allocations_json),
            "allocation pairs",
        )
        return self


def _cents(value: Decimal) -> int:
    """Convert validated cash to integer cents without Decimal context rounding."""
    numerator, denominator = value.as_integer_ratio()
    return numerator * 100 // denominator


def validate_row(row: PlanRow, request: MarketingRequest) -> tuple[str, ...]:
    """Check row binding and money at the transport boundary."""
    issues = []
    if row.case_id != request.case_id:
        issues.append("case ID mismatch")
    allocated_cents = sum(_cents(line.allocation_usd) for line in row.allocations_json)
    if allocated_cents + _cents(row.unallocated_budget_usd) != _cents(request.budget_usd):
        issues.append("allocated and unallocated cash do not reconcile with request budget")
    return tuple(issues)


EncodedRow = tuple[str, str, str, str, str, str, str, str]


def row_digest(encoded: EncodedRow) -> str:
    """Hash the eight exact parsed CSV cells in published header order."""
    canonical = json.dumps(encoded, ensure_ascii=False, separators=(",", ":"))
    return sha256(canonical.encode("utf-8")).hexdigest()


class ResolveReferenceArgs(Contract):
    delivery_id: ID | None = None
    brand: Text | None = None
    purpose: Literal["benchmark", "inspiration"]

    @model_validator(mode="after")
    def validate_selector(self):
        if (self.delivery_id is None) == (self.brand is None):
            raise ValueError("provide exactly one reference selector")
        return self


class ExpandComparisonArgs(Contract):
    comparison_id: ID


class PlayedSegmentsArgs(Contract):
    delivery_id: ID


class InspectAssetArgs(Contract):
    ad_id: ID
    delivery_id: ID | None = None
    card: Positive | None = None
    interval_ms: tuple[Count, Count] | None = None
    cue: Text

    @model_validator(mode="after")
    def validate_interval(self):
        if self.interval_ms is not None and self.interval_ms[0] >= self.interval_ms[1]:
            raise ValueError("played interval must have positive duration")
        return self


class ToolAction(Contract):
    key: CaseKey
    action_id: ID
    version: ID
    obligation_ids: tuple[ID, ...]
    prerequisite_event_ids: tuple[ID, ...]
    reason: Text
    required: bool
    attempt: Positive


class ResolveReference(ToolAction):
    tool: Literal["resolve_reference"]
    args: ResolveReferenceArgs


class ExpandComparison(ToolAction):
    tool: Literal["expand_comparison"]
    args: ExpandComparisonArgs


class PlayedSegments(ToolAction):
    tool: Literal["played_segments"]
    args: PlayedSegmentsArgs


class InspectAsset(ToolAction):
    tool: Literal["inspect_asset"]
    args: InspectAssetArgs


Action = Annotated[
    ResolveReference | ExpandComparison | PlayedSegments | InspectAsset,
    Field(discriminator="tool"),
]


class SourceKey(Contract):
    source: ID
    native_key: Annotated[tuple[ID, ...], Field(min_length=1)]
    reported_on: Date | None = None
    effective_on: Date | None = None


ToolDisposition = Literal["found", "empty", "ambiguous", "denied", "transient_error", "fatal_error"]
Payload = TypeVar("Payload", bound=Contract)


class EvidenceRecord(Contract, Generic[Payload]):
    source_key: SourceKey
    owner: CaseKey
    role: Literal["client", "peer"]
    delivery_id: ID | None = None
    settlement_date: Date | None = None
    payload: Payload
    digest: Digest


class ToolResult(Contract, Generic[Payload]):
    key: CaseKey
    action_id: ID
    disposition: ToolDisposition
    payload: Payload | None
    source_keys: tuple[SourceKey, ...]
    digest: Digest
    event_id: ID
    next_evidence_needs: tuple[Action, ...] = ()
    usage_ids: tuple[ID, ...] = ()

    @model_validator(mode="after")
    def validate_result(self):
        if self.disposition == "found" and self.payload is None:
            raise ValueError("found result requires a payload")
        if self.disposition in {"denied", "transient_error", "fatal_error"} and self.payload is not None:
            raise ValueError("failed or denied result cannot carry a payload")
        if any(action.key != self.key for action in self.next_evidence_needs):
            raise ValueError("next action belongs to another case")
        return self

    def require_action(self, action: Action) -> None:
        if (self.key, self.action_id) != (action.key, action.action_id):
            raise ValueError("tool result identity mismatch")


class Scope(Contract):
    scope_id: ID
    case_id: ID | None
    country: Text
    region: str | None
    audience: Text
    platform: Text
    channel: Text
    device: str | None
    os: str | None
    language: str | None
    age_band: str | None
    eligible: bool | None
    max_spend_usd: USD | None

    @model_validator(mode="after")
    def validate_role(self):
        if (self.case_id is None) != (self.eligible is None):
            raise ValueError("client scope needs an eligibility value")
        if self.case_id is None and self.max_spend_usd is not None:
            raise ValueError("peer scope cannot have a client cap")
        return self


class Delivery(Contract):
    delivery_id: ID
    scope_id: ID
    delivery_date: Date
    impressions: Count
    clicks: Count
    interactions: Count | None
    video_starts: Count | None
    spend_usd: USD
    ad_id: ID


class Ad(Contract):
    ad_id: ID
    campaign_id: ID
    ad_copy: str | None
    cta: str | None
    media_path: str
    ad_source: Literal["campaign", "peer"]
    brand: Text


class Outcome(Contract):
    report_id: ID
    delivery_id: ID
    event: ID
    stage: Literal["funnel", "outcome"]
    count: Count | None
    reported_on: Date
    settles_on: Date | None
    measurement_definition: str | None

    @model_validator(mode="after")
    def validate_settlement(self):
        if self.settles_on is not None and (
            self.count is not None or self.settles_on < self.reported_on
        ):
            raise ValueError("invalid outcome settlement forecast")
        return self


class Review(Contract):
    report_id: ID
    delivery_id: ID
    metric: ID
    numerator: Count | None
    denominator: Count | None
    window_days: Count
    reported_on: Date
    settles_on: Date | None

    @model_validator(mode="after")
    def validate_review(self):
        if self.numerator is not None and (
            self.denominator is None or self.numerator > self.denominator
        ):
            raise ValueError("invalid reviewed cohort counts")
        if self.settles_on is not None and (
            self.numerator is not None or self.settles_on < self.reported_on
        ):
            raise ValueError("invalid secondary settlement forecast")
        return self


class Limit(Contract):
    limit_id: ID
    scope_id: ID
    ad_id: ID
    max_spend_usd: USD | None
    remaining_capacity: Count | None
    effective_on: Date
    reported_on: Date
    reason: Text

    @model_validator(mode="after")
    def validate_operand(self):
        if self.max_spend_usd is None and self.remaining_capacity is None:
            raise ValueError("limit needs a cash or capacity operand")
        return self


class Assignment(Contract):
    comparison_id: ID
    arm_id: ID
    delivery_id: ID
    assignment_method: Text
    changed_element: Text
    held_fixed: Text
    reported_on: Date


class Segment(Contract):
    segment_report_id: ID
    delivery_id: ID
    segment_start_ms: Count
    segment_end_ms: Positive
    playbacks_at_start: Count
    playbacks_at_end: Count
    cta_clicks: Count | None
    reported_on: Date

    @model_validator(mode="after")
    def validate_interval(self):
        if self.segment_end_ms <= self.segment_start_ms or self.playbacks_at_end > self.playbacks_at_start:
            raise ValueError("invalid measured video interval")
        return self


class ReferenceMatch(Contract):
    scope: EvidenceRecord[Scope]
    delivery: EvidenceRecord[Delivery]
    ad: EvidenceRecord[Ad]
    outcomes: tuple[EvidenceRecord[Outcome], ...]
    reviews: tuple[EvidenceRecord[Review], ...]

    @model_validator(mode="after")
    def validate_links(self):
        key = self.delivery.owner
        role = self.delivery.role
        delivery = self.delivery.payload
        if (
            self.scope.payload.scope_id != delivery.scope_id or self.ad.payload.ad_id != delivery.ad_id
            or self.ad.payload.campaign_id != key.campaign_id
            or self.scope.payload.case_id != (key.case_id if role == "client" else None)
            or self.ad.payload.ad_source != ("campaign" if role == "client" else "peer")
            or delivery.delivery_date > key.as_of
        ):
            raise ValueError("reference delivery does not match its scope, catalog or cutoff")
        for row in (self.scope, self.ad, *self.outcomes, *self.reviews):
            if row.owner != key or row.role != role:
                raise ValueError("reference record owner or role differs")
        if any(row.payload.delivery_id != delivery.delivery_id or row.payload.reported_on > key.as_of
               for row in (*self.outcomes, *self.reviews)):
            raise ValueError("reference report does not match its delivery or cutoff")
        return self


class ReferenceResult(Contract):
    purpose: Literal["benchmark", "inspiration"]
    matches: tuple[ReferenceMatch, ...]
    ambiguous: bool


class ComparisonResult(Contract):
    comparison_id: ID
    members: tuple[EvidenceRecord[Assignment], ...]
    deliveries: tuple[EvidenceRecord[Delivery], ...]
    ads: tuple[EvidenceRecord[Ad], ...]
    outcomes: tuple[EvidenceRecord[Outcome], ...]
    reviews: tuple[EvidenceRecord[Review], ...]
    complete: bool


class SegmentResult(Contract):
    delivery_id: ID
    segments: tuple[EvidenceRecord[Segment], ...]
    intervals_ms: tuple[tuple[Count, Positive], ...]
    gaps_ms: tuple[tuple[Count, Positive], ...]
    overlaps_ms: tuple[tuple[Count, Positive], ...]


class EvidenceBundle(Contract):
    key: CaseKey
    request: MarketingRequest
    brief: CampaignBrief
    scopes: tuple[EvidenceRecord[Scope], ...]
    deliveries: tuple[EvidenceRecord[Delivery], ...]
    ads: tuple[EvidenceRecord[Ad], ...]
    outcomes: tuple[EvidenceRecord[Outcome], ...]
    reviews: tuple[EvidenceRecord[Review], ...]
    limits: tuple[EvidenceRecord[Limit], ...]
    assignments: tuple[EvidenceRecord[Assignment], ...]
    segments: tuple[EvidenceRecord[Segment], ...] = ()
    references: tuple[ReferenceMatch, ...] = ()

    @model_validator(mode="after")
    def validate_case(self):
        if self.request.key != self.key or self.brief.campaign_id != self.key.campaign_id:
            raise ValueError("evidence bundle request or brief identity mismatch")
        for rows in (self.scopes, self.deliveries, self.ads, self.outcomes,
                     self.reviews, self.limits, self.assignments, self.segments):
            _unique(tuple(row.source_key.native_key for row in rows), "evidence native keys")
            for row in rows:
                if row.owner != self.key or row.role != "client":
                    raise ValueError("client evidence identity mismatch")
                if row.source_key.reported_on is not None and row.source_key.reported_on > self.key.as_of:
                    raise ValueError("future publication in client evidence")
                if isinstance(row.payload, Delivery) and row.payload.delivery_date > self.key.as_of:
                    raise ValueError("future delivery in client evidence")
        scope_ids = {row.payload.scope_id for row in self.scopes}
        ad_ids = {row.payload.ad_id for row in self.ads}
        delivery_ids = {row.payload.delivery_id for row in self.deliveries}
        pairs = {(row.payload.scope_id, row.payload.ad_id) for row in self.deliveries}
        if (
            any(row.payload.case_id != self.key.case_id for row in self.scopes)
            or any(row.payload.campaign_id != self.key.campaign_id or row.payload.ad_source != "campaign"
                   for row in self.ads)
            or any(scope_id not in scope_ids or ad_id not in ad_ids for scope_id, ad_id in pairs)
            or any((row.payload.scope_id, row.payload.ad_id) not in pairs for row in self.limits)
            or any(row.payload.delivery_id not in delivery_ids
                   for row in (*self.outcomes, *self.reviews, *self.assignments, *self.segments))
            or any(match.delivery.owner != self.key for match in self.references)
        ):
            raise ValueError("evidence bundle contains an unrelated source record")
        return self

    @property
    def candidates(self) -> tuple[CandidatePair, ...]:
        eligible = {row.payload.scope_id for row in self.scopes if row.payload.eligible is True}
        pairs = sorted({(row.payload.scope_id, row.payload.ad_id) for row in self.deliveries
                        if row.payload.scope_id in eligible})
        return tuple(CandidatePair(key=self.key, pair=Pair(scope_id=scope, ad_id=ad)) for scope, ad in pairs)


class EvidenceExclusion(Contract):
    source: SourceKey
    reason: Text


class FactSelection(Contract):
    series: tuple[ID, ...]
    selected: SourceKey | None
    excluded: tuple[EvidenceExclusion, ...]
    status: Literal["selected", "confirmed", "pending", "partial_window", "unavailable", "unresolved"]
    reason: Text


class ClauseEvidenceReview(Contract):
    clause: Clause
    linked_sources: tuple[SourceKey, ...] = ()


class ResolvedEvidence(Contract):
    raw: EvidenceBundle
    facts: tuple[FactSelection, ...]
    prospective_limits: tuple[EvidenceRecord[Limit], ...]
    selected_group_terms: tuple[Clause, ...]
    unresolved_clauses: tuple[ClauseEvidenceReview, ...]
    condition_dependencies: tuple[ClauseEvidenceReview, ...]
    issues: tuple[Text, ...]


PixelBox = tuple[Count, Count, Positive, Positive]
MediaInterval = tuple[Count, Positive]


class AssetReference(Contract):
    relative_path: Text
    content_digest: Digest
    card: Positive
    media_kind: Literal["image", "video"]
    size_bytes: Positive


class ImageInspection(Contract):
    width: Positive
    height: Positive
    exif_orientation: Annotated[int, Field(ge=1, le=8)]
    crop_pixels: PixelBox
    rendered_digest: Digest
    decoder: Text

    @model_validator(mode="after")
    def validate_crop(self):
        left, top, right, bottom = self.crop_pixels
        if not (left < right <= self.width and top < bottom <= self.height):
            raise ValueError("image crop lies outside oriented asset")
        return self


class VideoFrameEvidence(Contract):
    pts: int
    time_seconds: ExactRatio
    display_end_seconds: ExactRatio | None = None
    pixel_digest: Digest


class VideoMetadata(Contract):
    codec: Text
    width: Positive
    height: Positive
    time_base_seconds: ExactRatio
    timeline_origin_seconds: ExactRatio
    stream_start_seconds: ExactRatio
    stream_end_seconds: ExactRatio | None
    container_duration_seconds: ExactRatio | None
    audio_streams: Count
    decoder: Text


class VideoInspection(Contract):
    metadata: VideoMetadata
    reported_intervals_ms: tuple[MediaInterval, ...]
    inspected_intervals_ms: tuple[MediaInterval, ...]
    segments: tuple[EvidenceRecord[Segment], ...]
    frames: tuple[VideoFrameEvidence, ...]
    decoded_frame_count: Count
    stream_end_gap: bool


class Observation(Contract):
    status: Literal["verified", "ambiguous", "unavailable"]
    modality: Literal["text", "image", "video", "ocr", "metadata"]
    cue: ID
    finding: Text
    sources: tuple[SourceKey, ...]
    asset_digest: Digest | None = None
    card: Positive | None = None
    crop_pixels: PixelBox | None = None
    pixel_bounds: PixelBox | None = None
    interval_ms: MediaInterval | None = None
    presentation_time: ExactRatio | None = None
    recorded_by: ID | None = None
    present: bool | None = None
    span: Span | None = None
    uncertainty: Text | None = None

    @model_validator(mode="after")
    def validate_confidence(self):
        if self.status != "verified" and (self.uncertainty is None or self.present is not None):
            raise ValueError("unverified observation needs uncertainty without a presence claim")
        return self


class InterpretationNeed(Contract):
    cue: Text
    reason: Text
    allowed_asset: Digest | None
    allowed_intervals_ms: tuple[MediaInterval, ...] = ()
    allowed_crop_pixels: PixelBox | None = None


class AssetInspection(Contract):
    key: CaseKey
    ad_id: ID
    delivery_id: ID | None
    scope_id: ID | None
    view: Literal["asset", "served", "proposed"]
    selector: InspectAssetArgs
    asset: AssetReference | None
    cards: tuple[AssetReference, ...]
    ad_copy: str | None
    cta: str | None
    audience_language: str | None
    copy_script: Literal["latin", "telugu", "devanagari", "mixed", "unknown"]
    image: ImageInspection | None = None
    video: VideoInspection | None = None
    observations: tuple[Observation, ...]
    needs: tuple[InterpretationNeed, ...] = ()


class RenderRequirement(Contract):
    key: CaseKey
    requirement_id: ID
    pair: Pair
    mode: Literal["crop", "full", "video", "unresolved"]
    sources: Annotated[tuple[SourceKey, ...], Field(min_length=1)]
    rule_text: Text
    top_percent: Annotated[int, Field(ge=1, le=100)] | None = None
    require_storefront_copy: bool = False
    original_copy: str | None = None
    original_cta: str | None = None
    required_cue: ID | None = None
    forbidden_cue: ID | None = None
    maximum_ms: Positive | None = None
    first_ms: Positive | None = None

    @model_validator(mode="after")
    def validate_render_mode(self):
        if (self.mode == "crop") != (self.top_percent is not None):
            raise ValueError("approved crop requires its exact percentage")
        return self


class TreatmentAudit(Contract):
    comparison_id: ID
    status: Literal["language_only", "copy_only", "playback_only", "package", "unverified"]
    observed_differences: tuple[ID, ...]
    audience_languages: tuple[str | None, ...]
    copy_scripts: tuple[ID, ...]
    ctas: tuple[str | None, ...]
    delivery_ids: tuple[ID, ...]
    excluded_delivery_ids: tuple[ID, ...] = ()
    sources: tuple[SourceKey, ...]
    reason: Text


class CohortExclusion(Contract):
    delivery_id: ID
    source: SourceKey
    reason: Text


class Cohort(Contract):
    cohort_id: ID
    kind: Literal["delivery", "pair", "arm"]
    pair: Pair | None = None
    comparison_id: ID | None = None
    arm_id: ID | None = None
    delivery_ids: tuple[ID, ...]
    excluded: tuple[CohortExclusion, ...] = ()
    pool_primary: bool
    pool_secondary: bool
    sources: tuple[SourceKey, ...] = ()
    varied: tuple[Text, ...] = ()
    held_fixed: tuple[Text, ...] = ()
    reason: Text

    @model_validator(mode="after")
    def validate_membership(self):
        _unique(self.delivery_ids, "cohort deliveries")
        _unique(tuple(entry.delivery_id for entry in self.excluded), "excluded cohort deliveries")
        if set(self.delivery_ids) & {entry.delivery_id for entry in self.excluded}:
            raise ValueError("a delivery cannot be included and excluded from the cohort")
        if (self.kind == "arm") != (self.comparison_id is not None and self.arm_id is not None):
            raise ValueError("comparison and arm identities are required for arm cohorts")
        if self.kind != "arm" and self.pair is None:
            raise ValueError("delivery and pair cohorts require a pair")
        if self.kind == "delivery" and len(self.delivery_ids) != 1:
            raise ValueError("a delivery cohort requires one delivery")
        return self


class CohortPlan(Contract):
    key: CaseKey
    cohorts: tuple[Cohort, ...]

    @model_validator(mode="after")
    def validate_ids(self):
        _unique(tuple(cohort.cohort_id for cohort in self.cohorts), "cohort IDs")
        return self


class RateBounds(Contract):
    minimum_pct: ExactRatio
    maximum_pct: ExactRatio
    known_numerator: Count
    fixed_denominator: Positive
    unresolved_count: Count
    additional_tolerance: int
    worst_case_meets_limit: bool


class MetricResult(Contract):
    pair: Pair | None
    delivery_ids: tuple[ID, ...]
    name: ID
    value: ExactRatio | None
    unit: Literal["USD", "count", "percent"]
    status: MetricStatus
    source_keys: tuple[SourceKey, ...]
    reason: Text
    basis: ID = "historical"
    spend_cents: Cents | None = None
    qualifying_count: Count | None = None
    qualifying_status: MetricStatus | None = None
    numerator: Count | None = None
    denominator: Count | None = None
    window_days: Count | None = None
    operator: Operator | None = None
    limit: Pct | None = None
    meets_limit: bool | None = None
    bounds: RateBounds | None = None


class CohortMetrics(Contract):
    cohort: Cohort
    primary: MetricResult
    secondary: tuple[MetricResult, ...]


class MetricSet(Contract):
    key: CaseKey
    cohorts: tuple[CohortMetrics, ...]
    economics: tuple["UnitEconomics", ...] = ()


class ArmResult(Contract):
    comparison_id: ID
    arm_id: ID
    cohort: Cohort
    components: tuple[CohortMetrics, ...]
    pooled: CohortMetrics | None


class UnitEconomics(Contract):
    pair: Pair
    contribution_cents: int | None
    incentive_cents: Cents | None
    sources: tuple[SourceKey, ...]
    reason: Text


class QuoteLine(Contract):
    pair: Pair
    spend_cents: Positive
    outcomes: Count | None = None
    numerator: Count | None = None
    denominator: Count | None = None

    @model_validator(mode="after")
    def validate_secondary_counts(self):
        if (self.numerator is None) != (self.denominator is None) or (
            self.numerator is not None and self.numerator > self.denominator
        ):
            raise ValueError("incomplete or invalid signed secondary counts")
        return self


class Offer(Contract):
    offer_id: ID
    lines: Annotated[tuple[QuoteLine, ...], Field(min_length=1)]
    indivisible: bool
    projection: Literal["explicit", "historical_floor", "linear_when_supported", "unspecified"]
    sources: Annotated[tuple[SourceKey, ...], Field(min_length=1)]
    exclusive_group: ID | None = None
    conflicts: tuple[ID, ...] = ()
    capacity_included: bool = False

    @model_validator(mode="after")
    def validate_offer(self):
        _unique(tuple((line.pair.scope_id, line.pair.ad_id) for line in self.lines), "offer pairs")
        if self.projection == "explicit" and any(line.outcomes is None for line in self.lines):
            raise ValueError("explicit offer requires its signed outcome counts")
        if self.indivisible and self.projection == "linear_when_supported":
            raise ValueError("indivisible offer cannot be linearly scaled")
        return self


class ForecastLine(Contract):
    pair: Pair
    spend_cents: Positive
    qualifying_outcomes: ExactRatio | None
    net_value_cents: ExactRatio | None
    numerator: Count | None = None
    denominator: Count | None = None
    sources: tuple[SourceKey, ...]


class OfferForecast(Contract):
    key: CaseKey
    offer_id: ID
    lines: tuple[ForecastLine, ...]
    status: Literal["projected", "unavailable"]
    reason: Text


class ScopeRule(Contract):
    scope_id: ID
    eligible: bool
    cap_cents: Cents | None
    source: SourceKey
    market: str | None = None


class PairLimit(Contract):
    pair: Pair
    cap_cents: Cents | None
    capacity: Count | None
    capacity_unit: Literal["qualifying_outcome", "unknown"] | None
    source: SourceKey


class GroupCap(Contract):
    clause: Clause
    cap_cents: Cents
    source: SourceKey


class BoundedReview(Contract):
    delivery_id: ID
    metric: ID
    source: SourceKey
    fixed_denominator: Positive
    known_numerator: Count
    unresolved_count: Count
    sources: tuple[SourceKey, ...]

    @model_validator(mode="after")
    def validate_counts(self):
        if self.known_numerator + self.unresolved_count > self.fixed_denominator:
            raise ValueError("bounded values exceed the fixed cohort")
        return self


class RuleReview(Contract):
    clause: Clause
    disposition: Literal["blocks_rollout", "test_only", "context", "bound"]
    reason: Text
    sources: tuple[SourceKey, ...] = ()


class ConstraintResult(Contract):
    constraint_id: ID
    subject_ids: tuple[ID, ...]
    stage: Literal["local", "portfolio", "test"]
    status: Literal["pass", "fail", "unknown", "deferred"]
    reason: Text
    sources: tuple[SourceKey, ...] = ()
    measured: ExactRatio | None = None
    operator: Literal["<=", ">=", "=", "<", ">"] | None = None
    bound: ExactRatio | None = None
    unit: Literal["cents", "count", "percent"] | None = None


class RuleSet(Contract):
    key: CaseKey
    request: MarketingRequest
    clauses: ClauseSet
    policy: Policy
    scopes: tuple[ScopeRule, ...]
    pairs: tuple[Pair, ...]
    pair_limits: tuple[PairLimit, ...]
    groups: tuple[GroupCap, ...]
    economics: tuple[UnitEconomics, ...]
    offers: tuple[Offer, ...]
    bounded_reviews: tuple[BoundedReview, ...]
    zero_audit_metric: ID | None = None
    projected_secondary: bool = False
    projected_market_limit: Pct | None = None
    require_positive_net: bool = False
    single_pair: bool = False
    common_creative: bool = False
    booking_on: Date | None = None
    reviews: tuple[RuleReview, ...]
    open_checks: tuple[ConstraintResult, ...]


class EligibilityDecision(Contract):
    pair: Pair
    allowed: Literal["yes", "no", "unknown"]
    checks: tuple[ConstraintResult, ...]
    local_ceiling_cents: Cents | None


class PortfolioLine(Contract):
    pair: Pair
    spend_cents: Positive
    offer_id: ID | None = None


class Portfolio(Contract):
    lines: tuple[PortfolioLine, ...]
    held_cents: Cents
    booking_on: Date | None = None


class BookingProblem(Contract):
    rules: RuleSet
    metrics: MetricSet
    eligibility: tuple[EligibilityDecision, ...]


class AllocationLineEvidence(Contract):
    line: PortfolioLine
    projection: Literal["linear_when_supported", "historical_floor", "explicit"]
    forecast: ForecastLine
    local_checks: tuple[ConstraintResult, ...]
    sources: tuple[SourceKey, ...]


class AllocationAlternative(Contract):
    portfolio: Portfolio
    score: ExactRatio | None
    status: Literal["feasible", "rejected"]
    checks: tuple[ConstraintResult, ...]
    reason: Text


class AllocationSearch(Contract):
    offer_subsets: Count
    greedy_branches: Count
    bounded_nodes: Count
    verified_portfolios: Count


class AllocationDecision(Contract):
    key: CaseKey
    objective: Objective
    status: Literal["allocated", "infeasible", "no_beneficial_allocation", "review_required"]
    score: ExactRatio
    score_unit: Literal["expected_outcomes", "net_cents", "outcomes_per_cent"]
    portfolio: Portfolio
    lines: tuple[AllocationLineEvidence, ...]
    chosen_offers: tuple[ID, ...]
    checks: tuple[ConstraintResult, ...]
    alternatives: tuple[AllocationAlternative, ...]
    search: AllocationSearch
    assumptions: tuple[Text, ...]
    exclusions: tuple[Text, ...]
    reason: Text
    tie_reason: Text


class InterpretationQuote(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    fact_id: ID
    start: Count
    end: Positive
    quote: Text


class ClauseProposal(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    kind: Literal["condition", "scope", "authority", "attribution", "comparison", "context"]
    subject_ids: tuple[ID, ...]
    authority: Literal["signed_wording", "context", "unknown"]
    supporting: InterpretationQuote
    condition: InterpretationQuote | None
    confidence: Literal["low", "medium", "high"]


class ObservationProposal(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    cue_id: ID
    frame_or_card_id: ID
    assessment: Literal["supports", "conflicts", "uncertain"]
    supporting: InterpretationQuote
    confidence: Literal["low", "medium", "high"]


class ReadSuggestion(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    action_id: ID
    supporting: InterpretationQuote


class InterpretationEvidence(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    fact_id: ID
    source: SourceKey
    source_start: Count
    source_end: Positive


class InterpretationResult(Contract):
    disposition: Literal["disabled", "proposed", "unresolved"] = "disabled"
    span_proposals: tuple[ClauseProposal, ...] = ()
    observation_proposals: tuple[ObservationProposal, ...] = ()
    action_suggestion: ReadSuggestion | None = None
    evidence: tuple[InterpretationEvidence, ...] = ()
    issue: Text = "External inference is disabled."
    usage_ids: tuple[ID, ...] = ()

    @model_validator(mode="after")
    def validate_disposition(self):
        has_proposals = bool(self.span_proposals or self.observation_proposals or self.action_suggestion)
        if has_proposals != (self.disposition == "proposed"):
            raise ValueError("proposals require the proposed interpretation disposition")
        if self.disposition == "disabled" and self.usage_ids:
            raise ValueError("disabled interpretations cannot have attempt IDs")
        if self.disposition != "proposed" and self.evidence:
            raise ValueError("source spans require a proposed interpretation")
        _unique(self.usage_ids, "interpretation usage IDs")
        return self


class CaseFailure(Contract):
    key: CaseKey
    phase: ID
    code: Literal["invalid_input", "required_read", "unauthorized", "invalid_result", "incomplete", "internal"]
    detail: Text
    event_ids: tuple[ID, ...] = ()


class TraceValue(Contract):
    name: ID
    value: Text | int | bool | ExactRatio | tuple[Text, ...] | None
    unit: ID | None = None


class TraceEvent(Contract):
    event_id: ID
    sequence: Positive
    phase: ID
    event_type: ID
    operation: ID
    arguments: tuple[TraceValue, ...] = ()
    purpose: Text
    input_ids: tuple[ID, ...] = ()
    source_keys: tuple[SourceKey, ...] = ()
    spans: tuple[Span, ...] = ()
    content_digest: Digest | None = None
    disposition: ID
    reason: Text
    parent_event_ids: tuple[ID, ...] = ()
    usage_ids: tuple[ID, ...] = ()
    error_class: ID | None = None


class Claim(Contract):
    claim_id: ID
    output_field: Literal[
        "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
        "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
    ]
    array_position: Count | None = None
    statement: Text
    input_ids: tuple[ID, ...]
    operands: tuple[TraceValue, ...] = ()
    operation: ID
    result: TraceValue | None = None
    source_dates: tuple[Date, ...] = ()
    event_ids: Annotated[tuple[ID, ...], Field(min_length=1)]
    creative: InspectAssetArgs | None = None


class AgentTrace(CaseKey):
    run_id: ID
    request_digest: Digest
    brief_id: ID
    brief_digest: Digest
    obligations: tuple[ID, ...]
    events: tuple[TraceEvent, ...]
    selected_facts: tuple[SourceKey, ...]
    rejected_facts: tuple[SourceKey, ...]
    comparisons: tuple[Comparison, ...]
    portfolio_candidates: tuple[TraceValue, ...]
    chosen_lines: tuple[Allocation, ...]
    held_cents: Cents
    checks: tuple[TraceValue, ...]
    citations: tuple[EvidenceCitation, ...]
    claims: tuple[Claim, ...]
    usage_ids: tuple[ID, ...]
    outstanding_issues: tuple[Text, ...]
    row_digest: Digest

    @model_validator(mode="after")
    def validate_links(self):
        if self.brief_id != self.campaign_id:
            raise ValueError("trace brief and campaign IDs differ")
        seen: set[str] = set()
        sequence = 0
        _unique(self.usage_ids, "trace usage IDs")
        for event in self.events:
            if event.event_id in seen or event.sequence <= sequence:
                raise ValueError("trace events must be unique and ordered")
            if not set(event.parent_event_ids) <= seen:
                raise ValueError("trace event parent must precede its child")
            if not set(event.usage_ids) <= set(self.usage_ids):
                raise ValueError("event usage ID missing from case trace")
            seen.add(event.event_id)
            sequence = event.sequence
        claim_ids = tuple(claim.claim_id for claim in self.claims)
        _unique(claim_ids, "claim IDs")
        if any(not set(claim.event_ids) <= seen for claim in self.claims):
            raise ValueError("claim points to an unknown event")
        if any(not set(citation.claim_ids) <= set(claim_ids) for citation in self.citations):
            raise ValueError("citation points to an unknown claim")
        return self


class CaseResult(Contract):
    row: PlanRow
    encoded: EncodedRow
    trace: AgentTrace
    usage_ids: tuple[ID, ...]

    @model_validator(mode="after")
    def validate_binding(self):
        if len({self.row.case_id, self.encoded[0], self.trace.case_id}) != 1:
            raise ValueError("case result identity mismatch")
        if row_digest(self.encoded) != self.trace.row_digest:
            raise ValueError("encoded row digest mismatch")
        if self.usage_ids != self.trace.usage_ids:
            raise ValueError("usage references do not match the trace")
        if (
            self.trace.chosen_lines != self.row.allocations_json
            or self.trace.held_cents != _cents(self.row.unallocated_budget_usd)
        ):
            raise ValueError("trace allocations and hold do not match the row")
        return self

    def require_request(self, request: MarketingRequest) -> None:
        if (self.trace.case_id, self.trace.campaign_id, self.trace.as_of) != (
            request.case_id, request.campaign_id, request.as_of
        ):
            raise ValueError("trace request identity mismatch")


class FileDigest(Contract):
    relative_name: Text
    digest: Digest

    @model_validator(mode="after")
    def validate_relative_name(self):
        path = Path(self.relative_name)
        if path.anchor or ".." in path.parts or path == Path("."):
            raise ValueError("expected a relative file name")
        return self


class RunManifest(Contract):
    schema_version: ID
    run_id: ID
    split: Split
    request_ids: tuple[ID, ...]
    input_files: tuple[FileDigest, ...]
    source_digest: Digest
    dependency_digest: Digest
    config_digest: Digest
    policy_digest: Digest
    model_versions: tuple[ID, ...]
    prompts: tuple[FileDigest, ...]
    platform: Text
    runtime: Text
    case_count: Count
    csv_digest: Digest
    cases_digest: Digest
    usage_digest: Digest
    complete: bool

    @model_validator(mode="after")
    def validate_coverage(self):
        if not self.complete:
            raise ValueError("manifest is missing its completion marker")
        _unique(self.request_ids, "manifest request IDs")
        if len(self.request_ids) != self.case_count:
            raise ValueError("manifest case count does not match request IDs")
        return self


class UsageRecord(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    run_id: ID
    attempt_id: ID
    parent_attempt_id: ID | None = None
    reservation_id: ID
    case_id: ID | None = None
    shared_task_id: ID | None = None
    provider: ID
    requested_model: ID
    returned_model: ID | None = None
    route: ID
    effort: Effort
    prompt_digest: Digest
    schema_digest: Digest
    request_id: ID | None = None
    status: Literal["succeeded", "failed", "refused", "unreconciled", "cached"]
    cache_reference: ID | None = None
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    total_tokens: Count | None = None
    cached_tokens: Count | None = None
    image_tokens: Count | None = None
    reasoning_tokens: Count | None = None
    price_version: ID
    reserved_usd: NonnegativeNumber
    estimated_usd: NonnegativeNumber | None = None
    billed_usd: NonnegativeNumber | None = None
    latency_ms: Count | None = None
    retry_index: Count = 0
    failure_code: Literal["timeout", "rate_limit", "connection", "provider_error", "authentication", "billing_or_quota",
                          "invalid_request", "provider_refusal", "incomplete", "invalid_response",
                          "unresolved", "accounting"] | None = None

    @model_validator(mode="after")
    def validate_owner(self):
        if (self.case_id is None) == (self.shared_task_id is None):
            raise ValueError("usage record needs one case or shared task ID")
        if self.total_tokens is not None:
            counts = (self.input_tokens, self.output_tokens)
            if any(value is not None and value > self.total_tokens for value in counts) or (
                None not in counts and sum(counts) != self.total_tokens
            ):
                raise ValueError("total tokens disagree with the supplied token counts")
        for detail, total in ((self.cached_tokens, self.input_tokens), (self.reasoning_tokens, self.output_tokens)):
            if detail is not None and total is not None and detail > total:
                raise ValueError("token detail exceeds the supplied category count")
        return self
