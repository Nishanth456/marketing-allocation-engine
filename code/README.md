# Campaign decision agent

The campaign API and CLI can publish an offline batch with verified CSV rows, case traces and a run manifest. Configuration validation remains read-only. The optional M7 interpretation service and its private usage ledger are separate from this offline workflow.

## Setup and verification

Use CPython 3.12. From the repository root in PowerShell, create a private virtual environment and install the pinned requirements.

```powershell
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r code/requirements.txt
./.venv/Scripts/python.exe -m pip check
./.venv/Scripts/python.exe -B code/main.py --help
./.venv/Scripts/python.exe -B code/main.py --config code/config.example.toml --validate-config
./.venv/Scripts/python.exe -B code/main.py --split sample --validate-config
./.venv/Scripts/python.exe -B code/evaluation/main.py --split scored
./.venv/Scripts/python.exe -B code/evaluation/main.py --split sample
Push-Location code
../.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q tests
Pop-Location
```

On POSIX, use `python3.12` to create the virtual environment and use `.venv/bin/python` in place of `.venv/Scripts/python.exe`. Package installation needs a package index or a local wheel directory. Once installed, imports, CLI help, configuration validation and tests work without network access or API credentials.

The application uses Pydantic for contracts and Pillow and PyAV for local media. The optimizer and the independent evaluator input audit and synthetic booking oracle use standard-library arithmetic. Pytest and its dependencies support tests. The requirements file pins both direct and transitive dependencies.

## Configuration

Default paths resolve from the entry file, so calling the CLI from another directory has the same defaults. Explicit relative paths resolve from the caller's working directory. CLI path and split options override values in TOML.

| Split | Request file under the dataset directory | Default CSV path | Default trace path |
| --- | --- | --- | --- |
| scored | `marketing_requests.csv` | `output.csv` | `code/evaluation/traces/` |
| sample | `sample_marketing_requests.csv` | `.runs/sample/sample_output.csv` | `.runs/sample/traces/` |

Use `--dataset`, `--output` and `--run-dir` for a different checkout layout or a validation fixture. Tests use temporary directories for custom destinations. Validation checks resolved paths for overlap, keeps each split away from the other split's default destinations and requires a fresh CSV path and an absent or empty trace directory. Choose distinct custom paths for each split. Validation itself reads configuration and checks filesystem paths without loading request content or writing files.

The configuration CLI carries the offline run policy and rejects live batch mode. The separate M7 interpreter also defaults to `off`. Its environment settings, case permission and evidence admission are described below. Accepted efforts range from `minimal` through `high`. The project ceiling is $100, with $95 for planning envelopes and the existing $5 held back.

The sample TOML exposes `omit_missing` and `block_missing` for eligible null caps and `linear_when_supported` and `explicit_only` for projections. The rule compiler, metrics and optimizer apply these settings when supplied the corresponding `Policy`. The scored-run settings and authenticated submission execution protocol are still open.

## Case-binding API

Use `campaign.api` with `code/` on the Python import path. Gate A opens one selected split for local case binding. For example, from the checkout root in a Python process with that import path:

```python
from pathlib import Path

from campaign.api import BindingError, plan_case, run_batch
from campaign.contracts import RunConfig

config = RunConfig(
    dataset=Path("dataset"),
    split="sample",
    output=Path("scratch/gate-a/plans.csv"),
    run_dir=Path("scratch/gate-a/traces"),
)

try:
    with run_batch(config) as batch:
        context = batch.bind(batch.case_ids[0])
        bound = plan_case(context.binding.request, context=context)
        evidence = context.collect_evidence(bound.key)
except BindingError as error:
    print(error.diagnostic.code, error.diagnostic.detail)
```

In Gate A, `run_batch` returns a context-managed batch and `plan_case` returns a typed `BoundCase`. The binding carries the exact release request and `as_of`, its campaign brief, the literal clauses and a fingerprint of the eight SQLite files. Pass an independently supplied `MarketingRequest` to `plan_case` to verify that its complete contents agree with the release row. The batch reads the selected split in file order and reuses one read-only SQLite store on its owning thread. Open a fresh batch in another worker. Each case context has its own evidence reader and reference state. Closing the batch ends all reads through its contexts.

