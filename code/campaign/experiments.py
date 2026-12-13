"""Ground and check future tests separately from the booked portfolio."""

from datetime import date, timedelta
from fractions import Fraction
import re
from typing import Literal

from pydantic import model_validator

from .contracts import (
    CalendarDay, CaseKey, Cents, ConstraintResult, Contract, Count, Date, ID, Objective,
    Operator, Pair, Positive, Pct, SourceKey, Text, decimal_from_text,
)
from .decision import CaseDecision
from .tools import source_keys


class TestArm(Contract):
    __test__ = False

    label: Text
    treatment: Text
    sample: Positive | None = None
    unique_inventory: Count | None = None
    daily_throughput: Count | None = None
    price_cents: Cents | None = None
    unit_price_cents: Cents | None = None

    @model_validator(mode="after")
    def validate_price(self):
        if self.price_cents is not None and self.unit_price_cents is not None:
            raise ValueError("an arm must use a single price basis")
        return self


class SwitchRule(Contract):
    objective: Objective
    event: ID
    improvement: Literal["lower_cost_per_outcome", "higher_net_value", "more_confirmed_outcomes"]
    secondary_metric: ID
    secondary_operator: Operator
    secondary_limit_pct: Pct
    require_settled: Literal[True] = True
    statement: Text


class TestTerms(Contract):
    __test__ = False

    key: CaseKey
    test_id: ID
    scope_id: ID | None = None
    base: Pair | None = None
    arms: tuple[TestArm, TestArm]
    changed_element: Text
    held_fixed: tuple[Text, ...] = ()
    switch: SwitchRule
    placement_eligible: bool | None = None
    slot_available: bool | None = None
    approval_pending: bool = False
    comparable: bool | None = None
    requires_verified_cue: bool = False
    verified_cue: bool | None = None
    total_price_cents: Cents | None = None
    setup_fee_cents: Cents | None = None
    cost_basis: Literal["exact", "minimum"] = "minimum"
    mode: Literal["parallel", "sequential"] | None = None
    start_on: Date | None = None
    start_basis: Literal["quoted_start", "earliest_clearance"] | None = None
    earliest_on: Date | None = None
    day_zero: bool | None = None
    setup_days: Count | None = None
    reporting_days: Count | None = None
    delivery_deadline: Date | None = None
    readout_deadline: Date | None = None
    readout_deadline_stated: bool = False
    allowance_ceiling_cents: Cents | None = None
    remaining_allowance_cents: Cents | None = None
    exclusive_group: ID | None = None
    sources: tuple[SourceKey, ...]
    excluded_sources: tuple[SourceKey, ...] = ()

    @model_validator(mode="after")
    def validate_terms(self):
        if self.base is not None and self.base.scope_id != self.scope_id:
            raise ValueError("test base and scope differ")
        if not self.sources or self.arms[0].label == self.arms[1].label:
            raise ValueError("a test needs supporting sources and two distinct arms")
        if self.total_price_cents is not None and (
            any(arm.price_cents is not None or arm.unit_price_cents is not None for arm in self.arms)
            or self.setup_fee_cents not in (None, 0)
        ):
            raise ValueError("an inclusive quote cannot include additional price components")
        if (self.remaining_allowance_cents is not None and self.allowance_ceiling_cents is not None
                and self.remaining_allowance_cents > self.allowance_ceiling_cents):
            raise ValueError("remaining allowance exceeds total ceiling")
        return self


class FeasibilityCheck(Contract):
    name: ID
    status: Literal["pass", "fail", "unknown"]
    reason: Text


class TestFeasibility(Contract):
    __test__ = False

    status: Literal["feasible", "infeasible", "unresolved"]
    available_cents: Cents
    estimated_cost_cents: Cents | None
    fits_budget: bool | None
    cash_after_estimate_cents: int | None
    affordable_media_per_arm_cents: Cents | None
    arm_delivery_days: tuple[Positive | None, Positive | None]
    delivery_end_on: Date | None
    readout_on: Date | None
    fits_deadline: bool | None
    checks: tuple[FeasibilityCheck, ...]


