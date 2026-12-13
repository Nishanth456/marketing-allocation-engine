# Requirements and verification map

**Baseline.** All four files under `code/` are empty. The supplied inputs, format guide, samples and placeholders are the only existing support in the tables below. Each proposed behavior and verification step remains to be built or executed. The local guides give no task-specific point weights. The public program guidance is qualified below. “Evidence”, “reasoning” and “decision” follow [the problem statement](../problem_statement.md). Submission and transcript checks address compliance.

## Agent and evaluator

| Requirement and evaluation area | Existing input or file | Missing behavior | Verification |
|---|---|---|---|
| Reproducible agent and tools | `code/main.py` | Run each supplied request through the solution API, loading the shared brief by embedded ID | Fresh checkout run with documented command and read-only input |
| Evidence by review | Both request CSVs, `case_scopes` | Isolate cases, preserve all question clauses, apply market, audience, device, channel, language and eligibility | Trace keys back to request and check rejected decoys, e.g. `case_49` |
| Evidence by delivery | `ads`, `delivery_report` | Check source, campaign and served ad. Join reports to their own delivery, follow funnel to exact qualifying event | Rebuild joins for `case_37`. Verify no duplicate spend or peer allocations |
| As-of evidence | Publication, effective, delivery and settlement dates | Filter before selecting authoritative revisions. Distinguish provisional, pending, partial, confirmed and unavailable | Replay at earlier cutoffs, inject later records, verify no change. Check `case_164` and `case_62` |
| Objective reasoning | Brief, question, structured economics | Compute spend per outcome, counts or contribution with correct units, incentives, rounding and forecasts | Recalculate from raw evidence including `case_36`, `case_54`, `case_59` |
| Secondary protection | `secondary_reports` and question | Match metric, cohort and denominator. Apply inclusive direction, separate audits and explicit uncertainty rules | Use exact fractions, verify thresholds on both sides and unknown status. Check `case_429`, `case_642` |
| Feasible decision | `budget_usd`, `max_spend_usd`, `ad_limits.reason` and capacity | Apply eligibility, current and shared caps, indivisible blocks, overlap, stock and clearance. Justify leftover and re-entry condition | Independent cap sums, feasible alternative search and exact cent reconciliation |
| Creative evidence | Copy, CTA, JPG, MP4, galleries and segment records | Inspect relevant elements, compare delivered windows, match placement, identify what to keep or change, cite exact detail | Verify copy and audience languages, visual cue, original timestamp and IDs. Check `case_249`, `case_638` |
| Peer and new concept | `ad_source`, named extracts, media | Distinguish inspiration from benchmark. Check goal, audience, window and measurement. Provide producible scene, copy and CTA when asked | `case_68` and `case_275`. Check separate existing rollout and no unapproved offers |
| Completed comparisons | `ab_tests` | Recover both arms and actual changes, controls, assignment quality and decision impact. Combine compatible deliveries only | Verify each arm's IDs, spend, counts, primary, secondary, pass status and pending caveats. Check `case_52`, `case_58`, `case_640` and `case_641` |
| Proposed comparisons | Question and signed price/slot text | Provide concrete arms, isolated change, fixed conditions, assignment, metric switch rule and feasible timing/cost where specified | Reprice both arms, one-time fees, inventory, delivery and reporting. Check `case_50`, `case_433`, `case_459` |
| Trace and verdict | Empty `code/evaluation/main.py` and `evaluation.md` | Run whole-agent checks against actual scored traces and decisions. Include one verdict per scored case with reason and relevant steps | Require equal request, trace, CSV and verdict ID sets, unique coverage and reproducible failures |
| Token and cost accountability | Empty `code/evaluation/usage_report.md` | Measure the actual full run producing the submitted CSV | Reconcile per-model and overall calls, input/output and total tokens, tokens/request, estimated total cost and cost/request against usage ledger |

## Exact output contract