`collect_evidence(bound.key)` returns the canonical scoped bundle. `resolve_reference(bound.key, selector)` accepts a typed `ResolveReferenceArgs` and applies the existing literal authorization, campaign, role and cutoff checks. `BindingError.diagnostic` provides fixed codes and messages for invalid inputs, missing briefs, case mismatches, denied evidence, unsafe paths and unavailable resources. It omits caller-supplied values. Keep the input release static for the lifetime of the batch.

The API runs offline with a disabled interpreter and skips environment configuration and the private ledger. It validates prospective destinations without creating them.

## Bounded evidence investigation

Create a `campaign.orchestration.CaseInvestigation` from a bound context. It collects the mandatory M3 baseline and starts an in-memory event history. Enqueue a `campaign.tools.ReadRequest` with a typed `ResolveReferenceArgs`, `ExpandComparisonArgs`, `PlayedSegmentsArgs` or `InspectAssetArgs`. Each request can link its obligations and previously admitted prerequisite events. For a prospective crop or full render, pass the requirement ID. The dispatcher derives the requirement from current evidence and checks the exact case and pair. The caller supplies the IDs and reason for each read.

`step()` selects required reads first. Complete them before opening an optional round with `begin_optional_round()`. Newly queued required reads can preempt an active round. The controller admits at most two optional rounds and stops opening rounds after one yields no new evidence. A case defaults to 128 distinct selectable reads and one retry for transient local I/O. Logical read identity includes the bound case, release and policy, selector, relevant input evidence and render requirement. Duplicate requests link to the original observation and preserve their own obligation IDs.

The default deadline is ten seconds for the baseline or each logical read, including any retry. `InvestigationLimits` can set a shorter timeout, a timeout of up to 60 seconds, or smaller read and round limits. SQLite uses a bounded busy wait and progress checks. Media checks the deadline between assets and decoded frames. An in-flight native or filesystem operation can return after the deadline. The dispatcher discards late results and their admissions and never retries a timeout.

Each result keeps typed payloads or failure dispositions, source keys and causal event links. Empty and ambiguous results retain a gap. Ambiguous benchmarks do not admit candidate deliveries for subsequent reads. Evidence for admitted peer playback stays in a separate segment result. `freeze()` returns an immutable snapshot and blocks later reads through that investigation. Queued or technically failed required reads block freezing.

## Offline deterministic evaluation

Call `campaign.api.evaluate_case(request, context=context)` from a bound case. It returns either a `CaseDecision` with an exact `AllocationDecision` and supporting records or a `DecisionFailure` with a typed diagnostic. The case-binding API remains available through `plan_case`. Both routes use the selected release split.

Gate C uses the baseline to identify the primary and secondary evidence, eligibility terms, stated test triggers and visible comparisons. It follows literal reference selectors and recorded memberships, retrieves needed served segments, and binds creative reads to the relevant placement and authorities. Each obligation records its reason, source keys and result event. Historical creative observations and approved prospective renders have separate targets. If a benchmark lookup is ambiguous, a uniquely described creative can support local inspiration while the benchmark remains unresolved.

After the evidence freezes, the decision path verifies identity and the read-result digests, resolves authority, checks the admitted render, and invokes the existing cohort, metric, rule and optimizer modules. The result retains pending, zero and unavailable measurements and the optimizer's exact cents, assumptions, checks and held cash. Optimizer and required-read failures carry diagnostics without an allocation. Use `InvestigationLimits` or `node_limit` to exercise bounded failures in offline fixtures.

## Evidence-backed recommendations and proposed tests

Pass the outcome of `evaluate_case` to `campaign.api.recommend_case(decision)`. It composes an immutable `CaseRecommendation` in memory from the frozen Gate C evidence. A Gate C failure passes through with its original diagnostic, and a composition failure returns a `RecommendationFailure`. No evidence is fetched and the financial engines do not run again.

The recommendation retains the original allocation and hold. Each allocation explanation cites the placement, metric basis and checks. Historical comparisons retain recorded arm IDs, assigned and excluded deliveries, observed context, and the existing component or pooled measurements. Confounded or incomplete comparisons carry explicit limits. Creative entries preserve the asset digest, crop or original-file playback windows, view and verified or unverified observations. Keyed citations resolve to admitted read events and exact request or brief clause spans where available.

