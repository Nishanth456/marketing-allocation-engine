"""Strict, in-memory CSV boundary and public projection for Gate E."""

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from io import StringIO
import json
import re
from typing import Any

from .contracts import (
    AnalyzedComparison, Allocation, Bounds, CreativeRecommendation, DecisionMetrics, EncodedRow,
    EvidenceRef, Forecast, InspectAssetArgs, Metric, MetricResult, OUTPUT_HEADER, PlanRow,
    ProposedComparison, ScopeRef, SecondaryMetric, SourceKey,
)
from .inference_safety import contains_credential
from .recommendations import CaseRecommendation, Citation


class WireError(ValueError):
    """An unsafe or invalid row, CSV stream, or JSON value."""


_ARRAY_FIELDS = frozenset(field for field in OUTPUT_HEADER if field.endswith("_json"))
_CASH = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?")


def json_text(value: Any) -> str:
    """Canonical JSON with exact finite Decimal numbers and no float conversion."""
    if type(value) is Decimal:
        if not value.is_finite():
            raise WireError("JSON numbers must be finite")
        if not value:
            return "0"
        # A long exponent remains a JSON number without growing the representation.
        text = format(value, "f") if abs(value.adjusted()) <= 100 else str(value).lower()
        return text.rstrip("0").rstrip(".") if "." in text and "e" not in text else text
    if isinstance(value, date):
        return json_text(value.isoformat())
    if isinstance(value, dict):
        return "{" + ",".join(f"{json_text(key)}:{json_text(value[key])}" for key in sorted(value)) + "}"
    if isinstance(value, (tuple, list)):
        return "[" + ",".join(json_text(item) for item in value) + "]"
    if value is None or type(value) in {str, int, bool}:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    raise WireError("unsupported JSON value")


def content_digest(value: Any) -> str:
    return sha256(json_text(value).encode("utf-8")).hexdigest()


def _object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise WireError("duplicate JSON object key")
        obj[key] = value
    return obj


def _nonfinite(_value):
    raise WireError("JSON numbers must be finite")


def _tuples(value):
    if isinstance(value, list):
        return tuple(_tuples(item) for item in value)
    if isinstance(value, dict):
        return {key: _tuples(item) for key, item in value.items()}
    return value


def json_value(raw: str) -> Any:
    try:
        return _tuples(json.loads(raw, parse_float=Decimal, parse_constant=_nonfinite, object_pairs_hook=_object))
    except (ValueError, ArithmeticError, RecursionError) as exc:
        if isinstance(exc, WireError):
            raise
        raise WireError("invalid JSON value") from None


def assert_safe(value, *, credential=None) -> None:
    if isinstance(value, str) and contains_credential(value, credential):
        raise WireError("secret-like content cannot be serialized")
    if isinstance(value, str) and "\x00" in value:
        raise WireError("serialized text cannot contain a NUL")
    if isinstance(value, dict):
        for key, item in value.items():
            assert_safe(key, credential=credential)
            assert_safe(item, credential=credential)
    if isinstance(value, (tuple, list)):
        for item in value:
            assert_safe(item, credential=credential)


def encode_row(row: PlanRow) -> EncodedRow:
    try:
        row = PlanRow.model_validate(row)
        supplied = row.model_dump(mode="python", exclude_unset=True)
        assert_safe(supplied)
        return tuple(
            json_text(supplied[name]) if name in _ARRAY_FIELDS else
            format(row.unallocated_budget_usd.copy_abs() if not row.unallocated_budget_usd else
                   row.unallocated_budget_usd, ".2f") if name == "unallocated_budget_usd" else supplied[name]
            for name in OUTPUT_HEADER
        )
    except WireError:
        raise
    except (ValueError, ArithmeticError, RecursionError):
        raise WireError("invalid plan row") from None


