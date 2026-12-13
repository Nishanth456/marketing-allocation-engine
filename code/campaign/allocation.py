"""Exact booking optimization over current, authorized routes and signed quotes."""

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction

from .contracts import (
    AllocationAlternative, AllocationDecision, AllocationLineEvidence, AllocationSearch,
    BookingProblem, ExactRatio, ForecastLine, Offer, Pair, Portfolio, PortfolioLine, QuoteLine, SourceKey,
)
from .metrics import confirmed_yield, project
from .rules import assess, check_portfolio


class AllocationSearchIncomplete(RuntimeError):
    """A caller-imposed node limit prevented an optimality proof."""


def _fraction(value: ExactRatio) -> Fraction:
    return Fraction(value.numerator, value.denominator)


def _ratio(value: Fraction) -> ExactRatio:
    return ExactRatio(numerator=value.numerator, denominator=value.denominator)


def _pkey(pair: Pair):
    return (pair.scope_id, pair.ad_id)


def _key(pair, offer_id):
    return (*_pkey(pair), offer_id or "")


@dataclass(frozen=True, slots=True)
class _Route:
    pair: Pair
    offer: Offer | None
    ceiling: int
    gain: Fraction
    sources: tuple[SourceKey, ...]

    @property
    def key(self):
        return _key(self.pair, self.offer.offer_id if self.offer else None)

    def line(self, amount: int) -> PortfolioLine:
        return PortfolioLine(pair=self.pair, spend_cents=amount, offer_id=self.offer.offer_id if self.offer else None)


@dataclass(frozen=True, slots=True)
class _Fixed:
    offer: Offer
    lines: tuple[PortfolioLine, ...]
    forecast: tuple[ForecastLine, ...]


@dataclass(frozen=True, slots=True)
class _Candidate:
    portfolio: Portfolio
    score: Fraction
    rank: tuple
    checks: tuple


def _conflict(left: Offer | None, right: Offer | None) -> bool:
    if left is None or right is None or left.offer_id == right.offer_id:
        return False
    return (
        right.offer_id in left.conflicts or left.offer_id in right.conflicts
        or (left.exclusive_group is not None and left.exclusive_group == right.exclusive_group)
    )


