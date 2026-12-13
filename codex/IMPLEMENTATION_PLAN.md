# Implementation milestones

**Status — architecture direction approved. Implementation requires a separate go-ahead.** This is a dependency plan. Every gate must be met before promotion. There is no prescribed pace. File paths below are relative to `code/` unless explicitly rooted. The [module contracts](DETAILED_IMPLEMENTATION_BLUEPRINT.md), [tool permissions](AGENTIC_ARCHITECTURE.md) and [independent checks](EVALUATOR_DESIGN.md) define the expected behavior. Work on independent checks can proceed once their specified input contracts exist.

```text
M0 → M1 → M2 → M3 → M4 → M5 → M6
                          M5 → M7
M6 + M7 → M8 → M9 → M10 → M11 → M12 → M13
```

Run the relevant unit and integration tests plus all prior passing fixtures at each gate. Create independent checks alongside their corresponding features from M2. M9 proves the assembled evaluator. M6 and M7 may be built in either order after M5. The same contracts must support fully offline testing throughout.

## M0 · Confirm design and permissible operation

- **Requires** review of this plan, [decisions](DECISIONS.md) and official inputs. No implementation while review is pending.
- **Files and tasks** Record approvals in repository `codex/DECISIONS.md` and append actual development turns to root `log.txt`. Record the approved architecture direction and separate participant authorization to begin. Keep external services off. Configure unresolved scope and scaling policies as named alternatives with synthetic tests before adopting a release policy. Treat permission for external payloads and paid calls separately.
- **Output and tests** Agreed boundaries, reproducibility assumptions and unresolved live checks. Verify starting status, release paths, four empty starter files and log format. No credentials in notes.
- **Gate** Explicit implementation approval. Unapproved external services remain disabled. Upload is a separate action.

## M1 · Define contracts and a reproducible environment

- **Requires** M0. **Files** `campaign/__init__.py`, `campaign/contracts.py`, `main.py`, `requirements.txt`, `config.example.toml`, `README.md`, `tests/test_contracts.py`.
- **Tasks** Establish a Python 3.12 clean environment with pinned Pydantic v2, Pillow, PyAV and pytest. Define RunConfig, policy switches, identifiers, immutable case and tool contracts, row and trace schemas, money, date and failure types. Validate CLI arguments and split isolation without invoking a batch. Specify canonical hash inputs and test-only temporary destinations. Define a disabled interpreter contract without importing a provider. No SQL, campaign logic or production writer yet.
- **Output and tests** Importable package and contract fixtures. Test every required header, null vs zero, units, invalid dates, duplicate IDs, nested unknown fields, invalid output paths and config with a forbidden effort.
- **Gate** Clean installation, package import and CLI help work offline after dependencies are installed. Positive and negative contract fixtures pass, including null versus zero, wrong keys, invalid money, date and status, sample destination isolation, identity mismatch and configuration above High. No model dispatch, dataset write or production artifacts. Document the repeatable test command before M2.

## M2 · Ingest requests and compile client obligations

- **Requires** M1. **Files** `campaign/requests.py`, `campaign/contracts.py`, `tests/test_contracts.py`, `evaluation/main.py` and `tests/test_evaluator.py` for independent input reading and coverage tests.
- **Tasks** Read the two request files separately, map all embedded brief IDs, preserve raw spans and typed values, extract signed terms, eligibility, economic clauses, conditions, goals and required answers. Add independent raw CSV and manifest parsing for evaluation, including a separate evaluator-owned identity fixture.
- **Output and tests** A request/brief and obligations index per split. Exercise objective overrides, zero budget, duplicate wording, dated group revisions, test deadlines, unknown clauses and missing briefs. Confirm 500 + 37 distinct reviews, 30 briefs, 418/52/30 objective distribution in the scored split.
- **Gate** Every request has exactly one brief, a complete structured identity and an explicit disposition for consequential clauses including unresolved ones. No answer file accessible to planning logic.

## M3 · Build cutoff-safe evidence tools

- **Requires** M2. **Files** `campaign/evidence.py`, `campaign/authority.py`, `tests/test_evidence.py`, `evaluation/replay.py`, `tests/test_evaluator.py`.
- **Tasks** Implement the [eight-source retrieval plan](EVIDENCE_RETRIEVAL_DESIGN.md), primary keys, case restrictions, independent report series, named references, dated limits and revision rationale. Build separate evaluator lookups from original files. Record result provenance before interpretation.
- **Output and tests** Raw and resolved evidence bundles. Smoke-test the seven documented queries. Test `case_37`, `case_62`, `case_68`, `case_164` and `case_189`, unknown IDs, empty scopes, input reordering, later revisions and cross-case cache contamination.
- **Gate** All 537 reviews can be read in the correct split. Future-only perturbations do not change admitted facts. Require independent raw-ID and date parity with the scope reader. No spend or event duplicates from joins. Every selected version has a reason.

