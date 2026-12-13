# How to make and defend a booking

The [task](../problem_statement.md) requires evidence-based allocation, adherence to the client's objective and secondary limit, and justification of unsupported spending. It does not publish a universal forecast model, optimizer, tie-breaker or numeric score. Below are proposed defaults. Specific signed instructions and case calculations control. All case examples are design checks, never a runtime table of answers.

## 1. Compile obligations before ranking

1. Bind request budget, deadline, objective, qualifying event, secondary name, operator and limit. Record the brief's attribution unit and exclusions. Parse mandatory instructions, exceptions, signed terms, conditional asks and all date/number spans. Classify each as metric definition, historical evidence, rollout constraint, binding option, possible change, or future test term. Unclassified consequential spans require review.
2. For each relevant delivered client pair, verify campaign, market, audience, channel, device, language, active placement, asset and permission. Respect exact approved caption, crop, CTA, served interval or destination. Peer, disallowed, control-only and ineligible refill rows can inform an explanation. Exclude them from funding.
3. Apply the [authority rules](EVIDENCE_RETRIEVAL_DESIGN.md). Compare identical attribution units, time windows and disjoint cohorts only. A funnel start is never a substitute for the verified event. Record distinct reasons for no report, confirmed zero, expected settlement, partial coverage and contradictory reviews.
4. Apply minimum confirmed counts **before** scoring. If the text sets a threshold for an unproven alternative, establish which candidates it covers and compare the settled eligible count against that threshold inclusively. Never combine another audience, pending events or projected counts to cross it. If status as an exception is unclear, record both readings and withhold unsupported authorization. Forty scored questions mention a minimum confirmed count.
5. Evaluate each secondary and additional audit at the stated level. Leave rollout-only constraints for portfolio checks. A mandatory failure or missing proof blocks the affected buy. A technically failed evidence tool blocks a completed run. A successful retrieval finding no support can justify a hold.

## 2. Exact quantities

Use integer cents and exact fractions internally. Let S be compatible historical spend in cents, H the settled qualifying count, N/D the reviewed secondary counts, L the percent limit, B the request's remaining cents and x the proposed cents. For compatible disjoint deliveries sum raw spend, outcomes, numerators and denominators separately. Never average ratios. A pending component makes the complete group pending unless the request expressly defines a valid narrower denominator. Record the settled subset separately.

| Calculation | Exact operation and reporting |
|---|---|
| Qualifying efficiency | H/S outcomes per cent for S positive. Historical cost in USD is S/(100 H) when H positive. H=0 is confirmed zero outcomes, cost value null with unavailable ratio. Pending H stays null and pending. |
| Secondary | Display 100 N/D percent. For positive D compare 100 N with L D using <= or >= before rounding. Zero or missing denominator gives unavailable. Absent numerator with expected settlement gives pending. Unknown pass is null. |
| Tolerance | Ceiling permits at most floor(L D/100) adverse outcomes. A floor needs at least ceil(L D/100) successes. Give both total threshold and difference from current count when asked. In sample `case_03` Chicago `secondary-report_39` is 4/23. At 6% only one late order is allowed. |
| Uncertainty | For fixed D and f known adverse events plus k unresolved, each at most one, rates range from 100 f/D to 100(f+k)/D. Tolerance is floor(L D/100) − f. A negative margin already fails. For a floor use the lower bound to guarantee passage. Require explicit bounded authorization. |
| Status | Preserve confirmed, pending, unavailable, partial_window or projected per value. A known settlement date is never itself proof. For partial windows disclose observed interval, denominator and remaining risk. Do not turn observed bounds into a settled result. |

In `case_642` and `case_643` the two Spanish audits (`secondary-report_2494` and `secondary-report_2497`) are pending. The request supplies the adjudicated counts. With D=100 and k=2 the first range is 0–2%, tolerance two, and the second 1–3%, tolerance one. Only the first guarantees the 2% ceiling. Keep the unobserved numerator null. Record observed rate status separately from the authorization inequality, report bounds and tolerance, and explain that at most one additional misroute would preserve compliance in the second. Do not import a later report.

## 3. Objective-specific paths

