# Build specification and execution flow

Everything under the proposed tree is a design. The four empty starter files are marked *. [Architecture](ARCHITECTURE.md) defines invocation. [Agentic architecture](AGENTIC_ARCHITECTURE.md) defines tool permissions. The following names describe our own future code. No remote runner signature is implied.

## Project layout

```text
repository/
  dataset/                         supplied read-only pack
  codex/                           planning only
  log.txt                          development history
  code/                            stage its solution contents as ZIP root
    main.py *
    README.md
    requirements.txt
    config.example.toml
    prompts/
      clauses.md
      visual.md
    campaign/
      __init__.py
      api.py
      contracts.py
      requests.py
      evidence.py
      authority.py
      rules.py
      metrics.py
      comparisons.py
      creative.py
      allocation.py
      recommendations.py
      inference.py
      accounting.py
      trace.py
      writer.py
    evaluation/
      main.py *
      replay.py
      checks.py
      reports.py
      evaluation.md *
      usage_report.md *
      traces/
        cases.jsonl
        usage.jsonl
        manifest.json
    tests/
      test_contracts.py
      test_evidence.py
      test_decisions.py
      test_creatives.py
      test_costs.py
      test_samples.py
      test_evaluator.py
```

Propose CPython 3.12, standard library `csv`, `sqlite3`, `pathlib`, `hashlib`, `tomllib`, `decimal`, `fractions` and `json`. Use Pydantic v2 for typed boundaries, Pillow and PyAV for images and timed decoding, pytest for development. Pin tested versions after a clean environment check. An approved client's SDK is optional. No ORM, service, vector index, hosted telemetry or solver dependency by default. Never stage the project spending ledger, credentials, experimental outputs or private cache.

## Data contracts

