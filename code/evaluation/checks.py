"""Independent arithmetic, feasibility and exhaustive booking checks."""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import product


def objective_value(objective: str, spent_cents: int, qualifying: int | None,
                    contribution_cents: int | None = None, incentive_cents: int | None = None):
    if objective not in ("cost_per_outcome", "max_confirmed_outcomes", "net_value"):
        raise ValueError("unknown objective")
    if spent_cents < 0 or qualifying is not None and qualifying < 0:
        raise ValueError("invalid historical base")
    if qualifying is None:
        return None
    if objective == "max_confirmed_outcomes":
        return Fraction(qualifying)
    if objective == "cost_per_outcome":
        return Fraction(spent_cents, qualifying * 100) if qualifying else None
    if contribution_cents is None or incentive_cents is None:
        return None
    return Fraction(qualifying * contribution_cents - qualifying * incentive_cents - spent_cents, 100)


def floor_quote(historical_cents: int, settled_count: int | None, quote_cents: int) -> int | None:
    if historical_cents < 0 or quote_cents < 0 or settled_count is not None and settled_count < 0:
        raise ValueError("invalid quote operands")
    if settled_count is None or historical_cents == 0:
        return None
    whole, _ = divmod(quote_cents * settled_count, historical_cents)
    return whole


def review_pass(numerator: int | None, denominator: int | None, op: str, limit: Decimal) -> bool | None:
    if op not in ("<=", ">=") or not limit.is_finite() or not 0 <= limit <= 100:
        raise ValueError("invalid audit comparator or limit")
    if numerator is None or denominator is None or denominator == 0:
        return None
    if numerator < 0 or denominator < numerator:
        raise ValueError("impossible review counts")
    above, below = limit.as_integer_ratio()
    observed_scaled = numerator * 100 * below
    limit_scaled = denominator * above
    if op == "<=":
        return observed_scaled <= limit_scaled
    return observed_scaled >= limit_scaled


def audit_bounds(known: int, denominator: int, unreviewed: int, limit: Decimal):
    if min(known, unreviewed) < 0 or denominator <= 0 or known + unreviewed > denominator:
        raise ValueError("invalid fixed audit")
    cents, divisor = limit.as_integer_ratio()
    tolerance, _ = divmod(cents * denominator, 100 * divisor)
    return (
        Fraction(known * 100, denominator), Fraction((known + unreviewed) * 100, denominator),
        tolerance - known, review_pass(known + unreviewed, denominator, "<=", limit),
    )


@dataclass(frozen=True)
class BookingBounds:
    budget_cents: int
    eligible: frozenset[tuple[str, str]]
    scope_caps: tuple[tuple[str, int], ...] = ()
    pair_caps: tuple[tuple[tuple[str, str], int], ...] = ()
    group_caps: tuple[tuple[frozenset[tuple[str, str]], int], ...] = ()


def booking_violations(bounds: BookingBounds, lines: tuple[tuple[tuple[str, str], int], ...],
                       held_cents: int) -> frozenset[str]:
    """Verify raw cash limits with evaluator-owned identities and integers."""
    failures = set()
    pairs = Counter()
    markets = Counter()
    for pair, amount in lines:
        if pair in pairs:
            failures.add("duplicate-pair")
        if type(amount) is not int or amount <= 0:
            failures.add("nonpositive")
        if pair not in bounds.eligible:
            failures.add("ineligible")
        pairs[pair] += amount
        markets[pair[0]] += amount
    if held_cents < 0 or sum(pairs.values()) + held_cents != bounds.budget_cents:
        failures.add("budget")
    if any(markets[scope] > cap for scope, cap in bounds.scope_caps):
        failures.add("scope")
    if any(pairs[pair] > cap for pair, cap in bounds.pair_caps):
        failures.add("pair")
    if any(sum(pairs[pair] for pair in members) > cap for members, cap in bounds.group_caps):
        failures.add("group")
    return frozenset(failures)


def tiny_feasible_bookings(bounds: BookingBounds, ordered_pairs: tuple[tuple[str, str], ...]):
    """Enumerate tiny synthetic cent vectors for the evaluator's feasibility tests."""
    if len(set(ordered_pairs)) != len(ordered_pairs) or bounds.budget_cents < 0:
        raise ValueError("invalid oracle inputs")
    for values in product(range(bounds.budget_cents + 1), repeat=len(ordered_pairs)):
        if sum(values) > bounds.budget_cents:
            continue
        lines = tuple((pair, value) for pair, value in zip(ordered_pairs, values, strict=True) if value)
        if not booking_violations(bounds, lines, bounds.budget_cents - sum(values)):
            yield values


@dataclass(frozen=True)
class OracleRoute:
    pair: tuple[str, str]
    ceiling: int
    observed_cents: int
    outcomes: int | None
    contribution_cents: int | None = None
    incentive_cents: int | None = None
    review_counts: tuple[int | None, int | None] | None = None
    outcome_capacity: int | None = None


