# Campaign decision agent · technical design

**Architecture direction approved. See [implementation readiness](IMPLEMENTATION_READINESS.md) for the remaining gates.** Implementation has not started. The deliverable is a batch of 500 independent decisions with auditable evidence and one independent verdict each. Model use is conditional. The agent controls retrieval and can ask for more evidence before committing money.

## 1. API boundary and invocation

[SUBMISSION.md](../SUBMISSION.md#output-csv) requires the actual API-generated CSV, a runnable solution and one documented reproduction command. [README.md](../README.md#quick-start) suggests `python3 code/main.py`. [The problem statement](../problem_statement.md#what-you-need-to-build) requires tools and an evaluator. None publishes an HTTP route, binding port, request body for a server, mandatory framework or hosted judge invocation. The authenticated [challenge](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working) was login-gated in the public lookup.

**Choice.** Implement an importable Python API and a thin CLI. A CLI alone would leave the per-case interface unclear. FastAPI would add lifecycle, packaging and network assumptions. Only add an adapter if the challenge specifies one. Keep all calculations in the same API.

| Proposed callable or entry point | Contract |
|---|---|
| `campaign.api.plan_case(request: MarketingRequest, *, context: CaseContext) -> CaseResult` | One immutable row, a case-bound reader, tools, budget guard and trace sink. Reject a mismatched case, campaign or cutoff. Return a typed plan, evidence/decision trace and usage references. No CSV writing here. |
| `campaign.api.run_batch(config: RunConfig) -> RunManifest` | Validate inputs, select the named split and invoke `plan_case` for each row in file order. Aggregate trace and usage events. Validate the complete set before publishing any scored output. |
| `python3 code/main.py` | Proposed default from repo root, using sibling `dataset/` and writing root `output.csv`. Resolve defaults from the entry file, independent of working directory. Explicit `--dataset`, `--output` and `--run-dir` allow a clean extracted run. Sample mode must use a separate destination. |
| `python3 code/evaluation/main.py` | Proposed independent command reads the submitted run manifest, raw data, CSV and traces. Writes reports at the required paths. Expose equivalent path overrides. Never rerun inference merely to evaluate the original trace. |
| Extracted `code.zip` | Stage the contents of `code/`. From the extracted directory document `python3 main.py --dataset ../dataset --output ../reproduction/output.csv --run-dir ../reproduction/traces` and `python3 evaluation/main.py --dataset ../dataset --output ../reproduction/output.csv --run-dir ../reproduction/traces --report-dir ../reproduction/reports`. Use a fresh empty destination. Explain model settings, cost and any nondeterminism. |

The above is our invocation design. HackerRank's internal execution method is unknown. The documented commands must work for someone with the kickoff files. An external provider would additionally require an explicitly configured credential and network access for a fresh live run. Never depend on judge-provided credentials.

## 2. Design map

One Python case controller executes the mandatory baseline, selects additional evidence through a bounded read-only menu and freezes the cited record set before any allocation. A direct inference adapter can interpret approved, narrowly scoped material. Python owns permissions, arithmetic, optimization, claim verification and publishing. The independent evaluator reads the original inputs and final run without importing the agent.

| Review question | Authoritative internal design |
|---|---|
| Which framework, who selects a tool, and what can each tool do? | [Framework evaluation, state, tools and recovery](AGENTIC_ARCHITECTURE.md) |
| What is each file, interface and typed record, and how does one case execute? | [Complete tree, schema, module tests and execution diagram](DETAILED_IMPLEMENTATION_BLUEPRINT.md) |
| How are the eight sources queried and authoritative revisions selected? | [Read-only SQL, cutoff, provenance and examples](EVIDENCE_RETRIEVAL_DESIGN.md) |
| Which ad wins, how much is booked and when is a hold justified? | [Objectives, exact search, secondary constraints and proposed tests](DECISION_ENGINE_DESIGN.md) |
| How is the actual served version verified? | [Media timing, crops, observations and causal limits](MULTIMODAL_DESIGN.md) |
| When can interpretation use an external model? | [Candidate providers, routing, privacy, receipts and spending](LLM_AND_COST_DESIGN.md) |
| How are results audited independently and submitted? | [Trace schema, checker process and release controls](EVALUATOR_DESIGN.md) and [fixture strategy](EVALUATION_STRATEGY.md) |
| What needs approval, and what comes next? | [Decision register](DECISIONS.md) and [milestones](IMPLEMENTATION_PLAN.md) |

## 3. Run and release boundaries

Default from an unpopulated checkout is local-only, scored input, `code/evaluation/traces/` for the producing run and root `output.csv`. For extracted code, resolve the sibling dataset from the explicit path. Isolate sample, rehearsal, final and reproduction runs. Document a fresh generation command for the actual selected mode, including any required configuration, and a separate no-network audit command. No existing output or worked answer may serve as an agent input.

Use Python 3.12, standard library read-only SQLite and exact money calculations, Pydantic v2, Pillow, PyAV and pytest. Pin a single verified provider client only if approved. The intended starter paths remain `code/main.py` and `code/evaluation/main.py`. Those and `code/evaluation/evaluation.md` and `code/evaluation/usage_report.md` are empty at planning baseline. The proposed package, tests and artifacts do not yet exist.

The specific [official output rules](../SUBMISSION.md#output-csv) and [field guide](../dataset/output_json.md) control serialization. All internal component and trace shapes are engineering proposals. Staging puts runnable solution contents directly at ZIP root. Keep this knowledge base and development traces separate from the scored agent artifacts.

**Write protection.** Resolve default locations relative to the entry file and explicit path overrides relative to the calling directory. Reject overlapping inputs and outputs, nonempty run directories and sample destinations targeting scored artifacts. A later corrected run uses fresh staging. Preserve the prior producing set separately before promoting the new matched set. A run is complete only after the completion manifest validates all digests. A failed promotion must never be treated as a completed run. See [audit and reproduction modes](EVALUATOR_DESIGN.md#artifact-isolation).