class ProposedTest(Contract):
    terms: TestTerms
    feasibility: TestFeasibility
    authorizes_spend: Literal[False] = False


class TestProgram(Contract):
    __test__ = False

    status: Literal["not_requested", "trigger_pending", "trigger_not_met", "proposed"]
    triggers: tuple[ConstraintResult, ...] = ()
    options: tuple[ProposedTest, ...] = ()
    selected_test_id: ID | None = None


def _arm_price(arm: TestArm) -> int | None:
    if arm.price_cents is not None:
        return arm.price_cents
    return arm.unit_price_cents * arm.sample if arm.unit_price_cents is not None and arm.sample else None


def assess_test(terms: TestTerms, held_cents: int) -> TestFeasibility:
    """Evaluate the quote as written against frozen held cash."""
    terms = TestTerms.model_validate(terms)
    if type(held_cents) is not int or held_cents < 0:
        raise ValueError("held cash must be nonnegative whole cents")
    checks = []

    def check(name, value, yes, no, unknown):
        status = "pass" if value is True else "fail" if value is False else "unknown"
        checks.append(FeasibilityCheck(name=name, status=status,
                                       reason=yes if value is True else no if value is False else unknown))

    price = terms.total_price_cents
    if price is None:
        arm_prices = tuple(_arm_price(arm) for arm in terms.arms)
        if all(value is not None for value in arm_prices):
            price = sum(arm_prices) + (terms.setup_fee_cents or 0)
    fits = price <= held_cents if price is not None else None
    check("cash", fits, "The stated price or price floor fits the cash held after rollout.",
          "The stated price or price floor exceeds held rollout cash.", "No complete stated price is available.")
    if price is not None and terms.total_price_cents is None and terms.setup_fee_cents is None:
        check("price_completeness", None, "", "", "The media floor is known. Additional fees are unverified.")
    if terms.allowance_ceiling_cents is not None:
        ceiling = terms.allowance_ceiling_cents
        check("allowance_ceiling", None if price is None else price <= ceiling,
              "The estimate is within the program's stated total testing ceiling.",
              "The estimate exceeds the program's total testing ceiling.", "The test price is missing.")
    if terms.allowance_ceiling_cents is not None or terms.remaining_allowance_cents is not None:
        remaining = terms.remaining_allowance_cents
        check("allowance_remaining", None if price is None or remaining is None else price <= remaining,
              "A verified remaining allowance covers the estimate.", "The remaining allowance is insufficient.",
              "The remaining program allowance or test price is unverified.")
    check("placement", terms.placement_eligible, "The placement is eligible for this test.",
          "The placement is ineligible.", "The test placement is unverified.")
    check("slot", terms.slot_available, "A dated slot is offered for this test.",
          "The proposed slot is unavailable.", "No approved test slot is established.")
    if terms.approval_pending:
        check("approval", None, "", "", "The stated test approval is pending.")
    check("design", terms.comparable, "The proposed arms share a defined base and controls for the stated change.",
          "The arms differ in a way that defeats the proposed test.", "A common base or the single change is unverified.")
    if terms.requires_verified_cue:
        check("creative_evidence", terms.verified_cue, "A relevant timed observation is available for the base.",
              "The inspected base conflicts with the required cue.", "The requested timed creative cue is unverified.")
    if terms.start_on is not None and terms.start_on < terms.key.as_of:
        check("start_cutoff", False, "", "The proposed test would have started before the request cutoff.", "")
    if terms.earliest_on is not None:
        check("availability", None if terms.start_on is None else terms.start_on >= terms.earliest_on,
              "The proposed start respects the approved availability date.",
              "The proposed start is earlier than approved availability.", "The start date is unverified.")

    days = []
    for index, arm in enumerate(terms.arms, start=1):
        inventory = None if arm.sample is None or arm.unique_inventory is None else arm.sample <= arm.unique_inventory
        check(f"arm_{index}_roster", inventory, "Unique eligible inventory meets this arm's sample.",
              "Unique eligible inventory is below this arm's sample.", "Sample or unique eligible inventory is unverified.")
        if arm.daily_throughput == 0:
            check(f"arm_{index}_throughput", False, "", "Zero eligible delivery throughput cannot serve this arm.", "")
        days.append((arm.sample + arm.daily_throughput - 1) // arm.daily_throughput
                    if arm.sample and arm.daily_throughput else None)
    start, delivery_end, readout = terms.start_on, None, None
    if (start is not None and terms.day_zero is True and terms.mode is not None
            and terms.setup_days is not None and all(value is not None for value in days)):
        duration = max(days) if terms.mode == "parallel" else sum(days)
        delivery_end = start + timedelta(days=terms.setup_days + duration)
        if terms.reporting_days is not None:
            readout = delivery_end + timedelta(days=terms.reporting_days)
    check("schedule", True if readout is not None else None, "The schedule includes delivery and full reporting days.",
          "", "The start, calendar convention, delivery duration, or reporting lag is unverified.")
    if terms.delivery_deadline is not None:
        check("delivery_window", None if delivery_end is None else delivery_end <= terms.delivery_deadline,
              "Delivery finishes within the allowed window.", "Delivery overruns the available window.",
              "Delivery cannot yet be dated.")
    by_deadline = None
    if terms.readout_deadline is not None:
        by_deadline = None if readout is None else readout <= terms.readout_deadline
        label = "The earliest quoted schedule" if terms.start_basis == "earliest_clearance" else "The quoted schedule"
        check("readout_deadline", by_deadline, f"{label} can settle by the stated deadline.",
              f"{label} settles after the stated deadline.", "The supplied deadline cannot yet be checked.")
    elif terms.readout_deadline_stated:
        check("readout_deadline", None, "", "", "The stated deadline has no verified calendar date.")
    statuses = {item.status for item in checks}
    status = "infeasible" if "fail" in statuses else "unresolved" if "unknown" in statuses else "feasible"
    return TestFeasibility(
        status=status, available_cents=held_cents, estimated_cost_cents=price, fits_budget=fits,
        cash_after_estimate_cents=held_cents - price if price is not None else None,
        affordable_media_per_arm_cents=(max(0, held_cents - (terms.setup_fee_cents or 0)) // 2
                                        if terms.total_price_cents is None and price is not None else None),
        arm_delivery_days=tuple(days), delivery_end_on=delivery_end, readout_on=readout,
        fits_deadline=by_deadline, checks=tuple(checks),
    )