Use the [header template](../dataset/output.csv), [field guide](../dataset/output_json.md), [README](../README.md) and [submission rules](../SUBMISSION.md). Column order is fixed.

```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

| Column | Generation and validation |
|---|---|
| `case_id` | Exact scored string. Require 500 parsed data records, every ID once, no extras or samples. |
| `allocations_json` | Per funded placement supply `ad_variant_id`, `scope` containing `scope_id`, and positive `allocation_usd`. Check the actual ad/scope pair. |
| `unallocated_budget_usd` | Nonnegative request budget less rollout allocations only. No test deductions. |
| `decision_metrics_json` | Cover decision-relevant ads and scopes including rejected alternatives. Give `ad_variant_id`, `scope.scope_id`, `primary` and `secondary`. Both need `name`, `value`, `unit`, `status`. Secondary also needs `operator`, `limit`, `meets_limit` (true/false/null). Include supporting spend, qualifying counts, underlying rates, forecasts and uncertainty when needed. |
| `creative_recommendations_json` | `ad_variant_id` or null for an original concept, `element`, `proposed_change` and relevant `reference`. Add creative reasoning and corresponding evidence. |
| `comparisons_json` | `arms`, `varied`, `held_fixed` are arrays of strings. `status` is `analyzed` with real `comparison_id`, arm IDs and `finding`, or `proposed` with null ID, names and `decision_rule`. Include both when needed. |
| `evidence_refs_json` | Each object pairs a resolvable `source_id` with a claim-specific `detail`. Cite all material assertions, including rejected options, creative and applicable terms. |
| `rationale` | Briefly connect goal, decisive contrast, limit, amounts and leftover to the action. State the condition that would change it. |

All five JSON cells are compact single-line arrays of objects, `[]` for none. Use finite JSON numbers, numeric `0` for measured zero and `null` for unknown or undefined values. Allowed metric statuses are `confirmed`, `pending`, `unavailable`, `partial_window` and `projected`. A confirmed zero count can produce an unavailable cost ratio. Use percent units consistently with the stated threshold.

For priced proposals include `estimated_cost_usd`, `available_for_test_usd` and `fits_budget`. Add `fits_deadline` only with a test result deadline. Include relevant dates, sample sizes, throughput and review time. No published exact sub-schema exists for every forecast or uncertainty extension. Retain guide fields and document additions.

Generate UTF-8 CSV with LF, proper CSV quoting and no hand edits, patched rows, filled omissions or corrective post-processing. On failure fix the solution or writer and regenerate through the API. Preserve `dataset/`. Keep run artifacts out of version control.

## Packaging and development evidence

| Deliverable | Existing state | Required completion and verification |
|---|---|---|
| Root `output.csv` | Only the template exists inside `dataset/` | Submit actual final API run. Parse and validate the full contract above and associate it with the trace and usage run. |
| Root `code.zip` | Empty source and report placeholders | Clean-stage runnable source, tools, evaluator, prompts, safe configuration templates, dependency declarations, solution README, actual scored agent traces, `evaluation/evaluation.md` and `evaluation/usage_report.md`. No wrapper directory or nested archive. |
| Solution README | Absent | Include setup, one CSV reproduction command, evaluator commands, input placement, comparison logic, evaluator method, model costs and nondeterminism. Extract to a clean directory and reproduce with original inputs. |
| Root `chat_transcript.zip` | Absent | Exactly `log.txt` and `agent-trace.zip` at root. Verify both open and the inner archive passes integrity and member checks. |
| Upload | No live checks or uploads in this phase | Check the selected December challenge's current slots, formats, deadlines and timezone. Browser upload or optional Orchestrate MCP. Review files and warnings before final confirmation. Follow AI interview instructions and deadline. |

Use [SUBMISSION.md](../SUBMISSION.md) for fresh staging, moving aside any earlier code archive and clean extraction. Exclude dataset, generated submissions, unrelated material including `codex/`, installed dependencies, environments, caches, builds, editor files, `.git/`, credentials, keys and sensitive configuration. Check archive listings and test reproducibility before upload.

### Development log and session export

1. [AGENTS.md](../AGENTS.md) requires one append-only UTF-8 LF `log.txt` beside it. Include a real ISO timestamped session start, actual harness/model metadata when available, checkout, branch, worktree and any parent agent. Note unavailable metadata. All worktrees and agents contribute to that same file. See [the documented retrospective start](PROGRESS.md).
2. Append a dated titled entry per turn with `User Prompt:`, `Agent Response Summary:`, `Actions:` and `Context:` in that order. Preserve the real prompt with private information removed. Record relevant visible calls, results and corrections. Label summaries, omissions and redactions. Reopen after the first development turn and verify session start, real content, labels and no placeholders.
3. [Trace instructions](../agent_trace_instructions.md) include planning, building, debugging and review across all used tools. Finish and close sessions before copying them. Select challenge-only structured exports by path, ID and timestamps. Include related subagent files and preserve relationships. On Windows check `%USERPROFILE%\.codex\sessions\` or custom `CODEX_HOME` for dated `rollout-*.jsonl`. Stage copies in fresh `agent-trace/codex/` and analogous tool folders.
4. Review staged copies, including tool outputs and attachments. Remove secrets, cookies, personal data and unrelated history. Exclude application/config/auth directories. Record redactions, missing history, readable-only or unavailable exports in the log. Preserve originals. Verify fresh `agent-trace.zip` contains `agent-trace/<tool-name>/`. This is the coding history, separate from the scored agent traces in `code.zip`.
5. Keep log, staged traces and generated submissions untracked. Confirm with Git status and archive allowlists. No repository ignore file was supplied at root.

## Architecture checks against current guidance

- **API.** A callable Python interface invoked by the CLI is our proposed realization of [SUBMISSION.md](../SUBMISSION.md#output-csv). The reviewed sources give no FastAPI or HTTP requirement and no published external harness signature. Document both CSV generation and independent evaluator commands. Validate a clean extracted run.
- **Unspecified cap.** An eligible null scope cap contributes no separate numeric inequality under the proposed policy. Preserve the null and justify it in traces. Verify the 73 affected requests against active limits, capacity, budget and all other rules. [The record analysis](DATASET_ANALYSIS.md#what-a-null-spending-cap-can-mean) distinguishes this assumption from literal zero.
- **Models and spend.** [The official guide](https://help.hackerrank.com/articles/3728112689-hackerrank-orchestrate?lang=en) permits model choice. No authenticated provider-specific or network guarantee was available. External calls require an agreed provider and data policy. Maximum High and the $50 cumulative budget are participant constraints. Enforce before dispatch and reconcile per-call receipts. See [DECISIONS](DECISIONS.md).
- **Live guidance.** The same guide gives a 50 MB per-file ceiling and general weights of 30% each for code, output and interview and 10% for transcript, which may vary by edition. Confirm actual uploads against the [December challenge](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working) or its selected live MCP context before finalization. The problem page required sign-in during public lookup.
- **Live checks and originality.** The [December event and FAQ](https://www.hackerrank.com/hackerrank-orchestrate-december26) provide the official submission and interview requirements. Verify them at release. Substantially similar ZIP contents can disqualify both entrants. Preserve original work and an honest development record. Verify files before irreversible final submission.

## Implementation and independent verification

[Module contracts](DETAILED_IMPLEMENTATION_BLUEPRINT.md) assign the planned implementation and direct tests. [Evaluator design](EVALUATOR_DESIGN.md) assigns separate reconstruction and mutation checks. [Readiness review](IMPLEMENTATION_READINESS.md) and [milestones](IMPLEMENTATION_PLAN.md) give the acceptance gates. Tool names, file-level trace schemas, validator severity and internal cost controls are proposals. The official CSV, reports, development history and packaging requirements above remain controlling.
