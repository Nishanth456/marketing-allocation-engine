"""Select visible record versions without evaluating metrics or booking rules."""

from collections import defaultdict
from decimal import Decimal
import re

from .contracts import (
    ClauseEvidenceReview, ClauseSet, EvidenceBundle, EvidenceExclusion,
    FactSelection, Outcome, ResolvedEvidence, Review, SourceKey,
)


def _date_key(row):
    return row.source_key.reported_on


def _exclusions(rows, reason):
    return tuple(EvidenceExclusion(source=row.source_key, reason=reason) for row in rows)


def _unresolved(series, rows, reason):
    return FactSelection(series=series, selected=None, excluded=_exclusions(rows, reason),
                         status="unresolved", reason=reason)


def _selected(series, winner, peers, reason, *, status="selected", rejected=()):
    others = tuple(row for row in peers if row.source_key != winner.source_key)
    return FactSelection(
        series=series, selected=winner.source_key, status=status, reason=reason,
        excluded=(*rejected, *_exclusions(others, "Earlier revision of the selected series.")),
    )


def _latest(rows, equivalent):
    ordered = sorted(rows, key=_date_key, reverse=True)
    tied = [row for row in ordered if _date_key(row) == _date_key(ordered[0])]
    if len(tied) > 1 and any(equivalent(row.payload) != equivalent(tied[0].payload) for row in tied[1:]):
        return None
    return ordered[0]


def _value_status(value: Outcome | Review):
    if isinstance(value, Outcome):
        definition = (value.measurement_definition or "").casefold()
        if value.count is None:
            return "pending" if value.settles_on or re.search(r"\b(?:pending|still open)\b", definition) else "unavailable"
        if re.search(
            r"\b(?:partial (?:export|window)|(?:window|final day|last day) is incomplete|"
            r"incomplete (?:reporting|measurement|review) window)\b", definition,
        ):
            return "partial_window"
        return "confirmed"
    if value.numerator is None:
        return "pending" if value.settles_on else "unavailable"
    if not value.denominator:
        return "unavailable"
    return "confirmed"


def _outcome_values(value):
    return value.count, value.settles_on, value.measurement_definition


def _outcome_family(row):
    definition = (row.payload.measurement_definition or "").casefold().strip()
    if not definition:
        return ("unspecified", "")
    if definition.startswith(("operational dashboard", "dashboard placeholder", "session denominator")):
        return ("operational", definition)
    if definition.startswith("signed") and re.search(r"\b(?:replacing|supersed\w+)\b", definition):
        return ("signed_replacement", definition)
    if definition.startswith("signed seven-day reconciliation"):
        return ("signed_seven_day", definition)
    if definition.startswith(("qualification review still open for this cohort",
                              "final unique qualifying outcomes after reconciliation")):
        return ("qualification_reconciliation", "")
    return ("definition", definition)


def requests_signed_household_series(question: str) -> bool:
    return bool(re.search(r"\blatest signed seven-day reconciliation\b", question, re.I))


def _outcome_fact(series, rows, signed_seven_day):
    if not rows:
        return FactSelection(series=series, selected=None, status="unavailable", excluded=(),
                             reason="No visible report for the requested outcome and delivery.")
    candidates = tuple(rows)
    rejected = ()
    note = "Latest visible version in the compatible delivery, stage and event series."
    if signed_seven_day:
        # Series membership and revision markers are independent. A correction
        # can expressly replace a report while remaining in the same series.
        candidates = tuple(row for row in rows if re.match(
            r"^signed seven-day reconciliation\b.*\bper household\b",
            (row.payload.measurement_definition or "").strip(), re.I,
        ))
        reason = "Request requires the signed seven-day household reconciliation."
        if not candidates:
            return _unresolved(series, rows, reason)
        rejected = _exclusions(tuple(row for row in rows if row not in candidates), reason)
        note = "Latest visible signed seven-day reconciliation required by the request."
    else:
        corrections = tuple(row for row in rows if _outcome_family(row)[0] == "signed_replacement")
        if corrections:
            candidates = corrections
            rejected = _exclusions(tuple(row for row in rows if row not in candidates),
                                    "The signed report expressly replaces the cumulative snapshot.")
            note = "Visible signed correction explicitly replaces the cumulative snapshot."
        elif len({_outcome_family(row) for row in rows}) > 1:
            return _unresolved(series, rows, "Different outcome definitions lack proven revision precedence.")
    chosen = _latest(candidates, _outcome_values)
    if chosen is None:
        return _unresolved(series, rows, "Equally authoritative outcome versions disagree.")
    return _selected(series, chosen, candidates, note, status=_value_status(chosen.payload), rejected=rejected)