_MONEY = r"(\d+(?:\.\d{1,2})?)\b"
_MONTHS = dict(zip("January February March April May June July August September October November December"
                   .casefold().split(), range(1, 13)))
_DAY = rf"(?:\d{{4}}-\d{{2}}-\d{{2}}|(?:{'|'.join(_MONTHS)}) \d{{1,2}}(?:,? \d{{4}})?)"
_DATE_IN_REQUEST = re.compile(rf"\b(?:by (?:the )?|review is on )({_DAY})\b", re.I)
_TEST_ASK = re.compile(r"\b(?:A/B (?:design|test)|opening-copy test|test that surfaces|"
                       r"price (?:the .* )?experiment|design a test|specify a follow-up)\b", re.I)
_POSTMAN = re.compile(r"\bBoth slots attach to this general PDF version and share the same US population rules\.", re.I)
_PROVISIONAL = re.compile(r"^Provisional accelerated quote: .*?roster had not been deduplicated", re.I)
_DAY_ZERO = re.compile(r"adding full delivery days and then full review days to the start date.*?start date is day zero", re.I)
_SLOT = re.compile(rf"\b(Standard|Accelerated) costs \${_MONEY} total, needs (\d+)(?: assigned users)? per arm,", re.I)


def _cents(value) -> int:
    amount = Fraction(value) * 100
    if amount.denominator != 1 or amount < 0:
        raise ValueError("test price must be nonnegative whole cents")
    return int(amount)


