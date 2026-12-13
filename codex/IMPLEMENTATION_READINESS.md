# Implementation readiness

**Ready to begin M1 after explicit approval.** The architecture is settled enough to build and test offline. The design review has not established production accuracy, model quality, costs, judge compatibility or reproducibility. Those require working software and the gates below.

Review scope covered all 15 earlier planning documents, [AGENTS](../AGENTS.md), [README](../README.md), [problem statement](../problem_statement.md), [submission guide](../SUBMISSION.md), [coding trace guide](../agent_trace_instructions.md) and [JSON guide](../dataset/output_json.md). The [requirements map](REQUIREMENTS_MAPPING.md) preserves the official contract. This review clarifies implementation details. Where a live rule or client instruction conflicts with a configurable default, the rule controls.

## 1. Final approved architecture

The participant selected **one custom Python orchestrator**, specialized tools, direct SDK integration behind a provider abstraction, deterministic calculations and enforcement, SQLite, Pydantic v2 and a separately implemented evaluator. This approval concerns the architecture. Implementation, paid processing and submission remain separate actions.

Proposed entry points are `campaign.api.plan_case(request, *, context) → CaseResult` and `campaign.api.run_batch(config) → RunManifest`. The CLI calls the same batch API. No server, message broker, separate agents, persistent agent session, generic plugin loader, vector store or solver service is needed. Exposure via HTTP would be a thin adapter only if required. See [API and paths](ARCHITECTURE.md).

### Findings that changed the design

| Risk found in the earlier specification | Resolution and proof to require |
|---|---|
| A two-pass loop could end between comparison discovery, segment retrieval and asset inspection | Resolve mandatory prerequisites to completion within finite authorized sets. Limit optional rounds separately. Verify `case_71` reaches both cuts with optional rounds disabled |
| Rules appeared both before and after authority selection | Separate literal ClauseSet, ResolvedEvidence and enforceable RuleSet. Changing an authority record invalidates dependent permissions |
| Both metrics and comparisons could pool data, with no group input to the metric engine | Comparisons owns membership and pooling permission, metrics receives CohortPlan and performs all arithmetic. Exercise `case_107` and `case_58` |
| A pair could overwrite one delivery, and a brand lookup could return the wrong ad | Preserve every delivery through audit and return all authorized brand matches. Verify the ten repeated pairs and Meesho sample |
| Two interpreter signatures exposed a reservation and invited duplicate retries | One public interpretation service owns dispatch and retry. Private adapter performs one transport attempt. Ledger alone updates exposure |
| No single owner for test pricing and final row binding | Controller calls comparisons after rollout. Recommendations renders verified claims. Writer maps and encodes once for trace and CSV |
| Evaluator was assembled after the optimizer | Independent readers start at M2, financial oracle at M4, comparison at M6. M9 exercises the whole evaluator |
| Fresh execution could overwrite packaged evidence | Distinct paths for the original audit, new CSV, traces and reports. Reject collisions and check manifest hashes |
| Uncertain facts, failed reads and invalid releases were conflated | Explicitly separate supported absence, unresolved meaning and execution defects. A failed read cannot justify holding money |

## 2. Final technology stack

Target CPython 3.12. Use standard library CSV/JSON and TOML for transport and configuration, pathlib and hashlib for paths and fingerprints, read-only sqlite3 for evidence, Decimal for decimal inputs, integer cents and Fraction for arithmetic, Pydantic v2 for strict boundaries, Pillow for images, PyAV for timed decoding and pytest for tests. Pin versions only after a clean installation proves compatibility. A direct provider client and OCR engine are optional dependencies. No SDK import, credentials or network are required in off mode.

## 3. Complete agent execution flow