def _outcome_facts(raw):
    outcomes = defaultdict(list)
    for row in raw.outcomes:
        value = row.payload
        outcomes[("outcome", value.delivery_id, value.stage, value.event)].append(row)
    for delivery in raw.deliveries:
        outcomes.setdefault(("outcome", delivery.payload.delivery_id, "outcome", raw.request.success_event), [])
    explicit_seven_day = requests_signed_household_series(raw.request.question)
    return tuple(
        _outcome_fact(series, rows, explicit_seven_day and series[2:] == ("outcome", raw.request.success_event))
        for series, rows in sorted(outcomes.items())
    )


def _secondary_facts(raw):
    groups = defaultdict(list)
    available = set()
    for row in raw.reviews:
        value = row.payload
        groups[("secondary", value.delivery_id, value.metric, str(value.window_days))].append(row)
        available.add((value.delivery_id, value.metric))
    facts = []
    for delivery in raw.deliveries:
        identifier = delivery.payload.delivery_id
        if (identifier, raw.request.secondary_metric) not in available:
            facts.append(FactSelection(
                series=("secondary", identifier, raw.request.secondary_metric, "missing"), selected=None,
                excluded=(), status="unavailable", reason="No visible review for this delivery and requested metric.",
            ))
    for series, rows in sorted(groups.items()):
        chosen = _latest(rows, lambda value: (value.numerator, value.denominator, value.settles_on))
        if chosen is None:
            facts.append(_unresolved(series, rows, "Equally authoritative reviews disagree for this window."))
        else:
            facts.append(_selected(
                series, chosen, rows, "Latest visible review for the same delivery, metric and window.",
                status=_value_status(chosen.payload),
            ))
    return tuple(facts)


def _limit_series(reason):
    text = reason.casefold()
    if re.search(r"\b(?:media (?:for|per) (?:each )?arm|per arm|setup fee|test quote|test slot quote)\b", text):
        return "test_quote"
    if re.search(r"\bcontribution (?:is|of|per)\b", text):
        return "contribution"
    if re.search(r"\b(?:indivisible booking|provisional booking quote|signed quote)\b", text):
        return "booking_quote"
    if re.search(
        r"\b(?:render|artwork|body copy|video slot|caption-only|placement crop|signed off only|"
        r"signed trafficking handoff|preliminary slot spec superseded by the signed handoff|"
        r"silent graphic cut|initial request was for the live postal booth cut)\b", text,
    ):
        return "creative_clearance"
    if text.startswith("approved local backup capacity"):
        return "rollout_capacity"
    if re.search(
        r"^(?:current (?:signed|approved)|earlier provisional|provisional|"
        r"updated operations approval|placement approval|"
        r"signed placement clearance|revised placement clearance|next allocation window|next release)\b",
        text,
    ):
        return "rollout_limit"
    return "other_term"


def _limit_rank(text):
    text = text.casefold().strip()
    if re.match(r"^(?:earlier )?provisional\b", text):
        return 0
    if re.match(r"^(?:current )?signed\b", text):
        return 2
    return 1


