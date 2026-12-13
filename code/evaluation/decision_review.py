"""Independent checks of source authority, measurements, and legal alternatives."""

from collections import Counter, defaultdict
from decimal import Decimal
from fractions import Fraction
from itertools import combinations
import re

from .artifacts import cents
from .checks import audit_bounds, floor_quote, review_pass


def _cash(value):
    return cents(Decimal(str(value)))


def _key(row):
    return row.native_key[0]


def _latest(rows, operands):
    if not rows:
        return None
    newest = max(row.reported_on for row in rows)
    candidates = [row for row in rows if row.reported_on == newest]
    if len({tuple(row[name] for name in operands) for row in candidates}) != 1:
        return None
    return min(candidates, key=lambda row: row.native_key)


def _definition(row):
    return (row["measurement_definition"] or "").casefold().strip()


def _outcome(rows, question):
    if "latest signed seven-day reconciliation" in question.casefold():
        rows = [row for row in rows if _definition(row).startswith("signed seven-day reconciliation")
                and "per household" in _definition(row)]
    else:
        signed = [row for row in rows if re.match(r"^signed.*\b(replac\w+|supersed\w+)\b", _definition(row))]
        if signed:
            rows = signed
        else:
            definitions = {re.sub(r"^(qualification review still open for this cohort|"
                                  r"final unique qualifying outcomes after reconciliation)\..*$",
                                  "qualification reconciliation", _definition(row)) for row in rows}
            if len(definitions) > 1:
                return None
    return _latest(rows, ("count", "settles_on"))


def _settled(row):
    return row is not None and row["count"] is not None and not re.search(
        r"\bpartial (?:window|export)\b|\bincomplete (?:reporting|measurement|review) window\b|"
        r"\b(?:final|last) day is incomplete\b", _definition(row),
    )


def _money_display(value):
    magnitude = abs(value)
    exact = (magnitude * 100 + Fraction(1, 2)) // 1
    return Fraction((-1 if value < 0 else 1) * exact, 100)


def _ratio(data):
    return None if data is None else Fraction(data["numerator"], data["denominator"])


def _pairs(case):
    result = defaultdict(list)
    for row in case.deliveries:
        result[row["scope_id"], row["ad_id"]].append(row)
    return result