1. Validate configuration, split, paths, input header, distinct IDs, release fingerprint and policy. Keep the sample answer file outside agent reads. Bind a fresh case context.
2. Read the full question and one brief by embedded campaign ID. Extract source spans, success definition, objective, monetary units, restrictions, deadlines, conditions and answer obligations.
3. Retrieve all case scopes and visible deliveries, client catalog, outcome and secondary series, applicable and prospective terms, and experiment memberships. Record empty results.
4. Resolve authority and status. Determine which facts could change a booking, comparison, approval, test or requested explanation. Choose and execute ready evidence actions, check results and revise the outstanding needs.
5. Inspect actual treatments, images or cuts and relevant peers. If material ambiguity remains, attempt only authorized interpretation. Reassess affected clauses and obligations. Record why investigation ends.
6. Freeze the verified evidence. Audit assignment and cohort membership. Apply render checks and compile binding rules. Calculate pair and arm metrics. Analyze completed comparisons, including pending and excluded components.
7. Assess local eligibility, construct BookingProblem, evaluate feasible portfolios, recheck the winner and reconcile every cent. Preserve the best rejected alternative and the conditions for using any balance.
8. Price conditional future experiments from remaining cash. Prepare the rationale, creative actions, analyzed or proposed tests, decision metrics and claim-specific citations. Map to one row, verify claims, validate the contract and encode once.
9. Bind encoded fields to the case trace and reconcile usage. Close the full split only after ID and digest checks. Publish a matched artifact set with its manifest last.
10. Run independent reconstruction against raw inputs and that exact set. Review findings, fix causes in the solution and rerun whenever an output correction is required.

## 4. Agent state and tool architecture

The controller implements **select → dispatch → observe → revise**. This gives it evidence-directed choices even offline. The financial rules remain mandatory. [Tool schemas and control policy](AGENTIC_ARCHITECTURE.md) define all operations.

| Mechanism | Decision and observable behavior |
|---|---|
| State | Immutable CaseState holds identity, fact version, admissible sources, issues, unmet obligations, action history and remaining limits. CaseContext injects the case-scoped reader, inspector, interpreter and event sink |
| Tool registry | Four selectable typed operations, `resolve_reference`, `expand_comparison`, `played_segments` and `inspect_asset`. Direct baseline reads and deterministic checks cannot be skipped |
| Selection | Rank ready mandatory needs first, then potential impact on eligibility, ranking, attribution or presentation. The model may suggest a source-backed action. The controller validates selectors and permissions |
| Observation | Accept only typed authorized results. Re-resolve affected versions, invalidate stale conclusions, enqueue new prerequisites and record changed state. A previously satisfied branch may reopen with a new source digest |
| Bounds | Mandatory dependencies first, then at most two discretionary rounds. Proposed 128 logical selectable reads per case, one retry for transient read failures, at most four model attempts per case. Exercise bounds before freezing. No duplicate call with unchanged evidence |
| Termination | Satisfied, supported absence, no further evidence, exhausted limit or error. A required read blocked by a limit fails. Unknown authorization blocks affected spend. An unrelated optional gap may be explained |
| Audit | Record reason, arguments stripped of sensitive data, state version, source IDs, parent event, result status, consequential change and usage links. Link each significant claim to its generating events |

**Trajectory tests.** In `case_33` a brand-only lookup finds two creatives. The first-order discount and delivery text identify `ad_91`, while the other creative targets returning shoppers. In `case_71` membership leads to two distinct windows of one master. In `case_55` a confirmed zero enables a test. The same question with a pending count in `case_260` does not. Prove both positive and skipped actions. A system that always executes the same list or accepts a suggested unauthorized tool fails these tests.

## 5. Module responsibilities and dependencies

