"""Exact metrics and forecasts from explicitly admitted, compatible inputs."""

from fractions import Fraction

from .contracts import (
    Cohort, CohortMetrics, CohortPlan, ExactRatio, ForecastLine, MetricResult, MetricSet,
    Offer, OfferForecast, Policy, RateBounds, ResolvedEvidence, RuleSet, SourceKey,
)


def _ratio(value) -> ExactRatio:
    exact = Fraction(value)
    return ExactRatio(numerator=exact.numerator, denominator=exact.denominator)


def _fraction(value: ExactRatio) -> Fraction:
    return Fraction(value.numerator, value.denominator)


def _cents(value) -> int:
    amount = Fraction(value) * 100
    if amount.denominator != 1:
        raise ValueError("nonintegral cash in cents")
    return amount.numerator


def _sources(*groups):
    return tuple(dict.fromkeys(source for group in groups for source in group))


def _meets(value: Fraction, operator, limit) -> bool:
    return value <= Fraction(limit) if operator == "<=" else value >= Fraction(limit)


def _bounds(term, request):
    divisor = term.fixed_denominator
    minimum = Fraction(100 * term.known_numerator, divisor)
    maximum = Fraction(100 * (term.known_numerator + term.unresolved_count), divisor)
    threshold = Fraction(request.secondary_limit_pct) * divisor / 100
    if request.secondary_operator == "<=":
        tolerance = threshold.numerator // threshold.denominator - term.known_numerator
        extreme = maximum
    else:
        required = -(-threshold.numerator // threshold.denominator)
        tolerance = term.known_numerator - required
        extreme = minimum
    return RateBounds(
        minimum_pct=_ratio(minimum), maximum_pct=_ratio(maximum),
        known_numerator=term.known_numerator, fixed_denominator=divisor,
        unresolved_count=term.unresolved_count, additional_tolerance=tolerance,
        worst_case_meets_limit=_meets(extreme, request.secondary_operator, request.secondary_limit_pct),
    )


def _review_record(value, fact, request, delivery, explicit_bound):
    main = value.metric == request.secondary_metric
    limit = request.secondary_limit_pct if main else None
    operator = request.secondary_operator if main else None
    coordinate = (value.numerator, value.denominator)
    rate = Fraction(100 * coordinate[0], coordinate[1]) if fact.status == "confirmed" and (
        coordinate[0] is not None and coordinate[1]
    ) else None
    bounds = _bounds(explicit_bound, request) if main and explicit_bound is not None and (
        fact.selected == explicit_bound.source and fact.status == "pending"
        and value.numerator is None and value.denominator == explicit_bound.fixed_denominator
    ) else None
    return MetricResult(
        pair=delivery.pair, delivery_ids=delivery.delivery_ids, name=value.metric,
        value=_ratio(rate) if rate is not None else None, unit="percent",
        status=fact.status if rate is not None or fact.status == "pending" else "unavailable",
        numerator=value.numerator, denominator=value.denominator, window_days=value.window_days,
        operator=operator, limit=limit,
        meets_limit=_meets(rate, operator, limit) if rate is not None and main else None,
        bounds=bounds, reason=fact.reason,
        source_keys=_sources((fact.selected,), explicit_bound.sources if bounds else ()),
    )


def _unavailable_review(cohort, name, window, request, reason, evidence=()):
    main = name == request.secondary_metric
    return MetricResult(
        pair=cohort.pair, delivery_ids=cohort.delivery_ids, name=name, value=None, unit="percent",
        status="unavailable", window_days=window, operator=request.secondary_operator if main else None,
        limit=request.secondary_limit_pct if main else None, source_keys=_sources(cohort.sources, evidence),
        reason=reason,
    )


def pool(records: tuple[MetricResult, ...], basis: Cohort) -> MetricResult:
    """Pool a single compatible review series across proven disjoint deliveries."""
    if not records:
        raise ValueError("pool needs a review series")
    first = records[0]
    members = tuple(identifier for record in records for identifier in record.delivery_ids)
    if len(members) != len(set(members)) or set(members) != set(basis.delivery_ids):
        raise ValueError("pool membership differs or repeats a delivery")
    if first.window_days is None or any(
        (record.unit, record.name, record.window_days, record.operator, record.limit) !=
        ("percent", first.name, first.window_days, first.operator, first.limit)
        for record in records
    ):
        raise ValueError("incompatible review windows or definitions")
    sources = _sources(basis.sources, *(record.source_keys for record in records))
    if len(members) == 1:
        return first.model_copy(update={"pair": basis.pair, "source_keys": sources})
    data = dict(
        pair=basis.pair, delivery_ids=basis.delivery_ids, name=first.name, unit="percent",
        window_days=first.window_days, operator=first.operator, limit=first.limit, source_keys=sources,
    )
    if not basis.pool_secondary:
        return MetricResult(**data, value=None, status="unavailable", reason=basis.reason)
    states = {record.status for record in records}
    if states != {"confirmed"} or any(record.numerator is None or not record.denominator for record in records):
        pending = "pending" in states and "unavailable" not in states
        denominator = (
            sum(record.denominator for record in records)
            if pending and all(record.denominator is not None for record in records) else None
        )
        return MetricResult(
            **data, value=None, denominator=denominator, status="pending" if pending else "unavailable",
            reason="A complete compatible reviewed count is unavailable for the pooled cohort.",
        )
    numerator = sum(record.numerator for record in records)
    denominator = sum(record.denominator for record in records)
    value = Fraction(100 * numerator, denominator)
    return MetricResult(
        **data, value=_ratio(value), numerator=numerator, denominator=denominator, status="confirmed",
        meets_limit=_meets(value, first.operator, first.limit) if first.limit is not None else None,
        reason="Pooled exact numerator and denominator from disjoint, compatible delivery reviews.",
    )


def _validate_cohort(cohort, deliveries, assignments):
    ids = set(cohort.delivery_ids)
    if not ids <= deliveries.keys():
        raise ValueError("cohort contains an unadmitted delivery")
    if cohort.kind == "arm":
        expected = assignments.get((cohort.comparison_id, cohort.arm_id), set())
        if ids | {item.delivery_id for item in cohort.excluded} != expected or not expected:
            raise ValueError("comparison arm membership differs from admitted assignment rows")
        expected_id = f"arm:{cohort.comparison_id}:{cohort.arm_id}"
    else:
        scope, ad = cohort.pair.scope_id, cohort.pair.ad_id
        matching = {identifier for identifier, row in deliveries.items()
                    if (row.payload.scope_id, row.payload.ad_id) == (scope, ad)}
        if not ids <= matching or (cohort.kind == "pair" and ids != matching):
            raise ValueError("cohort delivery membership does not match its pair")
        expected_id = f"pair:{scope}:{ad}" if cohort.kind == "pair" else f"delivery:{cohort.delivery_ids[0]}"
    if cohort.cohort_id != expected_id:
        raise ValueError("cohort ID does not match its admitted members")


def _primary(cohort, request, deliveries, facts, outcomes, economics):
    ids = cohort.delivery_ids
    selected = [facts.get(("outcome", did, "outcome", request.success_event)) for did in ids]
    values = [outcomes.get(fact.selected) if fact else None for fact in selected]
    data = dict(
        pair=cohort.pair, delivery_ids=ids, name=request.objective,
        unit="count" if request.objective == "max_confirmed_outcomes" else "USD",
        source_keys=_sources(cohort.sources, (deliveries[did].source_key for did in ids),
                             (row.source_key for row in values if row is not None)),
    )
    if not ids or not cohort.pool_primary:
        return MetricResult(**data, value=None, status="unavailable", reason=cohort.reason)
    spend = sum(_cents(deliveries[did].payload.spend_usd) for did in ids)
    data["spend_cents"] = spend
    if any(fact is None or fact.status in {"unresolved", "unavailable"} or row is None
           for fact, row in zip(selected, values, strict=True)):
        data["source_keys"] = _sources(
            data["source_keys"], (item.source for fact in selected if fact is not None for item in fact.excluded),
        )
        return MetricResult(
            **data, value=None, status="unavailable", qualifying_status="unavailable",
            reason="No complete compatible qualifying report series for this cohort.",
        )
    if any(fact.status == "pending" for fact in selected):
        return MetricResult(
            **data, value=None, status="pending", qualifying_status="pending",
            reason="At least one qualifying report is still pending.",
        )
    if any(row.payload.count is None for row in values):
        return MetricResult(
            **data, value=None, status="unavailable", qualifying_status="unavailable",
            reason="The selected series has a missing count.",
        )
    if len(ids) > 1 and len({_measurement_family(row.payload.measurement_definition) for row in values}) > 1:
        return MetricResult(
            **data, value=None, status="unavailable", qualifying_status="unavailable",
            reason="Outcome definitions across members do not establish a common measurement basis.",
        )
    count = sum(row.payload.count for row in values)
    quality = "partial_window" if any(fact.status == "partial_window" for fact in selected) else "confirmed"
    data.update(qualifying_count=count, qualifying_status=quality)
    if request.objective == "max_confirmed_outcomes":
        value = Fraction(count)
    elif request.objective == "cost_per_outcome":
        if count == 0:
            return MetricResult(
                **data, value=None, status="unavailable",
                reason="The observed qualifying count is zero, so cost per outcome is undefined.",
            )
        value = Fraction(spend, 100 * count)
    else:
        relevant = [economics.get((deliveries[identifier].payload.scope_id, deliveries[identifier].payload.ad_id))
                    for identifier in ids]
        if any(term is None or term.contribution_cents is None or term.incentive_cents is None for term in relevant):
            return MetricResult(
                **data, value=None, status="unavailable",
                reason="Applicable signed or request unit economics remain incomplete.",
            )
        data["source_keys"] = _sources(data["source_keys"], *(term.sources for term in relevant))
        receipts = sum(
            row.payload.count * (term.contribution_cents - term.incentive_cents)
            for row, term in zip(values, relevant, strict=True)
        )
        value = Fraction(receipts - spend, 100)
    return MetricResult(**data, value=_ratio(value), status=quality,
                        reason="Calculated from unique delivery spend and compatible qualifying reports.")


def _measurement_family(definition):
    return " ".join((definition or "").casefold().split())


def calculate(resolved: ResolvedEvidence, rules: RuleSet, plan: CohortPlan) -> MetricSet:
    """Calculate one result per admitted cohort, preserving raw operands."""
    raw = resolved.raw
    if raw.key != rules.key or raw.key != plan.key or raw.request != rules.request:
        raise ValueError("metric inputs belong to different requests")
    deliveries = {row.payload.delivery_id: row for row in raw.deliveries}
    facts = {fact.series: fact for fact in resolved.facts}
    assignments = {}
    for row in raw.assignments:
        assignments.setdefault((row.payload.comparison_id, row.payload.arm_id), set()).add(row.payload.delivery_id)
    outcomes = {row.source_key: row for row in raw.outcomes}
    reviews = {row.source_key: row.payload for row in raw.reviews}
    bounded = {term.delivery_id: term for term in rules.bounded_reviews}
    economics = {(item.pair.scope_id, item.pair.ad_id): item for item in rules.economics}
    individual_reviews = {}
    for cohort in plan.cohorts:
        _validate_cohort(cohort, deliveries, assignments)
        if cohort.kind != "delivery":
            continue
        identifier, = cohort.delivery_ids
        series = {}
        for fact in resolved.facts:
            if fact.series[0] != "secondary" or fact.series[1] != identifier:
                continue
            name, window = fact.series[2:]
            day_count = int(window) if window != "missing" else None
            if fact.selected is not None and fact.selected in reviews:
                series[name, day_count] = _review_record(
                    reviews[fact.selected], fact, raw.request, cohort, bounded.get(identifier),
                )
            else:
                series[name, day_count] = _unavailable_review(
                    cohort, name, day_count, raw.request, fact.reason,
                    tuple(item.source for item in fact.excluded),
                )
        individual_reviews[identifier] = series
    if individual_reviews.keys() != deliveries.keys() or sum(c.kind == "delivery" for c in plan.cohorts) != len(deliveries):
        raise ValueError("cohort plan must cover every delivery exactly once in the component results")

    results = []
    for cohort in plan.cohorts:
        primary = _primary(cohort, raw.request, deliveries, facts, outcomes, economics)
        groups = [individual_reviews[identifier] for identifier in cohort.delivery_ids]
        names = set().union(*(group.keys() for group in groups))
        secondary = []
        for name, window in sorted(names, key=lambda item: (item[0], -1 if item[1] is None else item[1])):
            components = tuple(group[name, window] for group in groups if (name, window) in group)
            if len(groups) == 1:
                result = components[0].model_copy(update={
                    "pair": cohort.pair, "source_keys": _sources(cohort.sources, components[0].source_keys),
                })
            elif len(components) != len(groups) or window is None:
                result = _unavailable_review(
                    cohort, name, window, raw.request, "The same review series is not available for every member.",
                    _sources(*(item.source_keys for item in components)),
                )
            else:
                result = pool(components, cohort)
            secondary.append(result)
        results.append(CohortMetrics(cohort=cohort, primary=primary, secondary=tuple(secondary)))
    return MetricSet(key=raw.key, cohorts=tuple(results), economics=rules.economics)


def confirmed_yield(metric: MetricResult | None) -> Fraction | None:
    """Return settled qualifying outcomes per observed cent, including measured zero."""
    if metric is None or metric.qualifying_status != "confirmed" or (
        metric.qualifying_count is None or not metric.spend_cents
    ):
        return None
    return Fraction(metric.qualifying_count, metric.spend_cents)


def project(offer: Offer, basis: MetricSet, policy: Policy) -> OfferForecast:
    """Calculate the supplied quote's forecast. This operation confers no permission."""
    historical = {row.cohort.pair: row.primary for row in basis.cohorts if row.cohort.kind == "pair"}
    economics = {item.pair: item for item in basis.economics}
    lines = []
    for line in offer.lines:
        count = Fraction(line.outcomes) if offer.projection == "explicit" else None
        sources = offer.sources
        if offer.projection == "historical_floor" or (
            offer.projection == "linear_when_supported" and policy.projection_mode == "linear_when_supported"
        ):
            metric = historical.get(line.pair)
            rate = confirmed_yield(metric)
            if rate is not None:
                yield_count = line.spend_cents * rate
                count = Fraction(yield_count.numerator // yield_count.denominator) if (
                    offer.projection == "historical_floor"
                ) else yield_count
                sources = _sources(sources, metric.source_keys)
        value = None
        term = economics.get(line.pair)
        if count is not None and term and term.contribution_cents is not None and term.incentive_cents is not None:
            value = count * (term.contribution_cents - term.incentive_cents) - line.spend_cents
            sources = _sources(sources, term.sources)
        lines.append(ForecastLine(
            pair=line.pair, spend_cents=line.spend_cents, qualifying_outcomes=_ratio(count) if count is not None else None,
            net_value_cents=_ratio(value) if value is not None else None,
            numerator=line.numerator, denominator=line.denominator, sources=sources,
        ))
    complete = all(line.qualifying_outcomes is not None for line in lines)
    return OfferForecast(
        key=basis.key, offer_id=offer.offer_id, lines=tuple(lines),
        status="projected" if complete else "unavailable",
        reason="Forecast uses the declared projection basis and signed quote price." if complete
        else "Projection basis or compatible historical operands are unavailable.",
    )