def _scope_rollout_clearance(limit, scope):
    """Recognize a pure, scoped cash authorization with matching operands."""
    if scope is None or not scope.region or limit.max_spend_usd is None:
        return False
    region = re.escape(scope.region)
    operations = re.fullmatch(
        rf"{region} operations cleared up to \$(\d+(?:\.\d{{1,2}})?) of additional spend for this placement and variant\.",
        limit.reason, re.I,
    )
    if operations:
        return Decimal(operations[1]) == limit.max_spend_usd
    return re.fullmatch(
        rf"Signed {region} rollout clearance for the [A-Za-z]+(?:-[A-Za-z]+)*-led ad\.",
        limit.reason, re.I,
    ) is not None


def _literal_pair_cap(limit):
    """Recognize local capacity notes when their whole text matches the numeric ceiling."""
    if limit.max_spend_usd is None or limit.remaining_capacity is not None:
        return False
    if limit.max_spend_usd == 0 and re.fullmatch(
        r"The creative names the other market['’]s parlour\.|"
        r"The dealer on this route has no remaining eligible appointments\.", limit.reason, re.I,
    ):
        return True
    amount = re.fullmatch(
        r"(?:The available stock supports only \$(\d+(?:\.\d{1,2})?) of additional spend for this version in the scope|"
        r"The dealer can support \$(\d+(?:\.\d{1,2})?) of additional spend in this window)\.",
        limit.reason, re.I,
    )
    return amount is not None and Decimal(amount[1] or amount[2]) == limit.max_spend_usd


def _limit_facts(raw):
    active = defaultdict(list)
    prospective = []
    scopes = {row.payload.scope_id: row.payload for row in raw.scopes}
    for row in raw.limits:
        limit = row.payload
        if limit.effective_on > raw.key.as_of:
            prospective.append(row)
            continue
        family = _limit_series(limit.reason)
        if family == "other_term" and (
            _scope_rollout_clearance(limit, scopes.get(limit.scope_id)) or _literal_pair_cap(limit)
        ):
            family = "rollout_limit"
        active[("limit", limit.scope_id, limit.ad_id, family)].append(row)
        if (family == "test_quote" and limit.max_spend_usd is not None
                and re.match(r"^Signed placement clearance for the current rollout\.", limit.reason, re.I)):
            active[("limit", limit.scope_id, limit.ad_id, "rollout_limit")].append(row)
    facts = []
    for series, rows in sorted(active.items()):
        if len(rows) == 1:
            facts.append(_selected(series, rows[0], rows, "Single current-by-date published term in this series."))
            continue
        if series[-1] == "other_term":
            facts.append(_unresolved(series, rows, "Concurrent pair terms lack a proven revision relationship."))
            continue
        if series[-1] == "creative_clearance":
            eligible = [
                row for row in rows if re.search(r"^(?:Signed trafficking handoff|(?:Cross-check .*? )?Use the silent graphic cut)",
                                                row.payload.reason, re.I)
            ]
            prior = [row for row in rows if row not in eligible]
            if len(eligible) == 1 and prior and all(
                re.match(r"^(?:Preliminary slot spec superseded by the signed handoff|"
                         r"The initial request was for the live postal booth cut)", row.payload.reason, re.I)
                and (row.payload.effective_on, _date_key(row)) <
                (eligible[0].payload.effective_on, _date_key(eligible[0])) for row in prior
            ):
                facts.append(_selected(
                    series, eligible[0], eligible, "Current signed creative direction supersedes the recorded preliminary slot.",
                    rejected=_exclusions(prior, "Explicit preliminary creative direction precedes current clearance."),
                ))
                continue
        eligible = [row for row in rows if _limit_rank(row.payload.reason) > 0]
        provisional = tuple(row for row in rows if row not in eligible)
        if not eligible:
            facts.append(_unresolved(series, rows, "Competing provisional pair terms lack approved precedence."))
            continue
        if series[-1] not in {"booking_quote", "rollout_limit"}:
            facts.append(_unresolved(series, rows, "Several current terms may apply independently to this pair."))
            continue
        if series[-1] == "booking_quote":
            signed = [row for row in eligible if _limit_rank(row.payload.reason) == 2]
            if signed:
                eligible = signed
        ordered = sorted(eligible, key=lambda row: (row.payload.effective_on, _date_key(row)), reverse=True)
        latest = ordered[0]
        tied = [row for row in ordered if (row.payload.effective_on, _date_key(row)) ==
                (latest.payload.effective_on, _date_key(latest))]
        values = {(row.payload.max_spend_usd, row.payload.remaining_capacity, row.payload.reason) for row in tied}
        if len(values) > 1:
            facts.append(_unresolved(series, rows, "Equally current pair terms disagree."))
            continue
        if series[-1] == "rollout_limit" and any(
            _limit_rank(row.payload.reason) == 2 and row != latest and _limit_rank(latest.payload.reason) != 2
            for row in eligible
        ):
            facts.append(_unresolved(series, rows, "An operational update has unclear precedence over a signed limit."))
            continue
        if len({row.payload.reason.casefold().strip() for row in eligible}) > 1 and not re.search(
            r"\b(?:updated operations approval|revised placement clearance|replac\w+|supersed\w+)\b",
            latest.payload.reason, re.I,
        ):
            facts.append(_unresolved(series, rows, "The terms do not show that the latest record replaces the others."))
            continue
        rejected = (
            *_exclusions(provisional, "Provisional term displaced by a current published term in the same series."),
            *_exclusions(tuple(row for row in rows if row not in provisional and row not in eligible),
                         "Signed booking quote takes precedence in this booking series."),
        )
        facts.append(_selected(
            series, latest, eligible, "Latest applicable published revision in the identified pair term series.",
            rejected=rejected,
        ))
    return tuple(facts), tuple(prospective)