def parse_row(cells: EncodedRow) -> PlanRow:
    if not isinstance(cells, (tuple, list)) or len(cells) != len(OUTPUT_HEADER) or any(
        not isinstance(cell, str) or "\x00" in cell for cell in cells
    ):
        raise WireError("expected eight text CSV cells")
    values = dict(zip(OUTPUT_HEADER, cells, strict=True))
    if _CASH.fullmatch(values["unallocated_budget_usd"]) is None:
        raise WireError("held cash must be plain nonnegative USD with at most two decimal places")
    try:
        values["unallocated_budget_usd"] = Decimal(values["unallocated_budget_usd"])
        for name in _ARRAY_FIELDS:
            decoded = json_value(values[name])
            if not isinstance(decoded, tuple) or any(not isinstance(entry, dict) for entry in decoded):
                raise WireError("JSON CSV cells must contain arrays of objects")
            values[name] = decoded
        assert_safe(values)
        return PlanRow.model_validate(values)
    except WireError:
        raise
    except (ValueError, ArithmeticError):
        raise WireError("invalid plan row values") from None


def _csv_record(cells) -> str:
    # Keep the quoting rule for a bare CR inside a cell, then change only
    # the record terminator to the published LF byte.
    stream = StringIO(newline="")
    csv.writer(stream, lineterminator="\r\n").writerow(cells)
    return stream.getvalue()[:-2] + "\n"


def _coverage(ids, expected_case_ids):
    if len(set(ids)) != len(ids):
        raise WireError("duplicate CSV case ID")
    if expected_case_ids is not None and tuple(ids) != tuple(expected_case_ids):
        raise WireError("CSV case coverage or input order differs")


def csv_bytes(rows, *, expected_case_ids: tuple[str, ...] | None = None) -> bytes:
    encoded = tuple(encode_row(row) for row in rows)
    _coverage(tuple(cells[0] for cells in encoded), expected_case_ids)
    try:
        return "".join((_csv_record(OUTPUT_HEADER), *(_csv_record(cells) for cells in encoded))).encode("utf-8")
    except UnicodeError:
        raise WireError("CSV must be valid UTF-8") from None


def parse_csv(data: bytes, *, expected_case_ids: tuple[str, ...] | None = None) -> tuple[PlanRow, ...]:
    try:
        reader = csv.reader(StringIO(data.decode("utf-8"), newline=""), strict=True)
        if tuple(next(reader, ())) != OUTPUT_HEADER:
            raise WireError("unexpected CSV header or field order")
        rows = tuple(parse_row(cells) for cells in reader)
    except (UnicodeError, csv.Error):
        raise WireError("malformed UTF-8 CSV") from None
    _coverage(tuple(row.case_id for row in rows), expected_case_ids)
    return rows


def cents_usd(cents: int) -> Decimal:
    absolute = abs(cents)
    return Decimal(f"{'-' if cents < 0 else ''}{absolute // 100}.{absolute % 100:02d}")


def _display(ratio, unit):
    if ratio is None:
        return None
    if unit == "count":
        count, remainder = divmod(ratio.numerator, ratio.denominator)
        if remainder:
            raise WireError("a whole-count wire metric cannot contain a fraction")
        return Decimal(count)
    # Exact half-up to two decimals for display. Never round before a decision.
    scaled, remainder = divmod(abs(ratio.numerator) * 100, ratio.denominator)
    return cents_usd((scaled + int(remainder * 2 >= ratio.denominator)) * (-1 if ratio.numerator < 0 else 1))


def _metric(row: MetricResult) -> dict:
    return dict(name=row.name, value=_display(row.value, row.unit), status=row.status, unit=row.unit)


def allocation_fields(decision) -> tuple[Allocation, ...]:
    by_pair = {}
    for line in decision.portfolio.lines:
        identity = (line.pair.scope_id, line.pair.ad_id)
        by_pair[identity] = by_pair.get(identity, 0) + line.spend_cents
    return tuple(Allocation(ad_variant_id=ad, scope=ScopeRef(scope_id=scope), allocation_usd=cents_usd(amount))
                 for (scope, ad), amount in sorted(by_pair.items()))