All names are relative to `code/`. The [blueprint](DETAILED_IMPLEMENTATION_BLUEPRINT.md#module-boundaries-and-unit-contracts) specifies signatures, types, imports and unit files. The matrix adds the failure boundary and required negative check for every production file. The campaign contracts are a leaf. The evaluator has no imports from campaign. Dependencies in the middle column exclude local types and standard utilities.

| Module | Owner and allowed connection | Failure handling and proof |
|---|---|---|
| `main.py` | CLI → contracts, then api | Invalid config, input/output overlap or incomplete run returns nonzero. Test clean and extracted paths |
| `campaign/__init__.py` | Package marker only | No import-time file, network or SDK operations |
| `contracts.py` | Immutable models and structural row checks | Reject bad types, unknown fields, wrong identity, nonfinite money and missing required fields |
| `requests.py` | Input files → requests, brief and literal clauses | Abort invalid identities. Preserve unknown meaningful text as unresolved. Test signed corrections and negation |
| `evidence.py` | Reader → separate authorized SQLite families | Distinguish empty, transient and failed reads. Reject cross-case IDs, wrong campaign and future visibility |
| `authority.py` | Evidence and ClauseSet → selected versions | Flag equally authoritative conflicts. Test latest pending and incorrect-window operational replacements |
| `creative.py` | Local inspection and render facts only | Reject paths outside media and out-of-window observations. Flag uncertain cues, fail required decoder errors |
| `comparisons.py` | Assignment audit, interpretation of completed arms and pricing future slots | Block unsupported pooling, show every component, identify inventory and timing failures separately |
| `metrics.py` | Cohort arithmetic, secondary bases, forecasts | No ratio for zero divisor. Test both inequality directions, signed units, pending bounds and one-time flooring |
| `rules.py` | Permission and portfolio constraints from selected terms | Block unknown local authority. Keep combined-only thresholds deferred until whole plan is known |
| `allocation.py` | Candidate generation and search → rules, metrics | Reject incomplete search as a proven winner. Compare against an independent exhaustive fixture |
| `recommendations.py` | Approved facts → narrative, tests, claims and reference verification | Fail missing citations, unsupported attribution or an unanswered required ask |
| `accounting.py` | Sole financial ledger and usage reconciliation | Refuse over-limit, unknown or duplicate charges. Test lost receipts and restart |
| `inference.py` | Public interpreter → accounting and optional private adapter | Refuse unapproved payloads and malformed responses. Verify one reservation per actual attempt, including failed attempts |
| `trace.py` | Events, case envelopes and manifest | Block missing links, sensitive records or write failures. Test event sequence and hashes |
| `writer.py` | Public row mapping, CSV encoding and publication | Reject unsafe destination or invalid encoding. Verify exact parsed strings and no partial promotion |
| `api.py` | Composition root → campaign modules | Own state, read retries and run closure. Test progress, limits, interrupted runs and distinct case contexts |
| `evaluation/replay.py` | Raw inputs → independently reconstructed ReferenceCase | Flag unknown facts and incorrect membership even if the trace omits a relevant delivery |
| `evaluation/checks.py` | ReferenceCase, row and trace → findings and verdict | Detect balanced but illegal portfolios, wrong statuses, fabricated facts and dominated choices |
| `evaluation/reports.py` | Evaluator findings and usage → separate reports | Reject missing verdicts and unreconciled usage, test exact 500 denominator |
| `evaluation/main.py` | CLI → replay, checks, reports | Offline execution, explicit failures for missing IDs, no CSV mutation. Test with campaign imports denied |

The seven test modules are `test_contracts`, `test_evidence`, `test_decisions`, `test_creatives`, `test_costs`, `test_samples` and `test_evaluator`. Their only entry points are pytest tests and fixtures. Use in-memory evidence or temporary directories for mutations. They supply no runtime behavior.

## 6. Data contracts and interfaces

| Boundary | Required exchange |
|---|---|
| Input | RunConfig and MarketingRequest → CaseKey, CampaignBrief and ClauseSet with exact spans |
| Investigation | CaseState → typed Action → scoped ToolResult → revised state. EvidenceRecord retains native key, role, dates and payload. EvidenceBundle separates references from client candidates |
| Authority and assignment | ResolvedEvidence, observations → CohortPlan. Selected terms and render findings → RuleSet |
| Financial decision | MetricResult and MetricSet, EligibilityDecision, ConstraintResult, Offer and budget → BookingProblem → Portfolio with Forecast → AllocationDecision |
| Recommendation | ArmResult, TestTerms and TestFeasibility, observations and allocation → Recommendation plus EvidenceCitation records → PlanRow |
| Run | Eight encoded strings, AgentTrace and UsageRecord references → CaseResult. Complete split → RunManifest. CaseFailure is a diagnostic, never a row |
| Audit | Original observations reconstructed separately in ReferenceCase → EvaluatorResult, findings and report files |

Exact field definitions and wire mapping are in the [contract specification](DETAILED_IMPLEMENTATION_BLUEPRINT.md#data-contracts). Internal IDs, observations and policy declarations do not add CSV columns. Numeric cash uses USD on the wire. Preserve unknown and measured-zero semantics. Strict input validation and public shape verification are separate from independent semantic review.

## 7. Decision engine implementation approach

[Decision engine design](DECISION_ENGINE_DESIGN.md) gives the detailed arithmetic and search pseudocode. Use exact operands, count spend once per compatible delivery, compare percentages before display rounding and preserve pending or partial evidence. For a ceiling compare 100 × numerator ≤ percent limit × denominator. Reverse for a floor. A positive denominator is required. Use worst-case bounds only where explicitly authorized.

- **Cost per outcome** uses compatible spend divided by positive qualifying count. Confirmed zero retains the count but the ratio is unavailable. Prefer supported lower costs subject to constraints.
- **Maximum confirmed outcomes** uses verified counts for history. Explicit fixed projections govern future offers. Apply a required whole-block floor once on quoted spend × qualifying count / historical spend.
- **Net value** uses qualifying units × applicable net contribution less advertising expense. Subtract incentives only where applicable. Compare full reservation totals or positive incremental net yield according to the offer.

Enumerate compatible fixed purchases including hold. For divisible positive linear gains use greedy fill only under disjoint or nested upper bounds. Use exact bounded search for crossing constraints. Check every selected pair, scope, group, booking, capacity, minimum count, secondary guardrail and aggregate condition together. Never spend an unsupported residual or debit proposed tests from rollout cash.

## 8. Evidence retrieval and temporal safeguards

Follow the [seven schema-verified query examples](EVIDENCE_RETRIEVAL_DESIGN.md). Bind case_id to case_scopes, scope_id to delivery_report and ad_id to ads. Match campaign_id, client source and the embedded brief ID. Read outcome_reports, secondary_reports, ab_tests and video_segment_metrics separately by authorized delivery_id. Match ad_limits by scope_id and ad_id. Expand discovered comparison IDs and separately authorize peer references.

Filter delivery_date and reported_on through the inclusive request as_of before selecting records or sending observations anywhere. Keep publicly known but later-effective terms apart from active authority. A settlement forecast never establishes a settled count. Resolve signed corrections, definitions, windows and cohorts before recency. Never use the booking deadline to extend historical visibility.

Read-only review found ten scored reviews with two visible deliveries for a single pair. Preserve all native IDs until the assignment audit establishes pooling. Keep version exclusions, operand links and cited spans. Only static content with a verified digest can be reused across cases without rebuilding the decision context.

## 9. Multimodal implementation approach

Use [media inspection rules](MULTIMODAL_DESIGN.md). Resolve only consented case inputs under the dataset media root. Match copy, CTA, audience language, exact gallery card and approved crop. Use original-video presentation time and played intervals. Record both the source window and actual frame location. Preserve stream/container differences. A sparse sample cannot establish absence. A sound-off requirement needs visible proof.

Use local inspection first. Permit interpretation only for material ambiguous details. Cache intrinsic observations by content, decoder, crop or interval, prompt and model identity. Recheck delivery and permissions every time. Include exact references in output for consequential findings. Engagement suggests a test. Qualifying outcomes and constraints justify funding.

## 10. Independent evaluator integration

Use [evaluator design](EVALUATOR_DESIGN.md) and [regression expectations](EVALUATION_STRATEGY.md). Reconstruct expected inputs from original files before inspecting the agent's conclusions. Maintain separate readers, clause checks, monetary arithmetic and search. Share published formats and the declared policy meaning only. Run without credentials, network or campaign imports.

M2 checks request identity. M3 verifies cutoff and record coverage. M4 adds independent ratio tests and an exhaustive tiny-budget oracle. M5 verifies media bounds. M6 compares solver outcomes. M9 tests the assembled evaluator and report writers. Never convert an unverified semantic assertion into a pass. Require one reasoned verdict with relevant steps per scored request, including failed cases.

## 11. Provider abstraction and cost controls

Default `mode=off`. An off-mode interpreter returns a typed disabled result. No provider dependency is required. In live mode the interpreter validates allowed facts and task, checks reusable observations, requests a worst-case reservation from accounting, invokes the private adapter once and settles the receipt. A second attempt requires a new reservation. No transparent SDK retries. Only a verified provider mapping up to **High** may be used.

The [cost design](LLM_AND_COST_DESIGN.md) limits all project spending to $50 cumulatively, with $45 available to planned stages and $5 held back. Preserve uncertain charges until reconciled. Use a private project ledger and sanitized producing-run receipts. Report actual calls, input/output and total tokens, per-request averages and estimated cost by model and overall. Use all 500 requests for averages, even for a partly cached run. No-charge runs still produce an honest usage report. An approved SDK adapter can be added without changing the decision engine.

## 12. Testing strategy

Run prior passing tests at every milestone. Add table-driven edge cases and synthetic adverse mutations. Check late publication invariance, reordered requests, stale evidence invalidation, duplicate suggestions, zero vs pending, bounds, group sums, rejected render, both arms, withdrawn approval, inventory, one-time fee, reference mismatch, timeout, duplicate receipt and interrupted publication. Recompute hashes on mutated test artifacts so semantic checks must catch defects.

Use all 37 worked plans as separate fixtures, then a fixed mixed 25-case diagnostic subset, then all 500 scored inputs. No sample answer enters the agent. Require exact ID sets, 500 complete envelopes, 500 reasoned verdicts, budget and citation checks, and closed material findings. Reproduce deterministic output byte-for-byte from a clean extraction in fresh destinations. For a separately approved live route measure variance, record costs and verify the submitted evidence offline. No such application run has occurred yet.

## 13. Submission compliance checklist

- [ ] Produce repository root `output.csv` through the solution API from the original scored file. No editing, backfilling or post-processing. Use the exact eight-column header, 500 distinct scored records, UTF-8 LF and five compact single-line JSON arrays of objects.
- [ ] Tie the CSV digest to the producing case traces, receipts and manifest. Include scored agent traces and `evaluation/evaluation.md` and `evaluation/usage_report.md` directly under the proper archive paths.
- [ ] Stage runnable code, evaluator, prompts, safe configuration, dependency declarations, solution README, setup, one generation command and evaluation instructions. Explain comparisons, costs and nondeterminism. Exclude dataset, development notes, secrets, installed dependencies, caches, generated submission files and nested archives from `code.zip`.
- [ ] Extract and audit the original submission. Use fresh paths for regeneration and new reports. Check the producing set remains unchanged.
- [ ] Continue root `log.txt` in UTF-8 LF with one session start per session and four labeled sections per turn. Preserve disclosed retrospective entries. After contributing sessions close, copy only relevant structured exports to `agent-trace/codex/` and corresponding tool folders, preserving relationships. Review staged copies for private material, record omissions and test the inner ZIP.
- [ ] Place exactly `log.txt` and `agent-trace.zip` at the root of `chat_transcript.zip`. Keep generated files and staged history outside version control.
- [ ] Verify the three root uploads, accepted formats, sizes, applicable deadlines and interview conditions against the live challenge. Manual browser submission and optional MCP upload are distinct routes. No upload is authorized.

## 14. Unresolved assumptions and safe alternatives

Policy keys below are proposed application settings or named decisions, never official flags. Keep the policy immutable within a run and hash it. A configuration cannot override the cutoff, explicit client rule, hard spending ceiling or output contract.

| Decision and evidence status | Proposed working behavior | Conservative alternative and owner |
|---|---|---|
| Eligible null scope cap. Storage verified, semantics unspecified | `scope_cap_mode=omit_missing` omits only that inequality. Zero binds. Preserve request, group, pair and capacity checks | `block_missing` in rules. Compare all 73 affected requests, including 47 without a numeric eligible ceiling. Require release policy review |
| Historical scaling. No universal forecast prescribed | `projection_mode=linear_when_supported` uses constant historical yield only for defensible divisible spending | `explicit_only` in metrics. Withhold unsupported estimates and flag consequential differences. Signed instructions always control |
| Ambiguous attribution, booking terms, partial windows, minimum evidence or capacity units | `authority.resolve` selects exact definitions. `rules.compile_terms` binds identified subjects, current terms and supported unit conversions | Preserve competing interpretations and flag. Do not prorate whole bookings, invent roster counts, equate units with USD or waive a minimum |
| Decision date, deadline and test timing | Distinguish evidence cutoff, booking deadline, brief restrictions and future readout. Respect the earliest compatible binding booking limit | Keep unresolved calendar semantics in comparisons for review. Do not infer a result deadline from a booking deadline |
| External processing and model | `mode=off`. General tool choice does not establish transmission rights or hosted credentials | Verify authenticated restrictions, provider terms, allowed payload, access, rates and participant permission before activation. No automatic alternate provider |
| Execution protocol and extra fields | Callable Python API and CLI. Keep published JSON keys and add requested forecasts or bounds within existing cells | Confirm any authenticated harness or stricter extension schema before release. Isolate changes in main and writer |
| Local visual adequacy and unknown judge scoring | Measure on the mixed pilot and full review. Preserve evidence and explicit review flags | Improve local verification or seek approval for restricted inference. No assumed score or guaranteed offline semantic coverage |

## 15. Final dependency-driven implementation sequence

[The milestone plan](IMPLEMENTATION_PLAN.md) specifies files, tests, outcomes and gates. M0 is an authorization gate. **M1 is the first implementation milestone.**

| Milestone | Prerequisite | Exit condition |
|---|---|---|
| M0 · Authorization | Review complete | Explicit permission to start coding, live calls disabled |
| M1 · Contracts and environment | M0 | Clean Python 3.12 install, pinned dependencies, import and CLI help offline, positive and negative contract tests, safe paths and documented test command |
| M2 · Request and brief | M1 | Both splits mapped to briefs and independent ID checks |
| M3 · Retrieval | M2 | All 537 readable under separate splits, cutoff and authority tests pass |
| M4 · Metrics and constraints | M3 | Independent arithmetic, assignment probes and exhaustive tiny booking oracle |
| M5 · Media | M4 | Grounded observations or explicit uncertainty, independent interval checks |
| M6 · Optimization | M5 | Exact solver comparisons and feasibility pass |
| M7 · Inference and costs | M5 | Offline interpreter and simulated provider guard tests, no live dependency |
| M8 · Controller and writer | M6 and M7 | Adaptive trajectories and complete temporary sample artifacts or explicit diagnostics |
| M9 · Independent audit | M8 | Isolated process catches seeded mutations with expected reasons |
| M10 · Regression and pilot | M9 | All worked cases and mixed probes reviewed, no unexplained critical violations |
| M11 · Rehearsal | M10 | All scored cases checked, consequential policies resolved, producing configuration frozen |
| M12 · Producing run | M11 | Matching generated CSV, traces, evaluated verdicts and usage report |
| M13 · Release review | M12 and closed sessions for their exports | Clean reproduction and inspected three-artifact set. Submission remains separate |

**M1 scope.** Only the package marker, contracts, CLI configuration boundary, dependency manifest, example config, solution README and contract tests. Require tests for unknown keys, identity mismatch, invalid dates, invalid money, null versus zero, invalid comparison variants, prohibited effort, unsafe paths and split isolation. Import and validation must not invoke a model, mutate the supplied release or generate a scored file. Retrieval and business logic start in later milestones.