def evaluate_metrics(case, row, trace, request, add):
    deliveries = {_key(item): item for item in case.deliveries}
    outcome_groups, review_groups = defaultdict(list), defaultdict(list)
    for item in case.outcomes:
        if (item["stage"], item["event"]) == ("outcome", request["success_event"]):
            outcome_groups[item["delivery_id"]].append(item)
    for item in case.reviews:
        if item["metric"] == request["secondary_metric"]:
            review_groups[item["delivery_id"], item["window_days"]].append(item)
    outcomes = {did: _outcome(outcome_groups[did], request["question"]) for did in deliveries}
    reviews = {key: _latest(items, ("numerator", "denominator", "settles_on")) for key, items in review_groups.items()}

    # Selected IDs must be attributable to the independently recovered current
    # series. Check them even when the published numerical value is unchanged.
    for fact in trace["facts"]:
        selected = fact.get("selected")
        if not selected:
            continue
        series = fact["series"]
        current = None
        if len(series) == 4 and series[0] == "outcome" and tuple(series[2:]) == ("outcome", request["success_event"]):
            current = outcomes.get(series[1])
        elif len(series) == 4 and series[0] == "secondary" and series[2] == request["secondary_metric"]:
            if series[3].isdigit():
                current = reviews.get((series[1], int(series[3])))
        if current and selected["native_key"] != list(current.native_key):
            add("wrong_authority", "evidence", "FAIL", "Selected report differs from the current compatible series.",
                (*selected["native_key"], _key(current)))

    groups = _pairs(case)
    seen = set()
    for metric in row.values["decision_metrics_json"]:
        pair = metric["scope"]["scope_id"], metric["ad_variant_id"]
        primary, secondary = metric["primary"], metric["secondary"]
        states = {"confirmed", "pending", "unavailable", "partial_window", "projected"}
        if (pair in seen or primary["name"] != request["objective"]
                or secondary["name"] != request["secondary_metric"]
                or secondary["operator"] != request["secondary_operator"]
                or secondary["limit"] != request["secondary_limit_pct"]
                or {primary["status"], secondary["status"]} - states
                or secondary["meets_limit"] is not None and type(secondary["meets_limit"]) is not bool):
            add("metric_contract", "reasoning", "FAIL", "Duplicate metric or objective, comparator, or status mismatch.", pair)
        seen.add(pair)
        ids = metric.get("delivery_ids", [])
        if not ids or set(ids) != {_key(item) for item in groups.get(pair, ())} or len(ids) != len(set(ids)):
            add("metric_membership", "evidence", "FAIL", "Metric delivery membership differs from the original pair.", pair)
            continue
        spend = sum(_cash(deliveries[did]["spend_usd"]) for did in ids)
        if metric.get("spend_usd") is not None and cents(metric["spend_usd"]) != spend:
            add("metric_spend", "reasoning", "FAIL", "Reported spend differs from unique delivery cash.", ids)
        selected = [outcomes[did] for did in ids]
        if all(_settled(item) for item in selected) and (len(ids) == 1 or len({_definition(item) for item in selected}) == 1):
            count = sum(item["count"] for item in selected)
            sources = tuple(_key(item) for item in selected)
            if metric.get("qualifying_outcomes") is not None and (
                type(metric["qualifying_outcomes"]) is not int or metric["qualifying_outcomes"] != count
            ):
                add("outcome_count", "reasoning", "FAIL", f"Settled sources give {count} qualifying outcomes.", sources)
            if primary["status"] == "confirmed":
                expected = Fraction(count) if request["objective"] == "max_confirmed_outcomes" else (
                    Fraction(spend, count * 100) if request["objective"] == "cost_per_outcome" and count else None
                )
                if expected is not None and primary["value"] != _money_display(expected):
                    add("primary_value", "reasoning", "FAIL", "Primary value differs from independently calculated operands.", sources)
        elif primary["status"] == "confirmed" or metric.get("qualifying_outcomes") is not None:
            if any(item is not None and not _settled(item) for item in selected):
                add("outcome_status", "reasoning", "FAIL", "An unresolved qualifying count was presented as settled.",
                    tuple(_key(item) for item in selected if item is not None))
            else:
                add("outcome_basis", "reasoning", "REVIEW", "The evaluator cannot establish a compatible outcome basis.", ids)

        window = re.fullmatch(r"(\d+) days", metric.get("window") or "")
        audit = [reviews.get((did, int(window[1]))) for did in ids] if window else []
        if window and all(audit):
            if all(item["numerator"] is not None and item["denominator"] for item in audit):
                numerator = sum(item["numerator"] for item in audit)
                denominator = sum(item["denominator"] for item in audit)
                if secondary["status"] == "confirmed" and (
                    (secondary.get("numerator"), secondary.get("denominator")) != (numerator, denominator)
                    or secondary["value"] != _money_display(Fraction(numerator * 100, denominator))
                    or secondary["meets_limit"] is not review_pass(
                        numerator, denominator, request["secondary_operator"], request["secondary_limit_pct"],
                    )
                ):
                    add("secondary_measurement", "reasoning", "FAIL",
                        f"Settled review counts are {numerator}/{denominator} before rounding.", tuple(map(_key, audit)))
            elif secondary["status"] == "confirmed" or secondary.get("numerator") is not None:
                add("secondary_status", "reasoning", "FAIL", "An unresolved or unusable review was reported as confirmed.",
                    tuple(map(_key, audit)))
        elif secondary["status"] == "confirmed":
            add("secondary_basis", "reasoning", "REVIEW", "No independent single-window denominator could be verified.", ids)
    for pair, _ in row.funding:
        if pair not in seen:
            add("missing_funded_metrics", "reasoning", "FAIL", "A funded placement has no metric record.", pair)
    return groups, outcomes, reviews


