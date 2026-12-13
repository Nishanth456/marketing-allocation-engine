# M7 controlled live smoke test readiness

**Status** Reviewed for offline preparation on December 12, 2026. Effective inference is off. No live request, configuration change, credential disclosure, application ledger or M8 work occurred. The runner requires separate approval before execution.

## Pre-flight results

- The configured model is `gpt-5.4-mini-2026-03-17`. The dedicated application key is present in the ignored `.env`. No application environment overrides were present. The price version, rates and externally incurred prior spending are unset. The current general application configuration permits one retry and is intentionally unsuitable for this smoke check.
- The M7 loader accepts the application-specific variable with process precedence. The smoke runner refuses every `CAMPAIGN_INFERENCE_*` process override, so its settings and key must come from `.env`. The SDK receives the dedicated credential explicitly, uses the pinned public OpenAI endpoint, omits organization and project overrides, and disables SDK retries, redirects and environment proxies. It has no development-key or generic `OPENAI_API_KEY` fallback.
- The [mini model card](https://developers.openai.com/api/docs/models/gpt-5.4-mini) confirms the applied snapshot, Responses endpoint and Structured Outputs capability. SDK 2.21.0 and HTTPX 0.28.1 are installed. The adapter uses strict JSON Schema and then verifies the returned structure and exact supporting text independently. The runner locks the reviewed prompt and schema by SHA-256. No live endpoint, key validity or account access has been tested.
- The interpreter requires file activation, per-task and per-fact permission, screened text and a valid ledger reservation. It rechecks effective settings immediately before dispatch and returns an unused reservation if it has not called the provider. A valid HTTP result is still subject to schema and provenance checks. Transient and terminal failures are classified separately. For this smoke check both retry mechanisms are off.
- The ledger commits its reservation before invoking the adapter. The fixed run and case IDs and one-attempt case limit prevent a second reservation on the same ledger, including contention with another runner. Charged estimates, verified provider charges and unreconciled exposure are separate. A timeout, interruption or missing billable data keeps corresponding unknown exposure. Authenticated account activity outside this ledger is beyond its control.
- Neither the runner nor the preview loads a dataset, file attachment, customer record or challenge excerpt. The actual call will include the synthetic question and one 24-character synthetic excerpt, along with the fixed instruction, schema and synthetic identifiers. The exact source mapping stays local. Logs and execution reports omit credentials, raw responses and input text. `--preview` prints only the reviewed synthetic request and its configuration.

## Exact request and controls

```json
{"cue_id":null,"facts":[{"excerpt":"Only after audit clears.","frame_or_card_id":null,"id":"smoke_fact"}],"question":"What condition does the fixture state?","reads":[],"route":"clause","subject_ids":[]}
```

The JSON line above is the exact `input` string. The full noncredential request body, including the locked instruction text and schema, is available offline from the repository root.

```powershell
./.venv/Scripts/python.exe -B code/m7_inference_smoke.py --preview
```

| Control | Reviewed setting |
|---|---|
| Run, case and fact | `m7-synthetic-smoke-01`, `m7-smoke-synthetic`, `smoke_fact` |
| Provider and model | OpenAI Responses, `gpt-5.4-mini-2026-03-17` |
| Endpoint | `POST https://api.openai.com/v1/responses` |
| Request options | Standard tier, `reasoning.effort=none`, temperature omitted, 256 maximum output tokens, tool use off, no automatic truncation, `store=false` |
| Transport | 20-second HTTPX transport timeout, zero SDK retries and zero application retries |
| Local limits | One case attempt, 8,000 combined input bytes, $0.31 case and pilot-stage caps, existing $95 planned project ceiling |
| Conservative reserve | $0.301152 at most for this attempt. The ledger prices 400,000 potentially billable input tokens at $0.75 per million and 256 output tokens at $4.50 per million. Actual synthetic input is much smaller. |
| Pricing reference | `openai-standard-2026-12-12`. The published cached input rate is $0.075 per million. [OpenAI model pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini) |

## Manual checks and future command

Complete these checks only after receiving separate approval for one live attempt.

- Verify in the provider dashboard that the dedicated application credential belongs to the intended project, has access to Responses and the mini snapshot, and has available quota and billing. Confirm the applicable standard-tier prices, provider-side limits, and adequate capacity for the local reservation. Do not use the development credential. Keep other application inference clients stopped during the smoke window so usage can be attributed.
- Confirm the cumulative external spend baseline for this project. The last participant-reported estimate was approximately $18.50. Enter the verified figure under `CAMPAIGN_INFERENCE_PRIOR_SPEND_USD` in `.env`. Enter the exact remaining file settings shown by the preview. After approval, activate the two flags for the smoke window, then restore `CAMPAIGN_INFERENCE_MODE=off` and `CAMPAIGN_INFERENCE_AUTHORIZED=0` when the window ends. Do not print or copy the key. Do not clear the ledger to allow a repeat.
- Verify provider data controls for the project and that the approved test contains synthetic text only. `store=false` disables later retrieval of the response. Default abuse monitoring can retain data up to 30 days, and account-specific caching and retention terms may apply. This smoke test does not authorize subsequent challenge-data transmission. [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)
- Once the approved settings are in `.env`, run the following command once from the repository root. Use the preview again if the prompt, schema, SDK or other reviewed implementation details changed.

```powershell
./.venv/Scripts/python.exe -B code/m7_inference_smoke.py --execute
```

## Success, failures and reconciliation

- Pass requires exactly one attributable, successful ledger entry, a grounded condition on the synthetic excerpt, matching request and schema digests, the pinned model, response request ID, latency, and known provider input, output and total counts. No calls are made to obtain a billing receipt. The console prints sanitized metadata and estimates. The ledger stores the attempt ID used as the client request ID and, when returned, the provider request ID. [Request IDs and timeout diagnostics](https://developers.openai.com/api/reference/overview#supplying-your-own-request-id-with-x-client-request-id)
- Verify that input plus output equals total tokens, and that the local uncached estimate and ledger exposure equal input × $0.75 plus output × $4.50 per million. If the cached count is reported, also calculate the standard list-price estimate using the lower cached input rate for those tokens. The response can include tokens without a monetary charge. Leave verified provider charge unset unless actual billing evidence can be attributed to this attempt. Compare the dedicated project's provider Usage and Costs views with the run time, model and request IDs. Delayed or aggregate-only billing data cannot establish an exact per-request charge.
- Spending or configuration denial yields zero dispatches. Timeout, interruption, provider error or refusal, malformed output, or missing required usage makes the outcome failed or inconclusive. Retain and inspect the ledger entry. Never repeat a recorded attempt. A timed-out request may have reached the provider, and a parse failure can still be billable. Unknown cached counts remain unknown and leave the cached-rate estimate unset. A cached count is optional for the independently reconciled local uncached estimate.
- The transport timeout is not an end-to-end deadline. Revocation blocks new attempts but cannot recall a request already sent. A successful structured response is not guaranteed. If the test fails, review the recorded request IDs, ledger exposure and provider data before deciding whether a different, separately approved check is appropriate.