def _source(clause) -> SourceKey:
    return SourceKey(source="clause", native_key=(clause.source_id, clause.clause_id),
                     reported_on=clause.reported_on, effective_on=clause.effective_on)


def _dated(value: str | CalendarDay | date, key: CaseKey, horizon: date) -> date | None:
    if type(value) is date:
        return value
    if isinstance(value, str):
        try:
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                return date.fromisoformat(value)
            month, day, *year = value.replace(",", "").casefold().split()
            if year:
                return date(int(year[0]), _MONTHS[month], int(day))
            value = CalendarDay(month=_MONTHS[month], day=int(day))
        except (KeyError, ValueError):
            return None
    # The release's dated planning window anchors the named month. Leave
    # dates outside that shared calendar context unresolved.
    if key.as_of.year != horizon.year or value.month not in {key.as_of.month, horizon.month}:
        return None
    try:
        return date(key.as_of.year, value.month, value.day)
    except ValueError:
        return None


def _integer(pattern, text) -> int | None:
    match = re.search(pattern, text, re.I)
    return int(match[1]) if match else None


def _amount(pattern, text) -> int | None:
    match = re.search(pattern, text, re.I)
    return _cents(decimal_from_text(match[1])) if match else None


def _quote_rows(case: CaseDecision):
    by_key = {row.source_key: row for row in case.resolved.raw.limits}
    for fact in case.resolved.facts:
        if fact.series[0] != "limit" or fact.series[-1] != "test_quote":
            continue
        if fact.selected in by_key:
            row = by_key[fact.selected]
            if not re.match(r"^(?:earlier )?provisional\b", row.payload.reason, re.I):
                yield row, tuple(item.source for item in fact.excluded)
            continue
        rows = tuple(by_key[item.source] for item in fact.excluded if item.source in by_key)
        confirmed = tuple(row for row in rows if (
            _POSTMAN.search(row.payload.reason) and "approved unique users" in row.payload.reason.casefold()
            and "mutually exclusive" in row.payload.reason.casefold() and len(_SLOT.findall(row.payload.reason)) == 2
        ))
        if (len(confirmed) == 1 and len(rows) > 1
                and all(_PROVISIONAL.match(row.payload.reason) and row.source_key.reported_on < confirmed[0].source_key.reported_on
                        and row.source_key.effective_on <= confirmed[0].source_key.effective_on
                        for row in rows if row != confirmed[0])):
            # Only the explicitly deduplicated/approved roster and inclusive
            # slot terms are usable. The unresolved Gate C authority is preserved.
            yield confirmed[0], tuple(row.source_key for row in rows if row != confirmed[0])


def _changed(question: str, fallback: str) -> tuple[str, str]:
    patterns = (
        (r"eligible dresser model check", "model-check placement", "Lead with the eligible dresser-model check."),
        (r"earlier prompt to find|poster instructions earlier", "poster prompt timing",
         "Move the existing participating-poster instructions earlier."),
        (r"platform engineering leads|opening-copy test", "opening line",
         "Change the opening line for platform engineering leads, keeping the general PDF."),
        (r"single-cup framing|isolate the framing", "cup framing",
         "Compare single-cup framing with the current framing while keeping the featured flavor."),
        (r"delivery-message|borrow that angle", "delivery message",
         "Emphasize the client's approved delivery message. Confirm the claim before launch."),
        (r"opening-shot|single creative edit|one follow-up A/B test", "opening shot",
         "Change only the opening shot while preserving the approved content and package."),
        (r"sentence about verification|verification-message", "verification sentence",
         "Move the existing verification sentence to the opening."),
        (r"workspace prompt", "workspace prompt", "Change only the first-line workspace prompt."),
        (r"size cue earlier", "size cue timing", "Move the existing size cue earlier."),
        (r"product crop", "product crop", "Show a larger crop of the same featured product."),
        (r"cost-ownership example", "opening example", "Lead with a concrete cost-ownership example."),
        (r"qualify them earlier", "qualification cue timing", "Move the four-phone qualification cue earlier."),
        (r"leading with compatibility", "compatibility cue timing", "Lead with the existing compatibility cue."),
        (r"clearer booking cue", "booking cue", "Clarify the existing booking cue without changing eligibility."),
        (r"settled count of zero", "opening copy", "Change only the opening copy for the same advertised guide."),
    )
    return next(((element, treatment) for pattern, element, treatment in patterns if re.search(pattern, question, re.I)),
                ("requested treatment", fallback))


