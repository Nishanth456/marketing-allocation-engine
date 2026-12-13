# Who makes each decision?

**Approved direction, implementation pending.** Use one Python controller per review, immutable case state, a small registry of read-only evidence tools, and an optional direct model client for interpretation. Use Pydantic at boundaries. Use a separate evaluator process. No runtime agent framework or multi-agent handoff is needed for the observed workload. These are design choices. The [official task](../problem_statement.md#what-you-need-to-build) requires an agent with retrieval and creative inspection tools and a whole-agent evaluator.

## Framework comparison

These are architecture trade-offs, not speed measurements. The direct SDK column describes a single model call interface used without a workflow runtime. The proposed combination adds our controller around that client. The last column describes adopting a framework only for one part of the workflow.

| Criterion | LangChain agent | LangGraph | Direct model SDK alone | OpenAI Agents SDK | Google ADK | Custom Python controller | Python core with framework |
|---|---|---|---|---|---|---|---|
| Tool selection | Dynamic tool menu | Tool nodes and explicit edges | Model proposes, application dispatches | Function tools and runner | Function tools and agent dispatch | Allowlisted choices from open evidence needs | Framework dispatch inside a restricted node |
| Multi-step decisions | Model/tool loop | Graph loops | Caller implements loop | Runner loop and handoffs | Agent and workflow composition | Finite evidence loop then pure decisions | Two loop owners unless deliberately limited |
| Routing | Middleware and model | Conditional transitions | Caller logic | Runner, tools and guardrails | Graph or programmatic workflows | Explicit predicates and reason codes | Keep outer routing in Python |
| State | Agent state via graph runtime | Shared state and checkpoints | Caller supplies context | Run state, sessions | Session state and events | Immutable case snapshots | Translate domain state to framework state |
| Structured outputs | Pydantic and provider/tool strategies | Validate node boundaries | Native schema subset varies | Pydantic-backed function tools | Output schema and model compatibility checks | Strict Pydantic and typed records | Avoid two competing schemas |
| Recovery | Tool/model retry middleware | Node recovery and retry policies | Configure SDK retries and application policy | Handle runner and provider failures | Handle tool, model and workflow faults | One attempt owner with cost reservation | Disable nested retries |
| Observability | Optional tracing integrations | Graph events and optional LangSmith | Record requests and replies locally | Built-in traces require privacy configuration | Event history and observability integrations | Local, domain-specific evidence events | Join span IDs to case claims |
| Usage and cost | Normalize provider metadata | Meter each model node | Raw provider receipts | Request-level usage when supplied | Normalize model event usage | Explicit receipts and project ledger | Extra reconciliation across integrations |
| Human oversight | Approval middleware | Interrupt and resume | Caller gate | Runtime approval support | Tool confirmation | Approve configuration before runs, review exceptions afterward | Useful for persistent approvals |
| Reproducibility | Constrain dynamic loop | Explicit paths, isolate side effects | Pin model and validate responses | Bound context and handoffs | Isolate session IDs and tools | Stable case order, evidence and policy versioning | More versions and replay dependencies |
| Independent testing | Fake model/tool loop | Test nodes and trajectories | Stub transport | Stub runner or model | Test session/event handling | Inject readers and interpretation results | Test framework adapter plus core |
| Complexity here | Additional agent runtime | Graph and checkpoint lifecycle | Small adapter, little orchestration | SDK conventions and telemetry policy | Session, event and workflow lifecycle | Own routing and logs, few dependencies | Highest integration surface for one optional loop |

**Sources for framework capabilities.** [LangChain agents](https://docs.langchain.com/oss/python/langchain/agents), [structured output](https://docs.langchain.com/oss/python/langchain/structured-output), [retry middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in) and [human approval](https://docs.langchain.com/oss/python/langchain/human-in-the-loop) describe the higher-level loop. [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview), [routing and recovery](https://docs.langchain.com/oss/python/langgraph/thinking-in-langgraph) and [interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) support the graph alternative. Review [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/), [usage](https://openai.github.io/openai-agents-python/usage/) and [tracing defaults](https://openai.github.io/openai-agents-python/tracing/) before enabling it. Tracing can include inputs and outputs. Google documents [graph workflows](https://adk.dev/graphs/), [LLM agents](https://adk.dev/agents/llm-agents/), [confirmations](https://adk.dev/tools-custom/confirmation/) and [observability](https://adk.dev/observability/). For a new ADK design prefer graphs over [superseded templates](https://adk.dev/agents/workflow-agents/). Direct SDK comparisons and prices are in [the model design](LLM_AND_COST_DESIGN.md).

The installed distributions include LangChain 1.2.10, LangGraph 1.0.8 and Google ADK 2.3.0. OpenAI Agents was absent in the inspected Python environment. This inventory does not establish compatibility with current online documentation. No package was installed or exercised as an agent.

### Why one controller

The 500 requests are independent. Each has one cutoff, one budget and at most four distinct eligible delivered pairs before later checks. There is no requirement for persistent chat or multiple reviewers to negotiate an allocation. Separate planning, media and finance agents would duplicate context, create disagreements over the applicable revision and complicate shared spending control. Specialized functions can share the same verified facts. Parallel processing of independent cases, if later justified, still uses one owner per case.

A fully autonomous retriever could skip a secondary audit or select a visually appealing future record. A fixed batch of all media and all peer history wastes cost and blurs attribution. Choose **mandatory retrieval plus bounded follow-up**. A general agent framework becomes attractive if cases must pause across sessions for human approvals or support many interacting branches. LangGraph would be the first alternate for that requirement. A framework adapter still cannot replace the evidence ledger or independent evaluator.

## Controller state and choices

The workflow in [the implementation blueprint](DETAILED_IMPLEMENTATION_BLUEPRINT.md) is the normative sequence. The controller owns one `CaseState` with immutable identity, checklist, admissible facts, open issues, previous calls and decisions. The checklist distinguishes required, conditional, satisfied, unsupported with reason, and unresolved obligations. Examples are “validate Spanish routing floor”, “find actual served clip” and “test only on confirmed zero”.

1. Validate the request and shared brief, compile explicit asks and run the mandatory baseline. No model decides whether to fetch a control arm, spend limit or secondary review.
2. From signed text, measurement definitions, test membership and the question, build dependencies between obligations. Queue a required targeted read whenever its inputs exist. A model may propose a missing follow-up from the allowed menu with a supporting source span. A local rule can make exactly the same request.
3. Deduplicate calls by case and normalized arguments. Check admissibility before dispatch. Use the priority order under selection below and break ties by tool name and IDs. Capture the observation. Re-evaluate unresolved claims against the new facts.
4. Resolve required dependencies in topological order, including newly revealed prerequisites of a mandatory tool. Allow at most two further rounds of discretionary investigation. Each round may expand a finite chain of authorized dependencies. Stop when complete, when no new evidence is possible, or at the bound. Log the reason. A required fetch blocked by a technical limit is an evaluation failure. Never call an incomplete run a valid hold.
5. Freeze the evidence view. Compute, allocate, explain and validate. A disagreement with the model is resolved by rechecking sources and hard rules. Permissions never come from model confidence.

**Examples.** In `case_71` trial membership plus a placement note requires inspecting both cuts of the same JBL master. In `case_68` the named peer is outside the case and the goal must be compared before benchmarking. In `case_55` a settled zero enables a follow-up proposal. The identical wording of `case_260` does not trigger that test while pending. Record the chosen and skipped actions in each trace.

## Tool boundary

All ID sets are nonempty, distinct, authorized strings. `Reader` is constructed with an immutable `CaseKey` and release root. The controller injects identity and cutoff. A model cannot select another case, lower the authority threshold, change dates or supply SQL or a path. Operations below are project-defined interfaces, not provider API claims. `Rows[T]` means immutable source records indexed by primary key. `?` means nullable.

### Mandatory application operations

These are directly invoked functions, even when they are also recorded as tool events. All are read-only or pure. None requires inference.

| Name and owner | Input → output | Invoker and purpose | Missing, conflict or error |
|---|---|---|---|
| `read_requests` and `read_brief` in requests | Release root, split → ordered requests. Campaign ID → `CampaignBrief` | Batch and controller establish identity and attribution | Missing or duplicate key aborts input validation |
| `scopes` in evidence | Bound case → `Rows[Scope]` | Controller learns all audiences and ceilings | No case scopes is a dataset defect, empty ineligible scope is retained |
| `deliveries` in evidence | Scope IDs → `Rows[Delivery]` | Controller anchors historical spend | Preserve scopes without rows, reject foreign IDs |
| `catalog` in evidence | Delivered ad IDs → `Rows[Ad]` | Controller checks brand, source and creative | Missing served ad is a broken join. Blank path can mean text only |
| `outcomes` and `reviews` in evidence | Delivery IDs → `Rows[Outcome]` and `Rows[Review]` | Controller loads visible primary, funnel and all secondary series | Empty series unavailable. Preserve revision chains |
| `limits` in evidence | Pair keys → `Rows[Limit]` | Controller retrieves applicable and visible future terms | Missing ad cap imposes no invented limit. Conflicting permissions require review |
| `memberships` in evidence | Delivery IDs → `Rows[Assignment]` | Controller discovers comparison membership | Empty is valid unless the question requires a missing comparison |
| `resolve` in authority | EvidenceBundle and ClauseSet → `ResolvedEvidence` | Controller checks dates, windows and authority | Unknown status stays unresolved. Conflicting signed facts escalate |
| `calculate` in metrics | ResolvedEvidence, RuleSet and CohortPlan → `MetricSet` | Controller computes three objectives and rate bases | Undefined ratios remain null. Invalid negative bases fail |
| `assess` and `check_portfolio` in rules | Pairs, metrics and rules or portfolio and BookingProblem → eligibility and constraint results | Controller, then optimizer, verify local and combined rules | Unknown authorization blocks affected spend |
| `solve` in allocation | BookingProblem → `AllocationDecision` | Controller chooses the best feasible supported option | Solver failure prevents publication |
| `verify_claims` in recommendations | Row, claims, evidence and decision → validation issues | Controller enforces evidence links | Reject ungrounded claims and unresolved required answers |

### Selectable read-only tools

Only these four operations appear in the adaptive menu. The controller may require them automatically. Internal fetches reuse the same restricted reader. The model can suggest an operation but receives no credentials or direct database access.

| Tool and owner | Allowed argument schema | Result schema | When invoked | Model use and failure |
|---|---|---|---|---|
| `resolve_reference` in evidence | `{delivery_id?: ID, brand?: str, purpose: benchmark or inspiration}`, one selector required | `{matches: list of (role, ad, scope, deliveries, visible_reports, comparable_dimensions)}` | Named extract or relevant peer request | SQL only. Reject unrelated clients, unmatched brands and ambiguous numeric benchmarks |
| `expand_comparison` in evidence | `{comparison_id: discovered ID}` | `{members: Rows[Assignment], deliveries, ads, visible_reports, complete: bool}` | Visible test or missing member coverage | SQL only. Incomplete mapping blocks comparative credit |
| `played_segments` in evidence | `{delivery_id: admitted video ID}` | `{segments: Rows[Segment], intervals_ms, gaps, overlaps}` | Served-cut checks, engagement or timestamp requests | SQL and Python. Empty never implies the full video ran |
| `inspect_asset` in creative | `{ad_id: admitted ID, delivery_id?: ID, card?: positive int, interval_ms?: pair, cue: requested feature}` | `{observations: list[Observation], uncertainty, source_ids, interpretation_need?}` | A new visual, copy or audio fact could affect the answer | Local only inside creative. Controller handles optional inference separately. Refuse out-of-range or cross-delivery claims, mark undecodable input as an error |

The request itself can carry signed terms. A tool may return the text but cannot change eligibility. The inference adapter only interprets an approved evidence slice. The budget service reserves cost and the trace sink persists events. The writer alone publishes a CSV. None of those three effects is model-callable. The independent evaluator reads raw inputs through its own access path.

### Error and oversight policy

- **Evidence gap.** An unpublished review, missing measurement or inconclusive comparison is a fact to explain. Identify what would change the decision.
- **Execution defect.** Unexpected schema, unauthorized lookup, corrupt required media, invalid serialized plan or failed trace write is a hard failure. Retain diagnostics and rerun the corrected solution.
- **Interpretation uncertainty.** Narrow the issue to one cited fact or crop. If consequential and unresolved, mark for review. A conservative supported alternative remains available, but the evaluator must expose any unanswered requirement.
- **Approvals.** Obtain participant approval before implementation and for any external provider, payload and spend. No interactive approval for routine case decisions. Review flags feed improvements to the agent and tests. Do not hand-edit scored rows or accept human-supplied answers during a run.

## Executable control policy for the blueprint

**State transition.** The private controller operations in `campaign/api.py` are `next_action(CaseState) → Action or Stop`, `dispatch(Action, CaseContext) → ToolResult` and `observe(CaseState, ToolResult) → CaseState`. Only dispatch performs I/O. The state consists of immutable inputs, current evidence version, outstanding obligations with priorities and prerequisites, authorized IDs, validated facts, exclusions, issues, call history, remaining limits and next phase. Context injects capabilities and run configuration. The selector sees facts and remaining limits, never secrets or unrestricted database connections.

**Action schema.** `Action` carries tool name, version, obligation IDs, typed arguments from the tables above, prerequisite event IDs, reason, required flag and attempt number. A registry inside api binds each name to its argument/result types, authorization predicate, handler and retry policy. No dynamic imports or model-generated handlers. `ToolResult` carries its action key, disposition (found, empty, ambiguous, denied, transient_error or fatal_error), typed payload if any, source keys, digest, event ID, next evidence needs and optional usage IDs. Model interpretation is an internal dispatch with the same result envelope. Local inspection emits an interpretation need without reserving or charging funds.

**Selection.** After every observation rebuild the affected obligations. A required chain starts with an actual question, governing clause or comparison and can traverse reference or membership → authorized delivery facts → played segments → asset inspection → validation. The controller can skip media when literal text and numeric limits settle the obligation. It must still inspect any cue required for the requested explanation, even for a rejected ad. Derive a preliminary status from resolved records for conditional triggers, then recompute final metrics on the frozen view. Keep any optional inference suggestion only when linked to an existing unmet obligation and validated against authorized selectors. Choose ready mandatory checks first, followed by unresolved decisions that can change eligibility, ranking, attribution and finally presentation. Break ties by stable tool name and normalized arguments. Reuse one verified result for multiple obligations.

**Progress and termination.** Count distinct normalized actions by CaseKey, release and policy, tool, arguments and actual input evidence digests. A call with unchanged inputs cannot be retriggered by a changed explanation. On new evidence, invalidate only dependent selections, groups, checks and claims, increment the fact version, and resolve authority again. A refusal or duplicate does not count as progress. The initial mandatory closure and each of two optional rounds run only over finite authorized IDs and cues from the case. Set a proposed additional ceiling of 128 logical selectable reads per case across all rounds, including mandatory ones. Test with the largest sample and review any exhaustion before release. A mandatory chain never consumes an optional round just to reach its next dependency. Log satisfied, confirmed absence, no progress, bound reached or defect. Missing optional information ends that branch. Exhausting a bound with a required read outstanding fails the run. Unknown hard permission blocks the affected spend.

**Recovery and audit.** Validate output type, membership, dates, source digests and temporal scope before accepting any result. Record a start event and linked terminal event even on failure. Retry an idempotent read once on a classified transient I/O error with the original selector. Never retry corruption, invalid authority, schema or scope. Reject an invalid suggestion before I/O and continue the deterministic route. An executed unauthorized read fails the run. Only inference owns provider retries, limited to one retry or escalation per task and four dispatches per case. These are engineering safeguards. The controller never wraps that call in another retry. A failed trace or mandatory read cannot become a client hold.

**Agent acceptance tests.** In `case_71` a membership reveals a required second cut, so inspect both, even with optional rounds disabled. In `case_33` the peer name yields multiple matches. Use the first-order and free-delivery wording to identify `ad_91` and distinguish `ad_88`. In `case_55` versus `case_260` change the triggering count from settled zero to pending and verify the follow-up proposal switches off. Inject repeated suggestions, an unauthorized ID, an empty read, a transient failure, a changed source digest and a loop limit. Assert the tool trajectory, the stop reason and the plan, then verify the same required coverage with inference disabled.