## M4 · Establish metrics, assignment and constraint semantics

- **Requires** M3. **Files** `campaign/metrics.py`, `campaign/rules.py`, `campaign/comparisons.py`, `tests/test_decisions.py`, `evaluation/checks.py`, `tests/test_evaluator.py`.
- **Tasks** Implement exact arithmetic, pooled bases, whole-count projections, signed contribution, status transitions, threshold checks and explicit bounds. Build arm membership and assignment audits. Write separate evaluator arithmetic and cap predicates from raw facts, plus a tiny exhaustive booking oracle before implementing the optimizer. Separate local clearance from portfolio checks, and historical status from forward authorization.
- **Output and tests** Metric sets, disjoint pooling groups, eligibility and open creative checks. Test `case_52` and `case_58` refills, `case_55` versus `case_260`, `case_429` floor, `case_642` versus `case_643`, zero denominator, partial window, zero-cap and eligible-null controls.
- **Gate** Raw operands reconcile. Independent arithmetic and boundary mutations pass. No missing proof becomes a pass. Local filtering keeps potentially valid pooled-only options.

## M5 · Establish creative evidence

- **Requires** M3 and M4. **Files** `campaign/creative.py`, `campaign/comparisons.py`, `campaign/rules.py`, `tests/test_creatives.py`, `evaluation/replay.py`, `tests/test_evaluator.py`.
- **Tasks** Resolve ordered gallery and media paths, literal copy, CTA, language and terms. Decode oriented images and timed frames, keep evidence for approved crops, windows, engagement and limitations. Compare delivered treatment with controls. Emit a typed request for unresolved visual meaning.
- **Output and tests** Observations and material cue checklist. Resolve the 240 references to 88 assets. Test `case_71` and `case_249` cuts, `case_638` versus `case_639`, `case_640` versus `case_641`, text-only, missing audio proof and stream-end discrepancies.
- **Gate** Independent frame-bound and crop checks reject swapped cuts. No cross-window reuse. Every decisive cue has a source or a review flag. Corrupt required media fails a read instead of creating a false negative.

## M6 · Solve bookings exactly

- **Requires** M4 and M5. **Files** `campaign/allocation.py`, `campaign/rules.py`, `campaign/metrics.py`, `tests/test_decisions.py`, `evaluation/checks.py`, `tests/test_evaluator.py`.
- **Tasks** Apply [objective rules](DECISION_ENGINE_DESIGN.md), classify offers, enumerate fixed subsets, solve proven linear routes by marginal fill, handle crossing groups with exact bounded search, compare hold and recompute the winner independently of intermediate balances.
- **Output and tests** AllocationDecision including rejected alternatives, exact cents and binding terms. Test `case_38`, `case_59`, `case_63`, `case_82` versus `case_165` and `case_293` versus `case_442`. Compare to the M4 independent oracle on exhaustive tiny cent instances including counterexamples to greedy. Test positive capacity and whole booking with capacity included.
- **Gate** No feasible improvement in exhaustive fixtures, no fractional quote, every USD reconciled, all combined requirements discharged. Search failure cannot masquerade as a hold.

## M7 · Add safe interpretation and accounting infrastructure

- **Requires** M5. **Files** `campaign/inference.py`, `campaign/accounting.py`, `prompts/clauses.md`, `prompts/visual.md`, `config.example.toml`, `tests/test_costs.py`.
- **Tasks** Implement local-only routing, strict schema and supporting spans, test doubles, persistent cumulative reservation and receipts, within-run cache attribution, capped attempts and redaction. Use a fake provider adapter for all required tests. A live adapter may be added in M10 only when approved. Do not enable live access as part of ordinary tests.
- **Output and tests** A disabled-by-default interpreter and reconciled mock ledger. Test over-budget race, timeout, restart, duplicate charge, refusal, price changes, unsupported effort, injection, hidden retries and denied external access.
- **Gate** Zero unauthorized dispatches. All paths preserve the $50 cumulative ceiling with High as maximum. Ambiguous billing blocks additional risk.

## M8 · Integrate agent, explanations, trace and writer

- **Requires** M6 and M7. **Files** `campaign/api.py`, `campaign/recommendations.py`, `campaign/trace.py`, `campaign/writer.py`, `campaign/comparisons.py`, `main.py`, `tests/test_samples.py`, `tests/test_contracts.py`.
- **Tasks** Wire plan_case and run_batch, bounded expansion, question coverage, evidence-to-claim bindings, completed arms, priced test feasibility, future design, reopening conditions, valid serialization, trace events and completion protocol.
- **Output and tests** End-to-end temporary sample run through the API. Test mandatory dependency chains, rejected tool requests, changed evidence, loop exhaustion, retry isolation, empty arrays, special CSV characters, creative null base, same question different outcome, late readout, incomplete traces, missing receipt and interrupted publish.
- **Gate** Every sample request produces a traceable plan or explicit diagnostic. No scored file from sample mode. Writer round-trips exact types and compact JSON.