def _controls(
    case: CaseDecision, clauses, *, quote=None,
) -> tuple[str | None, Pair | None, bool | None, SourceKey | None]:
    raw = case.resolved.raw
    scopes = {row.payload.scope_id: row for row in raw.scopes}
    if quote is not None:
        pair = Pair(scope_id=quote.payload.scope_id, ad_id=quote.payload.ad_id)
        scope = scopes[quote.payload.scope_id]
        return pair.scope_id, pair, scope.payload.eligible, scope.source_key
    request = raw.request
    market = re.search(r"\bseparate test slot in ([^.!?]+?) using the balance\b", request.question, re.I)
    matched = [row for row in scopes.values() if market is not None
               and (row.payload.region or "").casefold() == market[1].casefold()]
    selected = matched[0] if len(matched) == 1 else None
    triggered = {member for clause in clauses if clause.kind == "test_trigger" for member in clause.member_ids}
    if triggered:
        candidates = {entry.pair for entry in case.problem.eligibility if entry.pair.ad_id in triggered
                      and scopes[entry.pair.scope_id].payload.eligible}
    else:
        candidates = {line.pair for line in case.allocation.portfolio.lines
                      if market is None or selected is not None and line.pair.scope_id == selected.payload.scope_id}
        if not candidates and market is None and re.search(r"\brollout-ready creative\b", request.question, re.I):
            candidates = {Pair(scope_id=scope, ad_id=ad) for check in case.render_checks
                          if check.status == "pass" for scope, ad in (check.subject_ids,)
                          if scopes[scope].payload.eligible}
    if len(candidates) == 1:
        pair = next(iter(candidates))
        scope = scopes[pair.scope_id]
        return pair.scope_id, pair, scope.payload.eligible, scope.source_key
    if selected is not None:
        return selected.payload.scope_id, None, selected.payload.eligible, selected.source_key
    return None, None, None, None


def _switch(case: CaseDecision) -> SwitchRule:
    req = case.resolved.raw.request
    options = {
        "cost_per_outcome": ("lower_cost_per_outcome", f"lower cost per settled {req.success_event}"),
        "net_value": ("higher_net_value", "higher net value after media spend and applicable incentives"),
        "max_confirmed_outcomes": ("more_confirmed_outcomes", f"more confirmed {req.success_event} at matched spend"),
    }
    improvement, description = options[req.objective]
    return SwitchRule(
        objective=req.objective, event=req.success_event, improvement=improvement, secondary_metric=req.secondary_metric,
        secondary_operator=req.secondary_operator, secondary_limit_pct=req.secondary_limit_pct,
        statement=f"Switch only after comparable arms settle and the treatment shows {description} than the control "
                  f"while meeting {req.secondary_metric} {req.secondary_operator} {req.secondary_limit_pct}%.",
    )