`TestTerms` carries the two arms, common base and controls, switch rule, quote, eligible roster, throughput, schedule, reporting lag and any supplied allowance and deadlines. A `TestFeasibility` evaluates those checks independently using Gate C held cash. Per-arm prices and one-time fees are counted once, and parallel delivery uses the slower arm. The readout incorporates delivery and reporting days. The program ceiling and verified remaining allowance have separate checks. When either the cash floor, inventory or dates cannot be fully supported, the proposal retains an unresolved status. A known failing check makes the option infeasible. An earliest-clearance schedule describes the earliest quoted date. Every proposal has `authorizes_spend=False`.

## Gate E wire projection and traces

Use `campaign.trace.build_case(decision, run_binding)` with the Gate C result and a `RunBinding` carrying the run ID, split, selected request-file digest, release digest, evidence database fingerprint and policy digest. The result is a `CaseEnvelope` with the validated `PlanRow`, exact eight cells, and a versioned trace. A failed outcome goes to `build_failure`, which produces a diagnostic without a CSV row. These functions operate in memory.

`campaign.writer.csv_bytes` emits the exact eight columns in input order as UTF-8 with LF record endings. The five JSON cells use arrays of objects, including `[]` when empty. Decimal values appear as exact JSON numbers. Required nulls and explicitly supplied optional nulls survive parsing. Omitted optional fields stay omitted. Monetary amounts retain cents, and held cash prints two decimal places. `parse_csv` verifies the header and row shapes, rejects duplicate cases and keys, and can check expected case order. Rates and USD metric ratios use the plan's provisional two-decimal half-up display. Whole-count fields carry only integers. Unrepresentable fractional forecasts stay exact in the trace and can be cited in rationale.

`trace_text` and `parse_trace` handle the detached envelope. The validator hashes the frozen evidence index, links each material field or array entry to an admitted event and value digest, and checks the case, request, exact row, recorded optimizer result and whole-envelope integrity. `verify_case` can also check externally supplied snapshot and envelope digests. Keep producing-run anchors separately to detect coordinated rewrites and rehashes. The independent evaluator can inspect the JSON and replay evidence in its own process.

`associate_run` binds ordered case and failure envelopes to their producing run and sanitized M7 receipts. Each actual receipt must link to inference events and the correct owner. Offline associations have empty usage and the digest of an empty receipt stream. Identified secrets in operational metadata are redacted. A credential in a required public value or evidence span blocks serialization. The boundary reads no credentials and creates no artifacts.

## Offline batch publication

Run a sample batch from the checkout root with fresh paths. This command uses only local inputs and does not load `.env` or make provider calls.

```powershell
./.venv/Scripts/python.exe -B code/main.py --run --split sample --dataset dataset --output .runs/sample/gate-f/plan.csv --run-dir .runs/sample/gate-f/traces
./.venv/Scripts/python.exe -B code/evaluation/main.py --split sample --dataset dataset --run-dir .runs/sample/gate-f/traces
```

The importable equivalent is `campaign.api.publish_batch(config, run_id=None)`. It returns a `RunManifest` and raises `campaign.publication.PublicationError` with a typed diagnostic on failure. The existing `run_batch(config)` still opens a case-binding context for in-memory work. A run ID is generated when omitted. Supply the same safe ID through the API or `--run-id` for an exact replay with the same inputs, policies and runtime.

The batch emits the plan CSV and writes `cases.jsonl`, an empty offline `usage.jsonl`, and `manifest.json` in the trace directory. The case lines use the Gate E envelopes and follow input order. The manifest hashes the selected raw request CSV, its bound briefs, the eight evidence databases, and the media admitted through case inspection. The case trace's release digest binds the request file, databases and briefs. Admitted media have content digests in the frozen evidence and manifest. The manifest also records portable config, policy, source, dependency and prompt fingerprints. The other split's request file, worked answers, submission template and private ledger are outside the producing set.