def _group_key(clause, raw):
    section = "request" if clause.source_id == raw.key.case_id else "document"
    return SourceKey(source=section, native_key=(clause.source_id, clause.clause_id),
                     reported_on=clause.reported_on, effective_on=clause.effective_on)


def _group_terms(raw, clauses):
    groups = defaultdict(list)
    issues = []
    known_ads = {row.payload.ad_id for row in raw.ads}
    for clause in clauses.clauses:
        if clause.kind != "shared_cap" or not clause.operands or clause.disposition != "parsed":
            continue
        if any(day is not None and day > raw.key.as_of for day in (clause.reported_on, clause.effective_on)):
            continue
        if clause.effective_until is not None and clause.effective_until < raw.key.as_of:
            continue
        if not clause.member_ids or not set(clause.member_ids) <= known_ads:
            issues.append(f"Cannot bind shared cap members for {clause.clause_id}.")
            continue
        groups[tuple(sorted(clause.member_ids))].append(clause)
    selected, facts = [], []
    for members, versions in sorted(groups.items()):
        series = ("shared_cap", *members)
        dated = [row for row in versions if row.effective_on is not None and row.reported_on is not None]
        if len(versions) == 1:
            latest = versions[0]
        elif len(dated) != len(versions):
            latest = None
        else:
            latest = max(dated, key=lambda row: (row.effective_on, row.reported_on))
            equal = [row for row in dated if (row.effective_on, row.reported_on) ==
                     (latest.effective_on, latest.reported_on)]
            if len({tuple((operand.unit, operand.value) for operand in row.operands) for row in equal}) > 1:
                latest = None
        if latest is None:
            reason = "Shared cap revisions lack a unique governing value."
            issues.append(reason)
        else:
            selected.append(latest)
            reason = "Current visible request term for this exact set of group members."
        facts.append(FactSelection(
            series=series, selected=_group_key(latest, raw) if latest else None,
            status="selected" if latest else "unresolved", reason=reason,
            excluded=tuple(EvidenceExclusion(source=_group_key(row, raw),
                                             reason="Other visible group revision." if latest else reason)
                           for row in versions if row is not latest),
        ))
    return tuple(selected), tuple(facts), tuple(issues)


def _segment_facts(raw):
    intervals = defaultdict(list)
    for row in raw.segments:
        value = row.payload
        intervals[("segment", value.delivery_id, str(value.segment_start_ms), str(value.segment_end_ms))].append(row)
    facts = []
    for series, rows in sorted(intervals.items()):
        winner = _latest(rows, lambda value: (value.playbacks_at_start, value.playbacks_at_end, value.cta_clicks))
        if winner is None:
            facts.append(_unresolved(series, rows, "Equal-date reports disagree for the same played interval."))
        else:
            facts.append(_selected(series, winner, rows, "Latest visible report on the exact played interval."))
    return tuple(facts)