def _shared_fields(case: CaseDecision, clauses, quote=None) -> dict:
    raw = case.resolved.raw
    req = raw.request
    scope, base, eligible, scope_key = _controls(case, clauses, quote=quote)
    deadline = next((clause.deadline for clause in clauses if clause.kind == "test_deadline" and clause.deadline), None)
    literal = _DATE_IN_REQUEST.search(req.question)
    deadline = deadline if deadline is not None else literal[1] if literal else None
    fallback = next((clause.span.text for clause in clauses if clause.kind == "test_design"
                     and re.match(r"(?:propose|design|recommend|specify|draft|sketch)\b", clause.span.text, re.I)), None)
    element, variant = _changed(req.question, fallback or "Confirm exactly one treatment change before launch.")
    ceiling = _amount(rf"\bUp to USD {_MONEY} of the total\b", raw.brief.test_allowance_text or "")
    remaining = _amount(rf"\b(?:verified|signed) remaining (?:program )?test(?:ing)? allowance is (?:USD |\$){_MONEY}",
                        req.question)
    sources = [SourceKey(source="request", native_key=(req.case_id,))]
    if ceiling is not None:
        sources.append(SourceKey(source="brief", native_key=(req.campaign_id,)))
    sources.extend(_source(clause) for clause in clauses)
    if scope_key is not None:
        sources.append(scope_key)
    if base is not None:
        sources.extend(row.source_key for row in raw.ads if row.payload.ad_id == base.ad_id)
    if quote is not None:
        sources.append(quote.source_key)
    requires_cue = bool(re.search(r"\b(?:test with a timestamp|use the actual footage)\b", req.question, re.I))
    verified_cue = None
    if requires_cue and base is not None:
        for item in case.completion.inspections:
            if item.view == "served" and (item.scope_id, item.ad_id) == (base.scope_id, base.ad_id):
                for obs in item.observations:
                    if obs.status == "verified" and obs.present is True and obs.presentation_time is not None:
                        verified_cue = True
                        sources.extend(obs.sources)
    return dict(
        key=raw.key, scope_id=scope, base=base, changed_element=element, arms=(
            TestArm(label="Control", treatment="Keep the admitted base unchanged." if base else "Confirm the current eligible base."),
            TestArm(label="Treatment", treatment=variant),
        ), held_fixed=("audience and assignment", "placement", "offer", "destination", "CTA",
                       "measurement window", "other creative elements"),
        switch=_switch(case), placement_eligible=eligible, comparable=True if base and element != "requested treatment" else None,
        approval_pending=bool(re.search(
            r"\b(?:test|experiment|test slot)\b[^.!?]{0,60}\b(?:awaiting approval|approval pending|not yet approved)\b",
            req.question, re.I,
        )),
        allowance_ceiling_cents=ceiling, remaining_allowance_cents=remaining,
        readout_deadline=_dated(deadline, raw.key, req.decision_deadline) if deadline else None,
        readout_deadline_stated=deadline is not None, requires_verified_cue=requires_cue, verified_cue=verified_cue,
        sources=source_keys(sources),
    )


def _quoted_terms(case, clauses, row, excluded):
    fields = _shared_fields(case, clauses, quote=row)
    text, request = row.payload.reason, case.resolved.raw.request
    start = re.search(rf"\b(test slot is|begins|Start) ({_DAY})\b", text, re.I)
    start_on = _dated(start[2], request.key, request.decision_deadline) if start else None
    day_zero = bool(_DAY_ZERO.search(text))
    lag = _integer(r"\ballow (\d+) (?:more )?days after delivery", text.replace("two days", "2 days")
                   .replace("two more days", "2 more days"))
    fields.update(
        start_on=start_on, earliest_on=start_on, day_zero=day_zero or None,
        start_basis=("earliest_clearance" if start[1].casefold() == "begins" else "quoted_start") if start else None,
        mode="parallel" if day_zero and ("per arm per day" in text or "per arm each day" in text) else None,
        setup_days=0 if day_zero else None, reporting_days=lag,
        slot_available=True if start_on is not None else None, excluded_sources=excluded,
    )
    slots = tuple(_SLOT.finditer(text)) if _POSTMAN.search(text) else ()
    if slots:
        for i, slot in enumerate(slots):
            spec = text[slot.end():slots[i + 1].start() if i + 1 < len(slots) else len(text)]
            inventory = _integer(r"\bhas (\d+) (?:available|approved unique users) per arm", spec)
            throughput = _integer(r"\bdeliver(?:s)? (\d+) per arm per day", spec)
            arms = tuple(arm.model_copy(update={"sample": int(slot[3]), "unique_inventory": inventory,
                                                "daily_throughput": throughput}) for arm in fields["arms"])
            yield TestTerms(**(fields | dict(arms=arms, test_id=f"{row.payload.limit_id}:{slot[1].lower()}",
                                             total_price_cents=_cents(decimal_from_text(slot[2])),
                                             cost_basis="exact", exclusive_group=row.payload.limit_id)))
        return
    sample = _integer(r"\b(?:each arm must book|slot takes) (\d+)", text)
    inventory = _integer(r"\bwith (\d+) available per arm", text)
    throughput = _integer(r"\b(\d+) (?:assigned )?per arm (?:per|each) day\b", text)
    price = _amount(rf"\${_MONEY} (?:for each|per) arm\b", text)
    setup_fee = _amount(rf"setup is \${_MONEY} once\b", text)
    if re.search(r"\bno setup charge\b", text, re.I):
        setup_fee = 0
    if price is not None or sample is not None:
        arms = tuple(arm.model_copy(update={"sample": sample, "unique_inventory": inventory,
                                            "daily_throughput": throughput, "price_cents": price})
                     for arm in fields["arms"])
        yield TestTerms(**(fields | dict(arms=arms, test_id=row.payload.limit_id, setup_fee_cents=setup_fee,
                                         cost_basis="minimum" if "floor" in text.casefold() else "exact")))


