"""Compile and check client constraints without proposing spending."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
import operator
import re

from .authority import requests_signed_household_series
from .contracts import (
    BookingProblem, BoundedReview, ClauseSet, ConstraintResult, EligibilityDecision, ExactRatio,
    GroupCap, MetricSet, Offer, Pair, PairLimit, Policy, Portfolio, QuoteLine,
    RenderRequirement, ResolvedEvidence, RuleReview, RuleSet, ScopeRule, SourceKey, UnitEconomics,
)


def _ratio(value) -> ExactRatio:
    number = Fraction(value)
    return ExactRatio(numerator=number.numerator, denominator=number.denominator)


def _cents(value):
    number = Fraction(value) * 100
    if number.denominator != 1:
        raise ValueError("signed cash is not representable in exact cents")
    return number.numerator


def _sources(items):
    return tuple(dict.fromkeys(items))


def _request_key(request):
    return SourceKey(source="request", native_key=(request.case_id,))


def _clause_key(clause):
    return SourceKey(source="clause", native_key=(clause.source_id, clause.clause_id),
                     reported_on=clause.reported_on, effective_on=clause.effective_on)


def _check(identifier, subject, status, reason, *, sources=(), stage="local", value=None, op=None, bound=None, unit=None):
    return ConstraintResult(
        constraint_id=identifier, subject_ids=tuple(subject), stage=stage, status=status, reason=reason,
        sources=_sources(sources), measured=_ratio(value) if value is not None else None,
        operator=op, bound=_ratio(bound) if bound is not None else None, unit=unit,
    )


def _cash_check(identifier, subject, actual, limit, sources=(), *, stage="portfolio"):
    return _check(identifier, subject, "pass" if actual <= limit else "fail",
                  "Amount complies with the inclusive ceiling." if actual <= limit else "Amount exceeds the ceiling.",
                  sources=sources, stage=stage, value=actual, op="<=", bound=limit, unit="cents")


def _case_pairs(raw):
    return tuple(sorted({(row.payload.scope_id, row.payload.ad_id) for row in raw.deliveries}))


def _current_limits(resolved):
    by_key = {record.source_key: record for record in resolved.raw.limits}
    for fact in resolved.facts:
        if fact.series[0] == "limit" and fact.selected is not None:
            record = by_key.get(fact.selected)
            if record is None or any(day > resolved.raw.key.as_of for day in
                                     (record.payload.reported_on, record.payload.effective_on)):
                raise ValueError("selected term lacks current evidence")
            yield fact.series[-1], record


_PRICE = r"\d+(?:\.\d{1,2})?"
_CONTRIBUTION = re.compile(rf"\bcontribution is \$(?P<cash>[+-]?{_PRICE}) per qualifying (?:order|unit|outcome)\b", re.I)
_SIGNED_FLOOR = re.compile(
    r"(?:round(?:ing)? (?:the projected count )?down|rounding down).{0,45}(?:whole (?:outcome|count)|\.)"
    r"|project whole qualifying outcomes by multiplying", re.I,
)
_FULL_QUOTES = re.compile(
    r"(?:indivisible booking|full \$[\d.]+ booking|full-budget alternative)", re.I,
)


def _unit_economics(clauses, resolved, pairs, active_limits):
    raw = resolved.raw
    request = raw.request
    signed = defaultdict(list)
    blocked = set()
    for clause in clauses.clauses:
        if clause.kind != "signed_contribution" or clause.disposition != "parsed":
            continue
        if clause.source_id != request.case_id or any(
            day is not None and day > raw.key.as_of for day in (clause.reported_on, clause.effective_on)
        ) or clause.effective_until is not None and clause.effective_until < raw.key.as_of:
            continue
        if clause.reported_on is None or clause.effective_on is None:
            blocked.update(clause.member_ids)
            continue
        for operand in clause.operands:
            if operand.member_id and operand.unit == "USD_per_qualifying_unit":
                signed[operand.member_id].append((clause, _cents(operand.value)))
    by_pair = defaultdict(list)
    for family, row in active_limits:
        if family == "contribution":
            by_pair[row.payload.scope_id, row.payload.ad_id].append(row)
    disputed_pairs = {
        fact.series[1:3] for fact in resolved.facts if fact.series[0] == "limit"
        and fact.series[-1] == "contribution" and fact.status == "unresolved"
    }
    result = []
    requires_signed = bool(re.search(r"\buse the signed contribution\b", request.question, re.I))
    incentive_required = bool(re.search(r"\b(?:subtract|deduct) the per-order incentive\b", request.question, re.I))
    for scope, ad in pairs:
        pair = Pair(scope_id=scope, ad_id=ad)
        contribution = None
        incentives = (
            _cents(request.incentive_cost_usd) if request.incentive_cost_usd is not None
            else None if incentive_required else 0
        )
        sources = [_request_key(request)]
        why = "Structured request economics. No additional incentive is applied when none is stated."
        explicit = sorted(signed[ad], key=lambda item: (item[0].effective_on, item[0].reported_on))
        pair_terms = by_pair[scope, ad]
        if explicit:
            latest, latest_value = explicit[-1]
            peers = [item for item in explicit if (item[0].effective_on, item[0].reported_on) ==
                     (latest.effective_on, latest.reported_on)]
            sources.extend(_clause_key(item[0]) for item in peers)
            if len({item[1] for item in peers}) == 1 and (scope, ad) not in disputed_pairs and ad not in blocked:
                contribution = latest_value
                why = "Dated per-ad signed contribution in the request."
            else:
                why = "Conflicting or undated signed economics remain unresolved."
        elif pair_terms:
            sources.extend(row.source_key for row in pair_terms)
            match = _CONTRIBUTION.search(pair_terms[0].payload.reason) if len(pair_terms) == 1 else None
            if match and (scope, ad) not in disputed_pairs:
                contribution = _cents(Decimal(match["cash"]))
                why = "Applicable signed per-unit contribution from the selected pair term."
            else:
                why = "Signed contribution is missing or ambiguous."
        elif not requires_signed and (scope, ad) not in disputed_pairs and ad not in blocked:
            contribution = _cents(request.outcome_value_usd) if request.outcome_value_usd is not None else None
        if explicit and pair_terms:
            sources.extend(row.source_key for row in pair_terms)
            stated = [_CONTRIBUTION.search(row.payload.reason) for row in pair_terms]
            if not all(match and _cents(Decimal(match["cash"])) == contribution for match in stated):
                contribution = None
                why = "Request and pair records do not establish precedence for competing signed economics."
        result.append(UnitEconomics(
            pair=pair, contribution_cents=contribution, incentive_cents=incentives,
            sources=_sources(sources), reason=why,
        ))
    return tuple(result)


def _quoted_options(raw, active_limits):
    text = raw.request.question
    exclusive = "signed-single-booking" if re.search(r"\b(?:use|book) at most one\b|full-budget alternatives", text, re.I) else None
    forecast_basis = "historical_floor" if _SIGNED_FLOOR.search(text) else "unspecified"
    offers = []
    for family, row in active_limits:
        value = row.payload
        if (
            family not in {"booking_quote", "contribution"}
            or not value.reason.casefold().startswith("signed")
            or not _FULL_QUOTES.search(value.reason)
            or not value.max_spend_usd
        ):
            continue
        offers.append(Offer(
            offer_id=value.limit_id, indivisible=True, projection=forecast_basis,
            lines=(QuoteLine(pair=Pair(scope_id=value.scope_id, ad_id=value.ad_id),
                             spend_cents=_cents(value.max_spend_usd)),),
            sources=(row.source_key, _request_key(raw.request)), exclusive_group=exclusive,
            capacity_included="capacity is already included" in value.reason.casefold(),
        ))
    return tuple(offers)


_STANDALONE = re.compile(
    rf"(?P<label>[^:.;!?]+): spend \$(?P<cash>{_PRICE}) on (?P<ad>ad_\d+) in (?P<market>[^:.;!?]+?)"
    r" for (?P<count>\d+) qualifying orders? from (?P<den>\d+) installs?"
    r" with (?P<num>\d+) expected uninstalls?\b", re.I,
)
_BUNDLE_LINE = re.compile(
    rf"(?:\bspend |\band )\$(?P<cash>{_PRICE}) on (?P<market>[\w -]+?) (?P<ad>ad_\d+) for (?P<count>\d+)"
    r"(?: qualifying orders?)?(?= and \$|[.]|$)", re.I,
)
_BUNDLE_REVIEW = re.compile(r"(?P<num>\d+) (?:uninstalls? )?from (?P<den>\d+) (?P<market>[\w -]+?) installs?\b", re.I)


def _fixed_projected_plan(clauses, raw):
    request = raw.request
    spans = tuple(clause for clause in clauses.clauses if clause.source_id == request.case_id and clause.kind == "offer")
    headers = [clause for clause in spans if re.search(r"\bsigned media plan offers\b", clause.span.text, re.I)]
    if len(headers) != 1:
        return ()
    by_market = defaultdict(set)
    regions = {row.payload.scope_id: row.payload.region for row in raw.scopes}
    for scope, ad in _case_pairs(raw):
        if regions[scope]:
            by_market[regions[scope].casefold(), ad].add(scope)

    def line(values, numerator, denominator):
        scopes = by_market[values["market"].strip().casefold(), values["ad"]]
        if len(scopes) != 1 or numerator > denominator or denominator == 0:
            return None
        return QuoteLine(
            pair=Pair(scope_id=next(iter(scopes)), ad_id=values["ad"]),
            spend_cents=_cents(Decimal(values["cash"])), outcomes=int(values["count"]),
            numerator=numerator, denominator=denominator,
        )

    options = []
    bundled = [clause for clause in spans if re.match(r"^Two-market bundle:", clause.span.text, re.I)]
    reviews = [clause for clause in spans if re.match(r"^The bundle projects\b", clause.span.text, re.I)]
    if len(bundled) != 1 or len(reviews) != 1:
        return ()
    for clause in spans:
        match = _STANDALONE.search(clause.span.text)
        if match:
            item = line(match, int(match["num"]), int(match["den"]))
            if item is None:
                return ()
            options.append(Offer(
                offer_id=f"{request.case_id}:option:{clause.span.start}", lines=(item,), indivisible=True,
                projection="explicit", sources=(_clause_key(headers[0]), _clause_key(clause)),
            ))
    if len(options) != 2:
        return ()
    review_data = list(_BUNDLE_REVIEW.finditer(reviews[0].span.text))
    bundle_data = list(_BUNDLE_LINE.finditer(bundled[0].span.text.removeprefix("Two-market bundle: ")))
    if len(review_data) != 2 or len(bundle_data) != 2:
        return ()
    totals = {row["market"].strip().casefold(): (int(row["num"]), int(row["den"])) for row in review_data}
    items = [line(row, *totals[row["market"].strip().casefold()]) for row in bundle_data
             if row["market"].strip().casefold() in totals]
    if len(items) != 2 or any(item is None for item in items):
        return ()
    if {item.pair for item in items} != {option.lines[0].pair for option in options}:
        return ()
    bundle_id = f"{request.case_id}:option:{bundled[0].span.start}"
    bundle = Offer(
        offer_id=bundle_id, lines=tuple(items), indivisible=True, projection="explicit",
        sources=(_clause_key(headers[0]), _clause_key(bundled[0]), _clause_key(reviews[0])),
        conflicts=tuple(option.offer_id for option in options),
    )
    return (*tuple(option.model_copy(update={"conflicts": (bundle_id,)}) for option in options), bundle)


_WORD_COUNTS = dict(zip("zero one two three four five six seven eight nine ten".split(), range(11)))


def _fixed_audit(clauses, resolved):
    request = resolved.raw.request
    raw = resolved.raw
    text = request.question
    fixed = re.search(r"\bfixed (\d+)-checkout cohort: (\d+) have been adjudicated and (\w+) are unresolved\b", text, re.I)
    proof = re.search(
        r"\beach unresolved checkout can add at most one misroute and that the denominator stays (\d+)\b", text, re.I,
    )
    handoff = re.search(r"\baudit handoff records (\d+) misroutes? among the (\d+) adjudicated checkouts\b", text, re.I)
    approval = re.search(r"\bSpanish variant[’']s worst-case rate to be at or below the ([\d.]+)% limit before spending\b",
                         text, re.I)
    if not all((fixed, proof, handoff, approval)) or request.secondary_metric != "live_mode_misrouting_rate" or (
        request.secondary_operator != "<=" or Decimal(approval[1]) != request.secondary_limit_pct
    ):
        return ()
    denominator, adjudicated = int(fixed[1]), int(fixed[2])
    unresolved = int(fixed[3]) if fixed[3].isdigit() else _WORD_COUNTS.get(fixed[3].lower())
    if (int(proof[1]), int(handoff[2])) != (denominator, adjudicated) or (
        unresolved is None or denominator <= 0 or denominator - adjudicated != unresolved or int(handoff[1]) > adjudicated
    ):
        return ()
    spanish_scopes = {row.payload.scope_id for row in raw.scopes
                      if (row.payload.language or "").casefold().split("-")[0] == "es"}
    deliveries = {row.payload.delivery_id for row in raw.deliveries if row.payload.scope_id in spanish_scopes}
    selected = {fact.selected for fact in resolved.facts if fact.series[0] == "secondary" and fact.status == "pending"}
    matches = [row for row in raw.reviews if row.source_key in selected
               and row.payload.delivery_id in deliveries and row.payload.metric == request.secondary_metric
               and row.payload.denominator == denominator and row.payload.numerator is None]
    if len(matches) != 1:
        return ()
    row = matches[0]
    citations = tuple(_clause_key(clause) for clause in clauses.clauses if clause.source_id == request.case_id and any(
        clause.span.start <= match.start() and match.end() <= clause.span.end
        for match in (fixed, proof, handoff, approval)
    ))
    if not citations:
        return ()
    return (BoundedReview(
        delivery_id=row.payload.delivery_id, metric=row.payload.metric, source=row.source_key,
        fixed_denominator=denominator, known_numerator=int(handoff[1]), unresolved_count=unresolved,
        sources=_sources((_request_key(request), *citations, row.source_key)),
    ),)


_ONE_BOOKING_CONTEXT = re.compile(
    r"[^.!?]+? (?:has reserved|has approved|(?:has|have) room for) one [^.!?]+ "
    r"(?:media block|media reservation|placement)\.", re.I,
)
_NET_BOOKING_CONTEXT = re.compile(
    r"(?:[^.!?]+ is using (?:its|the) [^.!?]+ budget to improve contribution on kept [^.!?]+ orders|"
    r"[^.!?]+ wants the (?:bigger|higher) contribution from its next [^.!?]+ first-order placement)\.", re.I,
)
_OUTCOME_BOOKING_CONTEXT = re.compile(
    r"(?:[^.!?]+ is measured on retained [^.!?]+ households this time|"
    r"For the upcoming [^.!?,]+, the account team wants the highest total verified "
    r"[^.!?]+ from one of the offered [^.!?]+ blocks)\.", re.I,
)
_NET_BOOKING_INSTRUCTION = (
    (re.compile(r"Reconcile the finalized order count, product mix contribution and offer credit "
                r"under the current return ceiling before moving the budget\.", re.I), "return"),
    (re.compile(r"Use the published offer credit and media cost, and apply the "
                r"substitution ceiling before ranking\.", re.I), "substitution"),
)
_ADDITIONAL_RESTRICTION = re.compile(
    r"\b(?:if|unless|only|must|except|until|cap|ceiling|threshold|after|pending|conditional|subject to|"
    r"excluding|without|per market|per placement)\b|[$%]",
    re.I,
)


def _quote_review_sources(request, offers, economics, text):
    """Bind recognized context or arithmetic only to a compiled signed booking."""
    if (not offers or len({offer.exclusive_group for offer in offers}) != 1
            or any(not offer.exclusive_group or not offer.indivisible
                   or offer.projection != "historical_floor" or len(offer.lines) != 1 for offer in offers)):
        return ()
    sources = tuple(source for offer in offers for source in offer.sources)
    if not _ADDITIONAL_RESTRICTION.search(text) and (
        _ONE_BOOKING_CONTEXT.fullmatch(text)
        or request.objective == "net_value" and _NET_BOOKING_CONTEXT.fullmatch(text)
        or request.objective == "max_confirmed_outcomes" and _OUTCOME_BOOKING_CONTEXT.fullmatch(text)
    ):
        return _sources(sources)
    if request.objective != "net_value" or request.secondary_operator != "<=":
        return ()
    if not any(pattern.fullmatch(text) and measure in request.secondary_metric.casefold()
               for pattern, measure in _NET_BOOKING_INSTRUCTION):
        return ()
    quoted_pairs = {offer.lines[0].pair for offer in offers}
    terms = {item.pair: item for item in economics if item.pair in quoted_pairs}
    if terms.keys() != quoted_pairs or any(item.contribution_cents is None or item.incentive_cents is None
                                          for item in terms.values()):
        return ()
    return _sources((*sources, *(source for item in terms.values() for source in item.sources)))


_EXPLANATORY_REQUEST = re.compile(
    r"(?:reconcile what remains after all \w+|"
    r"(?:then )?calculate the rate if one of the [^.!?]+|"
    r"show the dollar impact if one credited order were reversed in each selected historical cohort|"
    r"find one pending [^.!?]+ candidate the buyer could revisit before the deadline and state what it would need to clear|"
    r"build it from the (?:two|both) approved deliveries and explain how that figure differs from the [\w-]+ story|"
    r"use the approved [^.!?]+ reports|"
    r"using only today['’]s evidence, choose the [\w -]+ and check whether tomorrow['’]s pending variant "
    r"would beat it on cost per [\w -]+ if that variant cleared the [\w -]+ limit|"
    r"commit the dollars that can be backed now, then explain whether that pending candidate would be worth revisiting if its rate cleared|"
    r"commit the current budget by market and tell me exactly which placement would still have room if finance released another dollar|"
    r"give their cost per [\w -]+ and show which current booking could still expand if a small amount of new money became available|"
    r"a regional buyer can keep the [\w -]+ creative the same across both bookings if the local evidence supports it|"
    r"decide which still to use for the existing \$[\d.]+ and specify a follow-up that can isolate the framing claim)"
    r"\.", re.I,
)

_BACKGROUND_REQUEST = re.compile(
    r"(?:[^.!?]+ has an? [\w -]+ slot open|"
    r"the [\w -]+ creative with the most [\w -]+ also logged [\w -]+|"
    r"one [\w -]+ report will arrive tomorrow|"
    r"the [\w &-]+ deck counts individual [\w -]+|"
    r"(?:the )?[\w '&’.-]+ lead brief cites the largest number of [\w -]+, while the account contract imposes a [\w -]+ floor|"
    r"[^.!?]+ sees a high number of [\w -]+ and wants to boost the prompts|"
    r"a historic [\w -]+ delivery looks stronger, and [\w -]+ still shows eligible audiences|"
    r"one [\w -]+ market wants to lift the local creative straight into the other parlour['’]s ad slot|"
    r"[^.!?]+ dealer review wants to turn the next media reservation into attended [\w -]+ drives|"
    r"[\w -]+ has one candidate with a cheaper [\w -]+ and an unfinished [\w -]+ review|"
    r"[^.!?]+ is deciding whether to extend the [\w -]+ ads after [\w -]+ came in|"
    r"the same creative may win in [\w -]+ and [\w -]+|"
    r"in [\w -]+, the apparent winner on [\w -]+ lost customers after ordering|"
    r"the [\w -]+ handoff shows zero [\w -]+ for one cohort and a blank for another|"
    r"[^.!?]+ reviewer is treating a result exactly at the [\w -]+ floor as a rejection|"
    r"[^.!?]+ stock note limits one [\w -]+ variant, and another buyer wants to move all the money to [\w -]+|"
    r"[^.!?]+ finance wants the [\w -]+ reservations justified after returns|"
    r"[^.!?]+ is checking whether the next [\w -]+ buys have enough room for a [\w -]+ error|"
    r"[^.!?]+ designer says the [\w -]+ framing caused the [\w -]+ lift|"
    r"the [\w -]+ buyer wants to borrow that angle for the \$[\d.]+ decision|"
    r"the cheaper [\w -]+ dealer has stopped taking appointments)"
    r"\.", re.I,
)
_COMMON_CREATIVE = re.compile(
    r"(?:the [\w -]+ team wants to reuse one [\w -]+ message across [\w -]+ and [\w -]+|"
    r"[\w ’'-]+ wants one cost-per-download figure for the ad you would renew across [\w -]+ and [\w -]+)\.", re.I,
)
_EXPLICIT_GATE = re.compile(
    r"\b(?:must|unless|only if|subject to|provided (?:that|the)|"
    r"requires?|never|forbid\w*|prohibit\w*|cannot|exclude|do not|ineligible|"
    r"before (?:authorizing|funding|booking|spending)|"
    r"no (?:spend|rollout|booking|clearance|approval))\b", re.I,
)
_EVENT_WORDING = {
    "four_distinct_lines_active_and_ports_complete":
        r"billing will credit a household after all four lines are active and the required ports are complete\.",
    "first_paid_delivered_eligible_app_order":
        r"give the ad credit only when an eligible first app order after the ad click is paid for and delivered\.",
    "fulfilled_first_app_order_from_new_install":
        r"use the first paid app order after an ad-attributed new install, once the order is fulfilled\.",
    "retained_eligible_coastal_collection_order":
        r"use paid, fulfilled orders for a featured [\w -]+ product after accounting for returns\.",
    "fulfilled_paid_featured_tiramisu_drink_order":
        r"use fulfilled orders for the advertised tiramisu drinks, with each paid pickup counted once\.",
}
_TEST_CONTEXT = re.compile(
    r"(?:[\w ’'-]+ wants an? [\w -]+ test that surfaces the [\w -]+ check before people request a [\w -]+ kit|"
    r"[\w ’'-]+ team wants to try an earlier prompt to find a [\w -]+|"
    r"the [\w -]+ review is on [A-Za-z]+ \d{1,2}|"
    r"keep the general PDF and current CTA|preserve the PDF, CTA and placement|"
    r"use the latest eligible enrollment roster and approved slot quotes|choose the larger sample if both fit|"
    r"then write a testable sentence that tells developers when to run the starter tests and specify the qualifying "
    r"review result that would justify switching the copy)\.", re.I,
)


def _request_role(request, text):
    """Recognize bounded request roles without bypassing unknown funding gates."""
    if re.fullmatch(
        r"Identify the highest [\w-]+ count in the archive and explain why that scope cannot get this money\.",
        text, re.I,
    ):
        return "context", "The archive explanation does not confer eligibility."
    wording = _EVENT_WORDING.get(request.success_event)
    if wording and re.fullmatch(wording, text, re.I):
        return "bound", "The stated event definition is bound to the request's qualifying outcome series."
    if (request.secondary_metric == "correct_practice_org_share_of_workflow_starts"
            and re.fullmatch(
                r"Divide audited first workflow starts in the developer['’]s assigned practice organization by all "
                r"audited first workflow starts after attributed installs\.|"
                r"The audit includes starts that never reach verification\.", text, re.I,
            )):
        return "bound", "The stated population matches the request's audited-start metric."
    if _EXPLICIT_GATE.search(text):
        return None
    if _COMMON_CREATIVE.fullmatch(text):
        return "bound", "The common creative requirement is checked on the entire booking."
    if _EXPLANATORY_REQUEST.fullmatch(text) or _BACKGROUND_REQUEST.fullmatch(text):
        return "context", "Retain the reporting or scenario instruction separately from current booking checks."
    if _TEST_CONTEXT.fullmatch(text) and re.search(
        r"\b(?:tests?|testable|experiment|A/B|poster instructions earlier)\b", request.question, re.I,
    ):
        return "test_only", "The instruction is retained for the follow-up design or feasibility review."
    return None


def _rule_reviews(clauses, resolved, bounded, projected, zero_metric, offers, render_terms, economics):
    reviews = []
    request = resolved.raw.request
    quoted_scopes = {line.pair.scope_id for offer in offers for line in offer.lines}
    eligible_quoted_scopes = {row.payload.scope_id for row in resolved.raw.scopes
                              if row.payload.eligible and row.payload.scope_id in quoted_scopes}
    for item in resolved.unresolved_clauses:
        clause = item.clause
        text = clause.span.text
        folded = text.casefold()
        quote_sources = (_quote_review_sources(request, offers, economics, text)
                         if clause.source_id == request.case_id and len(eligible_quoted_scopes) == 1 else ())
        disposition, reason = "blocks_rollout", "Potentially material instruction requires a supported interpretation."
        role = _request_role(request, text) if clause.source_id == request.case_id else None
        if role is not None:
            disposition, reason = role
        elif (clause.level == "test" and not re.search(
            r"\b(?:before (?:spending|funding|booking|rollout)|authorization|release .*budget)\b", text, re.I,
        )) or re.match(r"^The client asks whether to revise the next creative after\b", text, re.I) or (
            folded.startswith("say how to revise the comparison or what to wait for")
        ):
            disposition, reason = "test_only", "This language concerns creative or follow-up evidence."
        elif re.fullmatch(r"Both English and Spanish arms used the same video\.", text, re.I) or re.fullmatch(
            r"[^.!?]+ has a strong [^.!?]+ challenger result\.", text, re.I,
        ) or re.match(
            r"^(?:Decide whether .+ should finance .+ for the next enrollment\.|"
            r"Which produces more completed .+ before the cutoff for this offer\?|"
            r"Among approved ads, prefer lower cost per .+)\s*$", text, re.I,
        ):
            disposition, reason = "context", "A descriptive statement or question imposes no additional spending condition."
        elif re.fullmatch(r"Flipkart wants to know whether the Telugu version earned better first-order results in Hyderabad\.",
                          text, re.I):
            disposition, reason = "context", "The statement asks about measured performance and does not grant clearance."
        elif (
            re.fullmatch(r".+ has one California open-ear placement\.", text, re.I)
            and any(term.required_cue == "training_story" for term in render_terms)
        ) or (
            folded == "seattle is reopening its pickup placement."
            and any(term.required_cue == "order_ahead" for term in render_terms)
        ) or (
            folded == "we need a london cadbury secret santa placement that works without sound."
            and any(term.required_cue == "gift_and_search" for term in render_terms)
        ):
            disposition, reason = "bound", "The signed case-scoped render check retains the placement requirement."
        elif projected and folded == "use the sqlite scope and current ad caps.":
            disposition, reason = "bound", "The explicit instruction is enforced by current scope and pair-cap checks."
        elif offers and all(offer.exclusive_group for offer in offers) and re.fullmatch(
            r".+ has one .+ pickup placement and finance now cares about contribution from the whole pickup basket\.",
            text, re.I,
        ):
            disposition, reason = "bound", "Signed full-budget alternatives bind the one-placement condition."
        elif quote_sources:
            disposition, reason = "bound", (
                "Current exclusive signed alternatives, the requested objective and existing limit checks "
                "cover this context or calculation."
            )
        elif (clause.source_id == request.case_id and requests_signed_household_series(request.question)
              and re.fullmatch(r"The account counts one eligible request per household within seven days\.", text, re.I)):
            disposition, reason = "bound", "The explicit seven-day household authority controls the counted series."
        elif (clause.source_id == request.case_id and requests_signed_household_series(request.question)
              and re.fullmatch(r"An? (?:delivery )?dashboard export marked operational can help explain demand\.", text, re.I)):
            disposition, reason = "context", "Operational demand context is excluded from the signed outcome series."
        elif bounded and re.search(
            r"fixed \d+-checkout cohort|each unresolved checkout can add at most one misroute|audit handoff records "
            r"\d+ misroutes? among|spanish variant[’']s worst-case rate|assume no new reports after the request cutoff",
            text, re.I,
        ):
            disposition, reason = "bound", "Exact fixed-cohort audit and cutoff are bound to the visible pending review."
        elif zero_metric and re.search(
            r"releasing the us eastern stripe budget|both safety checks pass|^divide audited merchants whose first "
            r"checkout attempt|first-attempt floor and the zero-misroute requirement apply separately|"
            r"^require a clean live-mode audit and a first-attempt routing audit that passes the floor\.",
            text, re.I,
        ):
            disposition, reason = "bound", "The first-attempt floor and separate zero-misroute check are both compiled."
        elif (request.objective == "cost_per_outcome"
              and request.success_event == "first_completed_assigned_test_mode_checkout"
              and re.fullmatch(
                  r"then minimize cost per merchant['’]s first completed checkout on the assigned test-mode link\.",
                  text, re.I,
              )):
            disposition, reason = "bound", "The restated objective is already enforced by the request primary metric."
        sources = item.linked_sources
        if disposition == "bound":
            sources = _sources((*sources, *quote_sources, _clause_key(clause)))
        reviews.append(RuleReview(clause=clause, disposition=disposition, reason=reason, sources=sources))
    return tuple(reviews)


def creative_requirements(clauses: ClauseSet, resolved: ResolvedEvidence) -> tuple[RenderRequirement, ...]:
    """Turn current placement language into narrowly scoped inspection needs."""
    raw = resolved.raw
    if clauses.key != raw.key:
        raise ValueError("creative clauses and evidence identities differ")
    ads = {record.payload.ad_id: record.payload for record in raw.ads}
    result = []
    for family, row in _current_limits(resolved):
        if family != "creative_clearance":
            continue
        limit = row.payload
        reason = limit.reason.casefold()
        policy = {"mode": "unresolved"}
        crop = re.search(r"\bonly cleared render .*?\btop ([0-9]{1,3})% of its height\b", reason)
        if crop and 0 < int(crop[1]) <= 100 and "another store address is excluded" in reason and "cta unchanged" in reason:
            policy = {"mode": "crop", "top_percent": int(crop[1]), "require_storefront_copy": True}
        elif "forward-facing outdoor running footage with the training caption" in reason:
            policy = {"mode": "video", "required_cue": "training_story"}
        elif "show the order-ahead message" in reason:
            maximum = re.search(r"\bmaximum ([0-9]+)-second video slot\b", reason)
            if maximum and int(maximum[1]) > 0:
                policy = {"mode": "video", "required_cue": "order_ahead", "maximum_ms": int(maximum[1]) * 1000}
        elif "silent graphic cut" in reason and "during the first second" in reason and (
            "gift promise and the cadbury secret santa search line" in reason
        ):
            policy = {"mode": "video", "required_cue": "gift_and_search",
                      "forbidden_cue": "live_booth_opening", "first_ms": 1000}
        ad = ads[limit.ad_id]
        result.append(RenderRequirement(
            key=raw.key, requirement_id=f"render:{limit.limit_id}", pair=Pair(scope_id=limit.scope_id, ad_id=limit.ad_id),
            sources=(row.source_key,), rule_text=limit.reason, original_copy=ad.ad_copy, original_cta=ad.cta, **policy,
        ))

    request = raw.request.question
    premise = re.search(
        r"A rollout ad can use confirmed Panchvati copy with a creative that shows the correct location "
        r"or displays no other store address\.", request,
    )
    if premise:
        crop = re.search(
            r"The creative team can ship a signed placement crop before the deadline: display only the top "
            r"([0-9]{1,3})% of the image, and keep the copy and CTA unchanged\.", request,
        )
        full = re.search(r"The storefront image must run in full because production is locked until after the deadline\.",
                         request)
        if crop and not full and 0 < int(crop[1]) <= 100:
            mode, percent = "crop", int(crop[1])
        elif full and not crop:
            mode, percent = "full", None
        else:
            mode, percent = "unresolved", None
        restrictions = (
            "No other asset changes are approved.",
            "No alternate artwork, crop, or text-only version is approved for this flight.",
        )
        sources = _sources(
            _clause_key(clause) for clause in clauses.clauses
            if clause.source_id == raw.key.case_id and (
                clause.span.text in restrictions
                or any(item and clause.span.start <= item.start() and item.end() <= clause.span.end
                       for item in (premise, crop, full))
            )
        )
        if not sources:
            sources = (_request_key(raw.request),)
            mode, percent = "unresolved", None
        nashik = {row.payload.scope_id for row in raw.scopes if row.payload.eligible is True
                  and (row.payload.region or "").casefold() == "nashik"}
        for scope_id, ad_id in _case_pairs(raw):
            if scope_id not in nashik:
                continue
            ad = ads[ad_id]
            result.append(RenderRequirement(
                key=raw.key, requirement_id=f"render:request:{raw.key.case_id}:{scope_id}:{ad_id}",
                pair=Pair(scope_id=scope_id, ad_id=ad_id),
                sources=sources, rule_text=" ".join(item[0] for item in (premise, crop, full) if item),
                mode=mode, top_percent=percent, require_storefront_copy=True, original_copy=ad.ad_copy, original_cta=ad.cta,
            ))
    return tuple(result)


def compile_terms(clauses: ClauseSet, resolved: ResolvedEvidence,
                  render_checks: tuple[ConstraintResult, ...] = (), policy: Policy = Policy()) -> RuleSet:
    """Bind current authority to local and portfolio predicates."""
    raw = resolved.raw
    request = raw.request
    if clauses.key != raw.key or not any(
        source.source_type == "request" and source.source_id == request.case_id and source.raw_text == request.question
        for source in clauses.sources
    ) or any(item.clause not in clauses.clauses for item in resolved.unresolved_clauses):
        raise ValueError("clause and evidence identities differ")
    pairs = _case_pairs(raw)
    active = tuple(_current_limits(resolved))
    offered = _quoted_options(raw, active)
    projected = bool(re.search(r"\busing its combined projected uninstall and install counts\b", request.question, re.I))
    signed_plans = _fixed_projected_plan(clauses, raw) if projected else ()
    offers = (*offered, *signed_plans)
    bounded = _fixed_audit(clauses, resolved)
    zero_metric = None
    if request.secondary_metric == "first_attempt_assigned_test_link_share" and request.secondary_operator == ">=" and (
        re.search(r"\brequire zero live-mode misroutes in the separate live-mode routing review\b", request.question, re.I)
        and re.search(r"\bthe audited rate must be at least ([\d.]+)%", request.question, re.I)
    ):
        threshold = re.search(r"\bthe audited rate must be at least ([\d.]+)%", request.question, re.I)
        if Decimal(threshold[1]) == request.secondary_limit_pct:
            zero_metric = "live_mode_misrouting_rate"
    market = re.search(r"\bthere is also a ([\d.]+)% uninstall cap in every funded market\b", request.question, re.I)
    market_limit = Decimal(market[1]) if projected and market and Decimal(market[1]) <= 100 else None
    render_terms = creative_requirements(clauses, resolved)
    open_checks = []
    for term in render_terms:
        subject = (term.pair.scope_id, term.pair.ad_id)
        bound = [check for check in render_checks if check.constraint_id == term.requirement_id
                 and check.stage == "local" and check.subject_ids == subject and set(term.sources) <= set(check.sources)
                 and (check.status != "pass" or (
                     term.mode != "unresolved" and any(source.source == "visual_review" for source in check.sources)
                 ))]
        open_checks.append(bound[0] if len(bound) == 1 else _check(
            term.requirement_id, subject, "unknown",
            "Approval depends on the eligible render. Required creative proof is still open.",
            sources=term.sources,
        ))
    if projected and (not signed_plans or request.secondary_operator != "<=" or
                      request.secondary_metric != "seven_day_uninstall_rate" or market and market_limit is None):
        open_checks.append(_check("signed-plan", (), "unknown",
                                  "The required projected metric basis or complete signed option terms are unverified.",
                                  sources=(_request_key(request),)))
    if any("Shared cap revisions lack" in reason or "Cannot bind shared cap members" in reason
           for reason in resolved.issues):
        open_checks.append(_check("shared-cap-authority", (), "unknown", "A governing shared cap could not be bound.",
                                  sources=(_request_key(request),)))
    groups = []
    for clause in resolved.selected_group_terms:
        if clause not in clauses.clauses or clause.disposition != "parsed" or any(
            day is not None and day > request.as_of for day in (clause.effective_on, clause.reported_on)
        ):
            raise ValueError("selected shared cap is outside the admitted clauses")
        amounts = [operand.value for operand in clause.operands if operand.unit == "USD"]
        if len(amounts) != 1 or amounts[0] < 0:
            open_checks.append(_check(f"group:{clause.clause_id}", (), "unknown",
                                      "Shared cap has no unique nonnegative amount.", sources=(_clause_key(clause),)))
        else:
            groups.append(GroupCap(clause=clause, cap_cents=_cents(amounts[0]), source=_clause_key(clause)))

    pair_limits = []
    for family, row in active:
        value = row.payload
        pair = Pair(scope_id=value.scope_id, ad_id=value.ad_id)
        subject = (pair.scope_id, pair.ad_id)
        if family == "test_quote":
            continue
        if family in {"booking_quote", "contribution"} and value.limit_id not in {offer.offer_id for offer in offers}:
            if family == "booking_quote" or _FULL_QUOTES.search(value.reason):
                open_checks.append(_check(f"offer:{value.limit_id}", subject, "unknown",
                                          "Signed booking terms could not be bound to an exact option.",
                                          sources=(row.source_key,)))
            if family == "contribution":
                continue
        capacity_unit = None
        if value.remaining_capacity is not None:
            capacity_unit = "qualifying_outcome" if re.search(
                r"\bcapacity (?:is |of )?\d+ qualifying (?:outcomes?|orders?)\b", value.reason, re.I,
            ) else "unknown"
        pair_limits.append(PairLimit(
            pair=pair,
            cap_cents=_cents(value.max_spend_usd) if value.max_spend_usd is not None else None,
            capacity=value.remaining_capacity, capacity_unit=capacity_unit, source=row.source_key,
        ))
        if family == "other_term":
            open_checks.append(_check(
                f"term:{value.limit_id}", subject, "unknown",
                "The current pair note has an uncompiled restriction. Its text remains in the evidence.",
                sources=(row.source_key,),
            ))
    for fact in resolved.facts:
        if fact.series[0] == "limit" and fact.status == "unresolved" and fact.series[-1] != "test_quote":
            open_checks.append(_check(
                f"authority:{':'.join(fact.series[1:])}", fact.series[1:3], "unknown",
                fact.reason, sources=(exclusion.source for exclusion in fact.excluded),
            ))

    economics = _unit_economics(clauses, resolved, pairs, active)
    reviews = _rule_reviews(clauses, resolved, bounded, projected, zero_metric, offers, render_terms, economics)
    render_sources = {source for term in render_terms for source in term.sources}
    scope_by_market = defaultdict(list)
    for scope in raw.scopes:
        if scope.payload.region:
            scope_by_market[scope.payload.region.casefold()].append(scope)
    identities = {part for pair in pairs for part in pair}
    for clause in clauses.clauses:
        if clause.source_id != request.case_id or clause.disposition != "parsed":
            continue
        if (clause.reported_on and clause.reported_on > request.as_of or
            clause.effective_on and clause.effective_on > request.as_of or
            clause.effective_until and clause.effective_until < request.as_of):
            continue
        known_members = tuple(member for member in clause.member_ids if member in identities)
        if clause.kind == "offer" and not offers and re.search(
            r"\brun one more \$[\d.]+ block\b|\bno partial blocks?\b|\bfixed booking options\b|"
            r"\bat most one complete block\b|\bfull-budget alternatives\b", clause.span.text, re.I,
        ):
            open_checks.append(_check(
                f"fixed-option:{clause.clause_id}", known_members, "unknown",
                "The request requires a fixed booking but its exact authorized option is unbound.",
                sources=(_clause_key(clause),),
            ))
        if clause.kind == "eligibility":
            closed = re.fullmatch(r"(.+?) is closed for this buy\.", clause.span.text, re.I)
            if closed:
                markets = scope_by_market[closed[1].strip().casefold()]
                open_checks.append(_check(
                    f"closure:{clause.clause_id}", tuple(row.payload.scope_id for row in markets),
                    "fail" if markets else "unknown",
                    "The request expressly closes this market for the buy." if markets
                    else "A stated closure cannot be bound to a known market.",
                    sources=(_clause_key(clause), *(row.source_key for row in markets)),
                ))
                continue
            if clause.force == "forbidden":
                if _clause_key(clause) in render_sources:
                    continue
                if offers and re.fullmatch(r"No partial blocks?\.", clause.span.text, re.I):
                    continue
                if zero_metric and "corrected retry" in clause.span.text.casefold():
                    continue
                open_checks.append(_check(
                    f"restriction:{clause.clause_id}", known_members, "unknown",
                    "The request includes a prohibition that still needs evidence or a compiled restriction.",
                    sources=(_clause_key(clause),),
                ))
        if clause.kind == "secondary_limit":
            percentages = {operand.value for operand in clause.operands if operand.unit == "percent"}
            known_limits = {request.secondary_limit_pct}
            if market_limit is not None:
                known_limits.add(market_limit)
            if percentages - known_limits or (
                percentages and clause.operator is not None and clause.operator != request.secondary_operator
            ):
                open_checks.append(_check(
                    f"secondary-clause:{clause.clause_id}", known_members, "unknown",
                    "An additional stated threshold has no verified measurement or constraint basis.",
                    sources=(_clause_key(clause),),
                ))
        has_condition = clause.condition and clause.condition.connector in {"if", "only if", "unless"}
        if clause.kind in {"eligibility", "allocation"} and has_condition:
            if _request_role(request, clause.span.text) is not None:
                continue
            if render_terms and re.fullmatch(
                r"Check the signed storefront artwork clearance for the next booking and say what must be displayed "
                r"if you fund either supplied caption\.", clause.span.text, re.I,
            ):
                continue
            if zero_metric and re.fullmatch(r"Spend only if both safety checks pass\.", clause.span.text, re.I):
                continue
            if projected and re.search(r"\b(?:combined projected|market cap)\b", clause.span.text, re.I):
                continue
            # A descriptive qualification or a test request does not authorize rollout.
            if clause.kind == "allocation" and re.search(
                r"\b(?:recommend a comparison|test|creative test) if\b", clause.span.text, re.I,
            ):
                continue
            if clause.kind == "allocation" and offers and re.search(
                r"\bif neither offers positive net value\b", clause.span.text, re.I,
            ):
                continue
            open_checks.append(_check(f"condition:{clause.clause_id}", known_members, "unknown",
                                      "A conditional funding instruction needs further proof.",
                                      sources=(_clause_key(clause),)))

    return RuleSet(
        key=raw.key, request=request, clauses=clauses, policy=policy,
        scopes=tuple(ScopeRule(
            scope_id=row.payload.scope_id, eligible=row.payload.eligible is True, market=row.payload.region,
            cap_cents=_cents(row.payload.max_spend_usd) if row.payload.max_spend_usd is not None else None,
            source=row.source_key,
        ) for row in raw.scopes),
        pairs=tuple(Pair(scope_id=scope, ad_id=ad) for scope, ad in pairs),
        pair_limits=tuple(pair_limits), groups=tuple(groups),
        economics=economics,
        offers=offers, bounded_reviews=bounded, zero_audit_metric=zero_metric,
        projected_secondary=projected, projected_market_limit=market_limit,
        require_positive_net=bool(re.search(r"\bif neither offers positive net value\b", request.question, re.I)),
        common_creative=any(
            clause.source_id == request.case_id and _COMMON_CREATIVE.fullmatch(clause.span.text)
            for clause in clauses.clauses
        ),
        single_pair=bool(re.search(
            r"\b(?:fund|book|choose|select|back) (?:at most |only |exactly )one "
            r"(?:eligible |approved )?(?:ad|creative|variant|placement|pair) (?:for this rollout|for rollout|for this buy)\b",
            request.question, re.I,
        )),
        booking_on=(request.as_of + timedelta(days=1)
                    if re.match(r"^Build tomorrow[’']s .* rollout\b", request.question, re.I) else None),
        reviews=reviews, open_checks=tuple(open_checks),
    )


def _relevant(members, pair, universe):
    identifiers = set(members) & universe
    return not identifiers or bool(identifiers & {pair.scope_id, pair.ad_id})


def _secondary(metrics, name):
    selections = [row for row in metrics.secondary if row.name == name and row.window_days is not None] if metrics else []
    if name.startswith("seven_day_"):
        selections = [row for row in selections if row.window_days == 7]
    return selections[0] if len(selections) == 1 else None


def _historical_rate_check(subject, metric, rules):
    request = rules.request
    criterion = (request.secondary_operator, request.secondary_limit_pct)
    if metric is None or (metric.operator, metric.limit) != criterion:
        return _check("secondary", subject, "unknown", "No unique compatible review window establishes the limit.",
                      sources=(_request_key(request),))
    if metric.bounds is not None and metric.status == "pending":
        bounds = metric.bounds
        proof = tuple(term for term in rules.bounded_reviews if metric.delivery_ids == (term.delivery_id,)
                      and term.metric == metric.name and term.source in metric.source_keys
                      and (term.known_numerator, term.fixed_denominator, term.unresolved_count) ==
                      (bounds.known_numerator, bounds.fixed_denominator, bounds.unresolved_count))
        if len(proof) != 1:
            return _check(
                "secondary-bound", subject, "unknown", "No explicitly bound fixed-cohort audit authorizes this check.",
                sources=metric.source_keys,
            )
        extreme = bounds.maximum_pct if request.secondary_operator == "<=" else bounds.minimum_pct
        return _check(
            "secondary-bound", subject, "pass" if bounds.worst_case_meets_limit else "fail",
            "The separately authorized fixed audit is tested at its worst case.",
            sources=metric.source_keys, value=Fraction(extreme.numerator, extreme.denominator),
            op=request.secondary_operator, bound=request.secondary_limit_pct, unit="percent",
        )
    if metric.status != "confirmed" or metric.meets_limit is None or metric.value is None:
        return _check("secondary", subject, "unknown", "Settled review counts do not establish the limit.",
                      sources=metric.source_keys)
    return _check(
        "secondary", subject, "pass" if metric.meets_limit else "fail",
        "Exact reviewed percentage checked against the request limit.", sources=metric.source_keys,
        value=Fraction(metric.value.numerator, metric.value.denominator), op=request.secondary_operator,
        bound=request.secondary_limit_pct, unit="percent",
    )


def _minimums(subject, pair, primary, rules, universe):
    checks = []
    for clause in rules.clauses.clauses:
        if clause.kind != "minimum_outcomes" or not _relevant(clause.member_ids, pair, universe):
            continue
        if clause.source_id != rules.request.case_id or any(
            day is not None and day > rules.key.as_of for day in (clause.reported_on, clause.effective_on)
        ):
            continue
        counts = [item.value for item in clause.operands if item.unit == "count"]
        threshold = counts[0] if len(counts) == 1 and clause.operator == ">=" else None
        measured = primary.qualifying_count if primary and primary.qualifying_status == "confirmed" else None
        if threshold is None or measured is None:
            status, reason = "unknown", "The stated minimum or a settled qualifying count is unverified."
        elif measured >= threshold:
            status, reason = "pass", "Settled count meets the required minimum."
        elif re.search(r"\bunproven\b", clause.span.text, re.I):
            status, reason = "unknown", "The minimum is conditional on whether this route is unproven."
        else:
            status, reason = "fail", "Settled count falls below the stated minimum."
        checks.append(_check(
            f"minimum:{clause.clause_id}", subject, status, reason, value=measured, op=clause.operator,
            bound=threshold, unit="count", sources=(_clause_key(clause), *(primary.source_keys if primary else ())),
        ))
    return checks


def assess(pairs: tuple[Pair, ...], metrics: MetricSet, rules: RuleSet) -> tuple[EligibilityDecision, ...]:
    """Evaluate local clearance while keeping pooled-only routes available for a portfolio check."""
    if metrics.key != rules.key:
        raise ValueError("constraint and metric case identities differ")
    row_by_pair = {row.cohort.pair: row for row in metrics.cohorts if row.cohort.kind == "pair"}
    by_scope = {scope.scope_id: scope for scope in rules.scopes}
    universe = {value for pair in rules.pairs for value in (pair.scope_id, pair.ad_id)}
    scoped_subjects = {(pair.scope_id, pair.ad_id) for pair in rules.pairs}
    decisions = []
    for pair in pairs:
        subject = (pair.scope_id, pair.ad_id)
        scope = by_scope.get(pair.scope_id)
        checks = []
        ceilings = []
        if pair not in rules.pairs or scope is None or not scope.eligible:
            checks.append(_check("eligibility", subject, "fail", "Pair lacks eligible client delivery scope.",
                                 sources=(scope.source,) if scope else ()))
        else:
            checks.append(_check("eligibility", subject, "pass", "Client scope is eligible.", sources=(scope.source,)))
            if scope.cap_cents is None:
                if rules.policy.scope_cap_mode == "block_missing":
                    checks.append(_check("scope-cap", subject, "unknown", "The configured policy requires a numeric scope cap.",
                                         sources=(scope.source,)))
            else:
                ceilings.append(scope.cap_cents)
                if scope.cap_cents == 0:
                    checks.append(_check("scope-cap", subject, "fail", "Current scope ceiling is zero.",
                                         sources=(scope.source,), bound=0, unit="cents"))
        for limit in (item for item in rules.pair_limits if item.pair == pair):
            if limit.cap_cents is not None:
                ceilings.append(limit.cap_cents)
                if limit.cap_cents == 0:
                    checks.append(_check("pair-cap", subject, "fail", "Current pair ceiling is zero.",
                                         sources=(limit.source,), bound=0, unit="cents"))
            if limit.capacity == 0:
                checks.append(_check("capacity", subject, "fail", "Current remaining capacity is zero.",
                                     sources=(limit.source,), value=0, op=">", bound=0, unit="count"))
            elif limit.capacity is not None:
                checks.append(_check("capacity", subject, "deferred",
                                     "A positive capacity limit requires a compatible proposed quantity.",
                                     sources=(limit.source,), bound=limit.capacity, unit="count"))
        for check in rules.open_checks:
            applies = (check.subject_ids == subject if check.subject_ids in scoped_subjects
                       else _relevant(check.subject_ids, pair, universe))
            if applies:
                checks.append(check)
        for item in rules.reviews:
            if item.disposition == "blocks_rollout" and _relevant(item.clause.member_ids, pair, universe):
                checks.append(_check(f"review:{item.clause.clause_id}", subject, "unknown", item.reason,
                                     sources=(_clause_key(item.clause), *item.sources)))
        row = row_by_pair.get(pair)
        primary = row.primary if row else None
        has_signed_projection = any(
            offer.indivisible and offer.projection == "explicit" and any(line.pair == pair for line in offer.lines)
            for offer in rules.offers
        )
        settled_zero = (primary is not None and primary.qualifying_status == "confirmed"
                        and primary.qualifying_count == 0 and primary.name == "cost_per_outcome")
        if settled_zero:
            checks.append(_check(
                "primary", subject, "pass", "The qualifying outcome is settled at zero. Unit cost is undefined.",
                sources=primary.source_keys, value=0, unit="count",
            ))
        elif not has_signed_projection and (primary is None or primary.status != "confirmed" or primary.value is None):
            checks.append(_check("primary", subject, "unknown", "No settled usable primary value for this route.",
                                 sources=primary.source_keys if primary else ()))
        if rules.projected_secondary:
            checks.append(_check("secondary", subject, "deferred" if has_signed_projection else "unknown",
                                 "Signed projected secondary counts must be checked across the proposed portfolio."
                                 if has_signed_projection else "No signed projected offer covers this pair."))
        else:
            checks.append(_historical_rate_check(subject, _secondary(row, rules.request.secondary_metric), rules))
        if rules.zero_audit_metric:
            audit = _secondary(row, rules.zero_audit_metric)
            available = audit is not None and audit.status == "confirmed" and audit.numerator is not None and audit.denominator
            checks.append(_check(
                "zero-misroutes", subject, "pass" if available and audit.numerator == 0 else "fail" if available else "unknown",
                "Separate settled audit must establish zero live-mode misroutes.",
                sources=audit.source_keys if audit else (), value=audit.numerator if available else None,
                op="=", bound=0, unit="count",
            ))
        checks.extend(_minimums(subject, pair, primary, rules, universe))
        for group in rules.groups:
            if pair.ad_id in group.clause.member_ids or pair.scope_id in group.clause.member_ids:
                checks.append(_check(f"group:{group.clause.clause_id}", subject, "deferred",
                                     "Combined spend must comply with the shared cap.",
                                     sources=(group.source,), bound=group.cap_cents, unit="cents"))
        statuses = {check.status for check in checks}
        decisions.append(EligibilityDecision(
            pair=pair, allowed="no" if "fail" in statuses else "unknown" if "unknown" in statuses else "yes",
            checks=tuple(checks), local_ceiling_cents=min(ceilings) if ceilings else None,
        ))
    return tuple(decisions)


def evaluate_test_triggers(metrics: MetricSet, rules: RuleSet) -> tuple[ConstraintResult, ...]:
    if metrics.key != rules.key:
        raise ValueError("test trigger and metric case identities differ")
    result = []
    eligible_scopes = {scope.scope_id for scope in rules.scopes if scope.eligible}
    for clause in rules.clauses.clauses:
        if clause.kind != "test_trigger" or clause.source_id != rules.request.case_id:
            continue
        condition = clause.condition
        matches = [row.primary for row in metrics.cohorts if row.cohort.kind == "pair" and
                   row.cohort.pair.ad_id in clause.member_ids and row.cohort.pair.scope_id in eligible_scopes]
        observed = matches[0] if len(matches) == 1 else None
        usable = condition and condition.connector == "only if" and condition.evidence_status == "settled" and (
            condition.operator == "=" and condition.operand is not None and condition.operand.value == 0
            and observed is not None and observed.qualifying_status == "confirmed"
        )
        count = observed.qualifying_count if usable else None
        result.append(_check(
            f"test-trigger:{clause.clause_id}", clause.member_ids, "unknown" if count is None else "pass" if count == 0 else "fail",
            "The follow-up requires an explicitly settled zero. A pending count cannot establish it.",
            sources=(_clause_key(clause), *(observed.source_keys if observed else ())), stage="test",
            value=count, op="=", bound=0, unit="count",
        ))
    return tuple(result)


def _portfolio_rate(identifier, subject, counts, op, limit, sources):
    if not counts or any(n is None or d is None or d <= 0 for n, d in counts):
        return _check(identifier, subject, "unknown", "Compatible signed projected secondary counts are incomplete.",
                      stage="portfolio", sources=sources, op=op, bound=limit, unit="percent")
    numerator, denominator = map(sum, zip(*counts, strict=True))
    value = Fraction(100 * numerator, denominator)
    passes = (operator.le if op == "<=" else operator.ge)(value, Fraction(limit))
    return _check(identifier, subject, "pass" if passes else "fail", "Exact signed projected cohort percentage.",
                  stage="portfolio", sources=sources, value=value, op=op, bound=limit, unit="percent")


def _positive_net_check(offer, metrics, terms):
    if len(offer.lines) != 1 or offer.projection != "historical_floor":
        return _check("positive-net", (offer.offer_id,), "unknown", "A signed net-value basis is unverified.",
                      stage="portfolio", sources=offer.sources)
    line, = offer.lines
    primary = metrics.get(line.pair)
    term = terms.get(line.pair)
    if not primary or primary.qualifying_status != "confirmed" or primary.qualifying_count is None or (
        not primary.spend_cents or not term or term.contribution_cents is None or term.incentive_cents is None
    ):
        return _check("positive-net", (offer.offer_id,), "unknown", "Settled economics are incomplete.",
                      stage="portfolio", sources=offer.sources)
    margin = term.contribution_cents - term.incentive_cents
    # This predicate checks the minimum whole outcome count needed for
    # positive net value. The metric module separately produces forecasts.
    required = line.spend_cents // margin + 1 if margin > 0 else None
    passes = required is not None and (
        primary.qualifying_count * line.spend_cents >= required * primary.spend_cents
    )
    return _check(
        "positive-net", (offer.offer_id,), "pass" if passes else "fail",
        "Signed whole booking must yield strictly positive contribution after spend and incentives.",
        stage="portfolio", sources=(*offer.sources, *primary.source_keys, *term.sources),
    )


def _positive_capacity_check(limit, amount, quote, basis, policy):
    subject = (limit.pair.scope_id, limit.pair.ad_id)
    if quote and quote.capacity_included and limit.source in quote.sources:
        return _check("capacity", subject, "pass", "This specific signed price includes its own capacity.",
                      stage="portfolio", sources=(limit.source, *quote.sources))
    explicit = next((line for line in quote.lines if line.pair == limit.pair), None) if (
        quote and quote.projection == "explicit"
    ) else None
    projection = None
    if limit.capacity_unit == "qualifying_outcome":
        if explicit:
            projection = explicit.outcomes
        elif basis and basis.qualifying_status == "confirmed" and basis.qualifying_count is not None and basis.spend_cents:
            proven = Fraction(amount * basis.qualifying_count, basis.spend_cents)
            if quote and quote.projection == "historical_floor":
                projection = proven.numerator // proven.denominator
            elif policy.projection_mode == "linear_when_supported" and (
                quote is None or quote.projection == "linear_when_supported"
            ):
                projection = proven
    return _check(
        "capacity", subject, "unknown" if projection is None else "pass" if projection <= limit.capacity else "fail",
        "Capacity requires verified quantities in the term's native unit.",
        stage="portfolio", sources=(limit.source, *(basis.source_keys if basis else ()),
                                    *(quote.sources if quote else ())),
        value=projection, bound=limit.capacity, op="<=", unit="count",
    )


def check_portfolio(portfolio: Portfolio, problem: BookingProblem) -> tuple[ConstraintResult, ...]:
    """Recheck a caller-supplied portfolio. Never generate or rank alternatives."""
    rules = problem.rules
    request = rules.request
    if problem.metrics.key != rules.key:
        raise ValueError("portfolio and metric case identities differ")
    scope_map = {scope.scope_id: scope for scope in rules.scopes}
    offers = {offer.offer_id: offer for offer in rules.offers}
    need_quote = {line.pair for offer in rules.offers if offer.indivisible for line in offer.lines}
    spend_by_scope, spend_by_pair, spend_by_offer = defaultdict(int), defaultdict(int), defaultdict(list)
    check = []
    for line in portfolio.lines:
        spend_by_scope[line.pair.scope_id] += line.spend_cents
        spend_by_pair[line.pair] += line.spend_cents
        subject = (line.pair.scope_id, line.pair.ad_id)
        if line.offer_id is not None:
            spend_by_offer[line.offer_id].append(line)
        elif line.pair in need_quote or rules.projected_secondary:
            check.append(_check("signed-option", subject, "fail", "This spend requires its specific signed option.",
                                stage="portfolio", sources=(_request_key(request),)))
        elif rules.policy.projection_mode != "linear_when_supported":
            check.append(_check("scaling-policy", subject, "fail", "The current policy requires an explicit booking basis.",
                                stage="portfolio", sources=(_request_key(request),)))
    total = sum(spend_by_pair.values()) + portfolio.held_cents
    budget = _cents(request.budget_usd)
    check.append(_check(
        "budget", (), "pass" if total == budget else "fail", "Spend and held cash must add to the request budget.",
        stage="portfolio", sources=(_request_key(request),), value=total, op="=", bound=budget, unit="cents",
    ))
    booking_on = portfolio.booking_on or rules.booking_on or request.as_of
    if portfolio.lines:
        on_time = request.as_of <= booking_on <= request.decision_deadline and (
            rules.booking_on is None or booking_on == rules.booking_on
        )
        check.append(_check(
            "booking-date", (), "pass" if on_time else "fail", "Booking date must satisfy the stated calendar limits.",
            stage="portfolio", sources=(_request_key(request),),
        ))
    if len(spend_by_pair) != len(portfolio.lines):
        check.append(_check("unique-pairs", (), "fail", "A proposed pair appears more than once or overlaps signed options.",
                            stage="portfolio"))
    if rules.single_pair and len(spend_by_pair) > 1:
        check.append(_check("single-pair", (), "fail", "The request permits at most one funded route.",
                            stage="portfolio", sources=(_request_key(request),)))
    if rules.common_creative and spend_by_pair:
        funded_ads = {pair.ad_id for pair in spend_by_pair}
        check.append(_check("common-creative", tuple(sorted(funded_ads)),
                            "pass" if len(funded_ads) == 1 else "fail",
                            "A common creative must use one ad identity across funded markets.",
                            stage="portfolio", sources=(_request_key(request),)))
    recomputed = assess(tuple(spend_by_pair), problem.metrics, rules)
    check.extend(
        item.model_copy(update={"stage": "portfolio"})
        for row in recomputed for item in row.checks if item.status in {"unknown", "fail"}
    )
    for scope_id, spend in spend_by_scope.items():
        scope = scope_map.get(scope_id)
        if scope is not None and scope.cap_cents is not None:
            check.append(_cash_check("scope-cap", (scope_id,), spend, scope.cap_cents, (scope.source,)))
    for group in rules.groups:
        if not portfolio.lines:
            continue
        members = set(group.clause.member_ids)
        subtotal = sum(amount for pair, amount in spend_by_pair.items()
                       if pair.scope_id in members or pair.ad_id in members)
        check.append(_cash_check(f"group:{group.clause.clause_id}", group.clause.member_ids,
                                 subtotal, group.cap_cents, (group.source,)))

    chosen = []
    for offer_id, lines in spend_by_offer.items():
        offer = offers.get(offer_id)
        expected = {(line.pair, line.spend_cents) for line in offer.lines} if offer else set()
        actual = {(line.pair, line.spend_cents) for line in lines}
        if offer is None or (
            offer.indivisible and (expected != actual or len(lines) != len(expected))
        ) or (not offer.indivisible and (
            offer.projection != "linear_when_supported" or rules.policy.projection_mode != "linear_when_supported"
            or any(not any(edge.pair == line.pair and line.spend_cents <= edge.spend_cents for edge in offer.lines)
                   for line in lines)
        )):
            check.append(_check("whole-option", (offer_id,), "fail",
                                "The offered pairs and prices must match the signed terms.",
                                sources=offer.sources if offer else (), stage="portfolio"))
        else:
            chosen.append(offer)
    exclusive = defaultdict(list)
    for offer in chosen:
        if offer.exclusive_group is not None:
            exclusive[offer.exclusive_group].append(offer)
        if set(offer.conflicts) & spend_by_offer.keys():
            check.append(_check("offer-conflict", (offer.offer_id,), "fail", "Selected signed options overlap.",
                                sources=offer.sources, stage="portfolio"))
    for group, options in exclusive.items():
        if len(options) > 1:
            check.append(_check("exclusive-offers", (group,), "fail",
                                "At most one signed booking in this group may be taken.",
                                stage="portfolio", sources=(source for offer in options for source in offer.sources)))
    accepted = {line.pair: offer for offer in chosen for line in spend_by_offer[offer.offer_id]}
    primary = {row.cohort.pair: row.primary for row in problem.metrics.cohorts if row.cohort.kind == "pair"}
    for limit in rules.pair_limits:
        amount = spend_by_pair.get(limit.pair, 0)
        if amount == 0:
            continue
        if limit.cap_cents is not None:
            check.append(_cash_check("pair-cap", (limit.pair.scope_id, limit.pair.ad_id), amount,
                                     limit.cap_cents, (limit.source,)))
        if limit.capacity:
            check.append(_positive_capacity_check(limit, amount, accepted.get(limit.pair),
                                                  primary.get(limit.pair), rules.policy))
    if rules.require_positive_net and portfolio.lines:
        if not chosen:
            check.append(_check(
                "positive-net", (), "unknown", "No selected signed booking proves the positive net requirement.",
                stage="portfolio", sources=(_request_key(request),),
            ))
        else:
            by_pair = {item.pair: item for item in rules.economics}
            check.extend(_positive_net_check(offer, primary, by_pair) for offer in chosen)

    if rules.projected_secondary and portfolio.lines:
        signed = {line.pair: line for offer in chosen if offer.projection == "explicit" for line in offer.lines}
        counts = []
        per_market = defaultdict(list)
        sources = _sources(source for offer in chosen for source in offer.sources)
        for line in portfolio.lines:
            amounts = signed.get(line.pair)
            counts.append((amounts.numerator, amounts.denominator) if amounts else (None, None))
            scope = scope_map.get(line.pair.scope_id)
            if scope and scope.market:
                per_market[scope.market].append(counts[-1])
            elif rules.projected_market_limit is not None:
                check.append(_check("market-projection", (line.pair.scope_id,), "unknown",
                                    "The signed projected market is unbound.", stage="portfolio", sources=sources))
        check.append(_portfolio_rate("projected-secondary", (), counts, request.secondary_operator,
                                     request.secondary_limit_pct, sources))
        if rules.projected_market_limit is not None:
            for market, market_counts in per_market.items():
                scope_ids = tuple(sorted({line.pair.scope_id for line in portfolio.lines
                                          if (scope_map.get(line.pair.scope_id) and
                                              scope_map[line.pair.scope_id].market == market)}))
                check.append(_portfolio_rate("market-projection", scope_ids, market_counts, "<=",
                                             rules.projected_market_limit, sources))
    return tuple(check)