| Objective and distribution | Evidence and reported primary | Optimization and hold rule |
|---|---|---|
| `cost_per_outcome`, 418 | Compatible spend, positive confirmed qualifying count, valid secondary reviews and all placement permissions. Report actual USD per outcome. | If one winner is requested, choose the lowest eligible cost. For incremental scalable spend, fill supported capacity in descending H/S order under constraints. This maximizes supported expected outcomes at a common spend. Hold unsupported residual. Never optimize a portfolio ratio by buying a token cent. |
| `max_confirmed_outcomes`, 30 | Report historical confirmed count with unit count. Separately label future estimates as projected. Use signed forecasts directly or the specified projection from the exact delivery. | For fixed offers maximize the sum of distinct permitted projected counts. If required, compute floor(x H/S) once per quoted block. For ordinary scalable buys use H/S as an estimated marginal yield when no alternative response model is given. A strictly historical comparison of equal purchases compares counts. No positive support means hold. |
| `net_value`, 52 | Resolve per-qualifying-unit value V and additional incentive I in cents from the applicable terms. Historical USD net is (H(V−I)−S)/100. A blank value requires evidence elsewhere. Deduct only costs applicable to that unit, once. | For divisible buys compare positive net per cent H(V−I)/S − 1. For a signed reservation compare total cents Q(V−I)−x with Q calculated as instructed. Choose the best positive admissible total. Hold when none is positive. Report sensitivity to one reversal as V−I when requested. |

**Scalability is an assumption.** Constant historical yield describes the ordering for unspecified incremental buys. It does not establish future certainty, allow scaling an indivisible quote, or override a cap. State that assumption when consequential. For unequal budgets compare on the requested basis, including one creative only, use of all supported room, or explicit test conditions. A client-specific award rule takes precedence over the defaults.

**Three numerical probes.**

- `case_38`, `scope_329`. `delivery_814` and `delivery_815` both spent $1,007.36. `outcome-report_1628` and `outcome-report_1630` give 384 and 304, so CPO is approximately $2.62 and $3.31. `secondary-report_883` is 82/1,025 exactly 8% and `secondary-report_884` is 48/800. Both qualify. Under the proposed null-cap policy the cheaper `ad_67` has support for the $145.
- `case_63`. Signed prices $131 and $62 are exclusive. Historical spend is $414.16 each. The corrected `outcome-report_1682` gives 48 for `delivery_837`, replacing 88. `outcome-report_1681` gives 64 for `delivery_838`. Floors of 131×48/414.16 and 62×64/414.16 give 15 versus 9. Reviews 36/468 and 20/268 pass 10%. The $131 block yields more despite lower efficiency, leaving $14. `ad-limit_708` is provisional, `ad-limit_707` and `ad-limit_709` govern.
- `case_59`. `delivery_832` and `delivery_831` spent $1,024.20 each. Counts 160 and 220 project to 21 and 28 whole orders on $135. Both pass 8% (60/970 and 47/799). Under `ad-limit_737` and `ad-limit_739` subtract the $0.55 incentive per order. `ad_101` earns 21×8.65−135 = $46.65 versus `ad_102` at 28×5.75−135 = $26.00. A count ranking would reverse the correct economic choice.

## 4. Portfolio constraints

Work in cents. For each pair i, xᵢ equals divisible spend plus the sum of chosen offer lines for i. Each fixed offer has a binary variable and immutable price vector. Other spend on the same inventory is forbidden unless the terms explicitly permit it. Combine repeated lines for output while retaining the line provenance.