Types below describe validated domain objects. `ID` is a nonempty exact source identifier, `Date` an ISO calendar date, `Cents` a nonnegative integer, `Q` an exact rational, `Pct` percentage points in [0,100], `?` nullable, `[T]` an ordered immutable sequence. Parse dollar text and SQLite decimal strings as Decimal, reject fractional cents on cash amounts, retain exact coefficients on rates. Use frozen Pydantic models with unknown fields forbidden for our internal messages. Parse explicitly before strict validation. Preserve original text and nulls. Immutable nested collections prevent a later step from editing an earlier decision. Serialize ratios in trace as numerator and denominator. Domain fields below are separate from [actual database names](DATASET_ANALYSIS.md#sqlite-inventory-and-schema).

| Type | Required shape and invariants |
|---|---|
| `RunConfig` | dataset, output, run_dir paths, split scored/sample, configuration and policy versions, inference mode off/live, approved model IDs, effort, ledger location and spending ceilings. Validate distinct paths, allowlisted settings and safe defaults before any side effect. |
| `CaseKey`, `Pair` | (case_id, campaign_id, as_of) and (scope_id, ad_id). Every candidate also carries its parent key. A peer can never become a candidate. |
| `MarketingRequest` | case_id, campaign_id, question strings, as_of and decision_deadline Date, budget_usd Decimal, objective enum of the three published values, success_event ID, outcome_value_usd and incentive_cost_usd Decimal?, secondary_metric ID, secondary_operator <= or >=, secondary_limit_pct Pct. Preserve the entire question. Reject duplicate IDs, late or malformed dates, blank required fields and negative budget. |
| `CampaignBrief` | campaign_id, path relative to pack, digest, raw text, goal, audience, qualifying definition, primary, total budget, test allowance text, deadline text, source spans. Require one matching embedded ID. Request controls this review's budget and objective. |
| `Clause` and `RuleSet` | kind, level (pair, arm, scope, group, portfolio, test), member IDs, operator, typed value including units, condition, reported/effective dates if stated, source ID and exact span. RuleSet retains clauses, offers, unresolved conflicts and answer obligations. A forecast must retain its specific offer. |
| `EvidenceRecord[T]` | source table or document, native key (triple for assignment), owner CaseKey, role, delivery ID?, reported/effective/settlement dates?, payload T, digest. T is Scope, Delivery, Ad, Outcome, Review, Limit, Assignment or Segment with the corresponding SQLite fields and nullability. Never synthesize a publication date for an undated source. |
| `EvidenceBundle` → `ResolvedEvidence` | key, brief, keyed sequences of all eight record types, separate references and observations. Resolution adds selected and excluded IDs per fact, reason, status and open issues. Future reports must never appear, even as excluded IDs. |
| `Observation` | asset digest, ad ID, delivery ID?, card?, crop?, original interval and frame presentation times?, cue, literal finding, modality, support IDs, confidence class and uncertainty. Link to actual treatment before making a performance claim. |
| `MetricResult` → `MetricSet` | pair, delivery IDs, metric name, value Q?, unit, status, source IDs, spend cents?, qualifying count?, numerator?, denominator?, window?, operator?, limit?, meets_limit bool?, bounds?, basis historical or offer ID. MetricSet maps cohorts/pairs and arms to primary and secondary results. Confirmed zero count persists when a ratio is undefined. |
| `ArmResult` | comparison and arm IDs, member and excluded delivery IDs with reasons, component metrics, pooled metrics?, assignment assessment, varied and fixed facts, limitations. |
| `EligibilityDecision` | pair, allowed yes/no/unknown, linked ConstraintResults, local ceilings in cents?, capacity in native units?, evidence IDs. A pooled obligation can be deferred to the portfolio. Unknown local permission blocks that route. |
| `ConstraintResult` | clause ID, subject IDs, stage, measured Q?, operator, bound, unit, pass/fail/unknown/deferred, reason, support IDs. Deferred must be discharged before funding. |
| `Offer`, `AllocationDecision` | offer ID, indivisible flag, priced pair lines, forecast counts?, conflicts, required permissions. Decision contains chosen offers, unique positive pair allocations, held cents, objective and exact score, binding checks, alternative summaries and tie reason. Cash must reconcile exactly. |
| `EvidenceCitation` | source_id, detail, internal claim IDs and source keys. A comparison citation links its arm members. Only source_id and detail need appear in its CSV object. |
| `Recommendation` | creative actions [ad_variant_id?, element, proposed_change, reference?], completed or proposed comparisons, concrete reasoning claims, release conditions, citations. Enforce different fields by comparison status. |
| `PlanRow` and `CaseResult` | eight official fields with typed arrays before encoding. CaseResult binds the validated row, final AgentTrace and referenced usage IDs. Require matching case and digest. |
| `CaseState`, `CaseContext` | State holds key, phase, checklist, facts, choices, visited calls, issues and decisions. Context injects reader, inspection function, interpreter with ledger, policy and event sink bound to the run. Replace state at transitions. Never serialize handles. |
| `AgentTrace`, `UsageRecord`, `RunManifest` | Ordered case events and claim links, per-attempt accounting, run fingerprints and completion marker. See [exact trace fields](EVALUATOR_DESIGN.md) and [billing fields](LLM_AND_COST_DESIGN.md). |
| `EvaluatorResult` | Independent type owned by evaluation only. case_id, verdict, evidence/reasoning/decision checks, relevant steps and IDs, discrepancies, explanation, remediation and run_id. |

### Clause extraction and question coverage

Use a typed inventory, independent of case IDs. Index every question, brief and applicable note by content digest and exact character spans. Split on sentence and list boundaries while preserving decimal amounts, quoted conditions and negation. For each span attach a subject (pair, audience, scope, group, test or campaign), modal force (required, allowed, forbidden, conditional or explanatory), unit, effective interval, provenance and dependency. Never infer a condition from a keyword alone.

| Trigger in source material | Extracted obligation | Required completion evidence |
|---|---|---|
| “only if”, “unless”, “after”, “at least” | Predicate with explicit comparator, subject and known/pending distinction | Evaluated predicate and branch, including why an action was skipped |
| Signed, provisional, correction, audit, roster, deadline | Dated terms, governing definition, exclusions and expiry | Selected source, replaced alternatives and exact unit conversion |
| Price per arm, one-time fee, full reservation, “together”, “overlaps” | Type of money and scope of coupling | Pair or group constraint, offer vector or test estimate, never both without evidence |
| “what changed”, “credit”, “actual”, “where”, “would switch” | Treatment contrast, required claim, source and decision effect | Members, verified observations, supported attribution or stated limitation |
| New concept, placement, caption, timing, language, peer | Production brief or approval predicate and cited evidence need | Specific verified cue and allowed proposed change or reason it cannot run |

Run a coverage pass after all evidence arrives. Each material monetary, threshold, timing, identity, negation and question span must map to at least one obligation or a justified contextual exclusion. Repeated text can share a parsing pattern. Instantiate it with fresh operands and dates every time. Unsupported phrases become explicit issues. An interpreter may propose a span-backed clause but cannot mark its own requirement satisfied.

### Wire mapping and validation

Use [the official nested fields](../dataset/output_json.md) and [exact header](REQUIREMENTS_MAPPING.md#exact-output-contract). Convert internal ad_id to ad_variant_id and scope_id to the nested scope object. Use numeric USD in the CSV and JSON, never decimal strings. Preserve full precision for decisions. Display ordinary rates and USD ratios to two decimals with explicit half-up rounding and retain enough exact operands for an auditor to resolve a borderline value. Keep required statuses and operator independent of display rounding.

| Data | Proposed representation when the question needs more than the base schema |
|---|---|
| Historical evidence | Include spend_usd and qualifying_outcomes alongside primary and secondary. Preserve distinct underlying numerator, denominator, window and delivery IDs for decision-relevant entries. Use null for unavailable values and numeric zero for measured counts |
| Forecast | Keep historical primary and secondary when used, add a clearly labeled forecast object with projected count, signed USD cost and relevant projected secondary bases. When the offer itself supplies the decision metric, mark its status projected. Identify option and aggregation level so a bundle cannot be confused with another price for the same pair |
| Pending bounds | Preserve the unknown point and status. Include best_case_pct, worst_case_pct and maximum additional adverse events when defined. Describe the guaranteed pass under the requested bound separately from the unsettled observation |
| Test | Use actual comparison IDs and findings for analyzed tests, null ID and decision_rule for proposed tests, arms/varied/held_fixed string lists, estimated_cost_usd, available_for_test_usd, fits_budget and conditional fits_deadline. Include necessary per-arm inventory, proposed sample and readout information |

Extra forecast and bounds field names above are proposed extensions. The guide defines no universal shape for them. Before freezing, reconcile any authenticated restrictions. Preserve the eight columns, include decisive amounts and effects in concise prose and retain full internal evidence in the trace.

### Integration records and order of operations

Use the [action and observation protocol](AGENTIC_ARCHITECTURE.md#executable-control-policy-for-the-blueprint). Define the following records in contracts. Only api coordinates transitions.

1. `ClauseSet` holds literal assertions from the request and brief and is extended with newly authorized source spans. `authority.resolve` selects governing facts before `rules.compile_terms` builds enforceable rules. Rebuild affected terms when evidence changes. Creative supplies render checks against the selected evidence. No back edge from rules to authority.
2. `CohortPlan` contains pair and comparison keys, arm IDs, delivery membership, pooling permissions per measurement, treatment changes, controls and exclusions. Include single-delivery cohorts without a comparison. Comparisons audits membership first, metrics aggregates counts once, then comparisons interprets the arm results.
3. `BookingProblem` binds CaseKey, budget, objective, policy, rules, metric set, eligibility, routes and offers. `Portfolio` carries offer IDs, pair amounts and `Forecast` records (basis, units, counts, spend, value and secondary bases). Allocation requests projections from metrics and calls rules to check portfolio constraints before ranking. Recheck the winner from the original problem.
4. `TestTerms` captures trigger, arms, sample, price basis, fees, inventory, throughput, start convention, lag, readout deadline and allowance if supplied. `TestFeasibility` contains required sample, cost, residual, inventory and budget checks, readout and deadline check when relevant. The controller calls comparisons for pricing after rollout. Recommendations composes cited claims. Writer maps decision, metrics and recommendation to the row once. Verify that row against claims, then validate its structure and money. Encode the eight fields once for both case digest and CSV.
5. `InterpretationResult` contains disposition, validated span or observation proposals, optional action suggestion, issue and usage IDs. The private adapter exposes `capabilities()`, `estimate(task)` and `invoke(task, reservation)`. Only the interpreter service calls it. Off mode uses the same result contract.
6. `CaseResult` retains the encoded strings with typed row, trace and usage references. Domain gaps are cited observations. Unresolved material interpretations require review and block unsupported spend. No safe row or technical failure raises a typed `CaseFailure` diagnostic. Batch may collect other diagnostics but cannot publish an incomplete split.

## Module boundaries and unit contracts

Unless stated otherwise a module in campaign may import contracts and standard utilities. All other internal dependencies are listed. Internal API names identify the public surface to build. Other helpers remain private. Tests are under `tests/`, grouped by the last column.

| File | Public interface and owner | Additional internal dependencies | Validation and unit probes |
|---|---|---|---|
| `main.py` | `main(argv) → exit code` validates paths and configuration, calls batch from M8 | contracts, api from M8 | contracts — extracted default and explicit paths, reject an output inside dataset, propagate failure |
| `campaign/__init__.py` | Package marker only | None | contracts — import has no I/O or provider loading |
| `contracts.py` | Domain types above and `validate_row(PlanRow, MarketingRequest) → issues` | None | contracts — bad keys, null vs zero, enum, finite USD, unknown fields and comparison union |
| `requests.py` | `read_requests(root, split) → [MarketingRequest]`, `read_brief(root, campaign_id) → CampaignBrief`, `extract_clauses(request, brief, visible_spans) → ClauseSet` | None | contracts — all columns, exact brief ID, signed amounts, objective override, conditional zero trigger, unparsed number |
| `evidence.py` | `Reader(root, CaseKey)` exposes the seven baseline reads and three selectable SQL reads in [tool contracts](AGENTIC_ARCHITECTURE.md#tool-boundary) | None | evidence — bound params, empty results, composite keys, post-cutoff denial, foreign peer |
| `authority.py` | `resolve(EvidenceBundle, ClauseSet) → ResolvedEvidence` selects governing facts | None | evidence — signed beats operational, latest pending replaces older pass, date boundary |
| `metrics.py` | `calculate(ResolvedEvidence, RuleSet, CohortPlan) → MetricSet`, `pool(records, basis) → MetricResult`, `project(offer, basis, policy) → Forecast` | None | decisions — weighted totals, zero, capacity units, partial and projected values |
| `comparisons.py` | `audit(resolved, observations) → CohortPlan`, `analyze(CohortPlan, MetricSet) → [ArmResult]`, `price_test(TestTerms, held_cents) → TestFeasibility` | None | decisions — overlapping refill, assigned vs delivered, setup once, delayed readout |
| `creative.py` | `inspect_asset(approved selector, Ad, segments) → observations or interpretation request`, `check_render(observations, terms) → [ConstraintResult]` | None | creatives — path safety, order, crop, silent cues, late shot, same master distinct cut |
| `rules.py` | `compile_terms(ClauseSet, resolved, render_checks, policy) → RuleSet`, `assess(pairs, metrics, rules) → [EligibilityDecision]`, `check_portfolio(portfolio, problem) → [ConstraintResult]` | None | decisions — cap scope, shared group, exclusion, threshold equality, bounded authorization |
| `allocation.py` | `solve(BookingProblem) → AllocationDecision` generates and ranks candidates | rules, metrics | decisions — compare exact oracle on small cent fixtures, bundle overlap, unsupported hold |
| `recommendations.py` | `compose(request, facts, arms, decision, test_results) → Recommendation`, `verify_claims(row, claims, evidence, decision) → issues` | None | creatives, samples — test cost and trigger, reproducible cited arithmetic, no invented attribution |
| `accounting.py` | `Ledger.reserve(max_cost, scope) → reservation`, `settle(reservation, receipt) → UsageRecord`, `reconcile(run_id) → totals` | None | costs — simultaneous reserve, lost response, retry, duplicate receipt, currency precision |
| `inference.py` | `Interpreter.interpret(task, allowed_facts, policy) → InterpretationResult` | accounting | costs — disabled default, unsupported capability, attempts, refusal, prompt injection, grounding |
| `trace.py` | `TraceSink.record(event)`, `finish_case(row_digest) → AgentTrace`, `manifest(run, hashes) → RunManifest` | None | contracts, costs — ordered unique events, redaction, missing usage, corrupted digest |
| `writer.py` | `to_row(result parts) → PlanRow`, `encode(row) → eight strings`, `publish(encoded_rows, target) → digest` | None | contracts — exact template, JSON numbers, quoting, compact UTF-8 LF, no partial publish |
| `api.py` | `plan_case(MarketingRequest, *, context) → CaseResult` and `run_batch(RunConfig) → RunManifest` own state transitions, read retries and final commit | All campaign modules above | samples — tool sequence, bounded expansion, 37 regressions, order independence, fail closed |
| `evaluation/main.py` | `main(argv) → exit code` independently loads run, enumerates IDs and dispatches checks | replay, checks, reports | evaluator — clean isolated process, missing/extra records, nonzero on defects |
| `evaluation/replay.py` | `reconstruct(row, root) → ReferenceCase`, evaluator-only source and contract readers | None | evaluator — alternate joins, independent source text, tampered trace |
| `evaluation/checks.py` | `judge(ReferenceCase, row, events) → EvaluatorResult`, `audit_run(files) → findings` | replay | evaluator — injected false pass, independent optimality, omitted test |
| `evaluation/reports.py` | `render(verdicts, usage, manifest, report_dir) → two report paths` | checks | evaluator — one heading per input, overall and per-model totals, 500 denominator |

The table defines a directed acyclic graph. For clarity, the public inference operation takes a task, allowed evidence and policy, obtains one reservation from accounting, then calls the private provider adapter with that task and reservation. The adapter cannot reserve again. In particular, tools return a need for extra evidence to api. They cannot import the controller. The interpreter has no database handle. Accounting has sole authority to reserve external charges. Evaluator imports only its own modules and independently chosen libraries. Test files `test_contracts`, `test_evidence`, `test_decisions`, `test_creatives`, `test_costs`, `test_samples` and `test_evaluator` each own the corresponding probes above, use temporary outputs and injected doubles, and expose no production API. Worked answers are accessible only to tests and independent comparison mode.

## Execution for one request

```mermaid
flowchart TD
  A[CLI or caller] --> B[Validate request and brief]
  B --> C[Extract terms and build checklist]
  C --> D[Scopes and deliveries through cutoff]
  D --> E[Catalog, reports, terms and memberships]
  E --> F[Resolve authority and identify gaps]
  F --> G{Need more evidence?}
  G -->|Allowed read| H[Peer, comparison, segments or exact creative]
  H --> I{Ambiguous material detail?}
  I -->|Approved and reserved| J[Interpret selected facts]
  J --> U[Settle usage]
  U --> K[Validate against sources]
  I -->|Local| K
  K --> F
  G -->|Required coverage resolved| L[Audit assignments and compute metrics]
  L --> M[Check clearance and eligibility]
  M --> N[Search and verify portfolios]
  N --> O[Price tests, map row and verify claims]
  O --> P[Validate row and close trace]
  P --> Q[Batch checks, CSV and manifest]
  Q --> R[Independent reconstruction and reports]
  G -->|Failed or required read blocked| X[Incomplete run]
  P -->|Invalid| X
```

All stages emit an event before advancing. Validation exceptions record the phase and stop publication. Missing evidence is a business state only when a successful search establishes the gap. A failed search is a technical error.

| Trigger | Owner and mode | Input → output | Missing, conflict or failure |
|---|---|---|---|
| Batch or single call | api and requests, Python | config and CSV → validated key and row | Abort wrong split, header or duplicate |
| Valid key | requests, Python | campaign ID → brief and definition | Quarantine unmatched or ambiguous brief |
| Both sources present | requests and api, Python with optional text adapter | question and brief → typed asks, signed terms, open issues | Require literal support for dates, amounts and negation. Preserve conflicts |
| Checklist ready | api, Python | asks → mandatory reads and follow-up triggers | Every hard condition needs a check or an open flag |
| Identity bound | Reader, SQL | case → all scopes → visible deliveries → catalog | Preserve ineligible alternatives. Foreign IDs fail |
| Delivery list ready | Reader, SQL | IDs → visible report families, limits, assignments | Empty evidence stays explicit. Reject a future return |
| Visible facts loaded or expanded | authority, Python | raw records and asks → governing snapshots | Resolve by meaning and dates. Quarantine contradictions |
| Named reference, comparison or material creative | api and Reader, Python/SQL | authorized selectors → peer, all members, segments | At most two expansion passes after required discovery. Reject open-ended navigation |
| Placement or treatment depends on media | creative, local decoder and optional vision | delivered intervals and terms → grounded observations | Unknown cue cannot prove approval. Required decoder failure fails run |
| Before and after every optional inference | accounting and inference | approved slice → reservation, typed interpretation, receipt | Reject unauthorized or unaffordable route. Preserve ambiguous charges |
| Coverage fixed | comparisons, Python | memberships and observations → assignment and pooling audit | Separate biased refills. Report incomplete readout |
| Cohorts established | metrics and comparisons, Python | unique delivery groups → exact ratios and arm findings | Keep pending and partial distinct. Never mix forecasts with history |
| Facts ready | rules, Python | terms, metrics and permissions → allowed pairs and portfolio obligations | Reject missing mandatory proof, preserve combined obligations |
| Candidate set frozen | allocation and rules, Python | options and budget → verified best supported plan | Hold when justified. Search exhaustion is a defect |
| Rollout selected | recommendations and comparisons, Python | plan, limitations and questions → answer and test feasibility | No forecast counted as delivered. Unpriced test cannot be declared affordable |
| Claims drafted | recommendations, Python | facts and source keys → citations and coverage map | Fail unsupported details, require explicit reasons for holds |
| All checks passed | writer and trace, Python | typed answer → eight strings, digest, event envelope | Reject invalid arrays, totals or missing links |
| Entire split done | api and writer, Python | rows, traces, receipts → validated artifacts and manifest | Stage separately, commit completion marker last. Failed run cannot replace a good run |
| Completed run | evaluation CLI, separate process | original release and artifacts → verdicts and usage | Report all errors. Never patch rows |

**Walkthrough.** For `case_189` the request narrows the denominator to all audited first starts. Read `scope_415`, both ads and the separately ineligible Warsaw scope. `delivery_946` has a signed 84 replacing 144. Its 50/60 audit meets the 82% floor. `delivery_947` has 108 completions, but `secondary-report_2517` supersedes the older 85/98 with a pending numerator. Preserve that null and cite the supersession. Apply the $130 budget and local ceiling to the verified alternative. Report the evidence that would reopen the other option. The evaluator must independently discover the pending replacement even if the trace hides it. No model call is needed to divide or decide the inequality.