def _active_limits(case):
    by_pair = defaultdict(list)
    for row in case.limits:
        if row.effective_on <= case.request.as_of:
            by_pair[row["scope_id"], row["ad_id"]].append(row)
    active = {}
    for pair, terms in by_pair.items():
        date_key = max((item.effective_on, item.reported_on) for item in terms)
        active[pair] = [item for item in terms if (item.effective_on, item.reported_on) == date_key]
    return active


def _shared_limit(question, cutoff):
    group = re.search(r"\bshared cap covers (ad_\d+) and (ad_\d+) together", question, re.I)
    if group is None:
        return None
    active = [(day, _cash(value.replace(",", ""))) for day, value in re.findall(
        r"\bshared cap published and effective on (\d{4}-\d\d-\d\d) (?:was|is) \$([\d,.]+)", question, re.I,
    ) if day <= cutoff]
    if not active:
        return None
    latest = max(day for day, _ in active)
    caps = {cap for day, cap in active if day == latest}
    return frozenset(group.groups()), next(iter(caps)) if len(caps) == 1 else None


def _signed_single(case, request, choices, outcomes, secondary, caps, policy, add, funding, decision):
    question = request["question"]
    block = bool(re.search(r"\bbook at most one complete block at its signed amount\b", question, re.I))
    economic = bool(re.search(r"\bthe reservations are full-budget alternatives\b", question, re.I))
    if not (block or economic):
        return False
    offers = {}
    unresolved = False
    scopes = {_key(item): item for item in case.scopes}
    for pair, members in choices.items():
        scope, ad = pair
        scope_cap = scopes[scope]["max_spend_usd"]
        if scope_cap is None and policy["scope_cap_mode"] == "block_missing":
            continue
        if len(members) != 1:
            unresolved = True
            continue
        delivery = members[0]
        terms = [item for item in caps.get(pair, ()) if item["max_spend_usd"] is not None
                 and "signed" in item["reason"].casefold()]
        if len(terms) != 1:
            unresolved = True
            continue
        term = terms[0]
        price = _cash(term["max_spend_usd"])
        reserved = funding.get(pair)
        if reserved is not None and reserved != price:
            add("partial_signed_booking", "decision", "FAIL", f"The indivisible signed price is {price} cents.", (_key(term),))
        report = outcomes[_key(delivery)]
        expected = floor_quote(_cash(delivery["spend_usd"]), report["count"] if _settled(report) else None, price)
        if expected is None or secondary.get(pair) is None:
            unresolved = True
            continue
        if economic:
            contributions = re.findall(r"(?:gross |net )?contribution(?: before incentives)?(?: is|:)? \$([\d.]+)",
                                       term["reason"], re.I)
            if len(contributions) != 1 or request["incentive_cost_usd"] is None:
                unresolved = True
                continue
            score = expected * (_cash(contributions[0]) - _cash(request["incentive_cost_usd"])) - price
        else:
            score = expected
        if (secondary[pair] and price <= cents(request["budget_usd"])
                and (scope_cap is None or price <= _cash(scope_cap))):
            offers[pair] = (score, _key(term), price, expected, scope_cap is not None)
    if len(funding) > 1:
        add("exclusive_booking", "decision", "FAIL", "The signed terms permit at most one full booking.")
    observed = sum(offers[pair][0] for pair in funding if pair in offers)
    best = max((item[0] for item in offers.values()), default=0)
    if best > max(observed, 0) and all(pair in offers for pair in funding):
        level = "FAIL" if any(item[0] == best and item[4] for item in offers.values()) else "REVIEW"
        add("dominated_signed_option", "decision", level, f"Independently priced option scores {best} versus {observed}.",
            tuple(item[1] for item in offers.values() if item[0] == best))
    for proof in decision["lines"]:
        line = proof["line"]
        pair = line["pair"]["scope_id"], line["pair"]["ad_id"]
        if pair not in offers or line["spend_cents"] != offers[pair][2]:
            continue
        score, authority, _, count, _ = offers[pair]
        forecast = proof["forecast"]
        if (_ratio(forecast["qualifying_outcomes"]) != count or
                economic and _ratio(forecast["net_value_cents"]) != score):
            add("signed_projection", "reasoning", "FAIL",
                "Whole-count forecast or contribution after one incentive differs from the signed calculation.", (authority,))
    if funding and all(pair in offers and offers[pair][2] == amount for pair, amount in funding.items()):
        unit = "net_cents" if economic else "expected_outcomes"
        if decision["score_unit"] != unit or _ratio(decision["score"]) != observed:
            add("signed_objective", "reasoning", "FAIL", "Objective score differs from the original quote and settled yield.",
                tuple(offers[pair][1] for pair in funding))
    return not unresolved and all(pair in offers and offers[pair][2] == amount for pair, amount in funding.items())