A single writer reserves both destinations, stages on each destination's volume, and reconciles the staged CSV, detached case envelopes and receipt stream before installation. `manifest.json` is the last completion marker. Use `campaign.publication.read_publication(output, run_dir)` to check the complete set and its digests. The separate evaluator command above checks manifest identity against the selected requests. Evidence replay and production verdicts are later milestones.

A technical case failure returns a diagnostic and no completed batch. An interruption during installation can leave a CSV, traces or writer reservations behind. Intake rejects a set without a valid matching manifest. Recover using a new CSV and trace directory after diagnosing the failure. Keep prior completed sets intact.

## Sample acceptance check

From `code/`, run `../.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q -s tests/test_samples.py`. Use `../.venv/bin/python` on POSIX. The check publishes all 37 sample rows to temporary paths in a guarded offline CLI process and replays them through the API in memory. It verifies exact CSV bytes, every normalized case trace, manifest digests and empty inference usage. The separate evaluator process checks the request identities and manifest binding. The test prints phase timings and summarizes the retained review cases and evidence gaps.

## Independent decision audit

From the checkout root, audit an existing sample publication using a fresh report directory.

```powershell
./.venv/Scripts/python.exe -B code/evaluation/main.py --split sample --dataset dataset --output .runs/sample/gate-f/plan.csv --run-dir .runs/sample/gate-f/traces --report-dir .runs/sample/gate-f/review
```

The evaluator reconstructs case evidence directly from SQLite and the original briefs. It checks manifest and case identity, source dates and citations, exact budget reconciliation, relevant metrics, constraints, and independently supported alternatives. It writes `evaluation.md`, `verdicts.jsonl`, `summary.json`, and `usage_report.md` to the report directory. The JSON Lines record identifies the case, observed decision, independent verdict, evidence links and reasons. A failed check or unresolved review yields a nonzero exit after the reports are written. Running the CLI without `--output` retains the request and optional manifest identity audit.

`PASS` requires an independently supported decision. `FAIL` identifies a verified violation or unusable case artifact. `REVIEW` records where a material interpretation, authority or optical claim could not be established. A complete artifact set may contain any of these verdicts. The evaluator reads the producing set without calling the application or its inference path.

## Reproduce the M10 offline comparisons

Run the producer and reviewer separately against a fresh private directory. The sample reviewer opens worked answers only after verifying the completed publication. Review output stays beside the producing artifacts.

```powershell
./.venv/Scripts/python.exe -B codex/m10_diagnostics.py .runs/m10-replay verified sample
./.venv/Scripts/python.exe -B codex/m10_diagnostics.py .runs/m10-replay verified sample --review
```

Repeat with `probe` for the fixed 25-case suite or `failures` for the nine prior M9 failures. These groups use temporary releases containing only their selected scored requests. Every producer keeps inference off. Each reviewer writes an independent audit, a case matrix in `review.md`, and normalized comparison details in `review.json`. The full policy sensitivity sweep runs in memory and writes a diagnostic JSON file through `codex/m9_policy_probe.py`.

## Contract and fingerprint conventions

Pydantic models and nested records are frozen. Domain messages use tuples for ordered sequences. Parse decimal input text to `Decimal`, preserve the distinction between a missing number and a measured zero, and reject binary floats. Cash fields must be representable in whole cents. Rate and receipt fields retain their units and precision. Serialize exact ratios as numerator and denominator in traces. The Gate E codec emits numeric USD and rates directly from the validated Decimal values.

The row digest hashes a compact JSON array of the eight exact parsed CSV strings in header order, encoded as UTF-8 with ASCII escaping disabled. The file digest hashes the original bytes of the entire CSV. These fingerprints serve different purposes.

Run fingerprints use SHA-256 over exact input, source, dependency, prompt and artifact bytes. File inventories use sorted release-relative names with forward slashes and per-file digests. The manifest hashes versioned config and policy values as sorted, compact UTF-8 JSON. Monetary settings use integer cents, and logical roles replace host paths in configuration fingerprints. Private ledger paths, credentials and generated files are excluded. Future shared action caching will require the release and policy fingerprints, case identity and cutoff, tool name and version, normalized selectors and admitted input digests.

## Request ingestion

