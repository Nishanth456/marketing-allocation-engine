# Are the Campaigns Working?

**Planning baseline · 12 December 2026 · main at 44cc3a7.** This directory is internal. It contains analysis and detailed planning documents only. No implementation or submission has been produced.

## The decision

For each of 500 independent budget reviews across 30 campaigns, tell the agency which existing client ad to book in which eligible placement, for how many USD, and why. Identify what could change the decision. The same client can ask a different question against a different slice of the archive. The performance figures are synthetic.

The agent must retrieve the shared brief, the specific request, delivery-level results, relevant creative and comparison evidence. It must turn that evidence into a plan. A separate evaluator must inspect the agent's actual retrieval, reasoning and final decision for every scored case. A correct CSV alone cannot demonstrate that.

### What counts as good judgment

1. Establish what the customer values. Optimize the requested qualifying event, count or net contribution. A click, form start, download attempt or scheduled demo can help explain a funnel. It earns credit only if it satisfies the outcome definition.
2. Check the evidence clock. The inclusive `as_of` governs which historical reports can be known. The booking deadline and any test result deadline govern what can happen next. Do not treat an expected settlement date as a result.
3. Check where the creative can run. Verify the client, actual ad, eligible scope including audience, channel, region and device, current signed terms and creative clearance. Check each constraint at its stated level. A cheap option can fail a returns ceiling or a verification floor.
4. Allocate the request's remaining money to supported options. Apply local, combined and ad-specific limits, inventory and booking rules. Leave the difference unallocated, identify the binding reason and state the evidence or clearance needed to release it.
5. Attribute effects conservatively. When only the language changed under valid assignment, a language comparison may be supported. When the CTA also changed, report the package effect. Propose an isolated change if useful. Keep future tests separate from rollout.
6. Link claims to source IDs and details. Show enough counts and spend to audit a ratio. Cite the actual line, image feature or original-video timestamp that matters.

### Worked decision from the release

In sample `case_01` the June 5 cutoff precedes the June 7 booking deadline. The [Starbucks brief](../dataset/campaign_briefs/starbucks.md) requires fulfilled first orders from qualifying new installs. The request has $180 remaining, even though the campaign total is $580.

| Placement and evidence | What changes the booking |
|---|---|
| Boston `scope_110`, `ab-test_01`, `delivery_01` and `delivery_02` | At $72 each, video has 12 orders and text 8 (`outcome-report_02` and `outcome-report_04`). Video costs $6 per order but fails at 3/25 uninstalls. Text costs $9 and passes at 1/25 (`secondary-report_01` and `secondary-report_02`). `ad-limit_01` caps text at $55. |
| Seattle `scope_29`, `delivery_03` and `delivery_04` | Video has 15 orders for $90 and 1/30 uninstalls (`outcome-report_06`, `secondary-report_03`). Text has nine orders but `secondary-report_04` is pending until June 8. The scope allows $110. |
| [Worked plan](../dataset/sample_output.csv) | $55 to Boston text and $110 to Seattle video leaves $15. The separate opening-shot test uses the phone and order-ahead line at 3–4 seconds (`video-segment_02`). The proposed test leaves the reported $15 unchanged. |

## Sources and precedence

All five root guides were read in full, including examples, platform-specific archive commands, export alternatives and review steps. Also read the referenced [JSON field guide](../dataset/output_json.md).

| Source | Use |
|---|---|
| [problem_statement.md](../problem_statement.md) | Governs agent and evaluator behavior, evidence, comparisons, required output and usage reporting. |
| [README.md](../README.md) | Quick start, independence of requests, output order, scoring dimensions, upload options and interview reminder. |
| [AGENTS.md](../AGENTS.md) | Checkout rules, append-only development transcript, run checks and current submission guidance. |
| [SUBMISSION.md](../SUBMISSION.md) | Specific artifact contents, clean staging, API generation, encoding, exclusions and final verification. |
| [agent_trace_instructions.md](../agent_trace_instructions.md) | Finished development sessions, tool-specific exports, privacy review and nested trace archive. |

### Conflicts, apparent conflicts and gaps

- **Development history.** The eight-file restriction applied to initial analysis only. The participant authorized `log.txt` during the architecture turn. It now contains the actual thread's session metadata, explicitly retrospective initial history and the current turn. The delayed start is disclosed in [PROGRESS](PROGRESS.md). Export completed planning sessions after closure.
- **Packaging.** README shows a shortcut over `code/*`. SUBMISSION explicitly requires clean staging, exclusions and a fresh ZIP. Stage the permitted contents of `code/`, preserving relative paths. Reports sit under `evaluation/` directly inside the ZIP. The problem's short heading `evaluation.md` is clarified by its own body and SUBMISSION.
- **Output.** The template is header-only and ends in CRLF. Use its column order and SUBMISSION's explicit UTF-8/LF rule. Map catalog `ad_id` to the field guide's `ad_variant_id`. Samples illustrate shapes. Add required forecasts, bounds and feasibility details even where examples omit them.
- **Run interface.** README gives `python3 code/main.py`, while AGENTS and SUBMISSION require running through the solution's API. No protocol or endpoint is supplied. Proposed interpretation is one callable agent API invoked by the documented command. Confirm any live server requirement before freezing the interface.
- **Economics.** The shared brief explains the campaign, total, testing allowance and success criteria. The specific review supplies its remaining budget, objective and signed exceptions. For example `case_36` requests net value for Target despite the brief's unit goal. Apply compatible rules together, document specific overrides and flag irreconcilable conflicts. Never carry spend between cases.

The local materials provide qualitative scoring dimensions without a task-specific point formula. [HackerRank’s guide](https://help.hackerrank.com/articles/3728112689-hackerrank-orchestrate?lang=en) gives general weights of 30% each for code, output and interview, and 10% for the transcript, subject to edition changes. It supports model choice. The participant caps API spend at $50 across this project with reasoning at most High. See [DECISIONS](DECISIONS.md) for data-sharing and cost controls.

The [official December page](https://www.hackerrank.com/hackerrank-orchestrate-december26) is the reference for official submission and interview deadlines. Verify applicable live requirements independently of the development milestones. The FAQ explicitly warns that substantially similar ZIPs can disqualify both entrants. The linked [challenge](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working) required login for access to its details. No authenticated runner protocol or provider-specific terms were verified.

## Where to look next

[Requirements and submission](REQUIREMENTS_MAPPING.md) · [Dataset and media](DATASET_ANALYSIS.md) · [Architecture](ARCHITECTURE.md) · [Evaluation](EVALUATION_STRATEGY.md) · [Dependency milestones](IMPLEMENTATION_PLAN.md) · [Decisions](DECISIONS.md) · [Progress](PROGRESS.md)