def _simple_question(question):
    # Only certify an identifiable direct placement request. More complex
    # natural-language scopes are still tested for hard violations above.
    first = re.split(r"(?<=[?!])\s+", question, maxsplit=1)[0]
    remainder = question[len(first):].strip()
    return bool(re.match(r"^(?:Which (?:creative|ad|variant)(?: earns| should| gets| is)|"
                         r"Where should (?:the|we)\b)", first, re.I)) and (
        not remainder or bool(re.fullmatch(r"(?:Count|Credit) [^.!?]+\.", remainder, re.I))
    ) and not re.search(r"\b(?:test|peer|signed|either|unless|only if|alongside|control|forecast|video|creative handoff)\b",
                        question, re.I)


def evaluate_booking(case, row, trace, request, inputs, add):
    groups, outcomes, reviews = inputs
    scopes = {_key(item): item for item in case.scopes}
    active = _active_limits(case)
    policy = trace["policy"]
    funding = dict(row.funding)
    by_scope = Counter()
    by_ad = Counter()
    market_cap = {}
    secondary = {}
    first_attempt_audits = {}
    separate_first_attempt_floor = (
        len(funding) == 1
        and request["secondary_metric"] == "first_attempt_assigned_test_link_share"
        and re.search(r"\bfirst-attempt floor and the zero-misroute requirement apply separately\b",
                      request["question"], re.I)
    )
    rates = {}
    unresolved = set()
    for pair, deliveries in groups.items():
        scope, ad = pair
        local = scopes[scope]
        if not local["eligible"]:
            continue
        if local["max_spend_usd"] is None and policy["scope_cap_mode"] == "block_missing":
            continue
        limits = active.get(pair, [])
        market_cap[pair] = min([cents(request["budget_usd"])] +
                               [_cash(item["max_spend_usd"]) for item in limits if item["max_spend_usd"] is not None] +
                               ([_cash(local["max_spend_usd"])] if local["max_spend_usd"] is not None else []))
        if len(deliveries) != 1:
            unresolved.add(pair)
            continue
        item = deliveries[0]
        did = _key(item)
        candidates = [entry for (key, _), entry in reviews.items() if key == did]
        if len(candidates) == 1 and candidates[0] is not None:
            report = candidates[0]
            secondary[pair] = review_pass(report["numerator"], report["denominator"], request["secondary_operator"],
                                          request["secondary_limit_pct"])
            if (separate_first_attempt_floor and secondary[pair] is False
                    and (report.settles_on is None or report.settles_on <= case.request.as_of)):
                first_attempt_audits[pair] = report
        primary = outcomes[did]
        if not _settled(primary) or _cash(item["spend_usd"]) == 0 or secondary.get(pair) is None:
            unresolved.add(pair)
            continue
        rates[pair] = Fraction(primary["count"], _cash(item["spend_usd"]))
        for term in limits:
            if term["remaining_capacity"] is not None and rates[pair] > 0:
                market_cap[pair] = min(market_cap[pair], term["remaining_capacity"] // rates[pair])

    for pair, amount in funding.items():
        scope, ad = pair
        local = scopes.get(scope)
        by_scope[scope] += amount
        by_ad[ad] += amount
        if local is None or not local["eligible"] or pair not in groups:
            add("ineligible_placement", "decision", "FAIL", "Funded pair has no eligible scoped delivery.", pair)
            continue
        if local["max_spend_usd"] is None and policy["scope_cap_mode"] == "block_missing":
            add("blocked_null_cap", "decision", "FAIL", "The declared policy requires a numeric scope cap.", (scope,))
        terms = active.get(pair, [])
        caps = {_cash(item["max_spend_usd"]) for item in terms if item["max_spend_usd"] is not None}
        if len(caps) == 1 and amount > next(iter(caps)):
            add("pair_cap", "decision", "FAIL", f"Spend of {amount} cents exceeds the dated pair ceiling.",
                tuple(map(_key, terms)))
        elif len(caps) > 1:
            add("pair_cap_authority", "evidence", "REVIEW", "Current pair ceiling terms conflict.", tuple(map(_key, terms)))
        if any(item["remaining_capacity"] == 0 for item in terms):
            add("zero_capacity", "decision", "FAIL", "Current pair capacity is zero.", tuple(map(_key, terms)))
        if pair in first_attempt_audits:
            add("secondary_limit", "decision", "FAIL",
                "The funded placement fails the exact settled secondary limit.",
                (*pair, _key(first_attempt_audits[pair])))
    for scope, amount in by_scope.items():
        current = scopes.get(scope)
        if current is not None and current["max_spend_usd"] is not None and amount > _cash(current["max_spend_usd"]):
            add("scope_cap", "decision", "FAIL", f"Combined scope spend of {amount} cents exceeds its ceiling.", (scope,))
    shared = _shared_limit(request["question"], request["as_of"])
    if shared and shared[1] is not None:
        group, cap = shared
        if sum(by_ad[ad] for ad in group) > cap:
            add("shared_cap", "decision", "FAIL", f"Combined booking exceeds the effective shared cap of {cap} cents.",
                tuple(sorted(group)))

    eligible = {pair: values for pair, values in groups.items() if scopes[pair[0]]["eligible"]}
    decision = trace["decisions"]
    fixed = _signed_single(case, request, eligible, outcomes, secondary, active, policy, add, funding, decision)
    if not funding and not any(limit > 0 for limit in market_cap.values()):
        return "acceptable_hold"
    if fixed:
        return "correct_allocation" if funding else "acceptable_hold"
    if "signed media plan offers" in request["question"].casefold():
        selection = _fixed_media_plan(case, request, policy, funding, add, decision)
        if selection:
            return selection
    if not _simple_question(request["question"]) or request["objective"] != "cost_per_outcome":
        general = _verify_general_booking(
            case, request, trace, scopes, eligible, outcomes, reviews, active, rates, secondary,
            market_cap, unresolved, shared, policy, funding, add,
        )
        if general is not None:
            return general
        add("decision_requires_replay", "decision", "REVIEW",
            "Complete authorization or objective proof requires review of the original campaign terms.")
        return "review_required"
    if unresolved or shared or any(len(terms) > 1 for terms in active.values()):
        add("alternative_unverified", "decision", "REVIEW", "The complete set of eligible alternatives could not be certified.",
            tuple(sorted({part for pair in unresolved for part in pair})))
    for pair in funding:
        if secondary.get(pair) is False and pair not in first_attempt_audits:
            add("secondary_limit", "decision", "FAIL", "The funded placement fails the exact settled secondary limit.", pair)
        if pair in market_cap and funding[pair] > market_cap[pair]:
            add("capacity_ceiling", "decision", "FAIL", "Spend exceeds independently derived available room.", pair)
    if policy.get("projection_mode", "linear_when_supported") != "linear_when_supported":
        if funding:
            add("unsupported_scaling", "decision", "FAIL", "Divisible spending has no permitted projection under this policy.")
        return "acceptable_hold"
    legal = {pair: rate for pair, rate in rates.items()
             if rate > 0 and secondary[pair] and market_cap[pair] > 0}
    if funding:
        for pair, amount in funding.items():
            if pair in legal and any(other_rate > legal[pair] for other_rate in legal.values()):
                rivals = tuple(sorted(ad for (_, ad), rate in legal.items() if rate > legal[pair]))
                add("dominated_cost_route", "decision", "FAIL", "A feasible alternative has strictly lower exact unit cost.", rivals)
            elif pair in legal and amount != market_cap[pair]:
                add("unused_cost_route_room", "decision", "REVIEW", "The chosen route leaves room under the inferred ceilings.", pair)
        return "correct_allocation" if all(pair in legal for pair in funding) and len(funding) == 1 else "review_required"
    if legal:
        add("unsubstantiated_hold", "decision", "REVIEW", "An independently identified candidate could deliver positive outcomes.")
        return "review_required"
    return "acceptable_hold" if not unresolved else "review_required"


def _verify_general_booking(
    case, request, trace, scopes, eligible, outcomes, reviews, active, rates, secondary,
    market_cap, unresolved, shared, policy, funding, add,
):
    """Independently certify general divisible bookings when all terms and evidence are resolved."""
    if not all(k in trace for k in ("eligibility", "facts", "obligations")):
        return None
    if policy.get("projection_mode", "linear_when_supported") != "linear_when_supported":
        return None
    if (unresolved & set(funding)) or any(secondary.get(p) is not None for p in unresolved) or shared or any(
        len(terms) > 1 for terms in active.values()
    ):
        return None
    if any(fact.get("status") == "unresolved" for fact in trace["facts"]):
        return None
    if any(ob.get("status") in {"unavailable", "unresolved", "failed"} for ob in trace.get("obligation_details", ())):
        return None
    for entry in trace["eligibility"]:
        scope_id = entry["pair"]["scope_id"]
        ad_id = entry["pair"]["ad_id"]
        if scope_id not in scopes or not scopes[scope_id]["eligible"]:
            continue
        is_funded = (scope_id, ad_id) in funding
        for check in entry["checks"]:
            if check["status"] == "unknown" and (is_funded or check["constraint_id"] not in {"primary", "secondary"}):
                return None
            if check["constraint_id"] == "capacity" and check["status"] == "deferred":
                return None
    if trace["decisions"].get("chosen_offers"):
        return None

    zero_misroutes_required = bool(re.search(
        r"\brequire zero live-mode misroutes in the separate live-mode routing review\b",
        request["question"], re.I,
    ))
    misroute_ok = {}
    if zero_misroutes_required:
        for pair, deliveries in eligible.items():
            dids = {d["delivery_id"] for d in deliveries}
            matched = [
                dict(r.cells) for r in case.reviews
                if dict(r.cells).get("delivery_id") in dids
                and dict(r.cells).get("metric") == "live_mode_misrouting_rate"
                and (r.reported_on is None or r.reported_on <= case.request.as_of)
            ]
            matched.sort(key=lambda item: item.get("reported_on") or date.min)
            latest = matched[-1] if matched else None
            if latest and latest.get("numerator") == 0 and latest.get("denominator"):
                misroute_ok[pair] = True
            else:
                misroute_ok[pair] = False
                if pair in funding:
                    add("secondary_limit", "decision", "FAIL", "Funded route failed zero live-mode misroutes audit.", pair)

    objective = request["objective"]
    budget = _cash(request["budget_usd"])
    gain = {}
    if objective in {"cost_per_outcome", "max_confirmed_outcomes"}:
        for pair, rate in rates.items():
            if rate > 0 and secondary.get(pair) is True and market_cap.get(pair, 0) > 0 and misroute_ok.get(pair, True):
                gain[pair] = rate
    elif objective == "net_value":
        if request.get("outcome_value_usd") is None:
            return None
        unit_cents = _cash(request["outcome_value_usd"]) - (_cash(request["incentive_cost_usd"]) if request.get("incentive_cost_usd") is not None else 0)
        for pair, rate in rates.items():
            net_per_cent = rate * unit_cents - 1
            if net_per_cent > 0 and secondary.get(pair) is True and market_cap.get(pair, 0) > 0 and misroute_ok.get(pair, True):
                gain[pair] = net_per_cent
    else:
        return None

    for pair, amount in funding.items():
        if secondary.get(pair) is False:
            add("secondary_limit", "decision", "FAIL", "The funded placement fails the exact settled secondary limit.", pair)
        if pair in market_cap and amount > market_cap[pair]:
            add("capacity_ceiling", "decision", "FAIL", "Spend exceeds independently derived available room.", pair)
        if pair not in gain:
            return None

    # Compute greedy optimal allocation
    ordered = sorted(gain, key=lambda p: (-gain[p], p))
    if objective == "cost_per_outcome" and re.search(r"\bone [^.!?]+ booking\b|\bat most one\b", request["question"], re.I):
        ordered = ordered[:1]
    expected = {}
    remaining = budget
    for pair in ordered:
        if remaining <= 0:
            break
        take = min(remaining, market_cap[pair])
        if take > 0:
            expected[pair] = take
            remaining -= take

    if funding == expected and sum(funding.values()) <= budget:
        return "correct_allocation" if funding else "acceptable_hold"
    if not funding and expected:
        add("unsubstantiated_hold", "decision", "REVIEW", "An independently identified candidate could deliver positive outcomes.")
        return "review_required"
    return None


def _fixed_media_plan(case, request, policy, funding, add, decision):
    """Replay the release's explicitly enumerated fixed, overlapping options."""
    question = request["question"]
    standalones = re.findall(
        r"spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+) expected uninstalls?",
        question, re.I,
    )
    bundle = re.search(
        r"bundle: spend \$(\d+) on (\w+) (ad_\d+) for (\d+) qualifying orders and \$(\d+) on (\w+) (ad_\d+) for (\d+)\."
        r" The bundle projects (\d+) uninstall\w* from (\d+) \w+ installs and (\d+) from (\d+) \w+ installs",
        question, re.I,
    )
    if len(standalones) != 2 or bundle is None:
        return None
    scopes = {_key(scope): scope for scope in case.scopes}
    scoped_pairs = defaultdict(list)
    for scope, ad in _pairs(case):
        scoped_pairs[ad, (scopes[scope]["region"] or "").casefold()].append((scope, ad))
    usd1, market1, ad1, count1, usd2, market2, ad2, count2, n1, d1, n2, d2 = bundle.groups()
    markets = {(ad, market.casefold()) for _, ad, market, *_ in standalones}
    markets.update(((ad1, market1.casefold()), (ad2, market2.casefold())))
    if any(len(scoped_pairs[location]) != 1 for location in markets):
        return None
    cap = re.search(r"(\d+(?:\.\d+)?)% uninstall cap in every funded market", question, re.I)
    market_limit = Decimal(cap[1]) if cap else None
    def line(usd, ad, market, count, denominator, numerator):
        pair, = scoped_pairs[ad, market.casefold()]
        return pair, int(usd) * 100, int(count), int(numerator), int(denominator)

    options = [(line(*item),) for item in standalones]
    options.append((line(usd1, ad1, market1, count1, d1, n1),
                    line(usd2, ad2, market2, count2, d2, n2)))
    feasible = {(): ()}
    possible = {()}
    caps = _active_limits(case)
    for size in range(1, len(options) + 1):
        for picked in combinations(options, size):
            lines = [line for option in picked for line in option]
            signature = tuple(sorted((pair, amount) for pair, amount, *_ in lines))
            if len(dict(signature)) != len(lines):
                continue
            possible.add(signature)
            totals = Counter()
            for (scope, _), amount, *_ in lines:
                totals[scope] += amount
            if (sum(totals.values()) > cents(request["budget_usd"])
                    or any(not scopes[scope]["eligible"]
                           or scopes[scope]["max_spend_usd"] is None and policy["scope_cap_mode"] == "block_missing"
                           or scopes[scope]["max_spend_usd"] is not None
                           and _cash(scopes[scope]["max_spend_usd"]) < amount for scope, amount in totals.items())
                    or any(any(term["max_spend_usd"] is not None and amount > _cash(term["max_spend_usd"])
                               for term in caps.get(pair, ())) for pair, amount, *_ in lines)
                    or market_limit is not None and any(not review_pass(n, d, "<=", market_limit) for _, _, _, n, d in lines)
                    or not review_pass(sum(line[3] for line in lines), sum(line[4] for line in lines),
                                       request["secondary_operator"], request["secondary_limit_pct"])):
                continue
            feasible[signature] = tuple(lines)
    scores = {signature: sum(line[2] for line in lines) for signature, lines in feasible.items()}
    actual = tuple(sorted(funding.items()))
    if actual not in possible:
        add("invalid_fixed_option", "decision", "FAIL", "Spend does not match a nonoverlapping set of signed options.")
    elif actual not in feasible:
        add("fixed_option_limits", "decision", "FAIL", "The fixed option fails the independent cash, pooled, or market limits.")
    elif scores[actual] < max(scores.values()):
        add("dominated_fixed_option", "decision", "FAIL",
            f"Fixed plan projects {scores[actual]} qualifying outcomes versus {max(scores.values())} for a legal alternative.")
    if actual in feasible and actual:
        expected = {pair: (count, n, d) for pair, _, count, n, d in feasible[actual]}
        forecasts = {(proof["line"]["pair"]["scope_id"], proof["line"]["pair"]["ad_id"]): (
            _ratio(proof["forecast"]["qualifying_outcomes"]), proof["forecast"]["numerator"], proof["forecast"]["denominator"],
        ) for proof in decision["lines"]}
        if forecasts != expected or _ratio(decision["score"]) != scores[actual]:
            add("fixed_option_counts", "reasoning", "FAIL", "Forecast counts do not match the original signed option.")
    return "correct_allocation" if funding else "acceptable_hold"


def check_pending_bounds(case, row, request, add):
    match = re.search(r"fixed (\d+)-checkout cohort: (\d+) have been adjudicated and (\w+) are unresolved", request["question"], re.I)
    known = re.search(r"records (\d+) misroutes among the (\d+) adjudicated", request["question"], re.I)
    if not match or not known:
        return
    denominator, adjudicated = map(int, match.groups()[:2])
    adverse = int(known[1])
    best, worst, tolerance, allowed = audit_bounds(adverse, denominator, denominator - adjudicated,
                                                  request["secondary_limit_pct"])
    groups = _pairs(case)
    audits = [audit for audit in case.reviews if audit["metric"] == request["secondary_metric"]]
    pending_deliveries = {audit["delivery_id"] for audit in audits if audit["numerator"] is None
                          and audit["denominator"] == denominator and not any(
                              other["delivery_id"] == audit["delivery_id"] and other.reported_on > audit.reported_on
                              for other in audits)}
    if len(pending_deliveries) != 1:
        add("pending_roster_binding", "reasoning", "REVIEW", "The fixed pending roster could not be tied to one original delivery.")
        return
    for pair, _ in row.funding:
        if any(_key(delivery) in pending_deliveries for delivery in groups.get(pair, ())) and not allowed:
            add("pending_worst_case", "decision", "FAIL", f"Pending worst case is {worst} percent, above the limit.", pair)
    for item in row.values["decision_metrics_json"]:
        bounds = item.get("bounds")
        if bounds and (bounds.get("best_case_pct") != _money_display(best)
                       or bounds.get("worst_case_pct") != _money_display(worst)
                       or bounds.get("max_additional_adverse_events") != (tolerance if tolerance >= 0 else None)):
            add("pending_bounds", "reasoning", "FAIL", "Bounds or adverse-event tolerance disagree with the fixed audit roster.")