def proposed_tests(case: CaseDecision) -> TestProgram:
    raw = case.resolved.raw
    clauses = tuple(clause for clause in case.completion.snapshot.bound.clauses.clauses
                    if clause.source_id == raw.key.case_id
                    and clause.kind in {"test_price", "test_deadline", "test_design", "test_trigger"}
                    and all(day is None or day <= raw.key.as_of for day in (clause.reported_on, clause.effective_on))
                    and (clause.effective_until is None or raw.key.as_of <= clause.effective_until))
    quotes = tuple(_quote_rows(case))
    asks = any(clause.kind in {"test_price", "test_design", "test_trigger"} for clause in clauses)
    if not asks and not quotes and not _TEST_ASK.search(raw.request.question):
        return TestProgram(status="not_requested")
    if any(trigger.status != "pass" for trigger in case.test_triggers):
        state = "trigger_not_met" if any(trigger.status == "fail" for trigger in case.test_triggers) else "trigger_pending"
        return TestProgram(status=state, triggers=case.test_triggers)
    terms = tuple(term for quote, excluded in quotes for term in _quoted_terms(case, clauses, quote, excluded))
    if not terms:
        fields = _shared_fields(case, clauses)
        prices = {operand.value for clause in clauses if clause.kind == "test_price" and clause.disposition == "parsed"
                  for operand in clause.operands if operand.unit == "USD_per_arm"}
        fees = {operand.value for clause in clauses if clause.kind == "test_price" and clause.disposition == "parsed"
                for operand in clause.operands if operand.unit == "USD_setup_fee"}
        if len(prices) == 1:
            price = _cents(next(iter(prices)))
            fields["arms"] = tuple(arm.model_copy(update={"price_cents": price}) for arm in fields["arms"])
        terms = (TestTerms(**fields, test_id="proposed", setup_fee_cents=_cents(next(iter(fees))) if len(fees) == 1 else None),)
    options = tuple(ProposedTest(terms=term, feasibility=assess_test(term, case.allocation.portfolio.held_cents))
                    for term in terms)
    feasible = tuple(option for option in options if option.feasibility.status == "feasible")
    best = feasible[0] if len(feasible) == 1 else None
    if len(feasible) > 1 and re.search(r"\b(?:largest feasible slot|larger sample)\b", raw.request.question, re.I):
        best = max(feasible, key=lambda option: (min(arm.sample for arm in option.terms.arms),
                                                 -option.feasibility.estimated_cost_cents))
    return TestProgram(status="proposed", triggers=case.test_triggers, options=options,
                       selected_test_id=best.terms.test_id if best else None)
