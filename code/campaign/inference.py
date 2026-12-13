"""Case-bound interpretation. Model output is advisory and has no tool handles."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
from time import monotonic, sleep
from typing import Literal, Protocol
from uuid import uuid4

from pydantic import ConfigDict, SecretStr, ValidationError, model_validator

from .accounting import Ledger, LedgerError, empty_usage_report, token_cost
from .contracts import (
    Action, CaseKey, ClauseProposal, Contract, Count, ID, InterpretationEvidence, InterpretationResult,
    NonnegativeNumber, ObservationProposal, Positive, ReadSuggestion, SourceKey, Text, UsageRecord,
)
from .inference_config import (
    FULL, MINI, ROOT, InferenceConfigurationError, InferenceSettings, load_application_environment,
)
from .inference_safety import EXCERPT_BYTE_LIMIT, QUESTION_BYTE_LIMIT, admitted_ids, contains_credential, text_admitted


class AllowedFact(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    key: CaseKey
    fact_id: ID
    source: SourceKey
    excerpt: Text
    external_allowed: bool = False
    frame_or_card_id: ID | None = None
    content_type: str = "text/plain"
    source_start: Count = 0
    source_end: Positive | None = None


class InterpretationTask(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    key: CaseKey
    route: Literal["clause", "visual", "next_read"]
    question: Text
    subject_ids: tuple[ID, ...] = ()
    cue_id: ID | None = None
    candidate_actions: tuple[Action, ...] = ()
    question_content_type: str = "text/plain"


class InterpretationPolicy(Contract):
    version: ID = "1"
    external_allowed: bool = False


class _Suggestions(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    clause: ClauseProposal | None
    observation: ObservationProposal | None
    read: ReadSuggestion | None

    def citations(self):
        supporting = tuple(item.supporting for item in (self.clause, self.observation, self.read) if item is not None)
        if self.clause is not None and self.clause.condition is not None:
            return (*supporting, self.clause.condition)
        return supporting


class ProviderUsage(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    total_tokens: Count | None = None
    cached_tokens: Count | None = None
    reasoning_tokens: Count | None = None
    billed_usd: NonnegativeNumber | None = None

    @model_validator(mode="after")
    def validate_counts(self):
        inputs, outputs, total = self.input_tokens, self.output_tokens, self.total_tokens
        if total is not None and (any(value is not None and value > total for value in (inputs, outputs))
                                  or (inputs is not None and outputs is not None and inputs + outputs != total)):
            raise ValueError("provider token total is inconsistent")
        for count, category in ((self.cached_tokens, inputs), (self.reasoning_tokens, outputs)):
            if count is not None and category is not None and count > category:
                raise ValueError("provider token detail is inconsistent")
        return self


@dataclass(frozen=True, slots=True)
class ProviderReply:
    status: Literal["completed", "provider_refusal", "incomplete", "invalid_response"]
    content: str | None = None
    usage: ProviderUsage = ProviderUsage()
    model: str | None = None
    request_id: str | None = None


class ProviderFailure(RuntimeError):
    def __init__(self, code: Literal["timeout", "rate_limit", "connection", "provider_error", "authentication",
                                    "invalid_request", "billing_or_quota"], retry_after: float | None = None):
        super().__init__("Application inference provider attempt failed.")
        self.code = code
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class BillableLimits:
    input_tokens: int
    output_tokens: int
    long_context_after: int | None = None

    def estimate(self, settings: InferenceSettings, input_tokens: int, output_tokens: int) -> Decimal:
        input_rate, output_rate = settings.input_usd_per_million, settings.output_usd_per_million
        if self.long_context_after is not None and input_tokens > self.long_context_after:
            input_rate *= 2
            output_rate *= Decimal("1.5")
        return token_cost(input_tokens, output_tokens, input_rate, output_rate)


class ProviderAdapter(Protocol):
    """One transport attempt. Retries, validation and settlement belong to Interpreter."""

    def capabilities(self) -> frozenset[str]: ...

    def estimate(self, settings: InferenceSettings) -> BillableLimits: ...

    def invoke(self, instructions: str, payload: str, schema: dict, attempt_id: str) -> ProviderReply: ...


_MODEL_LIMITS = {MINI: (400_000, None, Decimal("0.75"), Decimal("4.50")),
                 FULL: (1_050_000, 272_000, Decimal("2.50"), Decimal("15"))}
_TRANSIENT = {"timeout", "rate_limit", "connection", "provider_error"}
_BILLING = {"insufficient_quota", "credit_balance_exhausted", "billing_not_active", "billing_hard_limit_reached",
            "billing_error", "organization_spend_limit_exceeded", "project_spend_limit_exceeded",
            "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded"}
_THROTTLING = {"rate_limit_exceeded", "rate_limit_error", "requests_rate_limit_exceeded",
               "tokens_rate_limit_exceeded", "slow_down"}
_SERVER_TRANSIENT = {"server_error", "internal_server_error", "server_is_overloaded", "overloaded_error",
                     "service_unavailable_error", "timeout"}
_ISSUES = {
    "unapproved": "External inference is awaiting explicit approval for this task and its evidence.",
    "configuration": "Application inference settings, pricing, or credentials are unavailable or invalid.",
    "accounting": "Application inference spending could not be reserved or verified.",
    "invalid_response": "Model response failed structure, model identity or evidence validation.",
    "provider_refusal": "The provider declined to interpret this task.",
    "incomplete": "The model response was incomplete.",
    "unresolved": "No grounded interpretation or evidence read was proposed.",
    "payload": "The requested evidence exceeds the approved inference boundary.",
    "screening": "One or more supplied text slices or identifiers did not pass external inference screening.",
    "billing_or_quota": "The provider reported a billing, credit, spending, or quota limit.",
}


def _digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _safe_request_id(value: str | None) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"(?:req|resp)_[A-Za-z0-9]{1,100}", value):
        return None
    return value


def _retry_after(headers) -> float | None:
    raw = headers.get("retry-after", "").strip()
    if not raw:
        return None
    if re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6})?", raw):
        return float(raw)
    try:
        deadline = parsedate_to_datetime(raw)
        if deadline.tzinfo is not None:
            return max(0.0, (deadline - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        pass
    return float("inf")


def _status_failure(error) -> ProviderFailure:
    status, headers = error.status_code, error.response.headers
    code = error.code if isinstance(error.code, str) and error.code else None
    kind = error.type if isinstance(error.type, str) and error.type else None
    codes = {value for value in (code, kind) if value is not None}
    if codes & _BILLING:
        return ProviderFailure("billing_or_quota")
    if status in (401, 403):
        return ProviderFailure("authentication")
    if headers.get("x-should-retry", "").strip().lower() == "false":
        return ProviderFailure("invalid_request")
    delay = _retry_after(headers)
    signal = code or kind
    if status == 429 and (signal in _THROTTLING or (not codes and delay is not None and delay <= 10)):
        return ProviderFailure("rate_limit", delay)
    if status == 408 and (not codes or signal in _SERVER_TRANSIENT):
        return ProviderFailure("timeout", delay)
    if status in (500, 502, 503, 504) and (not codes or signal in _SERVER_TRANSIENT):
        return ProviderFailure("provider_error", delay)
    return ProviderFailure("invalid_request")


def _supported_suggestions(task: InterpretationTask, facts: dict[str, AllowedFact], content: str) -> _Suggestions:
    if len(content) > 24_000:
        raise ValueError("structured response exceeded its application limit")

    def unique_fields(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError("duplicate structured response field")
        return result

    # Pydantic validates the JSON representation strictly, including tuple fields.
    json.loads(content, object_pairs_hook=unique_fields)
    parsed = _Suggestions.model_validate_json(content)
    clause, observation, read = parsed.clause, parsed.observation, parsed.read
    for span in parsed.citations():
        fact = facts.get(span.fact_id)
        if (fact is None or not span.start < span.end <= len(fact.excerpt)
                or fact.excerpt[span.start:span.end] != span.quote):
            raise ValueError("model span is outside the admitted evidence")
    if clause is not None and (task.route != "clause" or not set(clause.subject_ids) <= set(task.subject_ids)
                               or len(set(clause.subject_ids)) != len(clause.subject_ids)):
        raise ValueError("model clause refers to an unauthorized subject or task")
    if observation is not None and (task.route != "visual" or observation.cue_id != task.cue_id
                                    or facts[observation.supporting.fact_id].frame_or_card_id != observation.frame_or_card_id):
        raise ValueError("model observation refers to an unauthorized cue or frame")
    if read is not None and not any(action.action_id == read.action_id for action in task.candidate_actions):
        raise ValueError("model suggested a read outside the approved candidates")
    return parsed


def _screen_input(task: InterpretationTask, facts: tuple[AllowedFact, ...],
                  credential: SecretStr | None) -> bool:
    identities = [task.key.case_id, task.key.campaign_id, *task.subject_ids]
    identities.extend(action.action_id for action in task.candidate_actions)
    if task.cue_id is not None:
        identities.append(task.cue_id)
    if not text_admitted(task.question, task.question_content_type, QUESTION_BYTE_LIMIT, credential):
        return False
    for fact in facts:
        identities.append(fact.fact_id)
        if fact.frame_or_card_id is not None:
            identities.append(fact.frame_or_card_id)
        if (fact.source_start < 0 or (fact.source_end is not None and fact.source_end != fact.source_start + len(fact.excerpt))
                or not text_admitted(fact.excerpt, fact.content_type, EXCERPT_BYTE_LIMIT, credential)):
            return False
    return admitted_ids(identities, credential)


class Interpreter:
    def __init__(self, settings: InferenceSettings = InferenceSettings(), *, run_id: str = "local",
                 ledger: Ledger | None = None, adapter: ProviderAdapter | None = None,
                 credential: SecretStr | None = None, _env_file: Path | None = None):
        if not admitted_ids((run_id,), credential):
            raise InferenceConfigurationError("Invalid or sensitive inference run identifier.")
        self.settings = settings
        self._bound_settings = settings
        self._env_file = _env_file
        self.run_id = run_id
        self.ledger = ledger
        self._adapter = adapter
        self._credential = credential
        self._cache: dict[str, tuple[InterpretationResult, UsageRecord]] = {}

    def usage_report(self) -> dict:
        if self.ledger is None:
            return empty_usage_report(self.run_id, self._credential)
        return self.ledger.reconcile(self.run_id, credential=self._credential)

    @classmethod
    def from_environment(cls, run_id: str, env_file: Path = ROOT / ".env") -> "Interpreter":
        settings, key = load_application_environment(env_file)
        if not admitted_ids((run_id,), key):
            raise InferenceConfigurationError("Invalid or sensitive inference run identifier.")
        if settings.mode == "off" or not settings.authorized:
            return cls(settings, run_id=run_id)
        value = key.get_secret_value() if key is not None else ""
        limits = _MODEL_LIMITS.get(settings.model)
        if (settings.provider != "openai" or limits is None or settings.prior_spend_usd is None
                or settings.price_version is None or settings.input_usd_per_million < limits[2]
                or settings.output_usd_per_million < limits[3]
                or not re.fullmatch(r"sk-[A-Za-z0-9_-]{20,512}", value)):
            return cls(settings, run_id=run_id)
        try:
            adapter = _OpenAIAdapter(settings, key)
            ledger = Ledger(ROOT / ".campaign-private" / "ledger.sqlite3", settings.prior_spend_usd,
                            credential=key)
        except InferenceConfigurationError:
            return cls(settings, run_id=run_id)
        except LedgerError:
            return cls(settings, run_id=run_id, adapter=adapter, credential=key)
        return cls(settings, run_id=run_id, ledger=ledger, adapter=adapter, credential=key, _env_file=env_file)

    def _dispatch_allowed(self, policy: InterpretationPolicy) -> bool:
        if (self.settings.mode != "live" or not self.settings.authorized or not policy.external_allowed
                or self.settings != self._bound_settings):
            return False
        if self._env_file is None:
            return True
        try:
            current, credential = load_application_environment(self._env_file)
        except InferenceConfigurationError:
            return False
        # The live adapter and its reserved pricing are bound to the original settings.
        return current == self._bound_settings and credential is not None and credential == self._credential

    def interpret(self, task: InterpretationTask, allowed_facts: tuple[AllowedFact, ...],
                  policy: InterpretationPolicy = InterpretationPolicy()) -> InterpretationResult:
        settings = self.settings
        if settings.mode == "off":
            return InterpretationResult()
        if not self._dispatch_allowed(policy):
            return self._unresolved("unapproved")
        if self._adapter is None or settings.price_version is None or task.route not in self._adapter.capabilities():
            return self._unresolved("configuration")
        if self.ledger is None:
            return self._unresolved("accounting")
        facts = {item.fact_id: item for item in allowed_facts}
        if (not facts or len(facts) != len(allowed_facts) or len(facts) > 24 or len(task.candidate_actions) > 8
                or any(not item.external_allowed or item.key != task.key or any(
                    date is not None and date > task.key.as_of for date in (item.source.reported_on, item.source.effective_on)
                ) for item in facts.values())
                or any(item.key != task.key for item in task.candidate_actions)
                or len({item.action_id for item in task.candidate_actions}) != len(task.candidate_actions)
                or (task.route == "visual" and (task.cue_id is None or not any(f.frame_or_card_id for f in facts.values())))
                or (task.route == "next_read" and not task.candidate_actions)):
            return self._unresolved("payload")
        credential = self._credential
        if (not admitted_ids((self.run_id, settings.provider, settings.model, settings.price_version, policy.version),
                             credential) or not _screen_input(task, allowed_facts, credential)):
            return self._unresolved("screening")
        prompt_path = Path(__file__).resolve().parents[1] / "prompts" / ("visual.md" if task.route == "visual" else "clauses.md")
        try:
            instructions = prompt_path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            return self._unresolved("configuration")
        payload = _json({
            "route": task.route, "question": task.question, "cue_id": task.cue_id, "subject_ids": task.subject_ids,
            "facts": [{"id": item.fact_id, "excerpt": item.excerpt, "frame_or_card_id": item.frame_or_card_id}
                      for item in allowed_facts],
            "reads": [{"id": item.action_id, "tool": item.tool} for item in task.candidate_actions],
        })
        schema = _Suggestions.model_json_schema()
        schema_text = _json(schema)
        if sum(len(item.encode("utf-8")) for item in (instructions, payload, schema_text)) > settings.max_input_bytes:
            return self._unresolved("payload")
        schema_digest = _digest(schema_text)
        prompt_digest = _digest(instructions + "\n" + payload)
        factory_context = _json([self.run_id, settings.model_dump(mode="json"), task.model_dump(mode="json"),
                                 [fact.model_dump(mode="json") for fact in allowed_facts], policy.version])
        if contains_credential(factory_context, credential) or contains_credential(instructions, credential):
            return self._unresolved("screening")
        cache_key = _digest(_json([factory_context, schema_digest, prompt_digest]))
        if cache_key in self._cache:
            result, receipt = self._cache[cache_key]
            try:
                self.ledger.record_cache_hit(receipt)
            except LedgerError:
                return self._unresolved("accounting")
            return result
        return self._interpret_uncached(task, facts, instructions, payload, schema, schema_digest, prompt_digest,
                                        cache_key, policy)

    @staticmethod
    def _unresolved(code: str, ids: tuple[str, ...] = ()) -> InterpretationResult:
        return InterpretationResult(disposition="unresolved", usage_ids=ids,
                                    issue=_ISSUES.get(code, "The provider attempt failed. Interpretation remains open."))

    def _interpret_uncached(self, task, facts, instructions, payload, schema, schema_digest, prompt_digest,
                            cache_key, policy):
        settings = self.settings
        limits = self._adapter.estimate(settings)
        maximum = limits.estimate(settings, limits.input_tokens, limits.output_tokens)
        ids = ()
        for retry in range(settings.retries + 1):
            if not self._dispatch_allowed(policy):
                return self._unresolved("unapproved", ids)
            reservation = UsageRecord(
                run_id=self.run_id, attempt_id=uuid4().hex, parent_attempt_id=ids[-1] if ids else None,
                reservation_id=uuid4().hex, case_id=task.key.case_id, provider=settings.provider,
                requested_model=settings.model, route=task.route, effort=settings.effort, prompt_digest=prompt_digest,
                schema_digest=schema_digest, status="unreconciled", price_version=settings.price_version,
                reserved_usd=maximum, retry_index=retry,
            )
            try:
                self.ledger.reserve(reservation, stage=settings.stage, planned_limit=settings.planned_limit_usd,
                                    stage_limit=settings.stage_limit_usd, case_limit=settings.case_limit_usd,
                                    case_attempts=settings.case_attempts)
            except LedgerError:
                return self._unresolved("accounting", ids)
            parsed = None
            failure = None
            freeze = False
            usage = ProviderUsage()
            returned_model = request_id = None
            if not self._dispatch_allowed(policy):
                try:
                    self.ledger.cancel_undispatched(reservation)
                except LedgerError:
                    return self._unresolved("accounting", ids)
                return self._unresolved("unapproved", ids)
            ids += (reservation.attempt_id,)
            start = monotonic()
            try:
                reply = self._adapter.invoke(instructions, payload, schema, reservation.attempt_id)
            except ProviderFailure as exc:
                failure = exc
                code = exc.code
            except Exception:
                # SDK exception text may contain the API key, prompt, or server body.
                code = "invalid_response"
            else:
                usage = reply.usage
                request_id = _safe_request_id(reply.request_id)
                if request_id and contains_credential(request_id, self._credential):
                    request_id = None
                if reply.model == settings.model:
                    returned_model = settings.model
                freeze = ((reply.model is not None and returned_model is None)
                          or (usage.input_tokens is not None and usage.input_tokens > limits.input_tokens)
                          or (usage.output_tokens is not None and usage.output_tokens > limits.output_tokens))
                code = reply.status if reply.status != "completed" else None
                if freeze or (code is None and (returned_model is None or reply.content is None
                                                or contains_credential(reply.content, self._credential))):
                    code = "invalid_response"
                if code is None:
                    try:
                        parsed = _supported_suggestions(task, facts, reply.content)
                    except (ValueError, TypeError, RecursionError):
                        code = "invalid_response"
                    else:
                        if not (parsed.clause or parsed.observation or parsed.read):
                            code = "unresolved"
            estimate = None
            if not freeze and usage.input_tokens is not None and usage.output_tokens is not None:
                estimate = limits.estimate(settings, usage.input_tokens, usage.output_tokens)
            status = "refused" if code == "provider_refusal" else "failed" if code is not None else "succeeded"
            if failure is not None and code in _TRANSIENT:
                status = "unreconciled"
            receipt = UsageRecord.model_validate(reservation.model_dump() | usage.model_dump() | {
                "status": status, "returned_model": returned_model, "request_id": request_id,
                "estimated_usd": estimate, "latency_ms": int((monotonic() - start) * 1000), "failure_code": code,
            })
            try:
                self.ledger.settle(reservation, receipt, freeze=freeze)
            except LedgerError:
                return self._unresolved("accounting", ids)
            if code is None:
                cited = dict.fromkeys(quote.fact_id for quote in parsed.citations())
                evidence = tuple(InterpretationEvidence(fact_id=fact_id, source=facts[fact_id].source,
                                                        source_start=facts[fact_id].source_start,
                                                        source_end=facts[fact_id].source_start + len(facts[fact_id].excerpt))
                                 for fact_id in cited)
                result = InterpretationResult(disposition="proposed", usage_ids=ids,
                                              span_proposals=(parsed.clause,) if parsed.clause else (),
                                              observation_proposals=(parsed.observation,) if parsed.observation else (),
                                              action_suggestion=parsed.read,
                                              evidence=evidence,
                                              issue="Model suggestions await deterministic review.")
                self._cache[cache_key] = (result, receipt)
                return result
            if failure is not None and code in _TRANSIENT and retry < settings.retries:
                delay = max(float(settings.backoff_seconds) * 2**retry, failure.retry_after or 0)
                if delay <= 10:
                    sleep(delay)
                    continue
            return self._unresolved(code, ids)
        raise AssertionError("configured retry loop did not return an interpretation")


class _OpenAIAdapter:
    """Lazy direct SDK adapter for a pinned OpenAI Responses model."""

    def __init__(self, settings: InferenceSettings, key: SecretStr, *, transport=None):
        try:
            import httpx
            import openai
        except ImportError:
            raise InferenceConfigurationError("Optional OpenAI inference dependencies are unavailable.") from None
        self._sdk = openai
        self._httpx = httpx
        self._settings = settings
        self._key = key
        self._transport = transport
        # The SDK and HTTP libraries may emit request or response details in debug mode.
        for name in tuple(logging.Logger.manager.loggerDict):
            if name.partition(".")[0] in {"openai", "httpx", "httpcore"}:
                logging.getLogger(name).setLevel(logging.CRITICAL + 1)

    def capabilities(self) -> frozenset[str]:
        return frozenset({"clause", "visual", "next_read"})

    def estimate(self, settings: InferenceSettings) -> BillableLimits:
        input_limit, long_context, _, _ = _MODEL_LIMITS[settings.model]
        return BillableLimits(input_limit, settings.max_output_tokens, long_context)

    def invoke(self, instructions: str, payload: str, schema: dict, attempt_id: str) -> ProviderReply:
        settings, sdk = self._settings, self._sdk
        timeout = float(settings.timeout_seconds)
        config = {"temperature": float(settings.temperature)} if settings.temperature is not None else {}
        effort = "none" if settings.effort == "minimal" else settings.effort
        try:
            with self._httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False,
                                    transport=self._transport) as http:
                client = sdk.OpenAI(api_key=self._key.get_secret_value(), base_url="https://api.openai.com/v1",
                                    organization="", project="", webhook_secret="", max_retries=0, timeout=timeout,
                                    default_headers={"OpenAI-Organization": sdk.Omit(), "OpenAI-Project": sdk.Omit()},
                                    http_client=http)
                response = client.responses.create(
                    model=settings.model, instructions=instructions, input=payload, store=False,
                    tools=[], tool_choice="none", truncation="disabled", service_tier="default",
                    reasoning={"effort": effort}, max_output_tokens=settings.max_output_tokens, **config,
                    text={"format": {"type": "json_schema", "name": "interpretation", "strict": True, "schema": schema}},
                    extra_headers={"X-Client-Request-Id": attempt_id},
                )
        except sdk.APITimeoutError:
            raise ProviderFailure("timeout") from None
        except sdk.APIConnectionError:
            raise ProviderFailure("connection") from None
        except sdk.APIStatusError as exc:
            raise _status_failure(exc) from None

        usage = response.usage
        try:
            tokens = ProviderUsage() if usage is None else ProviderUsage(
                input_tokens=usage.input_tokens, output_tokens=usage.output_tokens, total_tokens=usage.total_tokens,
                cached_tokens=getattr(usage.input_tokens_details, "cached_tokens", None),
                reasoning_tokens=getattr(usage.output_tokens_details, "reasoning_tokens", None),
            )
        except (ValidationError, AttributeError):
            return ProviderReply("invalid_response", model=response.model, request_id=response._request_id)
        parts = [part for item in response.output if item.type == "message" for part in item.content]
        unexpected = any(item.type not in {"message", "reasoning"} for item in response.output)
        if any(part.type == "refusal" for part in parts):
            status = "provider_refusal"
        elif response.status != "completed":
            status = "incomplete"
        elif unexpected or len(parts) != 1 or parts[0].type != "output_text":
            status = "invalid_response"
        else:
            status = "completed"
        return ProviderReply(status, parts[0].text if status == "completed" else None, tokens,
                             response.model, response._request_id)