Use `campaign.requests.build_request_index(root, split)` from the code directory or with it on the Python import path. It returns immutable entries in CSV order. Each entry binds the validated request to the brief identified by its embedded Campaign ID and to a `ClauseSet`. The brief overview supplies the literal goal and audience context. The request controls this review's objective and budget.

Clause spans use zero-based character offsets with an exclusive end in the decoded source. A parsed clause records a literal term or question. Context records describe background. Unresolved clauses retain the source text and an issue for review. Extraction is deliberately limited to supported wording. It does not select governing revisions, establish permission, evaluate conditions or fill in missing calendar details.

The independent input audit can take `--run-dir` for an existing `manifest.json`. It checks the input split, exact request order and coverage, and the SHA-256 of the selected request CSV. Verification through M3 uses synthetic test manifests.

## Evidence retrieval

From the code directory, open `campaign.evidence.EvidenceStore(Path("../dataset"))` as a context manager. It validates the schema and native keys and fingerprints the eight SQLite input files. Construct `Reader(store, entry.request.key, request=entry.request)` for an ingestion index entry. `reader.collect(entry.request, entry.brief)` returns independent record families anchored to visible case deliveries. `campaign.authority.resolve(bundle, entry.clauses)` selects identifiable versions with reasons and records missing or conflicting series.

Each worker connection uses read-only attached databases and query-only mode. Requests bind the inclusive cutoff in SQL. Case readers admit only their own scope and delivery keys. Exact references, discovered comparisons and admitted video deliveries use typed selectors. Report reads preserve one native record per key, including pending values, measured zero, distinct review windows and multiple deliveries for one pair. Comparison expansion reports visible arm coverage. It does not establish disjoint cohorts or permission to pool.

Published future-effective limits stay separate from current authority. Unresolved clauses keep their source spans and issues. Evidence links name admitted sources and do not resolve ambiguous instructions. `limit_clause_sources(bundle)` exposes current-by-date published limit notes for literal extraction when needed. Conditions can be linked to the relevant observed outcome without applying a funding rule.

`evaluation.replay.ReplayInputs` reads the original SQLite files independently with the standard library. The full suite checks raw identities and dates against the application and exercises cutoff and authority mutations in temporary copies.

## Metrics and constraints

Pass M3's resolved evidence and the request's clause set to `campaign.rules.compile_terms`. Use `campaign.comparisons.audit` to establish delivery, pair and arm membership before calling `campaign.metrics.calculate`. Metric results carry native source keys, exact ratios and the original counting bases. A confirmed zero outcome can leave the cost ratio undefined. A pending review retains its absent numerator, including when a separately bound audit establishes a worst-case percentage.

The rule checker evaluates local clearance with `assess` and validates a supplied portfolio with `check_portfolio`. A portfolio-only check stays deferred during local assessment. Whole-price quotes and signed projections have distinct identities. Use `campaign.metrics.project` to compute a forecast for a supplied quote. Explicit signed instructions control that basis. The projection policy governs explicitly supported divisible yield declarations. The scope-cap policy determines whether absent scope caps omit the individual inequality or leave clearance unknown.

Unresolved language retains its original span and review reason. Only narrowly recognized terms with a verified subject can be bound. Material interpretations and open creative proof keep the affected route uncleared. The independent evaluator checks arithmetic and feasibility on tiny synthetic instances.

## Creative inspection

Carry an admitted catalog ad and its optional delivery through the case's `EvidenceBundle`. For a video, first read its served segments with `Reader.played_segments` and collect those rows in the bundle. Use `CreativeInspector(dataset).inspect_asset(selector, bundle)` for literal text, image evidence or the served video. The inspector keeps gallery card order and resolves paths only inside the supplied media directory. Text-only creatives remain identifiable.

Pillow applies EXIF orientation before calculating native crop bounds. PyAV keeps stream and container durations separate and identifies frames with exact original-file presentation times. The video result retains the reported intervals and original segment operands. The sampler uses boundary, midpoint, local pixel-change and reviewed frame points. Sparse frames cannot establish that a cue is absent throughout a cut. The cache reuses intrinsic pixels and timing by content and slice, then binds each finding to the current case, ad, card and delivery.

