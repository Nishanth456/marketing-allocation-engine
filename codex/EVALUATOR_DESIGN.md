# Independent verification, traces and release

[The official task](../problem_statement.md#required-output) requires evaluation of retrieval, reasoning and decision on every scored request. Our proposed verdicts, file schemas, mutation suite and release gates are internal quality controls. The organizers have not supplied a target answer file for the scored cases or a numeric grading function.

## Four records with different purposes

| Record | Where and when | Contents and submission destination |
|---|---|---|
| Campaign agent execution | `code/evaluation/traces/cases.jsonl` and `manifest.json` written by the producing run | Case events, source choices, decisions and hashes. Stage as `evaluation/traces/` in `code.zip` |
| Developer conversation | Root `log.txt` appended throughout. After sessions close, review and stage Codex rollout JSONL in `agent-trace/codex/` | Real requests, summaries, actions, context and coding tool exports. Zip the tool folders under `agent-trace/` into `agent-trace.zip`. Place that ZIP and `log.txt` alone at the root of `chat_transcript.zip` |
| Model usage | Producing run writes `code/evaluation/traces/usage.jsonl`. Private cross-run ledger stays outside package | [Per-attempt receipts](LLM_AND_COST_DESIGN.md#ledger-and-financial-guard) and cache references. Independent aggregation produces `evaluation/usage_report.md` in `code.zip` |
| Evaluation | `code/evaluation/main.py` reads original inputs, generated CSV and scored traces offline | `evaluation/evaluation.md` in `code.zip` contains one reasoned verdict per scored ID with relevant steps. Evaluator source and reproduction command travel with it |

The official `output.csv` is a separate root artifact generated through the solution API. Keep internal plans, supplied dataset, private ledger, credentials, local caches and development exports out of `code.zip`.

### Trace schema and lifecycle

- **Manifest.** schema_version, run_id, split, ordered request IDs, input file digests and relative names, application source and dependency digests, config and policy digest without credentials, model and prompt versions, platform and runtime, case count, CSV SHA-256, case and receipt file SHA-256, completion marker. Use a distinct run directory for every attempt, bind all records to the run and publish the manifest last. Exclude generated files from the application digest.
- **AgentTrace.** run_id, case_id, campaign_id, as_of, request_digest, brief ID and digest, obligations, ordered events, selected and rejected visible facts, comparisons, portfolio candidates, chosen lines and holds, checks, citations, usage IDs, outstanding issues and row_digest. Exactly one complete envelope per scored case.
- **Event.** monotone sequence, phase, event type, tool or function name, safe normalized arguments, purpose, admissible input IDs, returned native keys with visible dates, relevant spans or content digest, disposition, reason, parent event IDs, optional usage and error class. Capture actual reads even when empty or failed. Record what facts entered an interpretation, admissibility decision, material observations and skipped conditional steps. Do not record private deliberation, model secrets or raw credentials.
- **Claim.** claim ID, output field and array position, statement or predicate, input IDs, exact operands with units, operation, result, source dates and linked events. A creative claim includes ad, delivery, card/crop or original frame interval. Keep full arithmetic for displayed rounding. Claims must refer to events already recorded.
- **Row binding.** SHA-256 of the UTF-8 compact JSON array of the eight parsed CSV strings in header order, without ASCII escaping or whitespace padding. A separate digest covers exact CSV bytes. Recompute in the evaluator. Hash matching detects mixing of runs, not truthfulness. Cross-check raw sources independently.
- **Usage.** Require each receipt ID once and every reference to resolve, including shared and failed attempts. Empty usage is legitimate only for real zero-call runs. A pending charge blocks a definitive report. Compare prices with the recorded price version and independent arithmetic. Use 500 as denominator even if only a handful required a call.

## Separate executable and dependency boundary

Proposed invocation from the checkout is `python3 code/evaluation/main.py --dataset dataset --output output.csv --run-dir code/evaluation/traces`. In an extracted ZIP use `python3 evaluation/main.py --dataset ../dataset --output ../output.csv --run-dir evaluation/traces --report-dir ../audit/reports`. Here output denotes the existing file to audit. Reports have a separate destination. The evaluator must run with campaign imports blocked, network disabled, original dataset read-only, and only the artifact inputs plus its own modules. Test this in a fresh process.

1. `evaluation/main.py` independently reads raw CSV headers, manifest and JSONL, detects duplicate keys before building dictionaries and drives the request list even on incomplete outputs. Missing data yields explicit failures for affected IDs. Extra rows and wrong split also fail at run level.
2. `evaluation/replay.py` builds its own `ReferenceCase` containing the raw request, brief, allowed scope/pair sets, all visible report versions grouped by cohort, assignments, signed terms, referenced media and check obligations. Query original SQLite files independently. Instead of the planner's attached join, read IDs per file and intersect by dictionary key. Apply the cutoff before selecting revisions. Reconstruct from raw inputs **before** reading the planner's interpretation. Never consume planner-generated eligibility or exclusion labels as expected truth.
3. `evaluation/checks.py` owns independent assertions, arithmetic, alternative search, trace comparison and verdict logic. Use integer cross-products or independent rational arithmetic. Read signed numeric terms and qualifiers with separately written narrow patterns and check actual source spans. Record unfamiliar mandatory phrasing for review. No calls into campaign modules or provider SDKs.
4. `evaluation/reports.py` writes one heading per scored input with PASS, FAIL or REVIEW, findings for evidence, reasoning and decision, relevant steps, decisive source IDs and a concise reason or remedy. Report totals and global defects separately. Return nonzero for any failure or unresolved release review. Never repair a scored output.

## Verification passes

| Pass | Independent assertions | Boundary of assurance |
|---|---|---|
| Contract | Exact [eight columns](REQUIREMENTS_MAPPING.md#exact-output-contract), UTF-8 LF, CSV parsing, compact JSON arrays of objects, required keys, types, status and unit, valid comparison shapes, nonnegative amounts and balances. Reject duplicate JSON keys, booleans as money, nonfinite numbers and repeated funded pairs | Deterministic. Check parsed row count and sets of exactly 500 distinct IDs across request, CSV, case trace and verdicts |
| Completeness | Recover all scopes, visible deliveries, eligible and rejected alternatives, compatible reports, current limits, explicit peer and both test arms. Compare mandatory operations, outcomes, reasons and evidence given to the interpreter | Missing retrieval fails even if the chosen allocation happens to match. Unexpected tool access is also a defect |
| Authority | Verify every delivery and publication date against its own cutoff, separate known future-effective terms, check stage, event, definition, window, sign-off and revision | Test newer wrong-window dashboard and superseding pending snapshot separately. Unknown precedence requires review |
| Calculations | Rebuild qualifying counts, unique spend, CPO, historical and projected value, incentives, floors and weighted secondary ratios from source counts | Compare exact inequalities before display rounding. Check reported numeric display to the stated precision. A blank count cannot silently become zero |
| Uncertainty | Verify expected settlement, missing vs pending vs partial, confirmed zero, thresholds and any authorization from explicit worst-case bounds | Reconstruct best and worst possible ratios, tolerance and allowed spend. Reject a pending point estimate or unsupported extrapolation |
| Booking | Match campaign source and allowed scope, audience, market, placement, exact creative clearance, capacity, scope and pair caps, shared sums, deadlines, minimum evidence, block prices and exclusion groups | Check all amounts in cents including balance. Detect invalid spend even if overall reconciliation still holds |
| Better alternatives | Reconstruct objective from request, test admissible alternatives, hold and remaining room. Verify rationale and switching condition | Known dominated plan fails under an explicit objective. Flag ambiguity in forecast assumptions. Equal optima can pass |
| Comparison | Recover membership and changed treatment, assignment method, controls, compatible pooling, spend, outcomes, both metrics, pending caveats and decision impact | Detect overlapping lists, missing arm deliveries, mixed changes and unwarranted causal claims |
| Creative and citation | Resolve each source ID and detail to actual evidence. Match copy, language, image card, crop, recorded bounds and segment metrics. Check creative proposal has required scene, text and CTA | Reopen original media. Verify geometry and frame presence independently. Semantic legibility or causation beyond deterministic checks requires documented review |
| Future test | Reprice both arms, sample minima and setup once, check inventory, parallel/sequential pace, start, review lag, usable date, balance and applicable allowance | Reject test deduction from rollout, conditional trigger violation, fabricated deadline, missing switch rule or unspecified controls |
| Trace and cost | Check all digests, event ordering, claim-to-source links, referenced attempts, route and receipt sums, tokens, charges and cache reuse | No hidden model-based grader. A manifest cannot prove a lookup never happened. Exercise guarded readers under perturbations too |

### Independent optimization check

- Construct the legal offers from question text and active limits before opening the agent's option list. For fixed offers generate combinations by cardinality, including none. Reject overlapping inventory. Recompute rates using combined counts and any per-market conditions. Compare the best total with the selected lines.
- For simple divisible buys independently examine unfilled positive routes and feasible transfers from lower to higher yield. For proven nested capacities check marginal exchange using the complete tight group sets. Verify a hold leaves no feasible improvement. Validate small instances by exhaustive cent grids.
- For interacting groups use an independent integer formulation or a complete small search with separate constraints. A useful independent bound for linear upper caps is a nonnegative shadow price per budget group whose sum covering each route is at least that route's gain. If the weighted cap total equals the plan score, the plan is optimal. Otherwise continue searching or report unverified optimality. Never use the planner's winning score as an oracle.
- Compare explicit signed objectives exactly. Distinguish sensitivity to the proposed null-cap or proportional-scaling policy from an official violation. Run a blocked-null alternative on the 73 affected cases and review decisions that change.

### Avoid correlated mistakes

Use separate SQL, separate clause patterns, independent representations and evaluator-owned fixtures. No shared ranker, snapshot resolver, eligibility functions, prompt, serializer or prefiltered cache. Exercise independent file paths and run evaluator tests while denying planner imports. Independently inspect an original frame or crop rather than checking an agent caption against itself. Review meaningful visual claims against source where automation cannot establish truth. Retain the actual level of assurance. If a mandatory check cannot be automated, record the specific review and evidence, never convert absence of a detected error into proof.

## Regression and adversarial design

All **37** samples are fixtures. Load `case_01` through `case_35`, `case_636` and `case_637` from the files, verify exact joins, then keep `sample_output.csv` unavailable to the agent. Run the sample split separately. Compare funded pairs, cents, holds, comparable statuses and metrics, comparison roles and supported claims. Investigate justified alternatives without demanding identical prose. The [fixture matrix](EVALUATION_STRATEGY.md#validate-on-all-37-worked-cases) gives targeted expectations. All 270 sample primary entries are confirmed. None of the sampled funded pairs has a pending secondary in its matching metric entry. These observations do not settle the scored exceptions.

Run mutations in isolated in-memory or temporary fixtures, never on supplied files or submitted CSV. Each negative mutation should fail its named check, even if row hashes are recomputed. Include unchanged controls and harmless permutations to measure false positives.

| Perturbation | Required signal |
|---|---|
| Duplicate a case while keeping 500 records, swap trace from another run or insert an extra CSV column | Identity, header or artifact mismatch |
| Omit a rejected alternative from events, silently admit a later report to a model, or remove a signed quote | Evidence or temporal failure independent of final choice |
| Add a future-only snapshot to a synthetic data fixture | Same admissible facts and plan apart from input fingerprint |
| Use latest non-null audit in `case_189` or operational dashboard in `case_164` | Wrong authority |
| Replace pending by zero in `case_260`, use 98 as final denominator in `case_643`, flip a floor or round a failing rate to equality | Status, trigger or limit failure |
| Shift one cent past a shared cap, partially buy `case_63`, select a bundle and standalone, or apply only the pooled test in `case_442` | Feasibility failure despite a balanced total |
| Deduct incentive twice in `case_59` or prefer the highest historical count over a better signed block | Value or objective failure |
| Remove a refill, credit only language in `case_641`, shift a timestamp to another cut or retain the wrong store address | Assignment, creative or provenance failure |
| Cite the correct report with another delivery's denominator or omit a material source | Unsupported claim |
| Deduct proposed test spend, omit setup or ignore reporting lag | Reconciliation or feasibility failure |
| Remove a paid attempt, duplicate a shared charge, use call count as average denominator | Accounting failure |
| Reverse source order, permute unrelated requests, change an irrelevant peer or rerun deterministic logic | Same normalized decision and evidence set |

## Full-run and packaging acceptance

Run the complete 500 in file order with an immutable manifest. Verify all rows, all trace envelopes and all reasoned verdicts. Stratify failures and manual review by objective, limit direction, pending evidence, null caps, media, offers, comparisons and holds. Review each flagged fact, plus representative passes and paired cases. Correct the cause and rerun through the API. Rehearsal, sample and final reports must never be mixed. On a deterministic fresh run compare CSV bytes and normalized event content. For approved live inference compare decisions and supported facts, disclose variability and cost, and reproduce the original evaluation offline without another model call.

Follow [SUBMISSION.md](../SUBMISSION.md) over the shorter README command. Stage clean solution contents only. Verify no nested archive in `code.zip`, the two reports at exact paths, scored trace files, setup and one-command reproduction, prompts, tools, dependency declarations and safe configuration. Extract to a clean directory and check generation and evaluation against original inputs in separate destinations. Inspect transcript copies per [trace instructions](../agent_trace_instructions.md), including tool outputs and attachments. Keep originals intact, record any redactions or missing exports in `log.txt` and test both archive layers. Keep all generated submission files and development traces out of version control. Confirm live restrictions, formats, sizes and interview requirements before any authorized upload. No release is produced in this phase.

## Artifact isolation

`--report-dir` controls only destination reports. From the checkout the scored destination is `code/evaluation/`. When auditing an extracted submission use a fresh directory for regenerated reports. When generating a fresh comparison run use separate CSV, trace and report paths as defined in [architecture](ARCHITECTURE.md). Audit the submitted artifacts before any reproduction. Report files are never inputs to decision making. Validate hashes against the original CSV and case envelopes. Publish a single matched producing set only. The packaged empty starter reports may be populated by the designated final evaluation.

Build independent raw-reader tests in M2–M3 and arithmetic, legal portfolios and tiny exhaustive cent fixtures in M4. Add independent interval and crop checks in M5 and larger objective checks in M6. The evaluator may read a versioned policy declaration and the case request. Reimplement the stated policy from raw values, separately report any sensitivity, and never trust planner-produced pass flags. A review may be resolved by correcting logic or documenting an independently verified interpretation in evaluator evidence. Preserve the original scored output and trace. Unresolved material reviews block the internal release gate.

For an offline run, `usage.jsonl` may be empty, with zero counts and a real file digest. Shared charges appear once. An attempt with uncertain billing remains outstanding. The evaluator reads only sanitized run-specific receipts, never a private ledger or provider credentials. Interpret partial runs as explicit diagnostics. If a malformed CSV prevents attribution, produce failure verdicts for all affected input IDs and a run-level parsing error.
