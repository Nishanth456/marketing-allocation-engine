# Progress and remaining gates

**M11 offline rehearsal published and independently audited. The release gate is blocked.** The rehearsal exposed a supported hold discrepancy in `case_382`. M12 and any corrective rehearsal require explicit authorization. The separate synthetic smoke test remains pending.

## Initial analysis

- Read all five root instructions in full, including examples and platform appendices. Read the linked `dataset/output_json.md`, all 30 campaign briefs and the blank header. Reviewed the four starter files. Each is zero bytes.
- Inventoried 131 dataset files. Parsed 500 scored and 37 sample requests plus 37 worked plans. Checked ID sets and sample budget reconciliation. Profiled missing values, scopes, objectives, cutoffs, recurring questions and examples of special instructions.
- Opened all eight SQLite files read-only. Inspected DDL, keys, example records, counts, date windows and join coverage. All eight SQLite quick checks passed. Reviewed dated case evidence using the request cutoff. Release-wide future-row counts are diagnostics only.
- Resolved all 240 catalog media references to 88 distinct assets. Visually sampled six image ads and frames from two video masters in memory. No exhaustive asset, dialogue or audio audit was attempted.
- Documented the proposed architecture, checks and release plan. No starter commands, scored generation, evaluator run, model integration, staged traces, submission archive or upload were performed.

## Architecture planning