def _capacity_floor(capacity: int, rate: Fraction) -> int:
    return int(capacity // rate)


class _Search:
    def __init__(self, problem: BookingProblem, node_limit: int | None):
        self.problem = problem
        self.rules = problem.rules
        self.request = self.rules.request
        if (problem.metrics.key != self.rules.key or self.request.key != self.rules.key
                or self.rules.clauses.key != self.rules.key):
            raise ValueError("booking inputs refer to different cases")
        self.budget = int(Fraction(self.request.budget_usd) * 100)
        self.booking_on = self.rules.booking_on or self.request.as_of
        self.is_net = self.request.objective == "net_value"
        self.single_cpo = self.rules.single_pair and self.request.objective == "cost_per_outcome"
        self.node_limit = node_limit
        self.offer_subsets = 0
        self.greedy_branches = 0
        self.bounded_nodes = 0
        self.verified = 0
        self.feasible_positive = False
        self.unresolved = False
        self.exclusions = []
        self.ranked = []
        self.rejected = []
        self._seen = {}
        self.best = None
        self.best_rank = None

        self.scopes = {scope.scope_id: scope for scope in self.rules.scopes}
        self.offers = {offer.offer_id: offer for offer in self.rules.offers}
        if (len(self.offers) != len(self.rules.offers) or len(self.scopes) != len(self.rules.scopes)
                or len(set(self.rules.pairs)) != len(self.rules.pairs)):
            raise ValueError("booking inputs contain duplicate offer, pair or scope identities")
        self.eligibility = {result.pair: result for result in assess(self.rules.pairs, problem.metrics, self.rules)}
        self.primary = {row.cohort.pair: row.primary for row in problem.metrics.cohorts if row.cohort.kind == "pair"}
        self.economics = {item.pair: item for item in problem.metrics.economics}
        self.limits = defaultdict(list)
        for limit in self.rules.pair_limits:
            self.limits[limit.pair].append(limit)
        self.cash_caps = self._cash_caps()
        self.fixed, self.routes = self._prepare()
        self.by_route = {route.key: route for route in self.routes}
        self.fixed_forecasts = {
            _key(line.pair, fixed.offer.offer_id): (fixed.offer, forecast)
            for fixed in self.fixed for line, forecast in zip(fixed.lines, fixed.forecast, strict=True)
        }
        self.signature_keys = tuple(sorted(self.by_route.keys() | self.fixed_forecasts.keys()))

    def _cash_caps(self):
        caps = {}
        for scope in self.rules.scopes:
            if scope.cap_cents is not None:
                members = frozenset(pair for pair in self.rules.pairs if pair.scope_id == scope.scope_id)
                caps[members] = min(caps.get(members, self.budget), scope.cap_cents)
        for group in self.rules.groups:
            labels = set(group.clause.member_ids)
            members = frozenset(pair for pair in self.rules.pairs if labels & set(_pkey(pair)))
            caps[members] = min(caps.get(members, self.budget), group.cap_cents)
        for decision in self.eligibility.values():
            if decision.local_ceiling_cents is not None:
                members = frozenset((decision.pair,))
                caps[members] = min(caps.get(members, self.budget), decision.local_ceiling_cents)
        return tuple(sorted(((members, cap) for members, cap in caps.items() if members),
                            key=lambda item: tuple(sorted(_pkey(pair) for pair in item[0]))))

    def _exclude(self, identifier, why, *, unresolved=False):
        self.exclusions.append(f"{identifier}: {why}")
        self.unresolved = self.unresolved or unresolved

    def _prepare(self):
        fixed = []
        for offer in sorted(self.rules.offers, key=lambda item: item.offer_id):
            if not offer.indivisible:
                continue
            if any(self.eligibility.get(line.pair) is None or
                   self.eligibility[line.pair].allowed != "yes" for line in offer.lines):
                self._exclude(offer.offer_id, "a signed line lacks local clearance",
                              unresolved=any(self.eligibility.get(line.pair) is None or
                                             self.eligibility[line.pair].allowed == "unknown" for line in offer.lines))
                continue
            forecast = project(offer, self.problem.metrics, self.rules.policy)
            if forecast.status != "projected" or self.is_net and any(
                line.net_value_cents is None for line in forecast.lines
            ):
                self._exclude(offer.offer_id, "signed forecast or economics unavailable", unresolved=True)
                continue
            lines = tuple(PortfolioLine(pair=line.pair, spend_cents=line.spend_cents, offer_id=offer.offer_id)
                          for line in offer.lines)
            fixed.append(_Fixed(offer, lines, forecast.lines))

        quotes = defaultdict(list)
        for offer in sorted(self.rules.offers, key=lambda item: item.offer_id):
            for edge in offer.lines:
                quotes[edge.pair].append((offer, edge.spend_cents))
        routes = []
        for pair in sorted(self.rules.pairs, key=_pkey):
            identifier = "/".join(_pkey(pair))
            eligibility = self.eligibility[pair]
            if eligibility.allowed != "yes":
                reasons = tuple(dict.fromkeys(check.reason for check in eligibility.checks
                                              if check.status in {"fail", "unknown"}))
                self._exclude(identifier, " ".join(reasons) or "local clearance unavailable",
                              unresolved=eligibility.allowed == "unknown")
                continue
            if self.rules.projected_secondary:
                # The compiled pooled provision requires whole signed counts.
                continue
            declared = tuple((offer, amount) for offer, amount in quotes[pair] if not offer.indivisible)
            if quotes[pair] and not declared:
                continue
            if self.rules.policy.projection_mode != "linear_when_supported":
                self._exclude(identifier, "current policy withholds historical scaling", unresolved=True)
                continue
            metric = self.primary.get(pair)
            rate = confirmed_yield(metric)
            if rate is None:
                self._exclude(identifier, "insufficient settled compatible history for a divisible yield", unresolved=True)
                continue
            term = self.economics.get(pair)
            if self.is_net and (term is None or term.contribution_cents is None or term.incentive_cents is None):
                self._exclude(identifier, "unresolved economic operands", unresolved=True)
                continue
            gain = rate * (term.contribution_cents - term.incentive_cents) - 1 if self.is_net else rate
            for offer, limit in declared or ((None, self.budget),):
                if offer is not None and offer.projection != "linear_when_supported":
                    self._exclude(offer.offer_id, "no approved proportional basis for this divisible offer", unresolved=True)
                    continue
                ceiling = min(limit, self.budget)
                for capacity in self.limits[pair]:
                    if capacity.capacity is None:
                        continue
                    if capacity.capacity == 0:
                        ceiling = 0
                    elif capacity.capacity_unit != "qualifying_outcome":
                        self._exclude(identifier, "positive capacity has no verified qualifying-outcome unit",
                                      unresolved=True)
                        ceiling = 0
                    elif rate > 0:
                        ceiling = min(ceiling, _capacity_floor(capacity.capacity, rate))
                if ceiling > 0:
                    sources = tuple(dict.fromkeys((
                        *metric.source_keys, *(term.sources if self.is_net else ()),
                        *(offer.sources if offer else ()),
                        SourceKey(source="request", native_key=(self.request.case_id,)),
                    )))
                    routes.append(_Route(pair, offer, ceiling, gain, sources))
        return tuple(fixed), tuple(sorted(routes, key=lambda route: route.key))

    def _tick(self):
        if self.node_limit is not None and self.offer_subsets + self.bounded_nodes > self.node_limit:
            raise AllocationSearchIncomplete("node limit reached before the search could prove optimality")

    def _facts(self, lines):
        total_score = Fraction(0)
        observed_basis_cents = 0
        spent = 0
        vector = {}
        for line in lines:
            key = _key(line.pair, line.offer_id)
            vector[key] = line.spend_cents
            spent += line.spend_cents
            if key in self.by_route:
                gain = self.by_route[key].gain
                total_score += gain * line.spend_cents
                if gain > 0:
                    observed_basis_cents += line.spend_cents
            else:
                offer, forecast = self.fixed_forecasts[key]
                number = forecast.net_value_cents if self.is_net else forecast.qualifying_outcomes
                total_score += _fraction(number)
                if offer.projection == "historical_floor":
                    observed_basis_cents += line.spend_cents
        if spent and self.single_cpo:
            total_score /= spent
        # Maximize benefit first. For positive ties prefer booked cash backed
        # by settled observations, then lower cost (supported room for a
        # single-route CPO comparison), then a stable earliest-key vector.
        reserve = spent if self.single_cpo else -spent
        rank = (total_score, observed_basis_cents if total_score > 0 else -spent, reserve,
                tuple(vector.get(key, 0) for key in self.signature_keys))
        return total_score, rank, spent

    def _consider(self, lines):
        canonical = tuple(sorted(lines, key=lambda line: _key(line.pair, line.offer_id)))
        if canonical in self._seen:
            return self._seen[canonical]
        score, rank, spent = self._facts(canonical)
        if spent > self.budget:
            return False
        portfolio = Portfolio(lines=canonical, held_cents=self.budget - spent, booking_on=self.booking_on)
        checks = check_portfolio(portfolio, self.problem)
        self.verified += 1
        valid = all(check.status == "pass" for check in checks)
        self._seen[canonical] = valid
        candidate = _Candidate(portfolio, score, rank, checks)
        if valid:
            self.feasible_positive = self.feasible_positive or bool(canonical)
            self.ranked.append(candidate)
            self.ranked.sort(key=lambda item: item.rank, reverse=True)
            del self.ranked[4:]
            if self.best is None or rank > self.best_rank:
                self.best, self.best_rank = candidate, rank
        elif not canonical:
            raise ValueError("full hold failed the original portfolio rules")
        else:
            self.unresolved = self.unresolved or any(check.status == "unknown" for check in checks)
            self.rejected.append(candidate)
            self.rejected.sort(key=lambda item: item.rank, reverse=True)
            del self.rejected[2:]
        return valid

    def _compatible_fixed(self, chosen, candidate):
        prefix = tuple(line for option in chosen for line in option.lines)
        lines = (*prefix, *candidate.lines)
        pairs = {line.pair for line in lines}
        return (
            len(pairs) == len(lines) and (not self.rules.single_pair or len(pairs) <= 1)
            and (not self.rules.common_creative or len({pair.ad_id for pair in pairs}) <= 1)
            and not any(_conflict(option.offer, candidate.offer) for option in chosen)
            and sum(line.spend_cents for line in lines) <= self.budget
            and all(sum(line.spend_cents for line in lines if line.pair in members) <= cap
                    for members, cap in self.cash_caps)
        )

    def _subsets(self, start, chosen):
        self.offer_subsets += 1
        self._tick()
        self._solve_residual(chosen)
        for index in range(start, len(self.fixed)):
            candidate = self.fixed[index]
            if self._compatible_fixed(chosen, candidate):
                self._subsets(index + 1, (*chosen, candidate))
            elif not chosen:
                # Keep evidence for an affordable standalone quote ruled out
                # by a structural cap, even though its search branch is closed.
                self._consider(candidate.lines)

    def _solve_residual(self, chosen):
        prefix = tuple(line for option in chosen for line in option.lines)
        prefix_valid = self._consider(prefix)
        spent = sum(line.spend_cents for line in prefix)
        if spent >= self.budget or (prefix and self.rules.single_pair):
            return
        available = tuple(
            route for route in self.routes if all(route.pair != line.pair for line in prefix)
            and not any(_conflict(route.offer, option.offer) for option in chosen)
            and (not self.rules.common_creative or not prefix or route.pair.ad_id == prefix[0].pair.ad_id)
        )
        if not available:
            return
        if self.rules.require_positive_net and (not prefix or not prefix_valid):
            # A divisible extension cannot supply or repair the independently
            # required signed whole-price net forecast.
            if not prefix:
                for route in available:
                    self._consider((route.line(1),))
            return
        if self.rules.single_pair:
            for route in available:
                self._vector_search(prefix, (route,))
        else:
            # With only upper bounds these lines cannot improve a positive
            # linear objective or restore feasibility. Verify witnesses for
            # the distinction between no feasible and no beneficial spend.
            if not self.feasible_positive:
                for route in available:
                    if route.gain <= 0:
                        self._consider((*prefix, route.line(1)))
            positive = tuple(route for route in available if route.gain > 0)
            if self.rules.common_creative:
                for ad_id in sorted({route.pair.ad_id for route in positive}):
                    self._vector_search(prefix, tuple(route for route in positive if route.pair.ad_id == ad_id))
            elif positive:
                self._vector_search(prefix, positive)

    def _vector_search(self, prefix, routes):
        if len(routes) == 1 and routes[0].gain <= 0:
            if not self.feasible_positive:
                self._consider((*prefix, routes[0].line(1)))
            return
        capacity_sets = {}
        for members, cap in self.cash_caps:
            active = frozenset(index for index, route in enumerate(routes) if route.pair in members)
            if active:
                remaining = cap - sum(line.spend_cents for line in prefix if line.pair in members)
                capacity_sets[active] = min(capacity_sets.get(active, self.budget), remaining)
        budget = self.budget - sum(line.spend_cents for line in prefix)
        constraints = tuple((tuple(sorted(indices)), limit) for indices, limit in capacity_sets.items())
        conflicts = tuple((i, j) for i, left in enumerate(routes) for j, right in enumerate(routes[i+1:], i+1)
                          if left.pair == right.pair or _conflict(left.offer, right.offer))
        ceilings = tuple(min(route.ceiling, budget) for route in routes)
        order = tuple(sorted(range(len(routes)), key=lambda i: (-routes[i].gain, routes[i].key)))

        def bundle(amounts):
            return (*prefix, *(route.line(amount) for route, amount in zip(routes, amounts, strict=True) if amount))

        zero = (0,) * len(routes)
        greedy = _fill(zero, ceilings, budget, order, constraints, conflicts)
        sets = tuple(capacity_sets)
        nested = not conflicts and all(
            not a & b or a <= b or b <= a for i, a in enumerate(sets) for b in sets[i+1:]
        )
        greedy_valid = self._consider(bundle(greedy))
        if nested and greedy_valid:
            self.greedy_branches += 1
            return
        # Use a pressure heuristic only as an incumbent, never as a proof.
        if not nested:
            pressure_order = tuple(sorted(range(len(routes)), key=lambda i: (
                -routes[i].gain / max(1, sum(i in group for group, _ in constraints if len(group) > 1)),
                routes[i].key,
            )))
            self._consider(bundle(_fill(zero, ceilings, budget, pressure_order, constraints, conflicts)))
        stack = [(zero, ceilings)]
        while stack:
            self.bounded_nodes += 1
            self._tick()
            low, high = stack.pop()
            high = _tighten(low, high, constraints, conflicts, budget)
            if high is None:
                continue
            # Budget and per-route limits alone are a superset. Their exact
            # greedy optimum is an optimistic bound for this integer box.
            optimistic = _fill(low, high, budget, order, (), ())
            optimistic_lines = bundle(optimistic)
            _, rank, _ = self._facts(optimistic_lines)
            for group, cap in constraints:
                if sum(optimistic[i] for i in group) <= cap:
                    continue
                # Retaining any one cap is another laminar relaxation. Its
                # optimum can tighten the bound without assuming the groups
                # are jointly laminar.
                restricted = _fill(low, high, budget, order, ((group, cap),), ())
                restricted_lines = bundle(restricted)
                _, restricted_rank, _ = self._facts(restricted_lines)
                if restricted_rank < rank:
                    optimistic, optimistic_lines, rank = restricted, restricted_lines, restricted_rank
            if rank <= self.best_rank:
                continue
            violations = [members for members, cap in constraints if sum(optimistic[i] for i in members) > cap]
            violations.extend((i, j) for i, j in conflicts if optimistic[i] and optimistic[j])
            if not violations and self._consider(optimistic_lines):
                continue
            candidates = set(violations[0]) if violations else set(range(len(routes)))
            varying = [i for i in candidates if low[i] < high[i]]
            if not varying:
                varying = [i for i in range(len(routes)) if low[i] < high[i]]
            if not varying:
                continue
            split = min(varying, key=lambda i: (high[i] - low[i], routes[i].key))
            mid = (low[split] + high[split]) // 2
            left = (low, (*high[:split], mid, *high[split+1:]))
            right = ((*low[:split], mid + 1, *low[split+1:]), high)
            stack.extend((left, right) if optimistic[split] > mid else (right, left))

    def _recompute(self):
        """Build final line evidence from original signed quotes and metrics."""
        portfolio = self.best.portfolio
        proofs = []
        total = Fraction(0)
        selected = set()
        full_forecasts = {}
        for line in portfolio.lines:
            key = _key(line.pair, line.offer_id)
            if line.offer_id is not None:
                selected.add(line.offer_id)
            if key in self.by_route:
                route = self.by_route[key]
                quote = Offer(
                    offer_id=line.offer_id or f"historical:{line.pair.scope_id}:{line.pair.ad_id}",
                    lines=(QuoteLine(pair=line.pair, spend_cents=line.spend_cents),), indivisible=False,
                    projection="linear_when_supported", sources=route.sources,
                )
                forecast, = project(quote, self.problem.metrics, self.rules.policy).lines
            else:
                quote = self.offers[line.offer_id]
                if quote.offer_id not in full_forecasts:
                    full_forecasts[quote.offer_id] = project(quote, self.problem.metrics, self.rules.policy)
                forecast, = (row for row in full_forecasts[quote.offer_id].lines if row.pair == line.pair)
            operand = forecast.net_value_cents if self.is_net else forecast.qualifying_outcomes
            if operand is None or line.spend_cents != forecast.spend_cents:
                raise RuntimeError("winning line failed original projection verification")
            total += _fraction(operand)
            local = self.eligibility[line.pair].checks
            sources = tuple(dict.fromkeys((*forecast.sources, *(source for item in local for source in item.sources))))
            proofs.append(AllocationLineEvidence(
                line=line, projection=quote.projection, forecast=forecast, local_checks=local, sources=sources,
            ))
        if portfolio.lines and self.single_cpo:
            total /= sum(line.spend_cents for line in portfolio.lines)
        checks = check_portfolio(portfolio, self.problem)
        self.verified += 1
        if total != self.best.score or any(check.status != "pass" for check in checks):
            raise RuntimeError("winning portfolio failed independent-from-search recomputation")
        return tuple(proofs), tuple(sorted(selected)), checks

    def solve(self):
        self._subsets(0, ())
        proofs, selected, checks = self._recompute()
        if self.best.portfolio.lines:
            status = "allocated"
            reason = "A positive supported objective improvement was verified against the original problem."
        elif self.feasible_positive:
            status = "no_beneficial_allocation"
            reason = "At least one positive-spend booking is feasible. None of the supported choices improves the objective."
        elif self.unresolved and self.budget:
            status = "review_required"
            reason = "No funded booking could be verified and relevant authority, evidence or policy remains unresolved."
        else:
            status = "infeasible"
            reason = "No positive-spend booking fits the active constraints. The full hold reconciles the budget."
        verified = tuple(
            AllocationAlternative(portfolio=item.portfolio, score=_ratio(item.score), status="feasible", checks=item.checks,
                                  reason="Evaluated alternative under the same objective and constraints.")
            for item in self.ranked if item != self.best
        )
        rejected = tuple(
            AllocationAlternative(portfolio=item.portfolio, score=_ratio(item.score), status="rejected", checks=item.checks,
                                  reason="Evaluated alternative fails or lacks proof on a hard constraint.")
            for item in self.rejected
        )
        return AllocationDecision(
            key=self.rules.key, objective=self.request.objective, status=status, score=_ratio(self.best.score),
            score_unit="net_cents" if self.is_net else "outcomes_per_cent" if self.single_cpo else "expected_outcomes",
            portfolio=self.best.portfolio, lines=proofs, chosen_offers=selected, checks=checks,
            alternatives=(*verified, *rejected),
            search=AllocationSearch(offer_subsets=self.offer_subsets, greedy_branches=self.greedy_branches,
                                    bounded_nodes=self.bounded_nodes, verified_portfolios=self.verified),
            assumptions=(
                f"Missing scope caps use {self.rules.policy.scope_cap_mode}. Other constraints still apply.",
                f"Divisible projection policy is {self.rules.policy.projection_mode}.",
                "Divisible historical yield is constant only on routes supported by confirmed compatible evidence.",
                *(("Scalable cost-per-outcome decisions maximize expected outcomes under the same available budget.",)
                  if self.request.objective == "cost_per_outcome" and not self.single_cpo else ()),
            ),
            exclusions=tuple(dict.fromkeys(self.exclusions)), reason=reason,
            tie_reason="Equal positive scores prefer beneficial spend with settled historical support, "
                       "then supported room for a single cost route "
                       "or lower spend for other objectives, then stable scope, ad and option order. Hold wins at zero.",
        )


def _fill(low, high, budget, order, constraints, conflicts):
    amounts = list(low)
    for i in order:
        if any((i == left and amounts[right]) or (i == right and amounts[left]) for left, right in conflicts):
            continue
        room = min(high[i] - amounts[i], budget - sum(amounts))
        for group, cap in constraints:
            if i in group:
                room = min(room, cap - sum(amounts[index] for index in group))
        amounts[i] += max(0, room)
    return tuple(amounts)


def _tighten(low, high, constraints, conflicts, budget):
    slack = budget - sum(low)
    if slack < 0:
        return None
    high = [min(top, base + slack) for base, top in zip(low, high, strict=True)]
    for group, cap in constraints:
        slack = cap - sum(low[index] for index in group)
        if slack < 0:
            return None
        for index in group:
            high[index] = min(high[index], low[index] + slack)
    for left, right in conflicts:
        if low[left]:
            high[right] = 0
        if low[right]:
            high[left] = 0
    return None if any(upper < lower for lower, upper in zip(low, high, strict=True)) else tuple(high)


def solve(problem: BookingProblem, *, node_limit: int | None = None) -> AllocationDecision:
    """Prove a winner under the compiled rules, or report an incomplete search."""
    if node_limit is not None and (type(node_limit) is not int or node_limit < 1):
        raise ValueError("node_limit must be a positive integer")
    return _Search(problem, node_limit).solve()
