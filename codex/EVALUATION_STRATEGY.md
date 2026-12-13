# Evaluation strategy

The [README](../README.md#evaluation) describes eligible, budget-balanced decisions, objective and limit compliance, evidence-based metrics, creative recommendations, comparisons, citations and rationale. The [problem statement](../problem_statement.md#required-output) also requires an evaluator of the whole agent. The [Orchestrate guide](https://help.hackerrank.com/articles/3728112689-hackerrank-orchestrate?lang=en) gives general weights of 30% each for code, output and interview, and 10% for the development transcript. They may vary by edition. The public [December FAQ](https://www.hackerrank.com/hackerrank-orchestrate-december26) confirms the four signals and the originality rule. No task-specific weights, pass threshold or answer key were found. The checks below are proposed internal release criteria.

See [the evaluator design](EVALUATOR_DESIGN.md) for the process boundary, event schema, mutation suite and release checks. This document provides the regression cases and verification strategy.

## Validate on all 37 worked cases

Join [sample requests](../dataset/sample_marketing_requests.csv) and [worked plans](../dataset/sample_output.csv) by ID. First test the reader and validators on all examples. Then run the agent on sample inputs without access to worked plans. Compare normalized funded pairs, amounts and balance, source-supported counts, comparable metric values, statuses, comparison elements and decision rationale. Use exact money and full precision for constraint checks. Accept display rounding appropriate to reported precision. Investigate different but defensible plans separately from hard failures. Never train the writer to copy example prose or source lists.

| Sample | Regression target |
|---|---|
| `case_01` | Both Boston arms, pending Seattle secondary, $55 + $110 + $15 = $180, timed future test. |
| `case_02`, `case_03`, `case_15` | Ineligible demand, different count objective and zero-cap market. |
| `case_06`, `case_07`, `case_20` | Intended PDF, completed four-line household, and delivered orders despite misleading starts. |
| `case_11`, `case_25` | A minimum share is a floor. 47/50 passes a 94% requirement exactly. |
| `case_12`, `case_27` | Compare contribution per dollar and sensitivity. In `case_12` a historical $58 with 19 qualifying orders at $26 yields $436 net. |
| `case_13`, `case_24` | Entire budget may be held. Distinguish pending verification, measured zero and missed deadline. |
| `case_16`, `case_26`, `case_35` | Local ad cap inside a market cap, stock and closed dealer. In `case_35` $50 fits and $20 remains. |
| `case_17`, `case_30` | Location-specific text and a controlled edit with a measurable switch rule. |
| `case_32` | 18 versus 12 pickups at $36 each. Both flavor and composition changed. Require a cup-count-only follow-up. |
| `case_33`, `case_34` | Peer inspiration and zero-budget video planning. Check 29/549 versus 7/980 CTA clicks per start as 5.28 versus 0.71 per 100, with no conversion claim. |
| `case_636`, `case_637` | Same $50 test. Balances of $60 and $30 imply opposite affordability. Preserve those balances in output. |

Sample limitations matter. All sampled primary metric entries are confirmed and only two analyses of completed tests appear. Scored cases include pending outcomes, multiple arm deliveries, signed overrides and forecast rules without matching worked examples.

## Independent evaluator contract

`code/evaluation/main.py` consumes the exact scored run manifest, `cases.jsonl`, `usage.jsonl`, generated CSV and original inputs. It can also be invoked against a separate sample run. Use separate queries and parsers in `evaluation/replay.py`, independent arithmetic and assertions in `evaluation/checks.py` and Markdown generation in `evaluation/reports.py`. Share the published field names and input locations only. Do not call the planner, its snapshot selector, rule objects, optimizer, model or writer to establish expected results.

**Evidence replay.** For each input case, recover the brief, allowed IDs, eligible and ineligible alternatives, controlling reports, limits, comparison members and explicit requests for evidence. Compare this inventory against actual events, including pre-model tool results, rejected options and evidence sent for interpretation. Verify that every citation can be reconstructed from the input, points to the correct cohort, and supports its claim. Recompute important values with an independent representation such as integer cents and fractions. Validate nontrivial textual terms against quoted source spans. Human review is for flagged meaning or ambiguous visual details during development. Fix source logic and rerun when a required claim lacks support.

**Trace shape.** Expect one case envelope with `run_id`, `case_id`, `campaign_id`, `as_of`, request digest, ordered tool events, derived facts, considered and rejected options, selected limits, cited observations, evidence-to-output mappings, usage references and plan digest. Each tool event records its type, scoped parameters, allowed input and returned source IDs, visible dates, selection reason and error state. Include brief identity and both arm IDs where relevant. Log actual actions and auditable reasons. Do not capture credentials or private deliberation. Link each final row to its trace via a digest of the same canonical eight fields and the manifest to the CSV bytes. Exclude timestamps from deterministic plan comparisons.

**Alternative search.** Reconstruct eligible pairs from raw records. For indivisible offers independently enumerate all legal subsets, including a hold, and compare objective values. For simple divisible buys compute the best admissible marginal order and check for a better feasible transfer or unused support. For crossing groups verify against an independent integer model or bounded exhaustive fixture. Never claim optimality from feasibility alone. Classify any unverified global optimum as a review item. Treat exact ties under the published constraints as alternatives. Numeric equality is checked before display rounding.

**Verdict layout.** Emit one heading per scored case with one overall `PASS`, `FAIL` or `REVIEW`, concise evidence, reasoning and decision findings, specific source IDs and steps, and reason or remediation. A hard contract error or known violation fails. An unresolved semantic assertion requires review. Missing output/trace still gets a failure verdict keyed from the request list. Report unexpected IDs separately. Return nonzero for unresolved release checks. The evaluator never repairs an output row.

## Full-run checks

1. **Identity and structure.** Parse the completed UTF-8 LF CSV with a real CSV reader. Check exact header order, 500 distinct scored IDs and equality across inputs, plans, scored traces and verdicts. Validate all five JSON arrays, field types, units, finite numbers, nulls and statuses. Check run identity across artifacts.
2. **Evidence.** Starting from each request, independently fetch its brief, scopes, served ads, eligible and rejected alternatives, applicable limits and relevant reports through cutoff. Check actual tool records, completeness and citations. A fabricated ID, wrong case, misleading detail, leaked future result or unmatched delivery fails even if the chosen ad looks right. Validate legitimate named peers separately.
3. **Metrics.** Recompute spend and qualifying counts on the same cohort. Check event and authority, deduplication, windows, supersession and funnel exclusions. Cost is spend divided by positive qualifying count. Show spend and zero outcomes with an undefined ratio when zero. For standard value, use qualifying count times applicable contribution less spend, deducting incentives only as specified. Preserve distinct historical and projected figures.
4. **Limits.** Recompute rates from underlying counts using `100 × numerator / denominator` with the specified window. Compare via cross multiplication before rounding. Respect `>=` and `<=`. Use null for unknown pass/fail unless a stated bound establishes authorization. Verify additional independent checks and any stated level of pooling. Do not average percentages.
5. **Comparisons.** Reconstruct both arms from all visible memberships. Verify assignment, population overlap, delivery conditions, copy, audience language, CTA, offer, destination, and actual image or cut. Require spend, qualifying counts, secondary bases, outcomes, limits, unsettled results and effect on the plan. Aggregate additive counts only for compatible non-overlapping cohorts. Restrict causal claims when multiple changes or biased assignment remain.
6. **Creative.** Check each cited line, card, crop, timestamp or audio detail directly against the asset and applicable playback/clearance. Validate segment bounds and denominator. Engagement may motivate a test. Funding the edit requires qualified evidence. Check peer suitability and production-ready scene, headline and CTA where requested.
7. **Allocation.** Aggregate positive amounts by pair, scope and shared group. Check valid campaign and eligible placement, explicit blocks, capacity, current terms, no overlap, and the appropriate secondary condition. Verify total plus unallocated equals request budget to the cent. Search for feasible improvements and unsupported idle spend. Require a reason and reopening condition for holds.
8. **Proposals.** Verify arms, randomized comparable audience if appropriate, one isolated edit, controls and a specific switch rule using both metrics after settlement. Check stated prices, inventory per arm, throughput, start convention, reporting lag and readout deadline. Compare to residual cash and applicable testing allowance. Distinguish an all-in price from a per-arm price. Never subtract proposed spend from the reported balance.
9. **Explanation and accounting.** Cross-check text against structured output and cited facts. Capture actionable failure reasons and source IDs. Reconcile all model receipts to the final full run. Separate any later evaluator-only activity and development usage from CSV generation.

## High-information scored probes

Use these for targeted assertions during development. They are evidence checks, not hard-coded production decisions.

| Requests | What the independent checker should detect |
|---|---|
| `case_55` / `case_260` | Same question. `outcome-report_1661` is settled zero, `outcome-report_2082` pending. Only the first triggers the conditional creative test. |
| `case_164` / `case_189` | Signed seven-day results outrank an operational export for IKEA. GitHub explicitly requires the latest audit even if pending. Avoid a global latest-non-null rule. |
| `case_54` | `outcome-report_1654` replaces 228 with 108. `ad-limit_713` signs $150. For that block the requested floor is 11 from 150 × 108 / 1,453.08. Check eligibility separately. |
| `case_59` | Signed contribution in `ad-limit_737` and `ad-limit_739` precedes the $0.55 per-order incentive. Floor the number of outcomes first, deduct full booking cost once and reject nonpositive value. |
| `case_82` / `case_165` | Dated shared ceiling in the question changes from $110 to $125 across the two decisions. Verify the sum across placements after individual caps. |
| `case_293` / `case_442` | Same projected standalone combination gives 4/40 overall but 3/20 in Seattle. Only the latter question adds a 12% per-market ceiling. Verify non-prorated options and mutual exclusion with the bundle. |
| `case_429` | `secondary-report_2524` and `secondary-report_2525` give 93/100 and 92/100 against a 94% floor. Zero live-mode errors in `secondary-report_1217` and `secondary-report_1218` cannot waive that floor. |
| `case_642` / `case_643` | `secondary-report_2494` and `secondary-report_2497` remain pending. Request handoffs imply 0–2% versus 1–3% on fixed 100. At 2%, tolerate two versus one additional misroutes. Report bounds separately from unknown final counts. |
| `case_52` / `case_58` | `ab-test_52` discloses possible duplicate shoppers across lists. `ab-test_58` includes two treatment deliveries under pending verification. Block unjustified pooling or completed claims. |
| `case_638` / `case_639` | Identical lower address issue, but one authorizes the top 76% crop and the other locks the full asset. Distinguish historical language test from prospective clearance. |
| `case_640` / `case_641` | Same Telugu-preferred audience setting. The second comparison also changes “Shop Now” to “Learn More”. Reject language-only credit there. |
| `case_50` | `ad-limit_10` quotes $22 per arm plus $6 once. Start Jan 28, one delivery day and two reporting days gives Jan 31. Check test deadline separately from Jan 30 booking. |
| `case_138` / `case_426` | `ad-limit_22` versus `ad-limit_25` changes start by one day. One delivery day plus two review days produces Dec 13 versus Dec 14 against Dec 13. |
| `case_433` / `case_459` | `ad-limit_698` versus `ad-limit_701`. Standard needs 2 + 2 days from Feb 22. Accelerated needs 1 + 2 days and 16 people per arm. Available 17 versus 13 changes feasibility even if cash fits. |

## Test the evaluator itself

Use in-memory fixtures with one deliberate defect each. Examples include future publication, omitted losing arm, duplicated spend, wrong event, null coerced to zero, swapped operator, rounded false pass, peer allocation, missing cap, changed CTA omitted, absent timestamp, fee counted twice, late readout and missing trace. Confirm each fails for its intended reason. Reordering reports or appending an unseen future revision should leave the decision unchanged. Never edit the submitted CSV to run these tests.

For each case write one consolidated verdict with evidence, reasoning and decision findings, source IDs, actual steps and reason. Proposed internal statuses are pass, fail and needs review. Resolve review flags before release and preserve honest remaining limitations. Report summary counts by failure type and objective. Prioritize leakage and infeasible decisions, then missing comparisons, weak citations and unexplained opportunity cost. Record model/provider, calls, input, output, total and average tokens, estimated total and per-request cost for the final run, with per-model rows and totals using the actual 500-request denominator.

## Execution and release protocol

1. **Sample suite.** Exercise all 37 real requests through the same API. Load worked answers only in the evaluator. Generate an ID-level difference summary and classify every divergence. The real header and nested arrays are hard checks. Sample wording, reference order and amount ties need semantic comparison.
2. **Scored probes.** Test `case_38` at exactly 8%, `case_60` at 11% against 10%, `case_63` with full signed blocks, and `case_115` with independent caps. Stress all 73 scored cases containing a null eligible scope ceiling. Independently toggle a null to zero and verify the affected scope closes. Separate sensitivity analysis from release decisions. Do not use case-specific production branches.
3. **Robustness.** Test the same case alone, in shuffled order, after another case from its campaign, with cold and warm caches and after adding an inadmissible future report. Verify identical admissible facts. Test extra instructions in copy or OCR, a gallery path leaving the asset root, malformed model output, repeated retries, duplicate usage IDs, lost receipts, partial writes and budget exhaustion.
4. **Full rehearsal.** Run all 500 cases, check all 500 traces and verdicts, and classify findings by objective, operator, scope, confirmation status, media, proposal feasibility, conflicting revisions and budget reason. Inspect all failures and unresolved cases plus representative passes, including full holds and unchanged paired decisions. Measure runtime and cost before starting the final run.
5. **Final acceptance.** Require correct unique ID sets, no failed checks, no unresolved binding constraints and no unsupported assertions. Capture the final manifest with input hashes, source version and working changes digest, Python and package versions, deterministic sort and tie rules, prompts, provider versions, settings, usage and output hash. Publish only the matching full-run results. Fix defects in source and rerun through the API.
6. **Reproducibility.** In a clean extracted environment with untouched inputs, rerun the documented command into a separate location. Require exact output for deterministic paths. For live inference compare structured facts, constraints and decisions, explain any variance, account for costs and never replace the original run's traces or report with verification data. An offline audit can check the archived run without model keys. This audit alone is insufficient to demonstrate fresh generation.
7. **Accounting and packaging.** Sum one receipt per billable attempt including failed billable calls, retries and shared work. Cache hits add no duplicate call. Resolve unknown usage before claiming totals. Report per model and overall calls, input/output, total tokens, tokens per request, estimated total and per-request USD using 500 as denominator. Disclose zero usage honestly. Separate developmental, evaluator-only and reproduction costs. Cross-check the ledger, run ID and final file digest. Confirm clean staged paths, no credentials, dataset or internal notes, upload sizes and transcript integrity.

These are internal acceptance gates. No evaluator or campaign run has been performed in this planning phase.