@dataclass(frozen=True)
class OracleQuoteLine:
    pair: tuple[str, str]
    price: int
    outcomes: int | None
    value_cents: int | None = None
    projected_review: tuple[int, int] | None = None
    review_counts: tuple[int | None, int | None] | None = None
    outcome_capacity: int | None = None
    includes_capacity: bool = False


@dataclass(frozen=True)
class OracleOffer:
    name: str
    lines: tuple[OracleQuoteLine, ...]
    exclusive_group: str | None = None
    conflicts: frozenset[str] = frozenset()


@dataclass(frozen=True)
class OracleResult:
    best_score: Fraction
    feasible_positive: bool
    optimal_lines: frozenset[tuple[tuple[tuple[str, str], int, str | None], ...]]
    examined: int


def exhaustive_booking_oracle(bounds: BookingBounds, objective: str,
                              divisible: tuple[OracleRoute, ...], fixed: tuple[OracleOffer, ...],
                              *, local_limit: tuple[str, Decimal] | None = None,
                              pooled_limit: tuple[str, Decimal] | None = None,
                              market_limits: tuple[tuple[frozenset[str], str, Decimal], ...] = (),
                              single_pair: bool = False) -> OracleResult:
    """Check every tiny offer mask and cent vector without planner imports."""
    if objective not in {"cost_per_outcome", "max_confirmed_outcomes", "net_value"}:
        raise ValueError("unsupported oracle objective")
    best = Fraction(0)
    winners = {()}
    examined = 0
    feasible_positive = False
    for switches in product((False, True), repeat=len(fixed)):
        offers = tuple(option for option, take in zip(fixed, switches, strict=True) if take)
        for amounts in product(*(range(min(bounds.budget_cents, route.ceiling) + 1) for route in divisible)):
            examined += 1
            booked = [(line.pair, line.price, offer.name) for offer in offers for line in offer.lines]
            booked += [(route.pair, amount, None) for route, amount in zip(divisible, amounts, strict=True) if amount]
            cash = sum(price for _, price, _ in booked)
            if booking_violations(bounds, tuple((pair, price) for pair, price, _ in booked),
                                  bounds.budget_cents - cash) or (single_pair and len(booked) > 1):
                continue
            names = {offer.name for offer in offers}
            groups = [offer.exclusive_group for offer in offers if offer.exclusive_group is not None]
            if len(groups) != len(set(groups)) or any(offer.conflicts & names for offer in offers):
                continue
            parts = []
            reject = False
            for option in offers:
                for line in option.lines:
                    if line.outcomes is None or line.outcome_capacity == 0 or (
                        line.outcome_capacity is not None and not line.includes_capacity
                        and line.outcomes > line.outcome_capacity
                    ) or (objective == "net_value" and line.value_cents is None):
                        reject = True
                        break
                    parts.append((line.pair, line.outcomes, line.value_cents, line.projected_review, line.review_counts))
            for route, amount in zip(divisible, amounts, strict=True):
                if not amount:
                    continue
                if route.outcomes is None or route.observed_cents <= 0:
                    reject = True
                    break
                outcomes = Fraction(route.outcomes * amount, route.observed_cents)
                if route.outcome_capacity == 0 or (
                    route.outcome_capacity is not None and outcomes > route.outcome_capacity
                ):
                    reject = True
                    break
                net = None
                if route.contribution_cents is not None and route.incentive_cents is not None:
                    net = outcomes * route.contribution_cents - outcomes * route.incentive_cents - amount
                if objective == "net_value" and net is None:
                    reject = True
                    break
                parts.append((route.pair, outcomes, net, None, route.review_counts))
            if reject:
                continue
            if local_limit and any(
                counts is None or review_pass(*counts, *local_limit) is not True for _, _, _, _, counts in parts
            ):
                continue

            def pooled_pass(values, criterion):
                if not values:
                    return True
                if any(counts is None or counts[1] <= 0 for counts in values):
                    return False
                return review_pass(sum(counts[0] for counts in values), sum(counts[1] for counts in values),
                                   *criterion) is True

            if pooled_limit and not pooled_pass([part[3] for part in parts], pooled_limit):
                continue
            if any(not pooled_pass([part[3] for part in parts if part[0][0] in scopes], (op, limit))
                   for scopes, op, limit in market_limits):
                continue
            eligible_outcomes = sum((Fraction(part[1]) for part in parts), Fraction(0))
            if objective == "net_value":
                score = sum((Fraction(part[2]) for part in parts), Fraction(0))
            elif objective == "cost_per_outcome" and single_pair and cash:
                score = eligible_outcomes / cash
            else:
                score = eligible_outcomes
            feasible_positive = feasible_positive or bool(booked)
            canonical = tuple(sorted(booked, key=lambda item: (item[0], item[2] or "", item[1])))
            if score > best:
                best = score
                winners = {canonical}
            elif score == best:
                winners.add(canonical)
    return OracleResult(best, feasible_positive, frozenset(winners), examined)
