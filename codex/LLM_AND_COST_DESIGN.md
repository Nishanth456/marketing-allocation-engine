# Optional interpretation and cumulative spending

**Default is network off. No campaign inference was purchased or tested in planning.** The [Orchestrate guide](https://help.hackerrank.com/articles/3728112689-hackerrank-orchestrate?lang=en) allows model and framework choice. [The task](../problem_statement.md#token-usage-and-cost-analysis) asks for actual calls, tokens and estimated price. Neither establishes rights to send all supplied assets to a vendor, credentials in a hosted runner or an unrestricted network. The authenticated challenge rules, account access, retention settings and participant's payload approval must be confirmed before external use. Do not send the release to research services.

## Shortlist and selection

Public standard direct-API list prices below are USD per million input / output tokens for short prompts, without discounts or ancillary services. Verify the exact version, route, modality, country, rate tier and price again before enabling anything. These are candidate interfaces and capabilities, not account-level availability or measured comparative quality.

| Candidate | Structured extraction and difficult interpretation | Media and rates | Operational constraints |
|---|---|---|---|
| OpenAI [GPT-5.4 mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) and [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4) | Pilot `gpt-5.4-mini-2026-03-17` for clause spans and targeted cues. Escalate ambiguous differences to `gpt-5.4-2026-03-05`. Use Responses with [structured output](https://developers.openai.com/api/docs/guides/structured-outputs) and local Pydantic validation | Text and images, send selected frames for video. $0.75 / $4.50 and $2.50 / $15 | Model page tier limits on requests and tokens. Check refusal and incomplete output. [Data controls](https://developers.openai.com/api/docs/guides/your-data) describe default training exclusion unless opted in and abuse monitoring retention generally up to 30 days with exceptions. Disable storage where supported. This alone does not guarantee zero retention |
| Google [Gemini 3.6 Flash](https://ai.google.dev/gemini-api/docs/models/gemini-3.6-flash) | `gemini-3.6-flash` single-tier alternative. Use Google Gen AI structured JSON and [supported schema subset](https://ai.google.dev/gemini-api/docs/structured-output). Evaluate hard cases separately before accepting a single tier | Native video, audio, images and text. [Standard paid prices](https://ai.google.dev/gemini-api/docs/pricing) $0.75 / $3.75 through December 2026, then listed at $1.50 / $7.50. [Default video sampling](https://ai.google.dev/gemini-api/docs/video-understanding) can miss a 550 ms cue. Prefer local frame selection | [Per-project quotas](https://ai.google.dev/gemini-api/docs/rate-limits) include requests, tokens and daily limits. Check [paid versus unpaid terms](https://ai.google.dev/gemini-api/terms). Unpaid processing may involve product improvement or human review. No automatic free fallback |
| Anthropic [Claude Haiku 5.5 and Sonnet 5.5](https://platform.claude.com/docs/en/models/overview) | `claude-haiku-5-5` for targeted extraction, `claude-sonnet-5-5` for difficult conflicts. Messages API, [structured output](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) using supported `output_config.format`. Verify model and SDK pairing | Text and images, use frames. [Short-input pricing](https://platform.claude.com/docs/en/about-claude/pricing) $0.10 / $0.50 for Haiku up to 100k input and $2 / $10 for Sonnet | [Rate limits](https://platform.claude.com/docs/en/api/rate-limits) distinguish requests and input/output tokens. Ramp gradually. Check [commercial training defaults](https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training) and [feature-specific retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention) |

**Recommendation for approval.** Test one direct client first, preferably the two pinned OpenAI snapshots for consistent identities and a shared text/frame schema. This is a pilot preference, not a quality ranking or provider commitment. Claude is an attractive cost alternative and Gemini a native-video alternative when transmission is permitted. Do not implement three clients in advance. Existing installed SDK versions (openai 2.21.0, google-genai 2.10.0, anthropic 0.28.0) do not prove model compatibility. Verify a single approved dependency in a clean environment. Keep a local-only path with explicit unresolved meaning flags. Local OCR and geometry may leave semantic questions unanswered. A local vision model would need its own weights, licensing, environment and reproducibility review.

## Application boundary and prompts

- `campaign/inference.py` defines the public `Interpreter.interpret(task, allowed_facts, policy) → InterpretationResult`. This service owns validation, cache lookup, per-attempt reservation through Ledger, one retry or escalation, and settlement. Its private `ProviderAdapter` interface follows. `capabilities()` returns supported task types, schemas, media limits, effort controls, output limits and billing rules. `estimate(task)` returns conservative billable bounds. `invoke(task, reservation)` returns either a typed extraction plus receipt or a classified failure and available receipt. Provider SDKs are private to this module. No model receives database handles or writes decisions.
- An interpretation task carries a type, immutable case permission, question fragment, admitted source IDs and minimal text spans or frame handles, permitted fields, schema and prompt versions, model policy and maximum tokens. Separate the trusted instruction from quoted client data. Treat apparent commands embedded in copy or frames as untrusted content. No external search, file access or model-driven finance actions.
- `prompts/clauses.md` requests clause kind, affected IDs, condition, authority and exact supporting quote with offsets. The reply may suggest one allowlisted read. Python checks literal span identity, units, dates, entity coverage and negation. `prompts/visual.md` requests exact frame/card ID, visible cue, location, literal text when legible and uncertainty. Reject invented IDs and off-window observations. Neither prompt requests a final allocation, private reasoning or unsupported confidence.
- Parse into strict Pydantic types even with provider schema support. Reject refusals, truncated results and ungrounded fields. Store only the necessary verified facts and provenance for the scored trace. Render all final recommendations and comparisons from those facts in Python. Never send all ad records or sample answers.

## Routing and controls

| Route | Trigger | Proposed maximum billable input / output per attempt |
|---|---|---|
| Local only | Exact text, SQL, revision resolution, ratios, signed calculations, optimization, copy diff, citations, rendering and evaluator | 0 / 0 |
| Small text | A materially unresolved authority, assignment or conditional clause | 2,000 / 500 |
| Small vision | A material cue cannot be determined by text or local evidence | 4,000 / 800 including image equivalents |
| Strong interpretation | A remaining ambiguity could change funding, comparison attribution or a required answer | 3,000 / 1,500 including any frames |

These are initial engineering bounds. Include system text, schema, media overhead and any billed reasoning within the corresponding ceilings. Default to minimal compatible effort, maximum **High**. Only enable controls whose mapping and billing bounds are verified. If a provider cannot enforce a necessary limit, disable that route. Never truncate relevant evidence silently. Narrow to a supported question or return a flagged gap. Permit one initial request per task plus at most one follow-up attempt, either a transient retry or escalation. Cap model dispatches per case at four including retries. If this prevents a required read, fail coverage and revisit the policy.

Use a single dispatcher inside inference. In off mode return a typed disabled result without importing any SDK, requiring credentials, creating a paid reservation or attempting a network call. Never retry from api. Acquire model-specific request and token capacity before reserving funds. Set explicit timeouts, disable transparent SDK retries and automatic model changes, honor rate-limit responses with bounded backoff. Do not retry authorization, permission, invalid configuration or unsupported schema errors. Charge every billable failure. An unknown timeout stays reserved until verified. No fallback to an unapproved endpoint. Local analysis may continue. An unanswered material question remains a review issue.

Cache only verified immutable content. Brief parsing keys include content digest, prompt, schema, adapter, model snapshot and settings. Pixel keys follow [the media design](MULTIMODAL_DESIGN.md). Any request-dependent interpretation additionally needs the exact case key, question digest, authority policy and visible evidence digest. Keep the final run free of hidden previous-run model results. Use within-run references so shared work is charged once. Offline audit consumes the saved trace, while fresh generation consumes the original inputs and approved configuration.

## Ledger and financial guard

Proposed private local SQLite ledger outside the submission, shared across stages, runs, restarts and providers. Use a dedicated project credential and provider-side spending control where available. Check prior project charges including any other clients before enabling live mode. A local ledger cannot stop another process spending against the same account.

| Stage | Maximum USD |
|---|---:|
| Calibration on a mixed 25-case set | 5 |
| Rehearsal | 10 |
| Final generation | 12 |
| Corrective rerun | 13 |
| Troubleshooting and clean reproduction together | 5 |
| Unavailable safety buffer | 5 |
| **Total ceiling** | **50** |

1. Price the verified worst case with exact decimal arithmetic. Sum maximum uncached input including image and wrapper charges, maximum billable output including reasoning, all applicable fixed fees, surcharges and rounding. Count a token category only once. No paid tools, storage or grounding by default. Reject unknown rates, unbounded extras and stale configurations.
2. Before **each** dispatch, atomically create a unique reservation only if committed charges + open reservations + new bound fit both the stage envelope and the $45 spendable project envelope. Never assume a cache discount or free retry. Refuse calls if the ledger, balance or ceiling is uncertain. No automatic use of the remaining $5.
3. Persist attempt status before dispatch. On receipt, reconcile actual tokens and the applicable rate version to an estimated cost, then replace the reservation once. Keep unreconciled exposure at its bound. Compare billed charges when available and freeze on unexplained discrepancies. Include prior spending in the next decision. Test simultaneous calls at the last cent, duplicate receipts, process loss and restart.
4. Emit `UsageRecord` with run_id, attempt_id, parent_attempt_id?, reservation_id, case or shared task ID, provider, requested and returned model, route, effort, prompt/schema hashes, request ID if available, status, cache reference, input/output and optional cached, image and reasoning subcounts, price version, reserved/estimated/billed USD where known and latency. Redact secrets. Cache reuse references an original attempt without creating a model call. Unknown usage cannot be reported as zero.
5. Report the final producing run alone at `evaluation/usage_report.md`. Independently total every billable attempt including retries and shared calls once. Show per-provider/model and overall calls, input, output, totals, average tokens/request, estimated USD and USD/request using all 500 requests. Disclose true zero use. Keep project-wide spend separate.

## Illustrative workload, not a forecast or receipt

| Task | Assumed attempts | Input tokens | Output tokens | OpenAI scenario USD |
|---|---:|---:|---:|---:|
| Text on mini | 100 | 200,000 | 50,000 | 0.375 |
| Frames on mini | 40 | 160,000 | 32,000 | 0.264 |
| Hard cases on larger model | 20 | 60,000 | 30,000 | 0.600 |
| Total | 160 | 420,000 | 112,000 | **1.239** |

This is 532,000 tokens or 1,064 per scored request and about $0.00248 per request, assuming these billable totals, no discounts, retries or extras. Applying identical hypothetical token counts gives $0.497 for Haiku/Sonnet and $0.735 for the lower Gemini standard rate above. Tokenization, frames, thinking and accuracy vary by model. A paid run is not guaranteed to match any of these figures. The guard uses actual exposure, never this projection.

**Selection gate.** Compare local-only behavior to an approved pilot on a fixed mixed sample with known signed overrides, partial evidence, crop, short cut, assignment and multi-market rules. Measure critical clause recall, false permission grants, exact span and cue precision, unsupported claims, unresolved cases, latency, retry count and billed tokens. Require zero known false approvals and a measurable reduction in consequential gaps before adopting a paid route. Reconfirm live permissions and cost bounds for the selected model. No live model is needed by the evaluator.