The bundled visual review inventory records manually inspected pixels for selected asset hashes and exact crops or frame times. It contains observations rather than placement verdicts. Optional local OCR returns review candidates with boxes. The solution does not require an OCR executable. Missing or uncertain cues produce a typed review need. Audio metadata identifies streams without establishing audible wording.

Use `campaign.rules.creative_requirements` to bind a current requirement. A prospective still must carry its matching requirement to the inspector. `campaign.creative.check_render` returns a scoped finding for the rule checker. Comparison treatment findings describe what changed and preserve assignment exclusions. Metrics and pooling remain separate. `evaluation.replay` verifies crop and frame boundaries independently against original inputs.

## Budget optimization

Call `campaign.allocation.solve(BookingProblem(...))` with the compiled rules and verified metrics for one case. The result has whole-cent line amounts and held cash, exact rational scores, signed offer IDs, forecast and source evidence for selected lines, portfolio checks, alternatives examined during search and diagnostics. The solver reassesses eligibility and rebuilds the final projections and checks from the original problem.

- For scalable cost-per-outcome requests, maximize expected qualifying outcomes within the budget in descending yield order where the constraints permit it. An explicit single-route request ranks by outcomes per cent and books supported room on the chosen divisible route.
- For net value, maximize projected contribution after applicable incentives and spend, comparing against a full hold. Whole-price signed offers keep their quoted prices and calculation basis.
- For maximum confirmed outcomes, maximize projected qualifying outcomes using signed counts, a prescribed floor applied once per whole quote, or supported historical yield under the active policy. Forecasts and historical settled counts retain separate bases.

The solver enumerates compatible subsets of whole offers. It uses greedy marginal fill for residual linear routes with disjoint or nested caps and no conflicts, followed by a portfolio check. Crossing limits and exclusive routes use exact search over bounded integer-cent intervals. A caller-provided `node_limit` raises `AllocationSearchIncomplete` when optimality remains unproved. A completed hold distinguishes infeasible spend, feasible spend with no objective improvement and unresolved evidence or policy.

The offline evaluator's exhaustive booking oracle independently enumerates every small synthetic offer subset and cent assignment. It checks the optimal score and feasible winning vectors across synthetic tests. Search diagnostics retain representative alternatives evaluated by the optimizer. The offline check does not establish a global runner-up across every possible cent split or settle ambiguous release policies.

## Optional application inference

Open `.env` at the repository root, beside `AGENTS.md`, in your local editor. Paste the **dedicated application** key after `CAMPAIGN_INFERENCE_API_KEY=`. Keep the key line in `.env.example` empty. The application reads only `CAMPAIGN_INFERENCE_*` from `.env` and its process environment, with process values taking precedence. It uses simple `NAME=value` assignments, allows a matching pair of quotes, and performs no variable expansion. The SDK is given the application key explicitly and does not use Codex or `OPENAI_API_KEY` credentials. Exclude `.env` and `.campaign-private/` from staging and submissions.

Leave `CAMPAIGN_INFERENCE_MODE=off` and `CAMPAIGN_INFERENCE_AUTHORIZED=0` until live inference is separately approved. For approved application use, install the optional requirements with `./.venv/Scripts/python.exe -m pip install -r code/requirements-inference.txt`, select `openai` and an approved pinned model, fill the prior-spend baseline and reviewed rate inputs, then set `CAMPAIGN_INFERENCE_MODE=live` and `CAMPAIGN_INFERENCE_AUTHORIZED=1`. Use `CAMPAIGN_INFERENCE_PRIOR_SPEND_USD` for spending outside this ledger, including applicable development spending, to avoid counting recorded application charges twice. Set `CAMPAIGN_INFERENCE_PRICE_VERSION`, `CAMPAIGN_INFERENCE_INPUT_USD_PER_MILLION` and `CAMPAIGN_INFERENCE_OUTPUT_USD_PER_MILLION` together. Set the effective mode to `off` or authorization to `0` to block new dispatches, including retries by existing environment-backed interpreters. Process settings take precedence over `.env`. A changed credential or other effective setting requires a fresh interpreter. A request already dispatched may still complete. The offline CLI continues to work without the optional packages or a key.