## M9 · Prove independent verification

- **Requires** M8 and the independent probes developed in M2–M6. **Files** `evaluation/main.py`, `evaluation/replay.py`, `evaluation/checks.py`, `evaluation/reports.py`, `tests/test_evaluator.py`.
- **Tasks** Integrate the earlier checks and independently reconstruct eligibility, contracts, authority, metrics, references, alternatives and timing independently. Bind artifacts, report all evidence, reasoning and decision findings and recompute usage. Complete the mutation suite in [evaluator design](EVALUATOR_DESIGN.md).
- **Output and tests** Evaluator executable against isolated sample artifacts. Check all named negative mutations, future-only invariance, equivalent reordered evidence and absent records. Run with campaign imports forbidden and network disabled.
- **Gate** Every seeded material defect is detected for the expected reason. No reliance on planner rules, inferred verdicts or provider availability.

## M10 · Validate all worked plans and pilot difficult cases

- **Requires** M8 and M9. **Files** `tests/test_samples.py`, `tests/test_evaluator.py`, targeted preceding modules, private test outputs and updated solution README. Only for a separately authorized live pilot, add `campaign/inference.py` adapter changes and the selected dependency declaration.
- **Tasks** Run all 37 without access to worked answers, compare normalized results afterward, document justified differences, and run a fixed 25-case offline subset of mixed probes covering objectives, visual approval, signed overrides, authority and uncertainty. Diagnose unresolved clauses. Compare an approved pilot only after verifying actual provider access, payload permissions, price and ledger.
- **Output and tests** Fixture matrix, coverage and unresolved issue list, cost and latency measurements if enabled. Compare with local-only quality and paired case behavior. Repeat fixtures after each change.
- **Gate** All 37 accounted for. No unexplained hard violations or false authorizations. Select a live route only if separately approved, useful and affordable. Otherwise require local evidence to meet the same standard.

## M11 · Rehearse the full release

- **Requires** M10. **Files** Separate non-submission run directory, fixes in responsible modules and tests, safe config and dependency manifest.
- **Tasks** Run 500 cases through the API, then independent evaluation of the same run. Audit all flagged issues, holds, semantics and representative successes. Check all 73 eligible-null cases under both assumptions. Inspect outlier model calls, unresolved obligations and deterministic replay.
- **Output and tests** Matched 500-row rehearsal, 500 traces, 500 verdicts and usage audit, no sample contamination. Repeat future-data, order independence and artifact consistency checks. Freeze application, prompt, manifest and policy versions for the producing run. Approve or resolve consequential assumptions before release.
- **Gate** No unresolved critical requirement, unsupported claim or unreconciled bill. Document any interpretation differences. Verify costs fit remaining limits before proceeding.

## M12 · Produce and verify final artifacts

- **Requires** M11. **Files** Root `output.csv` through API only, `evaluation/traces/{manifest.json,cases.jsonl,usage.jsonl}`, `evaluation/evaluation.md`, `evaluation/usage_report.md` and `README.md`.
- **Tasks** Generate all scored plans in one clean run. Evaluate independently. Validate CSV, exact source hashes, verdicts, costs, prompts, dependency setup and reproducibility commands. Any correction requires source changes, corresponding tests and a new producing run.
- **Output and tests** Exact matching ID sets, header, UTF-8 LF, JSON, trace and receipt integrity, actual calls and tokens, averages over 500, reasoned verdict per request. Recheck original inputs unchanged.
- **Gate** The three evidence sets and CSV all belong to one run. No hand editing. Offline evaluation verifies the frozen outputs.

## M13 · Package, reproduce and review

- **Requires** M12 for code staging. Require closure of contributing sessions before copying their coding traces. **Files** Clean `submission-stage/`, root `code.zip`, `output.csv`, `log.txt`, `agent-trace/`, `agent-trace.zip` and `chat_transcript.zip`, all generated material untracked.
- **Tasks** Follow [submission](../SUBMISSION.md) and [trace export](../agent_trace_instructions.md). Stage only solution contents at ZIP root. Extract and reproduce to distinct paths for the CSV, traces and reports. Guard against overwriting the included original scored traces. Verify exact deterministic results or documented live variance under the spending ceiling. Inspect challenge-only session copies, redact and log omissions, verify both transcript layers.
- **Output and tests** Three verified root deliverables. Check paths, integrity, no credentials, caches, redundant ZIPs, dataset or internal notes in code. Check live formats, sizes, submission and interview requirements. Preserve submitted-run traces during reproduction.
- **Gate** Present manual browser and optional MCP paths when requested. Upload and final submission require explicit authorization. No automated finalization is assumed.