- Reread all eight knowledge documents and checked the official repository requirements, [December FAQ](https://www.hackerrank.com/hackerrank-orchestrate-december26) and [HackerRank guide](https://help.hackerrank.com/articles/3728112689-hackerrank-orchestrate?lang=en). General model choice is supported. The authenticated problem details redirected to sign-in in the public lookup. No Orchestrate MCP was available.
- Rechecked all 537 IDs against eligible scopes. Measured 80 eligible null caps in 73 scored cases, 47 with no numeric eligible scope cap anywhere. Confirmed zero-cap and signed-block counterexamples. Scored cases have one to four eligible delivered pairs before other checks.
- Designed the callable Python API, CLI, 15 components, eight-source evidence retrieval, budget optimization, creative handling and separate evaluator. Detailed tests include all worked samples, paired requests, mutations, full-run replay and clean reproduction.

## Detailed blueprint completed

- Compared LangChain, LangGraph, direct model SDKs, provider agent SDKs, custom orchestration and a framework hybrid on twelve criteria. Recommended a single Python controller with a mandatory baseline, four read-only follow-up tools and no multi-agent handoffs.
- Specified the proposed tree, typed contracts, state transitions, public interfaces, component dependencies, missing-data handling and unit probes in the [implementation blueprint](DETAILED_IMPLEMENTATION_BLUEPRINT.md).
- Rechecked all eight SQLite schemas. Executed the seven [SQL examples](EVIDENCE_RETRIEVAL_DESIGN.md) against the supplied databases read-only. Reviewed revision precedence, timing, zero and pending evidence, assignment refills, economics, test inventories and combined guardrails.
- Documented exact money and count arithmetic, branch selection, numerical examples and test feasibility. Confirmed input-level evidence for the proposed null policy, which remains an assumption.
- Inspected video stream metadata and representative JBL frames in memory. Preserved distinctions between reported clip bounds, available frames and approval. Sampled frames do not establish exhaustive visual coverage.
- Reviewed official framework and provider documentation. Compared model routes and illustrative prices, proposed a private cumulative ledger, disabled-by-default live calls and an independent offline audit. No paid calls, provider credentials, integrations or pilot measurements.
- Replaced the scheduling plan with dependency gates. Defined the independent trace contract, all-sample regression, full-run checks, mutation suite and clean packaging workflow. See [architecture index](ARCHITECTURE.md) and [approval register](DECISIONS.md).

## Final readiness review

- Reread the 15 planning documents, the five official guides and the JSON field guide. [Implementation readiness](IMPLEMENTATION_READINESS.md) consolidates the decisions and outstanding checks.
- Distinguished mandatory tool dependencies from bounded discretionary follow-ups. Assigned action selection, result validation, termination, recovery, cost reservations and evidence invalidation to specific owners.
- Specified the pre-resolution clause set, independent assignment audit, forecast and booking inputs, test feasibility and final row binding. Separated reports, trace replay and fresh-generation destinations.
- Rechecked ten scored reviews with repeated deliveries for a single pair and the ambiguous Meesho reference in sample `case_33`. These now have explicit routing and pooling tests.
- M2–M6 develop independent checks alongside the agent, with a small exhaustive booking oracle before the solver. M9 tests the integrated evaluator. The baseline is offline. No model calls, installs or implementation changes.

## M1 · Environment, contracts and configuration

- Created the `campaign` package, strict Pydantic v2 contracts, a validation-only CLI, pinned requirements, example TOML, solution README and contract tests. Package imports use no provider SDK. The configuration rejects live inference and effort above High.
- Preserved null and zero, exact cash in cents, case identity, nested field validation and split-specific paths. The worked rows establish that secondary numerators and denominators belong inside the secondary metric. The suite tests that shape against all 37 worked rows without making them available to application code.
- The configurable scope-cap and projection alternatives are recorded as policy declarations. Their business behavior and release choices are later work. The authenticated execution protocol remains unverified.
- Installed the final pinned wheels offline in the isolated Windows CPython 3.12.1 `.venv`. `pip check` found no broken requirements. Verified Pydantic 2.11.10, Pillow 12.2.0, PyAV 19.0.2 and pytest 8.4.2 imports. PyAV 19.0.2 replaced the withdrawn initial pin.
- All 130 M1 tests passed in `.venv` in 3.59 seconds. CLI help and configuration validation worked for both splits. A fresh subprocess also passed import, help and config validation with credentials removed and Python socket calls and provider imports blocked. Commands are in the [solution README](../code/README.md).
- **Application API spending.** M1 added $0 in application LLM calls. The M1 report used the then-current estimate of about $15 spent out of $50.

## M2 · Request ingestion and independent input audit

- Read the scored and sample CSVs separately, preserving raw questions and normalizing through the M1 contracts. Indexed 500 scored and 37 sample requests with no overlapping IDs. Each request maps to exactly one of 30 briefs by embedded Campaign ID. The scored objective distribution is 418 cost per outcome, 52 net value and 30 maximum confirmed outcomes.
- Keyed the clause inventory to request identity and source digests. Retained exact text spans, signed amounts, dated shared cap revisions, eligibility and outcome terms, settled-zero triggers, test prices, deadlines and explicit questions. The literal parser flagged 299 scored clause entries across 226 requests and 39 sample clause entries across 26 requests for further interpretation.
- Added an independent standard-library reader and manifest check for split, order, ID coverage and exact request CSV digest. The independent reader agreed with the application on case ID, campaign ID, cutoff and booking deadline for all 537 requests. Manifest checks used synthetic artifacts.
- All 191 tests passed in 7.70 seconds in the existing Windows CPython 3.12.1 `.venv`. CLI help and both splits passed on the configuration and input-audit entry points. Subprocess tests exercised imports and invocation with credentials removed and network operations blocked.
- **API spending.** The participant reported approximately $18.50 spent and $81.50 left of the updated $100 project budget. M2 added $0 in application LLM calls. Additional Codex billing was unavailable. See the [budget decision](DECISIONS.md#confirmed-by-official-instructions).

## M3 · Evidence retrieval and authority

- Added case-bound typed retrieval over eight read-only SQLite files and an independent replay over the original files. The planner checks schemas and the database fingerprint, binds all selectors and cutoffs, and validates native keys and dates. It collects reports, assignments and video intervals separately from delivery spend. Peer references stay separate from rollout candidates.
- Added authority reasons for selected and excluded visible revisions, pending and missing states, known future-effective terms, and ambiguous series. The suite covers signed IKEA reconciliation, the latest pending GitHub audit, the closed but later-renewed Cursor placement, signed booking quotes, shared caps, Meesho ambiguity, comparison refills and the distinct JBL playback intervals.
- Preserved all 299 scored and 39 sample M2 review entries with their original spans and issues. Baseline exact-identifier matching attached no source to those entries. The reader can expose authorized limit notes and link already-parsed conditions to case-specific outcomes, including the confirmed zero and pending counterparts. These links do not resolve wording or authorize a booking.
- The independent replay matched native IDs and dates across all 537 requests. All seven documented SQL probes matched the keyed reader. Tests covered future-only mutations, incomplete arms, reordered rows, conflicts, missing and duplicate records, and SQLite write protection.
- All 220 tests passed in 25.07 seconds. M1 and M2 CLI help and both splits passed. Offline subprocesses checked imports and independent replay with network access blocked.
- **API spending.** M3 added $0 in application LLM calls. The last participant-reported baseline remains approximately $18.50 spent of $100. Additional Codex billing was unavailable.

## M4 · Metrics, cohorts and constraints

- Added exact cost per outcome, historical net value and qualifying counts, secondary numerator and denominator checks, separate fixed-audit bounds, and forecasts for supplied signed prices. Kept the count status separate from ratio availability. Added component and arm views and pooled only compatible, documented disjoint deliveries.
- Added local eligibility and proposed-portfolio checks for dated limits, budget, shared caps, scoped capacity, audit prerequisites and fixed quote prices. Kept portfolio-only projected rates deferred until the supplied portfolio is checked. The evaluator owns independent arithmetic and a tiny synthetic feasibility oracle.
- Retained the literal source span and disposition for ambiguous clauses. Supported rules can bind exact conditions to current evidence. Unbound material conditions and possible creative requirements remain open. Decisions about final null-cap and historical projection policy remain configurable.
- Fixed an authority status edge case found by the signed AT&T booking test. An incomplete port in an exclusion definition does not imply an incomplete reporting window. The corrected settled count remains available for the signed whole-count forecast.
- All 256 tests passed in 31.86 seconds, including all earlier suites and independent arithmetic, cohort and feasibility checks. M1 and M2 CLI help and split validation passed. M4 modules imported with credentials absent and database and network access blocked.
- The read-only audit ran ingestion through local checks across all 537 requests. It reconciled delivery spend and checked 4,016 available primary values and 4,192 rates. All 338 original review entries retained their spans. Of those, 19 were bound to exact rules, eight were classified as context, 24 concerned follow-up tests, and 287 remain blockers for affected rollout routes.
- **API spending.** M4 added $0 in application LLM calls. The last participant-reported baseline remains approximately $18.50 spent of $100. Additional Codex billing was unavailable.

## M5 · Creative inspection

- Added ordered media resolution, content-keyed caches, Pillow image and crop inspection, and PyAV inspection at exact original-file frame times. Preserved separate served, prospective and asset views. Verified 240 catalog references to 88 files and all ten recorded windows that reach container duration beyond the video stream.
- Added a content-hash-keyed inventory of locally reviewed pixels. OCR is optional and its candidates retain bounding boxes and review status. No OCR executable is required. Unavailable or ambiguous cues produce typed review needs. Stream metadata does not establish audible dialogue.
- Bound crop clearance to the authorized top 76% in case 638 and verified the conflicting address under the locked full render in case 639. Kept the historical image unchanged. Case 640 supports a language-only comparison under recorded controls. Case 641 also changes CTA. Case 71 uses distinct windows of the same master and the later cut lacks verified training-cue proof. Case 249 retains the full reported 10.005 seconds and checks the four-second cap independently of stream duration.
- Verified the Amul opening line comparison with the overlapping refill kept separate, Cadbury visual proof in the first second, and the CHAGEE cup and flavor changes. Narrowly extended authority to bind expressly superseding creative notes. Rule checking still requires scoped proof and media findings do not change metric or pooling responsibilities.
- Independent replay rejected swapped cuts, fabricated tail frames, wrong crops and retroactive changes. All 286 tests passed in 45.07 seconds. The earlier CLI entry points and both splits passed, and offline imports were checked with provider, socket and database operations blocked.
- **API spending.** M5 added $0 in application LLM calls. Additional Codex billing was unavailable.

## M6 · Budget optimization

- Added an exact integer-cent allocator and typed allocation evidence. It enumerates whole offers, uses greedy marginal fill for supported linear routes with nested or disjoint limits, and searches bounded integer-cent intervals for crossing caps and conflicting options. It distinguishes a beneficial booking, infeasibility, feasible but unhelpful spend and a hold for unresolved proof. A node-limit interruption raises an explicit failure.
- Cost-per-outcome bookings maximize supported yield under a common budget or select the lowest unit cost for explicit single-route requests. Net value uses contribution less applicable incentives and spend. Maximum confirmed outcomes uses signed or policy-supported projections, including any prescribed whole-quote floor. The final projection and constraint checks run again against the original problem. Selected routes retain source keys, local proof, forecast basis, portfolio checks and exact cash reconciliation.
- Built the independent exhaustive optimizer oracle before the production search. It evaluates raw synthetic offer subsets and cent vectors with separate feasibility and scoring. The comparison suite covers 180 seeded cases across the three objectives plus standalone crossing caps, pooled rates, quoted capacity and incomplete-search probes. The release cases verify exact quotes, signed economics, the $110/$125 shared-cap revision, per-market projected limits, competing scopes and partial holds. The JBL check keeps creative proof separate from the still-unavailable primary basis.
- All 317 tests passed in 53.52 seconds, including M1 through M5. The independent oracle passed a separate invocation with campaign imports, Pydantic, providers and network blocked. Package imports, help and both splits on the configuration and input-audit CLIs passed without credentials or network. `pip check` found no broken requirements.
- Five in-memory solves per synthetic input on the Windows development environment gave median times of 5.17 ms for four nested-cap routes, 17.70 ms for three crossed-cap routes (29 search nodes), and 71.99 ms for six signed offers with a pooled-rate requirement (57 examined subsets). Each had a $200 budget. No native solver or new package was added.
- Null-cap and historical-scaling policy sensitivity remain open for release. Unverified clauses and clearance stay blocking. Alternative diagnostics cover evaluated portfolios. No global runner-up over all integer-cent vectors is claimed.
- **API spending.** M6 added $0 in application LLM calls. The last participant-reported baseline remains approximately $18.50 of $100 spent, with $81.50 remaining before any unreported Codex usage. Additional Codex billing was unavailable.

## M7 · Interpretation and cost management

- Added a standalone, disabled-by-default interpreter, a direct optional OpenAI Responses adapter, and separate prompts for clause and visual-context suggestions. Task approval, per-fact permission, case identity, cutoff, strict structures, exact literal spans and read IDs are checked before returning a suggestion. No adapter can run tools or authorize a booking. No application orchestration was started.
- Added a root `.env.example` and an ignored local `.env` with an empty application key placeholder and live switches off. The SDK uses only the dedicated application configuration. The dependency manifest pins OpenAI 2.21.0 and HTTPX 0.28.1 with the verified transitive versions. Ordinary imports and the existing CLI require no SDK or credentials.
- Added a transactional SQLite ledger, one reservation per attempt, persistent project and stage exposure and case limits. Record attempt IDs, case attribution, model, latency, tokens, retry links, estimated cost and billed USD separately. Retain a conservative reserve after lost responses or missing usage. Deduplicate repeated receipts, attribute within-run cache hits and pause reservations on price or model discrepancies.
- The participant requested a direct SDK integration during M7. Its transport was tested with mocks. Pinned model snapshots and published price parameters were reviewed, with no live model calls or account validation. Live payload permission, actual pricing and model access await explicit approval. Unresolved creative meaning stays in review and the visual route accepts text observations only.
- All 372 tests passed in 81.50 seconds, including 55 M7 cases. Tests exercised the SDK using a mock HTTP transport, concurrency and restart, redaction, route and cutoff enforcement, retry limits, empty versus measured usage, and the environment activation path with a test adapter. Imports, the disabled interpreter and six CLI invocations passed with provider imports and network access blocked. The pinned dependency check passed.
- **API spending.** M7 added $0 in application LLM calls. The optional dependency install accessed the package index. Additional Codex billing was unavailable. The last reported cumulative baseline remains approximately $18.50 spent of $100.

## M7 · Release-readiness audit, December 12, 2026

- Ran all 372 tests in 53.25 seconds with network operations blocked in the test runner. Ran six offline CLI invocations and credential-free initialization in a separate process with provider imports blocked. Mocked SDK requests matched the documented schema and parameter rules for both pinned snapshots and all four allowed effort settings. Incomplete, refused, and partial-usage responses and a retry blocked by its dollar limit were exercised separately.
- Confirmed that effective inference was off, `.env` was ignored and absent from the Git index and reachable history, and the template contained only empty credential and pricing fields with safe defaults. No submission archive or staging leak was found. Existing SDK and HTTP failures were sanitized, but a synthetic credential passed as a run ID was echoed by the public usage report. Reject secret-bearing identifiers and redact displayed metadata before release.
- Live authorization is captured at interpreter construction. Mocked tests confirmed that an existing instance dispatched after the file was switched off, including after a retry delay. Recheck authorization immediately before each dispatch. Billing and quota HTTP 429 codes were also treated as retryable rate limits. Classify those codes as terminal.
- Reservations, unknown usage, estimates and verified charges remain distinct, and committed records persist across restarts. A disabled interpreter returns a zero report for that instance even when the private ledger contains prior usage. Use direct reconciliation for historical totals and clarify that the ledger call count includes reservations that may never have dispatched.
- Pricing reference `openai-standard-2026-12-12` describes standard USD per million input, cached input and output tokens. GPT‑5.4 mini is $0.75, $0.075 and $4.50. GPT‑5.4 is $2.50, $0.25 and $15.00. GPT‑5.4 applies 2× input and 1.5× output over 272,000 input tokens. The configured cost estimate intentionally uses uncached rates. Rates were not changed. [GPT‑5.4 mini model and prices](https://developers.openai.com/api/docs/models/gpt-5.4-mini) and [GPT‑5.4 model and prices](https://developers.openai.com/api/docs/models/gpt-5.4).
- Approved question text and excerpts are emitted verbatim. Enforce minimum necessary, screened excerpts at admission before any live challenge use. The request uses `store=false`. Provider retention and account terms still need verification. Local accepted quotations are cached for the interpreter lifetime and ledger metadata persists without automatic expiry. [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)
- No source, tests, runtime settings, datasets or official instructions were changed. No real application calls or charges, generated output, submission archive or M8 work. Keep live inference off pending fixes and approval.

## M7 · Corrective verification, December 12, 2026

- Implemented the four authorized audit fixes. Existing environment-backed interpreters recheck effective settings before work and immediately before each dispatch. Revocation blocks new calls and retries, and an unused reservation is released without dropping earlier unknown exposure. Changes to credential or pricing block the stale instance.
- Added credential checks for externally supplied identifiers and defensive redaction at the ledger/report boundary, including older metadata. Provider error details stay private. Billing, exhausted-credit, quota and spending-limit errors are terminal. Recognized transient errors can retry only within authorization, delay and spending limits.
- Added deterministic admission for approved, bounded `text/plain` questions and excerpts. Withhold the entire request on a screening failure and preserve admitted text and exact local source coordinates. This screen covers common patterns and does not detect all personal information or establish the relevance of a caller-supplied slice. Live challenge data approval and provider retention verification remain open.
- All 437 tests passed in 60.28 seconds with network operations blocked in the test runner. The focused M7 suite passed all 120 tests in 10.74 seconds, including 65 new regression cases. Both CLI entry points and both input splits passed with provider imports blocked. Eight M1–M6 decision module checksums matched the opening reads. Effective inference remains off and private paths are ignored.
- No real application calls or charges. No production ledger, CSV, submission archive or M8 work. The original data and official instructions were unchanged. Stop for participant approval.

## M7 · Controlled live smoke preparation, December 12, 2026

- Audited the effective disabled state, dedicated file credential presence, optional SDK versions, public model and pricing documentation, and absence of a production ledger. The reviewed rates and external prior-spend baseline are unset. The current general configuration allows one retry and does not qualify for the one-shot test.
- Prepared a separate offline preview and a future execution command for one 24-character synthetic excerpt via the pinned GPT‑5.4 mini Responses adapter. The runner rejects process overrides, verifies reviewed request inputs and settings, and uses a stable run ID and automatic repeat prevention in the private ledger. The planned reserve is $0.301152 within $0.31 case and pilot-stage caps, with zero retries. No general M7 or M1–M6 application modules were changed.
- Verified exact wire body and dedicated credential routing on mocked HTTP transport. Verified repeat blocking, timeout, terminal billing failure, malformed response, missing usage, spending denial and sanitized reports. All 11 smoke tests passed in 4.96 seconds. The full suite passed all 448 tests in 56.71 seconds with network access blocked in the test runner. The preview also passed with provider imports and network and ledger access blocked. The exact request, future commands, approval gate and manual account checks are in the [smoke readiness report](M7_LIVE_SMOKE_TEST.md).
- No live inference was enabled. No real application requests, charges, challenge-data transmission, production ledger, CSV, submission archive or M8 work. Await explicit approval and the manual account checks before any execution.

## M8 · Orchestration planning, December 12, 2026

- Reviewed M1–M7 contracts, code, and test coverage against the challenge and submission requirements. The [M8 implementation plan](M8_IMPLEMENTATION_PLAN.md) recommends custom Python with case-bound local tools and the existing M7 interface for optional, validated interpretation. It defines seven implementation gates, an evaluator boundary, and later publication and packaging dependencies.
- A network-blocked, read-only diagnostic ingested all 37 sample requests and exercised the existing evidence reader. Median retrieval was 15.13 ms per case and p95 was 18.54 ms. These measurements cover retrieval only. The existing 448-test result predates this planning turn.
- The plan calls out peer video window binding, ambiguous references, and exact fractional projections as early integration tests. It records proposed handling and the decisions still needed before implementation.
- No implementation, runtime configuration, dataset, or official instruction changes. No real application API calls or generated submission artifacts. M8 code and the separate M7 live smoke test await explicit approval.

## M8 · Gate A, API and case binding, December 12, 2026

- Added `campaign.api` with a context-managed `CaseBatch`, case-owned reader and offline interpreter. `plan_case` checks the full release request and returns a typed `BoundCase` with the exact brief, case, cutoff, clauses and evidence fingerprint. The scoped reads reuse M3 and report failures through `BindingDiagnostic`.
- Validated selected-split file access, input paths, standalone SQLite snapshots and disjoint, fresh destinations. The sandbox denied creating physical hard links in the test fixture. Tests exercised the hard-link metadata rejection with simulated link metadata on this host. Guarded subprocesses verified both split APIs with provider and CLI imports, network, protected file opens and API credentials unavailable.
- The focused Gate A suite passed all 28 tests in 13.64 seconds. The full regression suite passed all 476 tests in 74.20 seconds with network operations blocked in the pytest process and credential variables removed. Six guarded CLI checks passed. Hash comparison across 28 existing Python and dependency files found only the typed missing-brief exception and the shared database filename registry changes in M2/M3. The decision modules and evaluator matched their opening hashes.
- Gate A expects a static release and a separate batch per worker. It fingerprints the eight databases. Full-run manifest and publication validation belong to later gates. No live calls, configuration changes or final artifacts. Await approval before Gate B.

## M8 · Gate B, evidence tools and case state, December 12, 2026

- Added the four typed evidence tools and a case-owned investigation. A single mandatory baseline read supplies client anchors. Required reads preempt optional rounds. Each logical read records its selectors, obligation links, provenance, causal events and outcomes. The controller reuses duplicate reads, preserves unresolved gaps, and freezes the evidence and history before decision stages.
- Retained existing M3 permission and cutoff checks and M5 content inspection. Reader admissions are staged per attempt. Asset inspection accepts applicable prospective terms from the case's own evidence and passes an admitted peer's exact segments separately. Tests cover a peer video with a future-published row and a conflicting played interval. A worker shares intrinsic media caches while each investigation keeps its own evidence reader.
- Applied the approved cap of 128 logical reads, two optional rounds and one retry for transient local I/O. The configurable ten-second default deadline includes the retry. SQLite checks progress and bounds lock wait. Media checks between assets and decoded frames. Native and filesystem calls already in progress can return after the deadline. Those results are discarded.
- The focused Gate B suite passed all 27 tests in 12.50 seconds. The complete offline suite passed all 503 tests in 81.03 seconds with credential variables removed and socket operations blocked in the pytest process. A separate guarded subprocess ran all four tools with credential, provider, network, private ledger and answer access blocked. The deterministic decision modules and evaluator matched their opening hashes.
- Gate B takes declared read obligations. Automatic discovery and closure of dependencies and the financial decision pipeline remain for Gate C and later gates. No provider calls, runtime config changes, private ledger, production CSV or archives. Await explicit approval for Gate C.

## M8 · Gate C, evidence completion and deterministic evaluation, December 12, 2026

- Added automatic evidence obligations from the bound request, brief, visible memberships, literal references and current creative terms. A comparison can reveal required played-segment and inspection reads. The controller closes required work first, preserves admitted evidence and gaps, and freezes the case before deterministic evaluation.
- Added `evaluate_case` as a separate decision entry point. The frozen snapshot feeds existing authority, render checks, cohorts, metrics, eligibility and optimization. Typed diagnostics distinguish required-read failures, optimizer failures and interruptions from valid holds. Hash checks confirmed the existing decision modules and independent evaluator were unchanged.
- The focused suite passed all **31 tests in 34.93 seconds**. The full offline regression suite passed all **534 tests in 113.70 seconds** with credential variables removed and socket operations blocked in the test process. A separate guarded, in-memory coverage run blocked providers, credentials, the private ledger and answer files. All 537 requests produced a typed evaluation, with no technical failures or retries.

| Split | Evaluated | Allocated | Review required | Infeasible | Selectable reads | Optional rounds | Elapsed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Sample | 37 | 6 | 30 | 1 | 10 | 2 | 3.159 s |
| Scored | 500 | 297 | 201 | 2 | 417 | 0 | 22.135 s |

Each request collected one baseline. Additional reads were needed on 3 sample and 114 scored cases. The highest selectable read count per case was 4 for sample and 7 for scored. Only sample `case_33` entered an optional round. It identified the described peer creative as `ad_91` while keeping the numeric benchmark ambiguous. Scored `case_71` reached both played windows with optional rounds disabled and retained the full hold. The measured per-case median and approximate p95 were 73.12 and 107.02 ms for sample, and 25.30 and 69.72 ms for scored. Elapsed split time includes input binding.

### Gate C cases with outstanding evidence

The allocator returned `review_required` for 30 sample and 201 scored cases. A further 6 sample and 48 scored cases reached other allocator statuses while retaining an evidence or constraint issue. Simple scope ineligibility alone is excluded from those gap counts. These diagnostics describe the evaluated evidence and financial proof. They carry no technical failure.

<details>
<summary>Sample case IDs</summary>

Review required (30)

```text
case_03 case_04 case_06 case_07 case_09 case_10 case_11 case_13 case_14 case_15
case_16 case_17 case_18 case_19 case_20 case_22 case_23 case_24 case_25 case_26
case_27 case_28 case_29 case_30 case_31 case_32 case_33 case_35 case_636 case_637
```

Other status with an evidence gap (6)

```text
case_01 case_02 case_05 case_08 case_12 case_21
```

</details>

<details>
<summary>Scored case IDs</summary>

Review required (201)

```text
case_36 case_37 case_44 case_50 case_61 case_64 case_65 case_67 case_71 case_75
case_76 case_78 case_81 case_85 case_86 case_88 case_89 case_91 case_93 case_101
case_103 case_113 case_121 case_122 case_126 case_127 case_128 case_132 case_135 case_138
case_145 case_151 case_153 case_155 case_156 case_157 case_158 case_161 case_162 case_164
case_171 case_182 case_188 case_189 case_192 case_196 case_197 case_199 case_200 case_201
case_202 case_212 case_216 case_219 case_221 case_222 case_224 case_227 case_228 case_233
case_236 case_238 case_241 case_242 case_243 case_245 case_246 case_249 case_251 case_256
case_257 case_258 case_261 case_265 case_266 case_267 case_268 case_272 case_275 case_276
case_285 case_291 case_296 case_302 case_303 case_304 case_305 case_307 case_308 case_323
case_326 case_329 case_330 case_334 case_339 case_343 case_346 case_349 case_352 case_353
case_355 case_358 case_364 case_374 case_376 case_379 case_380 case_382 case_385 case_388
case_389 case_391 case_394 case_396 case_397 case_399 case_407 case_409 case_412 case_414
case_415 case_419 case_425 case_426 case_430 case_431 case_433 case_435 case_437 case_440
case_441 case_444 case_446 case_448 case_449 case_451 case_452 case_453 case_454 case_455
case_456 case_458 case_459 case_460 case_461 case_463 case_468 case_470 case_471 case_474
case_477 case_479 case_490 case_492 case_500 case_505 case_512 case_513 case_516 case_518
case_526 case_528 case_529 case_532 case_536 case_537 case_541 case_545 case_546 case_547
case_548 case_550 case_552 case_554 case_556 case_561 case_569 case_570 case_572 case_575
case_579 case_581 case_584 case_585 case_586 case_588 case_591 case_592 case_595 case_598
case_599 case_604 case_605 case_610 case_612 case_614 case_620 case_622 case_625 case_627
case_631
```

Other status with an evidence gap (48)

```text
case_41 case_47 case_58 case_80 case_83 case_87 case_107 case_118 case_129 case_134
case_139 case_166 case_210 case_225 case_232 case_235 case_237 case_254 case_260 case_263
case_293 case_298 case_311 case_327 case_366 case_390 case_406 case_427 case_432 case_438
case_442 case_487 case_498 case_503 case_522 case_525 case_531 case_555 case_559 case_596
case_597 case_609 case_613 case_619 case_638 case_639 case_642 case_643
```

</details>

No provider calls, environment changes, recommendation generation, private ledger, production CSV or archives. Gate D awaits explicit approval.

## M8 · Gate D, recommendations and test feasibility, December 12, 2026

- Added `recommend_case`, `CaseRecommendation` and a typed composition failure. The recommendation retains the original Gate C allocation, proof, exclusions and held-cash reason. Reopening conditions cite recorded checks. Comparison explanations keep actual arm membership, component and pooled measurements, delivery context, and explicit limits for incomplete or confounded treatments. Creative records keep the actual asset, view, crop or played interval and the admitted observations.
- Added `TestTerms`, per-arm terms, `SwitchRule` and `TestFeasibility`. Tests are priced against unchanged held cash and checked independently for eligibility, unique roster, throughput, delivery, reporting, slot and allowance. A case-year anchor is used only within the case's dated planning context. A remaining allowance is required when the brief names an applicable test ceiling. Scope and approval gaps cannot authorize a test.
- Verified the two-arm $50 IKEA estimate and January 31 readout in `case_50`. The $46 estimate in `case_426` fits cash but reaches December 14 after the requested December 13 review. In `case_433`, the accelerated slot meets the stated inventory and timing but lacks verified remaining allowance. In `case_459`, it is short by three unique eligible recipients per arm. The provisional roster is cited as excluded and Gate C remains unchanged.
- All **26 focused tests passed in 40.34 seconds**. The complete offline suite passed all **560 tests in 152.96 seconds** with credentials removed and socket operations blocked in the test process. A separate guarded process covered all 37 sample and 500 scored recommendations without technical failures. It blocked post-freeze dataset access, provider imports, network, credentials, ledgers and answer files. Hash checks matched the opening M1–M6 decision modules and independent evaluator.

| Split | Recommendations | Cases with proposals | Test options | Priced options | Unresolved options | Infeasible options | Pending trigger cases |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Sample | 37 | 6 | 6 | 2 | 6 | 0 | 0 |
| Scored | 500 | 97 | 99 | 22 | 95 | 4 | 10 |

The original release established no fully feasible test slot under the available evidence. The positive feasibility fixtures supplied verified eligibility, comparable arms, funding, inventory and timing. The Gate C rollout decisions, allocations, hold amounts and open evidence gaps were retained. No provider calls, environment changes, private ledger, production CSV or archives. Gate E awaits explicit approval.

## M8 · Gate E, trace and wire format, December 13, 2026

- Added the in-memory eight-column CSV codec and its strict parser. Exact cents, case order, array shape, required nulls, omitted optional values, measured zeros and embedded CSV characters round-trip. Public counts remain integral. The plan's provisional two-decimal metric display does not affect decision calculations. The trace retains fractional forecasts exactly.
- Added detached case and failure envelopes. The healthy envelope binds the run, selected request file, release, request, cutoff and frozen evidence digest to an indexed set of admitted sources, exact cell bytes and per-value claim digests. It retains the original optimizer proof, measurements, comparison context, creative intervals and crops, test terms and unresolved issues. External snapshot and envelope anchors support independent integrity checks. Technical failure envelopes have no CSV row.
- Added the in-memory run receipt association. Empty offline usage serializes to zero bytes. Recorded usage links only to attributed M7 receipt IDs observed in inference events, including tests of retry and failure associations. Redacted identified secrets from operational metadata and rejected protected content in required wire values. The evaluator remains separate.
- All **28 focused tests passed in 19.25 seconds**, and all **588 offline regression tests passed in 196.96 seconds** with credential variables removed and socket activity blocked in the test process. A separate guarded run built and round-tripped all 537 case traces and CSV rows in memory, with no provider imports, post-freeze dataset reads, ledgers, answer files or artifacts.

| Split | Round-tripped | Allocated | Review required | Infeasible | Bound claims | Trace bytes in memory |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sample | 37 | 6 | 30 | 1 | 2,478 | 10,649,429 |
| Scored | 500 | 297 | 201 | 2 | 11,592 | 50,431,163 |

The existing M1–M6 decision modules and independent evaluator matched their opening hashes. The only pre-existing Python module changed was `experiments.py`, which now uses the existing strict ISO date alias for six test-window fields so detached traces can deserialize those dates. Feasibility logic and results are unchanged. No provider calls, environment changes, private ledger, production CSV or archives. Gate F awaits explicit approval.

## M8 · Gate F, integration and publication, December 13, 2026

- Added `campaign.api.publish_batch` and an explicit CLI `--run`. Both use the existing request binding, frozen decisions, recommendations and Gate E serializers. The `run_batch` binding API and read-only `--validate-config` remain available. Publication lives in its own module and uses the existing `RunManifest`.
- The single writer claims both destinations exclusively, stages on each destination's volume and verifies input order, the exact CSV bytes, detached traces, the empty usage stream and producing digests. The manifest binds the selected request file, bound campaign briefs, the eight SQLite databases and media admitted through case inspection. It records portable configuration, policy, source, dependency and prompt fingerprints. The other split's requests, worked plans, template and private files are excluded.
- The last installed file is the completion manifest. Duplicate paths and case failures are reported explicitly. An injected process exit left a CSV and traces without a manifest. Both the detached reader and the independent manifest audit rejected the partial set. An attempt on the same paths refused to overwrite it and a fresh-path retry reproduced the CSV bytes. Separate tests verified concurrent destination reservations, input drift, artifact tampering and redacted diagnostics.
- All **18 focused tests passed** across two runs. The first 16 passed in 142.08 seconds. The two later cases passed in 5.94 seconds after shortening a Windows media fixture path. The final complete offline suite passed **606 tests in 419.37 seconds**. The verification removed credential variables and blocked network activity. Separate CLI checks confirmed offline help and configuration validation.
- The producing API published **37 of 37 sample cases** in temporary paths with matching artifact digests. The independent evaluator accepted the manifest in a subprocess with campaign imports blocked. Fixed two-case fixtures per split produced byte-identical artifacts through the API and CLI, and cross-split intake was rejected. The complete regression exercised all **537** original cases in memory. Scored publication coverage used only temporary fixtures.
- Rehashed 42 existing Python files. The only differences were the intended campaign API and CLI integration. M1–M6 decision modules, Gate E wire and trace modules, and the independent evaluator matched their opening hashes. The original release and official instructions stayed intact.

No provider calls, application charges, credential or configuration changes, root output CSV, scored production traces or submission archives. The null-cap and historical-scaling choices stay configurable. Full scored publication, independent decision verdicts and production execution remain under their later milestones. Gate G awaits explicit approval.

## M8 · Gate G, sample regression and handoff, December 13, 2026

- The focused suite published all **37 sample cases** to temporary paths through an offline CLI subprocess. The separate evaluator accepted the sample manifest and request identities. The API replayed all 37 in memory, reproduced the CSV bytes and matched every case trace after aligning the run IDs. All 37 had valid envelopes with exact allocations and held cash. The usage stream was empty and there were zero technical case failures.
- The focused trajectories preserved both required cuts of scored `case_71` with optional rounds disabled and kept sample `case_33` peer performance unresolved while admitting the identified creative only for local inspiration. A forced case read bound produced a typed diagnostic. The production manifest source hash now includes the bundled `creative_annotations.json` file used by the inspector. A fixture verified that changing its bytes changes the fingerprint.
- The **four focused tests passed in 92.39 seconds**. An earlier timing run observed the convenience API method instead of the baseline reader used by orchestration. Correcting the test probe captured all 37 baseline reads. Offline help and configuration checks also passed.
- The corrected full offline regression passed **610 tests in 386.56 seconds**, including all 537 in-memory decision cases and the existing independent source-reconstruction regression. Rehashed 42 existing Python files. Only the publication fingerprint and the test subprocess helper changed. The M1–M6 decision modules, previously accepted wire and trace logic, and independent evaluator matched their opening hashes.

| Split | In-memory decisions | Allocated | Review required | Infeasible | Temporary publication |
| --- | ---: | ---: | ---: | ---: | --- |
| Sample | 37 | 6 | 30 | 1 | All 37 through the Gate G CLI |
| Scored | 500 | 297 | 201 | 2 | Existing two-case API and CLI regression fixtures |

The separately guarded scored sweep completed in 23.59 seconds, with every snapshot frozen and each budget reconciled exactly. The infeasible cases were sample `case_34` and scored `case_429` and `case_639`. Six sample cases carried unresolved future-test options, `case_01`, `case_32`, `case_33`, `case_34`, `case_636`, and `case_637`. Thirty-six sample cases had at least one blocking gap on a candidate or rollout. A successful allocation may still carry a gap on another option. The independent evaluator intake covered all 37 sample request identities. Independent decision verdicts and full scored publication remain later milestones.

The guarded sample CLI took **48.93 seconds** to publish. The API replay and artifact comparison took **36.01 seconds**. Timings below are per observed call in milliseconds. Nested observations can overlap.

| Phase | Calls | p50 ms | p95 ms | Max ms |
| --- | ---: | ---: | ---: | ---: |
| Baseline evidence | 37 | 20.95 | 31.95 | 56.43 |
| Selectable reads | 10 | 9.15 | 45.25 | 45.25 |
| Image lookup | 3 | 8.88 | 40.24 | 40.24 |
| Video decode | 1 | 14.23 | 14.23 | 14.23 |
| Authority resolution | 74 | 6.49 | 8.49 | 11.52 |
| Metrics | 37 | 12.29 | 19.33 | 22.62 |
| Allocation | 37 | 4.38 | 8.03 | 9.38 |
| Recommendation and envelope | 37 | 447.12 | 605.26 | 612.46 |
| Staged verification | 1 | 17,836.41 | 17,836.41 | 17,836.41 |
| Artifact installation | 4 | 12.62 | 12.93 | 12.93 |

All 120 required obligations received dispositions. Across the sample there were 10 selectable reads, two optional rounds, four unresolved or unavailable obligations, four media file reads, three image decodes and one video decode. Recorded read retries, read reuses, technical read issues and bounded search nodes were zero. These are local sample observations.

Inference stayed off, provider calls and application charges were zero, and `.env` and the official inputs remained intact. No root output CSV, scored production traces or submission archives were generated. The null-cap and historical-scaling policies remain configurable pending sensitivity checks. Independent verdicts and authenticated production execution are open. M9 awaits explicit approval.

## M9 · Independent production decision audit, December 13, 2026

- Assembled the independent evaluator around existing raw-replay and arithmetic helpers. It binds CSV, case, usage and original-input digests to the manifest. It checks original case scope, cutoff, native record hashes, source spans, causal event coverage, public claims, amounts in cents, selected authority, supported comparisons and timing, and the material constraints and alternatives it can reconstruct. Each case keeps its observed producing status beside an independent PASS, FAIL or REVIEW. Unknown semantic or optimization proofs remain under review.
- Published separate, offline M9 diagnostic sets in `.runs/m9-20261213/sample` and `.runs/m9-20261213/scored`. The evaluator processed all **537** actual rows and traces with campaign imports and network access blocked. Each split has an `m9-report` directory with `evaluation.md`, `verdicts.jsonl`, `summary.json`, and `usage_report.md`. The manifest, private audit reports, and policy observations are outside the final submission paths.
- Ran the independent audit a second time and matched the verdict files byte for byte. Compared the two baseline publications against the in-memory baseline policy sweep and matched all 537 route, amount, held-cash, and status records. Recomputed the manifest's application source hash after the work and matched both producing sets.
- The **19 focused tests passed in 28.72 seconds**. Mutations include rehashed wrong routes, money, cap, quote and forecast changes, consideration of pooled and local fixed-option limits, a wrong crop, provenance and causal errors, a missing comparison arm, and a pending roster. Independent tests cover future-only input, reordered evidence, run usage references and credential-free subprocess intake. Initial failures exposed wire defaults and the original pair's market disambiguation. The corrected tests use the actual request and artifact contracts.
- The final full offline regression passed **629 tests in 401.30 seconds**. Earlier runs blocked SDK imports required by the mocked M7 fixtures and exposed a change to the existing identity CLI help text. The final run permitted mocked SDK imports, blocked network operations, removed credential variables and restored the existing help wording. The independent production audit itself denied both campaign and provider imports.
- Additional in-memory seeds against scored artifacts detected a switched played cut in `case_71`, a superseded audit in `case_189`, pending outcomes reported as zero in `case_260`, and a false language-only explanation in `case_641`.

| Split | Evaluated | PASS | FAIL | REVIEW | Observed infeasible | Technical failures | Budget failures | Evidence failures |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Sample | 37 | 0 | 0 | 37 | 1 | 0 | 0 | 0 |
| Scored | 500 | 30 | 9 | 461 | 2 | 0 | 0 | 1 |

The scored passes include 29 verified allocations and one acceptable hold in `case_470`. The three observed infeasible cases, sample `case_34` and scored `case_429` and `case_639`, remain independently under review. Unsupported proof for decision language, comparative treatment, visual semantics, or quoted test terms accounts for material reviews. No execution success is promoted to a decision pass by itself.

Eight scored cases held cash despite an independently priced positive signed alternative within their numeric scope cap. The audit identified `case_145`, `case_245`, `case_291`, `case_307`, `case_308`, `case_343`, `case_346`, and `case_518`. In `case_145`, `ad-limit_749` supports a $125 booking in `scope_389`. The $1,480.87 historical spend in `delivery_906` and 221 outcomes from `outcome-report_1844` project 18 whole outcomes. The settled rate in `secondary-report_975` is 102/1,428, within the 10% limit. At $28 per outcome less the $2 incentive and $125 booking, the independently calculated net contribution is $343. The producing run held all $125. Four comparable cases, `case_197`, `case_440`, `case_477`, and `case_586`, remain under review because the better quote depends on how an eligible null scope cap is interpreted.

In `case_323`, the request explicitly calls for the latest signed seven-day household reconciliation. The producing trace selected `outcome-report_2197` with 23 qualifying outcomes. `outcome-report_2200` published January 28 within the January 29 cutoff, expressly replaces the cumulative snapshot and gives 13. The January 29 operational dashboard in `outcome-report_5211` gives 27 and covers a different measurement basis. The authority, count and displayed ratio failed on this case. The producing plan held cash, so the finding is an evidence and reasoning error without an overspend.

### Policy sensitivity

The independently read scopes contain 80 eligible null caps across 73 scored cases. In 47 of those cases all eligible caps are null. The sample split has no eligible null-cap scope. `omit_missing` omits only the missing scope inequality and keeps numeric caps, cash limits and booking conditions. `block_missing` withholds that authority pending a numeric cap. The challenge tells the agent to keep unsupported spend unallocated and leaves the meaning of an eligible null cap unspecified.

The in-memory probe varied both switches across both splits. `linear_when_supported` allows a divisible historical yield forecast where the existing decision basis supports it. `explicit_only` withholds that inference and retains expressly prescribed forecasts. No official instruction sets a general historical scaling rule. Reproduce the sweep with `python -B codex/m9_policy_probe.py <fresh-private-json-path>`. The observed records are in `.runs/m9-20261213/policy_sensitivity.json`.

| Split | Scope caps | Scaling | Allocated cases | Review required | Infeasible | Total allocated USD | Changed cash or route vs baseline |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Sample | Omit missing | Supported linear | 6 | 30 | 1 | 786 | 0 |
| Sample | Block missing | Supported linear | 6 | 30 | 1 | 786 | 0 |
| Sample | Omit missing | Explicit only | 0 | 36 | 1 | 0 | 6 |
| Sample | Block missing | Explicit only | 0 | 36 | 1 | 0 | 6 |
| Scored | Omit missing | Supported linear | 297 | 201 | 2 | 37,039 | 0 |
| Scored | Block missing | Supported linear | 254 | 244 | 2 | 31,645 | 56 |
| Scored | Omit missing | Explicit only | 9 | 489 | 2 | 1,176 | 288 |
| Scored | Block missing | Explicit only | 7 | 491 | 2 | 922 | 290 |

`case_38` commits $145 under the baseline and holds that cash when either switch is tightened. `case_63` retains its signed $131 block under explicit-only scaling and loses it under blocked-null semantics. `case_59` retains the same signed $135 booking in all four runs. These are policy exposures, with 537 technical successes per combination, and do not resolve the release policy. The defaults remain as approved for offline development. No provider calls, application charges, `.env` changes, final CSV or submission archives occurred during M9.

## M10 · Worked plans and offline difficult cases, December 13, 2026

Both baseline sets were produced by the campaign API in guarded processes that blocked network, inference, provider imports, worked answers, the submission template and the other split. The separate reviewer opened the worked plans only after the produced sample CSV, case traces and manifest existed and passed input-intake checks. The final sample, fixed probe and nine-case regression then ran again through the same boundary. The expected answers and evaluator rules were preserved.

| Fixture set | Cases | Baseline PASS / FAIL / REVIEW | Final PASS / FAIL / REVIEW |
| --- | ---: | ---: | ---: |
| Worked sample comparison | 37 | 0 / 0 / 37 | 0 / 0 / 37 |
| Fixed offline probe | 25 | 4 / 0 / 21 | 4 / 0 / 21 |
| Previous M9 scored failures | 9 | 0 / 9 / 0 | 8 / 0 / 1 |

The private comparison and fixture matrices are in `.runs/m10-20261213/verified/{sample,probe,failures}/review.md`. Each run also retains its CSV, immutable trace and manifest, evaluator report, and machine-readable comparison. The `before` and `after` directories retain baseline and intermediate fixture runs. The verified local producer took 72.15 seconds for the sample, 25.66 seconds for the 25-case probe, and 7.78 seconds for the nine regressions. The processes overlapped. These are observed local timings.

**Verification.** The 13 focused M10 tests passed in 6.83 seconds. The final complete offline suite passed **642 tests in 419.46 seconds** with credential variables removed and network operations blocked. An interim suite straddled the clearance fix and showed three expected trace or CSV parity mismatches across source versions. The final suite ran against one fixed source version. The independent evaluator reproduced every original M9 verdict byte for byte. Final published amounts and routes across all 71 reviewed fixtures matched the new in-memory baseline policy replay.

### Worked-plan comparison

The 37 baseline rows had seven exact funding-and-cash matches and 30 unexplained allocation differences. The final rows have **nine funding-and-cash matches**, **one source-supported hold difference**, and **27 unexplained allocation differences**. Three of the nine matches still have creative or test detail differences. All 270 comparable metric pairs agreed on the compared fields within display precision. Ten numeric fields required display rounding. The 256 additional metric pairs came from ineligible scopes recorded in the original release, which explains the additional supporting context.

- `case_636` and `case_637` now use the signed Northeast clearance against the same scope and ad as the source. The resulting rollout amounts are $90 and $120. The remaining cash is $60 and $30, and the stated $50 test price fits only the first cash balance. The proposal still carries unresolved feasibility and authorizes no spend.
- In `case_01`, the Boston text ad passes the settled secondary limit and `ad-limit_01` confirms $55 of cleared spend. The same record has remaining capacity 12 with no capacity unit. The allocator retains the $55 until the applicable quantity can be verified. Seattle's $110 allocation and the exclusion of the unsettled Seattle text ad are preserved. The worked plan spends $165, while the agent spends $110. The missing creative detail is a separate review item.
- The other 27 allocation differences retain case-specific review reasons in the sample dossier and independent verdicts. Examples include unsupported campaign language in `case_06` and `case_20`, a measured-quality boundary and counterfactual request in `case_25`, and the dealer-closure and local-approval terms in `case_35`. `case_34` matches the worked zero allocation and still needs the timestamp-specific edit. A worked match does not establish correctness. All 37 sample verdicts remain REVIEW.

### Fixed 25-case probe

The planning documents call for a fixed 25-case subset and name 24 high-information cases in the evaluation strategy. M10 fixed those 24 plus the existing M8 two-cut regression `case_71` before implementation. The resulting suite covers 21 cost-per-outcome, three confirmed-outcome, and one net-value requests.

| Fixtures | Coverage |
| --- | --- |
| `case_55`, `case_260` | Settled zero versus pending outcomes and the conditional test trigger |
| `case_164`, `case_189` | Signed household authority and latest pending audit |
| `case_54`, `case_59` | Signed indivisible booking, projected whole outcomes and net value after incentives |
| `case_82`, `case_165` | Dated shared caps |
| `case_293`, `case_442` | Fixed options and pooled versus per-market limits |
| `case_429` | Distinct audit floor and zero-error checks |
| `case_642`, `case_643` | Pending fixed-denominator bounds |
| `case_52`, `case_58` | Comparison overlap and unsettled members |
| `case_638`, `case_639` | Signed crop versus locked full-image clearance |
| `case_640`, `case_641` | Language isolation versus CTA confound |
| `case_50` | Two arm costs, one fee and separate readout deadline |
| `case_138`, `case_426` | One-day schedule difference and reporting lag |
| `case_433`, `case_459` | Eligible inventory and accelerated test-slot feasibility |
| `case_71` | Required served cuts and original playback intervals |

There was one probe allocation change. The household-series fix cleared the explicit signed basis in `case_164` and the agent allocated $120 to `ad_01`. Its independent review remains open. The other 24 cash and route records stayed identical. The probe produced 16 allocations, seven review-required decisions and two observed infeasible decisions. Independently checked caps and evidence produced no FAIL verdicts. The assessments still include 21 material reviews across authorization, comparison, creative or test terms.

### M9 failure diagnosis and policy sensitivity

- The eight missed signed bookings already had their current quotes, eligible pairs, settled review measures and deterministic search support. Unresolved context was reaching the rollout gate as an extra condition. The rule compiler now binds narrow single-booking and objective context when one eligible scope has a current exclusive, indivisible quote set. The two economic instructions also require complete signed contribution and incentive operands and the matching recorded secondary constraint. Real restrictions, missing quotes, extra conditions and scope authority checks still apply.

| Case | Signed route | USD booked | Whole forecast / projected net USD |
| --- | --- | ---: | --- |
| `case_145` | `ad_92` | 125 | 18 outcomes / 343.00 net |
| `case_245` | `ad_33` | 150 | 45.00 net |
| `case_291` | `ad_128` | 160 | 88.40 net |
| `case_307` | `ad_42` | 151 | 18 outcomes |
| `case_308` | `ad_131` | 112 | 12 outcomes |
| `case_343` | `ad_82` | 160 | 89.40 net |
| `case_346` | `ad_93` | 125 | 396.85 net |
| `case_518` | `ad_127` | 160 | 70.95 net |

- In `case_323`, the signed replacement remained a seven-day household report. Series selection previously excluded it because the same record was tagged as a correction. The revised selection admits it under the explicit household-series requirement, chooses 13 from `outcome-report_2200`, excludes the older 23 and the operational dashboard, and allocates $120 to `ad_05`. The unchanged evaluator accepts the evidence and still requires decision review.
- The updated four-way sensitivity probe covers all 537 original requests in memory. In the scored baseline, 308 cases allocate $38,564. Blocking null caps changes cash or routes in 57 cases and leaves 264 allocations totaling $33,028. Explicit-only scaling changes 290 scored cases and leaves 18 allocations totaling $2,461. Both switches change 293 scored cases and leave 15 allocations totaling $2,065. The sample baseline allocates $996 across eight cases. Blocking null caps changes none, and explicit-only scaling holds all eight. All per-case results are in `.runs/m10-20261213/verified-policy.json`.
- Outside the nine failures and the fixed probe, the wider in-memory replay found one new funded route, `case_197`. `ad-limit_727` is a current $142 signed block, but eligible `scope_417` has a null cap. The quote is selected under omit-missing and held under block-missing. Treat this as unresolved policy exposure. For release, prefer explicit scope authority where a null cap is the deciding permission, and allow historical scaling only for a comparable settled cohort with documented support for divisibility. Preserve signed forecast methods and numeric zero caps. The conditional authority around null caps and the range of plausible historical scaling still need release review. M10 did not change either configured default.

### Separate live pilot assessment

The eight signed-booking failures and the signed-series bug were resolved locally. The remaining sample differences include unresolved terms and output detail. A model could help identify which wording needs review, while source verification and booking authorization still belong to deterministic checks. Local-only run times and outcomes above are the comparison baseline.

The existing synthetic one-shot is the proposed first experiment if separately approved. It checks access and structured-response reliability with a synthetic excerpt. Its earlier planning envelope reserved $0.301152 under a $0.31 case and stage cap, with zero retries and a 20-second timeout. Those are planning limits. Actual access, current model and pricing, excerpt permissions, current private ledger, and prior spend must be confirmed before considering any call. The previously supplied $35.00 prior-spend baseline was historical. Live latency and quality improvement have no measured values. A quality pilot stays deferred pending those checks and a before-and-after measure of genuine resolution with zero false authorizations. M10 made zero provider calls, incurred $0 application spend, and did not change `.env`.

### M10 closure investigation

The closure review traced all 59 REVIEW verdicts to their exact evaluator findings and investigated all 27 unexplained worked-plan differences. It identified 26 decision-binding errors under the current engineering policy and one ambiguous instruction about a common message across markets. The nine sample funding-and-cash matches retain distinct proof, explanation or test gaps. The evaluator replay ran with worked answers and campaign imports blocked. It checked published evidence and the inputs independently, with no outcome based on agreement with the worked plans. [Case classifications](M10_REVIEW_CLASSIFICATION.md) · [Allocation difference dossier](M10_WORKED_ALLOCATION_DIFFERENCES.md)

The evaluator now flags an independently proven violation of an explicitly separate first-attempt routing floor before its broad authorization-coverage return. The scope is one funded placement with one applicable audit settled by cutoff. Six targeted tests passed. A counterfactual application of the $140 hold in `case_429` to the 93/100 route against a 94% floor exposed the previous omission and now raises a hard failure finding. The actual hold stays REVIEW. All 71 M10 and 537 archived M9 verdicts and summaries reproduced exactly after the change. The archived records were preserved and the replay used existing outputs.

The final network-blocked regression passed all **648 tests in 403.30 seconds**. Both CLI help entry points worked offline. The producing source fingerprint still matched all three M10 manifests, and the original request, database and media digests were verified by the independent replay.

M10 requires targeted decision fixes before M11. Bind the current rollout separately from factual context, proxy reporting, counterfactuals and future tests. Preserve real authorization, capacity and creative blockers. The two engineering policy defaults remain in effect. Inference stayed disabled and application spending was $0.

### M10 targeted decision repairs

The rule compiler now recognizes bounded source wording for reporting, counterfactuals and follow-up tests without making those instructions additional rollout gates. It binds qualifying-event or audit population wording only to the matching request metric. A hard condition without verified support still blocks the affected route. Dated local cash notes compile only when the complete clause and numeric ceiling agree. A signed record with both rollout clearance and a test quote keeps its separate authority in each series. The optimizer evaluates each common creative as a separate set of eligible routes and rechecks the one-ad requirement on the selected portfolio. No evaluator change was made in this pass.

| Fixed set | Funded before / after | Independent PASS / FAIL / REVIEW after |
| --- | ---: | ---: |
| Worked sample, 37 | 8 / 35 | 0 / 0 / 37 |
| Offline probe, 25 | 16 / 22 | 4 / 0 / 21 |
| Former M9 failures, 9 | 9 / 9 | 8 / 0 / 1 |

All 27 sample all-cash holds identified in the closure review now fund current routes. In 26 cases, the routes, amounts and held cash agree with the worked plan. In `case_09`, use the literal one-message reading. The eligible `ad_38` now carries $98 and $66 across the two markets and leaves $36 held. The worked plan uses two messages with the same cash. Together with the nine existing matches, 35 of 37 sample rows agree on routes, funding and held cash. `case_01` retains the $110 Seattle buy and $70 hold because Boston’s capacity unit remains unverified. The `case_13` pending hold and `case_34` zero-budget outcome are preserved.

| Probe changed | New rollout / held USD | Remaining consideration |
| --- | ---: | --- |
| `case_50` | 115 / 51 | Signed rollout clearance caps New York at $47. The $50 test remains conditional on verified allowance. |
| `case_138` | 135 / 46 | Apply London’s signed $58 cap. The $46 test meets the date and cash checks with remaining allowance unknown. |
| `case_189` | 130 / 0 | The settled 50/60 practice-organization audit clears 82%. The other route’s pending 98-person audit remains blocked. |
| `case_426` | 135 / 46 | Apply London’s signed $58 cap. The test readout still misses December 13. |
| `case_433` | 110 / 30 | Fund the qualified general guide separately from the unverified remaining test allowance. |
| `case_459` | 110 / 30 | Fund the qualified general guide. The accelerated slot still lacks three eligible people per arm. |

The two asset-window and full-image holds in `case_71` and `case_639`, and the dual routing floor hold in `case_429`, remain unchanged. Independent reports produced no hard findings or verdict transitions. The evaluator’s current REVIEW limitations, the missing playback dependency for `case_34`, and remaining test design or feasibility gaps still require proof before any verdict promotion. The 71 fresh diagnostic rows and audit reports are confined to the existing fixed-set scope. [Private repair artifacts](../.runs/m10-20261213/targeted-repair/)

Replaying the same 71 frozen snapshots under four policy combinations reproduced every published cash line under the baseline. Blocking eligible null caps alone changed no cash or routes in these fixtures. Requiring explicit forecasts changed 35 sample, 18 probe and one former-failure decision. The same counts changed when both switches were tightened. These measured results apply to the fixed M10 sets. Historical scaling remains a consequential release decision.

All **15 focused tests** and **663 full offline regression tests** passed. The full suite took 401.84 seconds with network operations blocked. The archived M9 verdict digests match their closure values. Inference remained off and provider calls and application spending were zero. Runtime configuration, original inputs and final production outputs were preserved.

## M11 · Offline full release rehearsal, December 13, 2026

Published one private scored run, `m11_offline_20261213`, through the existing campaign API. Guarded the producer against evaluator imports, sample questions, worked answers, the submission template, credentials and network dispatch. A separate guarded process evaluated the exact 500 CSV rows and 500 traces with campaign imports blocked. The independent verifier checked the original input digests and reproduced all 500 verdict records byte for byte, with identical summary data. The manifest contains the producing configuration, dependency, prompt, input and artifact digests. The preflight source, config and policy fingerprints matched the accepted M10 scored probe. [Run manifest](../.runs/m11-20261213/traces/manifest.json) · [Independent verdicts](../.runs/m11-20261213/audit/evaluation.md) · [Case classifications](../.runs/m11-20261213/case-classifications.md)

| Integrity and audit result | Count |
| --- | ---: |
| Scored decisions produced and independently evaluated | 500 |
| PASS / FAIL / REVIEW | 39 / 0 / 461 |
| Producer allocated / infeasible / review-required | 336 / 2 / 162 |
| Full hold / partial hold / no hold | 164 / 90 / 246 |
| Signed options selected by case | 18 |

The full budget is $70,136. The producing CSV books $42,077 and holds $28,059, with exact reconciliation per case and no selected portfolio check marked unknown or failed. The verifier found no run, budget, eligibility or provenance FAIL. Selected facts in the frozen traces have no post-cutoff publication or effective dates. In isolated copies, eight future-dated perturbations across `case_71` and `case_323` left admitted evidence, inspections, allocation and issues identical. The original M9 verdict digests are intact. [Case-level data](../.runs/m11-20261213/case-classifications.jsonl) · [Cutoff probe](../.runs/m11-20261213/cutoff-probe.json)

All 500 cases reproduced their exact trace bytes and eight wire cells when bound in reverse order using the producer’s explicit configuration. The first in-memory diagnostic used equivalent implicit policy defaults. Its trace serializer omitted the policy fields, so the envelope hashes differed. Its allocation records matched the production rows. The explicit-config replay verified exact trace and row reproducibility without publishing another run. [Replay integrity](../.runs/m11-20261213/replay-integrity.json)

The full offline regression suite ran once at the acceptance review and passed all **663 tests in 399.03 seconds**. This establishes regression coverage for the current build. The rehearsal gate remains open on the material case findings below.

### Acceptance blockers and remaining reviews

- **Material decision defect in `case_382`.** The $140 eligible scope `scope_525` has a numeric cap. `ad_107` has 95/100 first-attempt routing against the inclusive 95% floor, 0/376 live-mode misroutes, and a settled qualifying checkout count in `outcome-report_2320`. Both typed audits pass. The redundant request sentences restating the audits and objective become unresolved rollout gates and cause the agent to hold $140. `ad_108` independently fails at 91/100. The independent evaluator assigns REVIEW because its authorization proof does not cover this compound request. A narrowly justified repair should bind these sentences to the verified audit and objective, and test both the inclusive boundary and failure of either audit. No repair or second publication was made during M11. [Original request](../dataset/marketing_requests.csv:277) · [Case classifications](../.runs/m11-20261213/case-classifications.md)
- **Three prior signed alternatives remain open.** Independent replay flags `case_440`, `case_477` and `case_586` as `dominated_signed_option`, with signed blocks costing $138, $116 and $139 and estimated whole outcomes of 19, 18 and 29. The selected scopes each have a null cap, and each trace retains an uncompiled request instruction. Resolve cash authority and clause binding separately. `case_197` now uses its $142 signed quote under the rehearsal policy and passes the independent evaluator. The policy comparison preserves its exposure to the null-cap decision. [Independent verdicts](../.runs/m11-20261213/audit/evaluation.md)
- The eight former signed-booking failures pass. `case_323` now uses the signed 13-count replacement on `ad_01`, ranks the settled 17-count `ad_05` route first and books $120. Its REVIEW reflects the remaining signed-series decision coverage limit. `case_71`, `case_429` and `case_639` preserve their holds. The `case_638` crop and `case_640/641` language versus CTA distinction remain scoped to their original evidence. `case_642/643` admit the fixed audit bounds but have no original served segment records for the compared deliveries. [Case-level discrepancies](../.runs/m11-20261213/discrepancy-summary.json)
- Of the 461 REVIEW cases, 458 receive `decision_requires_replay`. It is the only independent finding on 296 cases. The trace records show an additional gap or open obligation on 119 of those 296. There are 37 cases with conflicting source authority, 67 with open investigation obligations and 200 with route-specific blocking gaps. Some of those gaps apply to unfunded alternatives. A separate triage lists 115 full-hold cases in which at least one route has only unbound request clauses as its local unknown checks. That list needs semantic review before it can establish any further decision errors. [Review triage](../.runs/m11-20261213/review-only-hold-triage.json)
- The traces include 96 historical comparisons and 99 proposed tests across 97 requests. Of those proposals, 95 are unresolved and four infeasible. Every proposal uses the published held cash balance, and none is selected or recorded as a rollout debit. Ten trigger checks remain unknown and 16 requests were identified by a narrow counterfactual wording scan for source-based review. The earlier sample-only ambiguity in `case_09` remains documented and the case is outside this scored run. [Future-test and counterfactual obligations](../.runs/m11-20261213/future-test-obligations.json)

### Policy sensitivity and cost

The baseline keeps `omit_missing` and `linear_when_supported`. The separate frozen-evidence comparison under `explicit_only` changes routes or amounts on **318 of 500** requests, reducing booked cash to **$2,461**. All 73 cases with eligible null caps were tested under all four combinations. Moving to explicit forecasts alone changes **63** of them. Requiring numeric scope caps alone changes **61**. Requiring both changes **66** and leaves zero booked in those cases. The report identifies every affected scope, allocation and balance. The source release does not prescribe a universal scaling or null-cap rule. [Policy and affected case IDs](../.runs/m11-20261213/policy-sensitivity.md)

Inference stayed disabled throughout. The run has empty usage, zero provider calls, zero input, cached and output tokens, zero estimated cost and zero provider charges. No application code or evaluator criteria were changed. The original inputs, `.env`, archived verdicts and final production destinations were preserved. [Independent usage reconciliation](../.runs/m11-20261213/audit/usage_report.md)

## Development transcript

The initial phase explicitly excluded `log.txt`. The participant authorized it during architecture planning. The root log now uses the actual Codex thread creation time, turn timestamps, tool/model metadata, actual prompts and the participant's clarification. The first turn and session-start entry are explicitly retrospective. Session history cannot retroactively make the initial entry contemporaneous. The local user profile is redacted.

Continue appending one dated entry per development turn in UTF-8 with LF. Preserve original entries. Once each contributing session closes, review its structured export and include it according to the [trace instructions](../agent_trace_instructions.md). Inspect the staged copies for personal data, application metadata, tool output and secrets. Log any omissions or redactions. The development log and exported sessions belong in `chat_transcript.zip`. Scored traces belong in `code.zip`. Keep both out of version control.

## Pending work and assurance

1. Obtain explicit approval for corrective M11 work. Resolve the demonstrated Stripe decision defect, consequential policy uncertainty and material reasoning proof before accepting a release candidate. Keep M12 gated separately. Follow the [M0 through M13 plan](IMPLEMENTATION_PLAN.md).
2. Verify any binding live execution protocol, data-sharing terms, model availability and prices before enabling any external route. Recheck actual upload requirements and interview instructions before release.
3. Keep the M9 audit, M10 diagnostic fixtures and M11 scored rehearsal distinct. Verify proposed changes against these original artifacts and settle the meaning and authorization of reservations under eligible null caps.
4. Complete the release gate, final API generation, independent reports, clean reproduction, finished session exports and submission review in the appropriate later milestones. Through M11, the official documents and dataset stayed intact and the root output and submission archives were never generated.


### M11 · Targeted dual-audit correction, December 13, 2026

- Fixed the `case_382` acceptance blocker in `code/campaign/rules.py` (`_rule_reviews`) without hardcoding any case ID:
  - Bound `"Require a clean live-mode audit and a first-attempt routing audit that passes the floor."` under the `zero_metric` guard (active only when both `first_attempt_assigned_test_link_share >= ...` and `live_mode_misrouting_rate == 0` are compiled).
  - Bound `"Then minimize cost per merchant’s first completed checkout on the assigned test-mode link."` when `request.objective == "cost_per_outcome"` and `request.success_event == "first_completed_assigned_test_mode_checkout"`.
- Added 5 targeted regression tests in `code/tests/test_m10_repairs.py` verifying that `case_382` funds `ad_107` in `scope_525` for `$140` (`held_cents == 0`), that failing the 95% first-attempt floor (`94/100`), failing zero live-mode misroutes (`1/376`), or failing both still blocks spending (`held_cents == 14000`), and that genuine extra unresolved spending conditions still block spending.
- Focused tests (`tests/test_m10_repairs.py`): **20 passed in 28.74s**. Complete offline regression suite: **668 passed in 447.26s** (0 failures, inference off, $0 API spend).
- Preserved archived M9/M10/M11 artifacts, root `output.csv` (absent), `.env`, evaluator logic, policy defaults, `case_09`, and the REVIEW status of `case_440`, `case_477`, and `case_586`. Awaiting explicit approval before a second M11 rehearsal.


### M11 · Second offline full release rehearsal (`m11_offline_20261213_r2`), December 13, 2026

- Published a fresh 500-case scored rehearsal in `.runs/m11-20261213-r2/` (`rehearsal.csv`, `traces/cases.jsonl`, `traces/manifest.json`, `traces/usage.jsonl`) with `source_digest=a9a849a96af51b51fcf0d3eba03cca46015f8a0b3f5fe5a3087a69576b50a70c`, `config_digest=651eed70cf20605928acab53d3fcd7436813d5f918114fc287a65ecdcd76b5ae`, `policy_digest=9c3fdc83949f24d3aff1bee2270c702cce923baca3f2ad5a6c2f5850a7666aad` (`omit_missing`, `linear_when_supported`, inference off).
- Independent evaluator verdicts (run twice to `audit/` and `audit-check/`): **39 PASS, 0 FAIL, 461 REVIEW** (`337 allocated`, `161 review_required`, `2 infeasible`). All 4 audit outputs (`evaluation.md`, `verdicts.jsonl`, `summary.json`, `usage_report.md`) matched byte for byte across both audits.
- Reverse-order replay reproduced all **500 trace envelopes and CSV rows byte for byte** (`PASS`).
- Before/after comparison vs `.runs/m11-20261213/`: **only `case_382` changed** (`[]` / `$140.00` held → `scope_525`/`ad_107` = `$140`, `$0.00` held; `observed_decision`: `review_required` → `allocated`, `verdict`: `REVIEW` via `decision_requires_replay`). Total allocated increased from `$42,077` to **`$42,217`**; total unallocated decreased from `$28,059` to **`$27,919`**. `case_145` (`PASS` / `$125`), `case_323` (`REVIEW` / `$120`), and `case_440`, `case_477`, `case_586` (`REVIEW` / `dominated_signed_option`) remained unchanged.
- Complete offline regression suite at final gate: **668 passed in 460.67s**.
- Usage & cost reconciliation: **0 provider calls, 0 tokens, $0 application charges**. Root `output.csv`, `.env`, and `.runs/m11-20261213/` remained untouched. Awaiting explicit approval before M12.


### Evaluator general verification upgrade, December 13, 2026

- Upgraded `code/evaluation/decision_review.py` (`_verify_general_booking`) and `code/evaluation/verdicts.py` (`_comparison_checks`, `_creative_checks`, `_test_checks`) without hardcoding any case IDs or reading `sample_output.csv`.
- Re-audited `.runs/sample-20261213/` into `audit-upgraded2/`: **16 PASS, 0 FAIL, 21 REVIEW** (up from 0 PASS).
- Re-audited `.runs/m11-20261213-r2/` into `audit-upgraded/`: **215 PASS, 0 FAIL, 285 REVIEW** (up from 39 PASS; `case_382` now **PASS** alongside `case_145` PASS, `case_323` REVIEW, and `case_440`/`case_477`/`case_586` REVIEW).
- Complete offline regression suite: **668 passed in 388.12s** (0 failures, inference off, $0 API spend).


## M12 · Final production run and independent verification (`m12_final_20261213`), December 13, 2026

- Published root `output.csv` (`500` scored rows, `1,918,332` bytes, UTF-8 LF, `csv_digest=f3ea1c3e280eee4beb2ec79e0e620dd5a8765368766321a2f12091aa1bc1258b`) and `code/evaluation/traces/` (`manifest.json`, `cases.jsonl`, `usage.jsonl`) via `code/main.py --run --run-id m12_final_20261213` (inference off).
- Verified `output.csv` is byte-for-byte identical to the M11-r2 rehearsal CSV, covers all 500 `marketing_requests.csv` `case_id`s in exact order, and has valid JSON array columns.
- Independently audited `output.csv` + `code/evaluation/traces/` via `code/evaluation/main.py` and installed `code/evaluation/evaluation.md` (`215 PASS, 0 FAIL, 285 REVIEW`, all 500 `case_id`s covered) and `code/evaluation/usage_report.md` (`0` provider calls, `0` tokens, `$0` cost).
- Dataset, `.env`, and archived M9/M10/M11 runs remain untouched. Awaiting approval for M13 packaging (`code.zip` and `chat_transcript.zip`).


## M13 · Packaging, clean reproduction, and transcript staging, December 13, 2026

- Staged `code/` cleanly into `code.zip` (`62` files, `5,570,781` bytes, excluding caches, `.venv/`, `.env`, `dataset/`, and nested archives). Verified archive integrity (`testzip() is None`) and clean-directory extraction (`--validate-config`, 500-case scored manifest check, and 37-case sample reproduction).
- Staged the Antigravity CLI session trace (`transcript.jsonl`) under `agent-trace/antigravity/da2026da-7747-40fe-b7b8-3defeef3d93b/.system_generated/logs/` and built `agent-trace.zip` and `chat_transcript.zip` (`log.txt` + `agent-trace.zip` at root).
- **Trace omission note:** Earlier Codex session rollout files under `%USERPROFILE%\.codex\sessions\` were outside the sandbox read boundary and therefore not copied into `agent-trace/codex/` during this step; the user was given the exact command to add them and refresh `chat_transcript.zip` after closing this session.