`Interpreter.from_environment(run_id)` prepares the interpreter. Its `interpret(task, allowed_facts, policy)` call also requires `InterpretationPolicy(external_allowed=True)` and permission on each supplied fact. The caller provides scoped excerpts and read candidates. Python checks case identity, evidence dates, exact quoted spans, known subjects, card/frame IDs and candidate read IDs. Clause, visual-context and read suggestions remain advisory. Only text excerpts from admitted creative observations are supported. A suggestion cannot establish visual clearance or change the budget, rules, evidence cutoff or final allocation.

Each request may send the approved task question, route, subject and cue IDs, admitted fact text and its opaque fact and card/frame IDs, and the IDs and tool names of candidate reads. The system prompt and response schema accompany those fields. Case keys, native source keys, source offsets, local action arguments, files and media stay local. Pass only the source slice needed for the task. The application cannot infer whether an approved short slice is relevant or whether it contains part or all of a short source document.

Admission accepts `text/plain` only. The question is limited to 1,200 UTF-8 bytes and each excerpt to 2,048 bytes, with the configured combined input limit still in force. The screen checks for the bound credential, recognizable credential formats, emails, phone-like and account-like numbers, selected personal-data labels and address patterns, and rejects URLs, markup, common encodings and disallowed control characters. A rejection withholds the entire request and returns an unresolved result. Text is transmitted unchanged on admission. Provide `source_start` and, optionally, `source_end` as zero-based Unicode character offsets into the original source. The end is exclusive and defaults to the start plus the length of the slice. The result binds each cited fact to its local `SourceKey` and slice offsets, while quote offsets remain relative to the supplied excerpt. These deterministic checks can miss unfamiliar identifiers, personal names, obfuscation or other sensitive context, and can reject benign text. Caller review and scoped selection remain required.

The direct adapter supports pinned GPT‑5.4 mini and GPT‑5.4 snapshots through OpenAI Responses. `CAMPAIGN_INFERENCE_EFFORT=minimal` maps to the provider's `none` setting and permits an optional temperature. The other accepted efforts omit temperature and stop at `high`. The template exposes timeout, input bytes, output tokens, retries, delay, case attempts and case, stage and project limits. The API request disables tools, prompt truncation, response storage and SDK retries. See [OpenAI model parameters](https://developers.openai.com/api/docs/guides/latest-model?model=gpt-5.4) and [Responses request options](https://developers.openai.com/api/reference/resources/responses/methods/create).

Each attempt reserves a conservative dollar bound in `.campaign-private/ledger.sqlite3` before dispatch. If authorization is revoked after reservation and before provider invocation, only that unused reservation is released. The adapter caps serialized input bytes locally and reserves at the documented model context ceiling, plus the configured maximum output tokens. GPT‑5.4 long-context rates apply when relevant. This deliberately over-reserves for short excerpts, and the full GPT‑5.4 snapshot can exceed the default case or stage limit. After a usable receipt, the ledger applies the uncached rate as its conservative estimate. A timeout or missing billable counts keeps the reservation. `Ledger.record_billed_charge` records a separately verified provider charge. Unexplained billing overages block new reservations. The ledger stores IDs, hashes, measured counts, prices and statuses. Accepted quotations can remain in the interpreter's in-memory cache for its lifetime. `store=false` disables storage for later retrieval through Responses. OpenAI's abuse-monitoring and caching policies still apply. [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)

`interpreter.usage_report()` returns current-run totals, per-model subtotals and sanitized attempt records. Use `interpreter.ledger.reconcile()` for cumulative application accounting when a ledger is active. Reports suppress fields containing the bound credential or recognized key formats, including in legacy attempt metadata. Reports distinguish measured and estimated values from missing values, show unknown counts and unreconciled exposure, and keep billed charges separate from estimates. A documented throttle or transient timeout, connection or service error can get one newly reserved retry with bounded backoff. Billing, quota, credit and spending-limit errors are terminal. Unrecognized explicit provider errors are held for review. Running `main.py --validate-config` never dispatches inference. [OpenAI error codes](https://developers.openai.com/api/docs/guides/error-codes)