- Require nonnegative integers and Σxᵢ + held = B. The brief total is a sanity check. Do not debit other review budgets or subtract historical delivery spend from the remaining request. A genuine inconsistent ceiling requires review.
- For each non-null scope ceiling sum **all** its ads. Apply active pair ceilings and signed groups independently, including across scopes. Each group consumes the sum over its specified members once. A new signed revision replaces an older version of that group. For the Cursor example `case_82` with a published $133 then $110 shared cap, use the active revision at the case cutoff and never apply $110 to each ad.
- Null on an eligible scope is proposed to omit only that inequality. Trace this assumption, keep the finite request and all other limits. Literal zero closes. Recompute sensitivity for the [73 affected cases](DATASET_ANALYSIS.md#what-a-null-spending-cap-can-mean).
- Zero remaining capacity blocks spend. If explicitly measured in units with a valid proportional mapping, enforce x H ≤ capacity × S before rounding for a continuous forecast, or check the specified whole-unit forecast on a block. A signed capacity-inclusive price already covers it. Never treat unit counts as dollars. In the release only `ad-limit_01` has positive numeric capacity (12) and a $55 ceiling. Check the forecast against it and flag unclear units if binding.
- Enforce exclusivity, no partial purchases, availability, deadlines, eligible markets and signed package requirements on each option. Reject a bundle if any required line is unavailable. Keep indivisible prices exact. Recompute each market and overall rate from projected counts if the client asks. A locally poor contribution may be viable in a pooled-only policy.
- `case_293` and `case_442` illustrate the distinction. Seattle standalone is $60 for 12 orders and 3/20 uninstalls. Boston is $60 for 8 and 1/20. Combined 4/40 meets 10% with 20 orders. The exclusive $42 + $58 bundle offers 10 + 7 and 1/12 + 1/18 **as counts**, giving 2/30. In the second case Seattle standalone fails the extra 12% market ceiling. The bundle passes both markets and beats Boston alone, leaving $20. Verify the active ad and scope caps separately. Never prune a partial portfolio merely because its interim pooled rate fails.

## 5. Solver choice and exactness

| Approach | Safe use | Cost and failure boundary |
|---|---|---|
| Greedy marginal fill | Divisible constant positive yields, total budget and disjoint or nested upper bounds, no minimum purchase or portfolio rates | Sort by exact marginal benefit. Each cent takes the best remaining yield and uses one unit of each enclosing capacity. Exchange within the tightest nested group preserves feasibility. Crossing groups invalidate this proof. |
| Exact offer enumeration | Whole blocks, alternatives, test-free rollout bundles | Enumerate 2^m subsets of m offers including empty. Resolve conflicts and fixed terms, then solve any residual divisible problem. Four pairs do not imply four offers. |
| Bounded exact search | Rare small non-nested integer cases | Branch on the narrowest remaining cent interval, exploring promising values first. Prune impossible budgets and fixed conflicts. Upper-bound attainable gain by ignoring coupling and allocating remaining cents to highest positive marginal yields with individual bounds. Ignore optional negative costs only for optimistic bounds. Do not prune an equal score if ties can improve. |
| LP or mixed integer optimization | Many interacting groups or binary choices beyond demonstrated search size | LP relaxation can upper-bound a linear maximization. Integer cents and whole offers require integrality or an independently verified integral result. Cross-multiply rates only for positive denominators. Recheck all solver outputs exactly. Add a solver only after a failing scale test. |

The 500 scored reviews have 1, 409, 72 and 18 cases with one, two, three and four eligible historical pairs respectively. The 18 questions matching “The shared cap” have two such pairs each. Samples reach ten. A full cent grid with a $215 budget is wasteful. Prefer exact offer enumeration plus greedy fill where proven. For a crossing conflict, an option worth 10 consuming both group budgets can lose to two compatible options worth 6 each. Use exhaustive small fixtures to test this failure. For nonlinear remaining rules, use only proved bounds or an exhaustive finite search. If interrupted with a gap, mark incomplete and require review before release.

### Decision pseudocode

```text
Require a complete evidence read and supported rule interpretation.
Separate historical facts, current approvals and explicit forecasts.
Compute per-pair and per-arm metrics from verified cohorts.
Build eligible divisible routes and indivisible offers with their permissions.
Start with an explained no-spend alternative.
For every compatible set of whole offers, including none:
    Reject excess cash, overlap, closed lines and exceeded fixed capacities.
    Reserve exact prices and subtract consumed scope, pair and group headroom.
    Select linear fill only when its preconditions are demonstrated.
    Otherwise search feasible residual cent assignments with safe bounds.
    At each completed portfolio recompute all constraints from its original lines.
    Reject any undischarged obligation, including missing pooled denominators.
    Score on the requested basis, preserving forecast and realized fields separately.
    Compare with incumbent by exact value, then applicable tie rules.
Recheck the chosen plan from zero and explain every binding limit and hold.
Price any future test against held cash. Verify all claims and citations.
```

Apply express client priorities first. For otherwise equal supported plans prefer stronger confirmed evidence, then lower spend for equal total benefit, then stable ordered (scope_id, ad_id, offer_id). For a CPO tie with an explicit instruction to use supported capacity, fill it before using the key tie-breaker. Do not invent statistical significance. Show the best rejected alternative and why the decision would change.

## 6. After the rollout

For a completed comparison list both recorded arms, delivery membership, observed differences, fixed conditions, spend, qualifying counts and secondary bases, pending checks and impact. Distinguish intention-to-treat reporting from which inventory can be booked. For a future test obey conditional triggers, use the actual approved base, vary one element, lock the rest and specify a switch rule requiring the primary improvement and secondary compliance after settlement.

When quoted, sum per-arm prices or unit price times required samples for both arms plus applicable one-time fees once. Report estimated_cost_usd, available_for_test_usd = held and fits_budget. Evaluate the test allowance separately if binding. Use the prescribed start, parallel or sequential delivery durations, setup and reporting lag. Use the slowest required arm for parallel arms. Include fits_deadline only with a supplied readout deadline. Explain unresolved timing instead of inventing a date convention. Proposed tests never reduce held cash. If unaffordable or late give the requested alternative. Every residual must be tied to a limiting fact and a concrete release condition.

### Slot feasibility and independent treatment analysis

For each mutually exclusive quoted test slot, compare required sample per arm with unique total eligible inventory per arm. Reject a short roster even if daily throughput is high. For parallel delivery compute max over arms of ceil(required / daily throughput), then add setup if applicable and required full reporting days using the stated day-zero convention. Zero throughput is infeasible. Check availability date, cash, allowance, roster and deadline separately. Keep fits_budget true for an affordable but late option. If the client asks for the largest feasible slot, compare only those satisfying **all** conditions. Never add sample sizes across exclusive slots.

| Regression probe | Computation at the supplied cutoff |
|---|---|
| `case_50` and `ad-limit_10` | Two $22 arms plus one $6 fee gives $50. Each arm needs 15, has 34, and serves 18 per day. January 28 + 1 delivery day + 2 review days gives January 31. Separately compare $50 with rollout residual. |
| `case_433` and `ad-limit_698` | Standard $28 total needs 24 per arm at 12 per day, so February 22 + 2 + 2 reaches February 26, late. Accelerated $22 total needs 16 at 16 per day with 17 approved. It reaches February 25 and is the only timely slot if funded. |
| `case_459` and `ad-limit_701` | Same dates, but accelerated unique inventory is 13 per arm, short by three per arm. Extra days alone cannot fix that roster. Standard needs a later readout or earlier delivery. The provisional 28-person list cannot authorize this run. |

For each completed arm first list assignment IDs, observed delivery IDs and any enrollment deviation. Separate randomized assigned groups from refills, crossovers and non-random additions. Use the request's requested analysis population. Preserve assigned-arm results when identifiable, even when a different payload was delivered. Independently reconstruct the served creative for rollout approval. A settled disjoint arm uses aggregate spend divided by aggregate qualifying count and aggregate adverse events divided by the correct reviewed cohort. For unresolved overlap, show component results, state why an arm total is not identified and request the missing deduplication or settlement evidence. A higher click rate cannot repair a failed outcome, unknown secondary or confounded treatment.

## Policy isolation before implementation

Inject immutable `DecisionPolicy` from RunConfig into `rules.compile_terms` and `metrics.project`. `rules` owns scope-cap interpretation, eligible subjects, permissions, group constraints and applicable tests. `metrics` owns economic operands, projections and exact threshold arithmetic. `allocation` compares only fully specified feasible portfolios. The independent evaluator implements its own interpretation from the declared policy and input evidence. See the [policy register](IMPLEMENTATION_READINESS.md#14-unresolved-assumptions-and-safe-alternatives).

Scope and projection defaults above are conditional working assumptions. An active client quote, deadline, count rule, forecast, explicit no-partial condition or numeric limit always takes priority. Preserve delivery membership before aggregation. Resolve timing for each purpose, including an earlier applicable booking restriction, separately from evidence visibility and a future test readout. A brief's total testing allowance is an upper bound. An unknown remaining allowance is not a confirmed cash balance. A priced proposed test always reports comparison with the post-rollout balance, and any separate program restrictions are explained independently.