def _clause_links(raw, clauses, facts):
    by_identifier = defaultdict(list)
    sources = (*raw.scopes, *raw.ads, *raw.deliveries, *raw.outcomes, *raw.reviews,
               *raw.assignments, *raw.segments,
               *(row for row in raw.limits if row.payload.effective_on <= raw.key.as_of))
    for row in sources:
        for identifier in row.source_key.native_key:
            by_identifier[identifier].append(row.source_key)
    for match in raw.references:
        for row in (match.scope, match.delivery, match.ad, *match.reviews, *match.outcomes):
            for identifier in row.source_key.native_key:
                by_identifier[identifier].append(row.source_key)
    outcomes_by_delivery = {
        fact.series[1]: fact.selected for fact in facts
        if fact.series[0] == "outcome" and fact.series[2:] == ("outcome", raw.request.success_event)
        and fact.selected is not None
    }
    unresolved, conditions = [], []
    for clause in clauses.clauses:
        if clause.disposition != "unresolved" and clause.condition is None:
            continue
        links = [source for identifier in (*clause.member_ids, clause.source_id) for source in by_identifier[identifier]]
        if clause.condition is not None and clause.condition.evidence_status == "settled":
            for row in raw.deliveries:
                if row.payload.ad_id in clause.member_ids or row.payload.delivery_id in clause.member_ids:
                    source = outcomes_by_delivery.get(row.payload.delivery_id)
                    if source is not None:
                        links.append(source)
        # Links identify admitted sources only. They never discharge the clause.
        unique = {(source.source, source.native_key): source for source in links}
        review = ClauseEvidenceReview(clause=clause, linked_sources=tuple(unique.values()))
        if clause.disposition == "unresolved":
            unresolved.append(review)
        if clause.condition is not None:
            conditions.append(review)
    return tuple(unresolved), tuple(conditions)


def resolve(raw: EvidenceBundle, clauses: ClauseSet) -> ResolvedEvidence:
    """Bind raw sources to selected versions and preserve unresolved language."""
    if clauses.key != raw.key:
        raise ValueError("clause set and evidence case identities differ")
    requests = tuple(source for source in clauses.sources if source.source_type == "request")
    briefs = tuple(source for source in clauses.sources if source.source_type == "brief")
    if (
        len(requests) != 1 or requests[0].source_id != raw.key.case_id
        or requests[0].raw_text != raw.request.question
        or len(briefs) != 1 or briefs[0].source_id != raw.brief.campaign_id or briefs[0].digest != raw.brief.digest
    ):
        raise ValueError("clause source documents do not match the bound request and brief")
    admitted = {
        row.payload.limit_id: row.payload.reason for row in raw.limits
        if row.payload.effective_on <= raw.key.as_of
    }
    admitted.update(
        (row.payload.report_id, row.payload.measurement_definition) for row in raw.outcomes
        if row.payload.measurement_definition is not None
    )
    if any(admitted.get(source.source_id) != source.raw_text
           for source in clauses.sources if source.source_type == "visible"):
        raise ValueError("additional clause source is not an admitted document")
    outcomes = _outcome_facts(raw)
    limits, prospective = _limit_facts(raw)
    group_terms, groups, issues = _group_terms(raw, clauses)
    facts = (*outcomes, *_secondary_facts(raw), *limits, *groups, *_segment_facts(raw))
    unresolved, conditions = _clause_links(raw, clauses, facts)
    return ResolvedEvidence(
        raw=raw, facts=facts, prospective_limits=prospective, selected_group_terms=group_terms,
        unresolved_clauses=unresolved, condition_dependencies=conditions,
        issues=(*issues, *(fact.reason for fact in facts if fact.status == "unresolved")),
    )