@dataclass(frozen=True, slots=True)
class CellSupport:
    field: str
    position: int | None
    statement: str
    operation: str
    citations: tuple[Citation, ...]
    creative: InspectAssetArgs | None = None


@dataclass(frozen=True, slots=True)
class Projection:
    row: PlanRow
    support: tuple[CellSupport, ...]


def _metric_fields(case, by_source):
    req = case.problem.rules.request
    known = {}
    for item in case.allocation.lines:
        known.setdefault(item.line.pair, []).append(item)
    for row in case.problem.metrics.cohorts:
        if row.cohort.kind != "pair":
            continue
        pair = row.cohort.pair
        primary = row.primary
        secondary = next((m for m in row.secondary if m.name == req.secondary_metric), None)
        fields = dict(
            ad_variant_id=pair.ad_id, scope=ScopeRef(scope_id=pair.scope_id),
            primary=Metric(**_metric(primary)), qualifying_outcomes=primary.qualifying_count,
            spend_usd=cents_usd(primary.spend_cents) if primary.spend_cents is not None else None,
            delivery_ids=row.cohort.delivery_ids,
        )
        sources = (*primary.source_keys, *row.cohort.sources)
        if secondary is None:
            fields["secondary"] = SecondaryMetric(name=req.secondary_metric, value=None, unit="percent",
                                                  status="unavailable", operator=req.secondary_operator,
                                                  limit=req.secondary_limit_pct, meets_limit=None)
        else:
            fields["secondary"] = SecondaryMetric(**_metric(secondary), operator=req.secondary_operator,
                                                  limit=req.secondary_limit_pct, meets_limit=secondary.meets_limit,
                                                  numerator=secondary.numerator, denominator=secondary.denominator)
            sources += secondary.source_keys
            if secondary.window_days is not None:
                fields["window"] = f"{secondary.window_days} days"
            if secondary.bounds is not None:
                bound = secondary.bounds
                fields["bounds"] = Bounds(best_case_pct=_display(bound.minimum_pct, "percent"),
                                          worst_case_pct=_display(bound.maximum_pct, "percent"),
                                          **({"max_additional_adverse_events": bound.additional_tolerance}
                                             if bound.additional_tolerance >= 0 else {}))
        chosen = known.get(pair, ())
        if len(chosen) == 1 and chosen[0].line.offer_id is not None:
            proof = chosen[0]
            count = proof.forecast.qualifying_outcomes
            fields["forecast"] = Forecast(
                offer_id=proof.line.offer_id, cost_usd=cents_usd(proof.line.spend_cents),
                secondary_numerator=proof.forecast.numerator, secondary_denominator=proof.forecast.denominator,
                **({"projected_count": count.numerator // count.denominator}
                   if count is not None and count.numerator % count.denominator == 0 else {}),
            )
            sources += proof.sources
        yield DecisionMetrics(**fields), tuple(by_source[key] for key in dict.fromkeys(sources))


def _source_id(source: SourceKey) -> str:
    return source.native_key[0] if source.source == "ab_tests" else source.native_key[-1]


def project(case, recommendation: CaseRecommendation, by_source) -> Projection:
    """Map admitted decision and recommendation facts into the published fields."""
    basis = recommendation.basis.citations
    support = []
    lists = {name: [] for name in _ARRAY_FIELDS}

    def append(field, value, reason, citations, operation, creative=None):
        links = tuple(dict.fromkeys((*citations, *basis)))
        support.append(CellSupport(field, len(lists[field]), reason, operation, links, creative))
        lists[field].append(value)

    for item in allocation_fields(recommendation.decision):
        lines = [entry for entry in recommendation.allocations if
                 entry.proof.line.pair.scope_id == item.scope.scope_id
                 and entry.proof.line.pair.ad_id == item.ad_variant_id]
        append("allocations_json", item, " ".join(line.reason for line in lines),
               tuple(c for line in lines for c in line.citations), "verified_allocation")
    for item, citations in _metric_fields(case, by_source):
        append("decision_metrics_json", item, "Use the recorded primary and secondary basis for this pair.",
               citations, "display_exact_metric")

    for item in recommendation.creative:
        inspection = item.inspection
        relevant = [obs for obs in inspection.observations if obs.status == "verified"
                    and obs.modality in {"image", "video"} and obs.present is not None]
        if not relevant and not item.render_checks:
            continue
        obs = next((entry for entry in relevant if entry.present), relevant[0] if relevant else None)
        reference = None
        if obs is not None and obs.presentation_time is not None:
            time = obs.presentation_time
            reference = f"{time.numerator}/{time.denominator} seconds from the original video start"
        elif inspection.image is not None:
            reference = "Oriented crop " + ", ".join(str(n) for n in inspection.image.crop_pixels)
        sources = obs.sources if obs is not None else ()
        value = CreativeRecommendation(
            ad_variant_id=inspection.ad_id,
            element=obs.cue.replace("_", " ") if obs is not None else "render clearance",
            proposed_change=item.finding, reason=" ".join((obs.finding if obs is not None else "", *item.limitations)).strip()
            or item.finding,
            **({"reference": reference} if reference else {}),
            **({"source_id": _source_id(sources[-1])} if sources else {}),
        )
        append("creative_recommendations_json", value, item.finding, item.citations,
               "admitted_creative_observation", inspection.selector)
    for item in recommendation.references:
        if item.proposed_change:
            value = CreativeRecommendation(
                ad_variant_id=None, element="creative message", proposed_change=item.proposed_change,
                reason=item.limitation, **({"reference": item.catalog_copy} if item.catalog_copy else {}),
            )
            append("creative_recommendations_json", value, item.limitation, item.citations, "peer_creative_context")

    for item in recommendation.comparisons:
        if item.comparison_id is None or len(item.arms) < 2:
            continue
        cohorts = tuple(arm.result.cohort for arm in item.arms)
        varied = item.treatment.observed_differences if item.treatment and item.treatment.observed_differences else (
            tuple(dict.fromkeys(value for cohort in cohorts for value in cohort.varied))
        )
        fixed = tuple(value for value in cohorts[0].held_fixed if all(value in other.held_fixed for other in cohorts[1:]))
        parts = [item.supports]
        for arm in item.arms:
            ids = ", ".join(arm.result.cohort.delivery_ids)
            missed = ", ".join(entry.delivery_id for entry in arm.result.cohort.excluded)
            parts.append(f"{arm.result.arm_id} ({ids or 'no pooled deliveries'}). {arm.measured_summary}")
            if missed:
                parts.append(f"Excluded deliveries also have separate records: {missed}.")
            for metric in arm.result.components if arm.result.pooled is None else (arm.result.pooled,):
                value = _display(metric.primary.value, metric.primary.unit)
                limit = next((m for m in metric.secondary if m.name == case.problem.rules.request.secondary_metric), None)
                point = ", ".join(metric.cohort.delivery_ids) or metric.cohort.cohort_id
                parts.append(
                    f"{point}: {metric.primary.name} {value if value is not None else 'unavailable'} "
                    f"({metric.primary.status})."
                )
                if limit is not None:
                    assessed = {True: "passes", False: "fails", None: "cannot be verified"}[limit.meets_limit]
                    parts.append(f"The {limit.name} limit {assessed} ({limit.status}).")
        finding = " ".join((*parts, *item.limitations))
        append("comparisons_json", AnalyzedComparison(
            status="analyzed", comparison_id=item.comparison_id, arms=tuple(arm.result.arm_id for arm in item.arms),
            varied=varied, held_fixed=fixed, finding=finding,
        ), finding, item.citations, "recorded_arm_comparison")
    for item in recommendation.tests:
        terms = item.proposal.terms
        feasibility = item.proposal.feasibility
        checks = " ".join(check.reason for check in feasibility.checks if check.status != "pass")
        rule = f"{terms.switch.statement} Feasibility is {feasibility.status}."
        if checks:
            rule += f" {checks}"
        pricing = {}
        if feasibility.estimated_cost_cents is not None:
            pricing = dict(estimated_cost_usd=cents_usd(feasibility.estimated_cost_cents),
                           available_for_test_usd=cents_usd(feasibility.available_cents),
                           fits_budget=feasibility.fits_budget)
        sample = terms.arms[0].sample
        value = ProposedComparison(
            status="proposed", comparison_id=None, arms=tuple(arm.treatment for arm in terms.arms),
            varied=(terms.changed_element,), held_fixed=terms.held_fixed, decision_rule=rule, **pricing,
            **({"fits_deadline": feasibility.fits_deadline} if feasibility.fits_deadline is not None else {}),
            **({"sample_per_arm": sample} if sample is not None and terms.arms[1].sample == sample else {}),
            **({"readout_date": feasibility.readout_on} if feasibility.readout_on is not None else {}),
        )
        append("comparisons_json", value, rule, item.citations, "future_test_feasibility")

    hold = recommendation.hold
    req = case.problem.rules.request
    explanation = (f"{hold.reason} Hold USD {cents_usd(hold.held_cents):.2f}. "
                   f"The objective is {req.objective} for {req.success_event}, with "
                   f"{req.secondary_metric} {req.secondary_operator} {req.secondary_limit_pct}%.")
    if hold.reopening_conditions:
        explanation += f" {hold.reopening_conditions[0].requirement}"
    fractional = [item.forecast.qualifying_outcomes for item in recommendation.decision.lines
                  if item.forecast.qualifying_outcomes is not None
                  and item.forecast.qualifying_outcomes.numerator % item.forecast.qualifying_outcomes.denominator]
    if fractional:
        exact = ", ".join(str(Fraction(item.numerator, item.denominator)) for item in fractional)
        explanation += f" Exact expected outcome counts for fractional lines: {exact}."
    if recommendation.trigger_citations and not recommendation.tests:
        explanation += " The test trigger does not yet support a proposal."
    excluding = [item for item in recommendation.comparisons if len(item.arms) < 2]
    if excluding:
        explanation += " The visible assignments do not establish every arm of a requested comparison."
    support.extend((
        CellSupport("case_id", None, "Use the bound request's case identifier.", "request_identity", basis),
        CellSupport("unallocated_budget_usd", None, hold.reason, "preserved_held_cash", hold.citations),
        CellSupport("rationale", None, explanation, "decision_explanation",
                    tuple(dict.fromkeys((*basis, *hold.citations, *recommendation.trigger_citations,
                                         *(citation for item in excluding for citation in item.citations),
                                         *(by_source[key] for line in recommendation.decision.lines for key in line.sources))))),
    ))
    refs = {}
    for proof in support:
        for citation in proof.citations:
            identifier = _source_id(citation.source)
            group = refs.setdefault(identifier, {})
            group[citation.source] = (citation, proof.operation)
    for identifier, group in sorted(refs.items()):
        operation_names = sorted({operation.replace("_", " ") for _, operation in group.values()})
        detail = f"Evidence for {', '.join(operation_names)}."
        append("evidence_refs_json", EvidenceRef(source_id=identifier, detail=detail), detail,
               tuple(citation for citation, _ in group.values()), "admitted_source_reference")
    row = PlanRow(case_id=req.case_id, unallocated_budget_usd=cents_usd(hold.held_cents), rationale=explanation,
                  **{name: tuple(values) for name, values in lists.items()})
    return Projection(row, tuple(support))
