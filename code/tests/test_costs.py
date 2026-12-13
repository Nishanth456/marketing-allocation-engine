from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Barrier

from pydantic import SecretStr, ValidationError
import pytest

from campaign import inference
from campaign.accounting import Ledger, LedgerError, token_cost
from campaign.contracts import CaseKey, ResolveReference, SourceKey, UsageRecord
from campaign.inference import (
    AllowedFact, BillableLimits, InterpretationPolicy, InterpretationTask, Interpreter,
    ProviderFailure, ProviderReply, ProviderUsage,
)
from campaign.inference_config import FULL, MINI, InferenceConfigurationError, InferenceSettings, load_application_environment
from campaign.inference_safety import EXCERPT_BYTE_LIMIT, text_admitted


CODE = Path(__file__).resolve().parents[1]
KEY = CaseKey(case_id="test_case", campaign_id="test_campaign", as_of="2026-02-15")
FACT = AllowedFact(key=KEY, fact_id="terms", excerpt="Only after audit clears.", external_allowed=True,
                   source=SourceKey(source="fixture", native_key=("term_1",), reported_on="2026-02-15"))
TASK = InterpretationTask(key=KEY, route="clause", question="What is conditional?", subject_ids=("ad_1",))
POLICY = InterpretationPolicy(external_allowed=True)
PLACEHOLDER = "sk-fixture-placeholder-for-offline-tests-only"
SPAN = {"fact_id": "terms", "start": 0, "end": 24, "quote": FACT.excerpt}
CLAUSE = {"kind": "condition", "subject_ids": ["ad_1"], "authority": "unknown", "supporting": SPAN,
          "condition": SPAN, "confidence": "medium"}
SUGGESTION = {"clause": CLAUSE, "observation": None, "read": None}


def settings(**changes):
    return InferenceSettings(**(dict(mode="live", authorized=True, provider="fixture", model="mock-v1",
                                    price_version="2026-12", input_usd_per_million=Decimal("1.2"),
                                    output_usd_per_million=Decimal(4), prior_spend_usd=Decimal("18.50")) | changes))


class FakeAdapter:
    def __init__(self, *outcomes):
        self.outcomes = iter(outcomes)
        self.calls = []

    def capabilities(self):
        return frozenset({"clause", "visual", "next_read"})

    def estimate(self, config):
        return BillableLimits(1000, config.max_output_tokens)

    def invoke(self, instructions, payload, schema, attempt_id):
        self.calls.append((instructions, json.loads(payload), schema))
        outcome = next(self.outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def reply(content=SUGGESTION, **kwargs):
    data = dict(status="completed", content=content if isinstance(content, str) else json.dumps(content),
                model="mock-v1", request_id="req_mock",
                usage=ProviderUsage(input_tokens=100, output_tokens=20, total_tokens=120,
                                    cached_tokens=10, reasoning_tokens=3))
    return ProviderReply(**(data | kwargs))


@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path / "private" / "ledger.sqlite3", Decimal("18.50"))


def interpret(ledger, fake, *, task=TASK, facts=(FACT,), policy=POLICY, config=None, credential=None):
    service = Interpreter(config or settings(), run_id="test_run", ledger=ledger, adapter=fake, credential=credential)
    return service, service.interpret(task, facts, policy)


def test_disabled_import_and_execution_with_network_and_sdk_blocked(tmp_path):
    program = """
import sys
from pathlib import Path
class NoProvider:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in {'openai', 'httpx', 'anthropic'}:
            raise AssertionError('provider import')
def reject(event, args):
    if event.startswith('socket.') or event == 'sqlite3.connect':
        raise AssertionError('network or ledger access')
sys.meta_path.insert(0, NoProvider())
sys.addaudithook(reject)
sys.path.insert(0, sys.argv[1])
from campaign.inference import Interpreter
service = Interpreter.from_environment('offline', Path(sys.argv[2]))
assert service.interpret(None, ()).disposition == 'disabled'
assert service.usage_report()['totals']['calls'] == 0
"""
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    run = subprocess.run([sys.executable, "-IB", "-c", program, str(CODE), str(tmp_path / ".env")],
                         cwd=tmp_path, env=env, capture_output=True, timeout=15, text=True)
    assert run.returncode == 0, run.stderr


def test_env_namespace_precedence_literal_values_and_safe_errors(tmp_path):
    dot = tmp_path / ".env"
    dot.write_text("OPENAI_API_KEY=development\nCAMPAIGN_INFERENCE_MODE=live\n"
                   "CAMPAIGN_INFERENCE_AUTHORIZED=1\nCAMPAIGN_INFERENCE_API_KEY='test-only'\n", encoding="utf-8")
    config, key = load_application_environment(dot, {"OPENAI_API_KEY": "ignored"})
    assert config.authorized and key.get_secret_value() == "test-only" and "test-only" not in repr(key)
    off, no_key = load_application_environment(dot, {"CAMPAIGN_INFERENCE_MODE": "off"})
    assert off.mode == "off" and no_key is None
    with pytest.raises(InferenceConfigurationError) as caught:
        load_application_environment(dot, {"CAMPAIGN_INFERENCE_TIMEOUT_SECONDS": PLACEHOLDER})
    assert PLACEHOLDER not in str(caught.value)
    dot.write_text("CAMPAIGN_INFERENCE_MODE=off\nCAMPAIGN_INFERENCE_MODE=live\n", encoding="utf-8")
    with pytest.raises(InferenceConfigurationError, match="duplicate"):
        load_application_environment(dot, {})


@pytest.mark.parametrize("changes", [dict(effort="xhigh"), dict(retries=2), dict(case_attempts=5),
    dict(max_output_tokens=1501), dict(timeout_seconds=Decimal(0)), dict(planned_limit_usd=Decimal(96)),
    dict(input_usd_per_million=None), dict(case_limit_usd=Decimal(8)),
    dict(provider="openai", effort="high", temperature=Decimal("0.2"))])
def test_inference_config_bounds(changes):
    with pytest.raises(ValidationError):
        settings(**changes)


@pytest.mark.parametrize("line", ["", "CAMPAIGN_INFERENCE_API_KEY=invalid\n"])
def test_missing_or_invalid_key_does_not_trigger_sdk_or_read_development_key(tmp_path, monkeypatch, line):
    dot = tmp_path / ".env"
    dot.write_text("CAMPAIGN_INFERENCE_MODE=live\nCAMPAIGN_INFERENCE_AUTHORIZED=1\n"
                   "CAMPAIGN_INFERENCE_PRIOR_SPEND_USD=18.5\nCAMPAIGN_INFERENCE_PRICE_VERSION=fixture\n"
                   "CAMPAIGN_INFERENCE_INPUT_USD_PER_MILLION=0.75\nCAMPAIGN_INFERENCE_OUTPUT_USD_PER_MILLION=4.50\n"
                   + line, encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", PLACEHOLDER)
    def no_adapter(*args):
        pytest.fail("SDK must be gated before constructing an adapter")
    monkeypatch.setattr(inference, "_OpenAIAdapter", no_adapter)
    result = Interpreter.from_environment("test", dot).interpret(TASK, (FACT,), POLICY)
    assert result.disposition == "unresolved" and result.usage_ids == ()


def test_enabled_factory_routes_dedicated_credential_to_adapter_and_private_report(tmp_path, monkeypatch):
    dot = tmp_path / ".env"
    dot.write_text("CAMPAIGN_INFERENCE_MODE=live\nCAMPAIGN_INFERENCE_AUTHORIZED=1\n"
                   f"CAMPAIGN_INFERENCE_API_KEY={PLACEHOLDER}\n"
                   "CAMPAIGN_INFERENCE_PRIOR_SPEND_USD=18.5\nCAMPAIGN_INFERENCE_PRICE_VERSION=fixture\n"
                   "CAMPAIGN_INFERENCE_INPUT_USD_PER_MILLION=0.75\nCAMPAIGN_INFERENCE_OUTPUT_USD_PER_MILLION=4.50\n",
                   encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "development-only")
    monkeypatch.setattr(inference, "ROOT", tmp_path)
    fake = FakeAdapter(reply(model=MINI))

    def mock_adapter(config, dedicated_key):
        assert config.model == MINI
        assert dedicated_key.get_secret_value() == PLACEHOLDER
        return fake

    monkeypatch.setattr(inference, "_OpenAIAdapter", mock_adapter)
    service = Interpreter.from_environment("fixture_run", dot)
    assert service.interpret(TASK, (FACT,), POLICY).disposition == "proposed"
    assert len(fake.calls) == 1 and service.usage_report()["totals"]["calls"] == 1
    assert service.ledger.path == tmp_path / ".campaign-private" / "ledger.sqlite3"
    assert PLACEHOLDER not in repr(service.usage_report())


@pytest.mark.parametrize("changes", [dict(authorized=False), dict(mode="off")])
def test_enablement_requires_both_application_and_case_permission(ledger, changes):
    fake = FakeAdapter()
    _, result = interpret(ledger, fake, config=settings(**changes))
    assert result.disposition == ("disabled" if changes.get("mode") else "unresolved")
    _, result = interpret(ledger, fake, policy=InterpretationPolicy())
    assert result.disposition == "unresolved" and not fake.calls
    assert ledger.reconcile()["totals"]["calls"] == 0


def test_mock_success_with_structured_provenance_cost_and_cache(ledger):
    fake = FakeAdapter(reply(), reply())
    service, result = interpret(ledger, fake)
    assert result.disposition == "proposed" and result.span_proposals[0].supporting.quote == FACT.excerpt
    assert result == service.interpret(TASK, (FACT,), POLICY)
    assert len(fake.calls) == 1
    instructions, payload, schema = fake.calls[0]
    assert "spending decision" in instructions and payload["facts"][0]["id"] == FACT.fact_id
    assert schema["additionalProperties"] is False and "allocations" not in schema["properties"]
    report = ledger.reconcile("test_run")
    record, = report["attempts"]
    totals = report["totals"]
    assert record.estimated_usd == Decimal("0.0002") and record.billed_usd is None
    assert record.total_tokens == 120 and record.retry_index == 0 and record.request_id == "req_mock"
    assert record.latency_ms >= 0 and record.case_id == KEY.case_id and record.provider == "fixture"
    assert totals["cached_tokens"] == 10 and totals["reasoning_tokens"] == 3
    assert totals["calls"] == totals["cache_hits"] == 1 and totals["unknown_billed_usd_attempts"] == 1
    different_source = FACT.model_copy(update={"source": SourceKey(source="fixture", native_key=("term_2",))})
    assert service.interpret(TASK, (different_source,), POLICY).usage_ids != result.usage_ids
    assert len(fake.calls) == 2 and ledger.reconcile("other")["totals"]["calls"] == 0


@pytest.mark.parametrize("content", [
    "broken", '{"clause":null,"clause":null,"observation":null,"read":null}',
    json.dumps(SUGGESTION | {"spend": 5}), json.dumps(SUGGESTION | {"as_of": "2026-12-12"}),
    json.dumps(SUGGESTION | {"clause": CLAUSE | {"supporting": SPAN | {"quote": "invented"}}}),
    json.dumps(SUGGESTION | {"clause": CLAUSE | {"subject_ids": ["other"]}}),
    json.dumps(SUGGESTION | {"clause": CLAUSE | {"condition": SPAN | {"end": 999}}}),
    json.dumps(SUGGESTION | {"clause": CLAUSE | {"supporting": SPAN | {"start": "0"}}}),
    json.dumps(SUGGESTION | {"read": {"action_id": "external_search", "supporting": SPAN}}),
])
def test_malformed_or_ungrounded_responses_are_charged_without_retry(ledger, content):
    fake = FakeAdapter(reply(content=content))
    _, result = interpret(ledger, fake)
    attempt, = ledger.reconcile()["attempts"]
    assert result.disposition == "unresolved" and not result.span_proposals
    assert attempt.failure_code == "invalid_response" and attempt.estimated_usd == Decimal("0.0002")
    assert len(fake.calls) == 1


@pytest.mark.parametrize("mutation", [
    {"external_allowed": False}, {"key": KEY.model_copy(update={"case_id": "other"})},
    {"source": SourceKey(source="fixture", native_key=("future",), reported_on="2026-02-16")},
    {"source": SourceKey(source="fixture", native_key=("future",), effective_on="2026-02-16")},
])
def test_cross_case_future_and_unapproved_facts_are_refused_before_reservation(ledger, mutation):
    fake = FakeAdapter()
    _, result = interpret(ledger, fake, facts=(FACT.model_copy(update=mutation),))
    assert result.disposition == "unresolved" and result.usage_ids == () and not fake.calls


def test_payload_size_and_credential_echo_are_blocked(ledger):
    fake = FakeAdapter()
    _, result = interpret(ledger, fake, config=settings(max_input_bytes=70))
    assert not result.usage_ids
    _, result = interpret(ledger, fake, credential=SecretStr(PLACEHOLDER),
                          task=TASK.model_copy(update={"question": PLACEHOLDER}))
    assert not result.usage_ids and not fake.calls
    echo = FakeAdapter(reply(content=PLACEHOLDER))
    _, result = interpret(ledger, echo, credential=SecretStr(PLACEHOLDER))
    assert result.disposition == "unresolved"
    assert PLACEHOLDER not in repr(ledger.reconcile()) and PLACEHOLDER not in result.model_dump_json()


def test_visual_and_read_suggestions_require_admitted_cue_frame_and_action(ledger):
    action = ResolveReference(key=KEY, action_id="read_1", version="1", obligation_ids=(),
                              prerequisite_event_ids=(), reason="Peer read", required=False, attempt=1,
                              tool="resolve_reference", args={"brand": "Peer", "purpose": "inspiration"})
    visual = TASK.model_copy(update={"route": "visual", "cue_id": "logo", "candidate_actions": (action,)})
    source = FACT.model_copy(update={"frame_or_card_id": "frame_01"})
    observation = dict(cue_id="logo", frame_or_card_id="frame_01", assessment="uncertain", supporting=SPAN,
                       confidence="low")
    response = dict(clause=None, observation=observation, read=dict(action_id="read_1", supporting=SPAN))
    fake = FakeAdapter(reply(response), reply(response | {"observation": observation | {"frame_or_card_id": "other"}}))
    _, result = interpret(ledger, fake, task=visual, facts=(source,))
    assert result.observation_proposals[0].assessment == "uncertain" and result.action_suggestion.action_id == "read_1"
    assert fake.calls[0][1]["reads"] == [{"id": "read_1", "tool": "resolve_reference"}]
    _, invalid = interpret(ledger, fake, task=visual, facts=(source,))
    assert invalid.disposition == "unresolved" and not invalid.observation_proposals


@pytest.mark.parametrize("code", ["timeout", "rate_limit", "connection", "provider_error"])
def test_transient_errors_get_one_new_reserved_retry(ledger, monkeypatch, code):
    waits = []
    monkeypatch.setattr(inference, "sleep", waits.append)
    fake = FakeAdapter(ProviderFailure(code, 1 if code == "rate_limit" else None), reply())
    _, result = interpret(ledger, fake)
    first, second = ledger.reconcile()["attempts"]
    assert result.disposition == "proposed" and result.usage_ids == (first.attempt_id, second.attempt_id)
    assert second.parent_attempt_id == first.attempt_id and second.retry_index == 1
    assert second.reservation_id != first.reservation_id and first.total_tokens is None
    assert ledger.reconcile()["totals"]["unreconciled_exposure_usd"] == first.reserved_usd
    assert waits == ([1] if code == "rate_limit" else [0.5])


@pytest.mark.parametrize(("response", "expected"), [
    (ProviderFailure("authentication"), "authentication"),
    (ProviderFailure("invalid_request"), "invalid_request"),
    (ProviderFailure("rate_limit", 60), "rate_limit"),
    (ProviderReply("provider_refusal", model="mock-v1"), "provider_refusal"),
    (ProviderReply("incomplete", model="mock-v1"), "incomplete"),
    (RuntimeError(PLACEHOLDER), "invalid_response"),
])
def test_refusal_fatal_and_long_retry_after_do_not_retry_or_leak(ledger, monkeypatch, response, expected):
    monkeypatch.setattr(inference, "sleep", lambda delay: pytest.fail("unexpected retry"))
    fake = FakeAdapter(response)
    _, result = interpret(ledger, fake)
    attempt, = ledger.reconcile()["attempts"]
    assert result.disposition == "unresolved" and len(fake.calls) == 1
    assert attempt.failure_code == expected and PLACEHOLDER not in repr((result, attempt))


def test_retry_cap_and_unaffordable_retry(ledger, monkeypatch):
    monkeypatch.setattr(inference, "sleep", lambda delay: None)
    fake = FakeAdapter(ProviderFailure("timeout"), ProviderFailure("timeout"))
    _, result = interpret(ledger, fake)
    assert len(result.usage_ids) == len(fake.calls) == 2 and result.disposition == "unresolved"
    fake = FakeAdapter(ProviderFailure("timeout"), reply())
    _, result = interpret(ledger, fake, config=settings(case_attempts=3))
    assert len(result.usage_ids) == len(fake.calls) == 1
    assert ledger.reconcile()["totals"]["retries"] == 1


def _reservation(index, reserved=Decimal("0.01")):
    return UsageRecord(run_id="test_run", attempt_id=f"attempt_{index}", reservation_id=f"res_{index}",
                       case_id=f"case_{index}", provider="fixture", requested_model="mock-v1", route="clause",
                       effort="minimal", prompt_digest="0"*64, schema_digest="1"*64, status="unreconciled",
                       price_version="fixture", reserved_usd=reserved)


def _reserve(ledger, reservation, planned=Decimal(95), phase=Decimal(5), case=Decimal(2)):
    ledger.reserve(reservation, stage="pilot", planned_limit=planned, stage_limit=phase,
                   case_limit=case, case_attempts=4)


def test_atomic_reservation_at_last_project_cent_and_restart(ledger):
    barrier = Barrier(2)
    ledger = Ledger(ledger.path, Decimal("94.99"))
    def reserve(index):
        barrier.wait(timeout=5)
        try:
            _reserve(ledger, _reservation(index))
        except LedgerError:
            return False
        return True
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(reserve, (1, 2))) == [False, True]
    resumed = Ledger(ledger.path, Decimal("94.99"))
    assert resumed.reconcile()["totals"]["unreconciled_exposure_usd"] == Decimal("0.01")
    with pytest.raises(LedgerError, match="limit"):
        _reserve(resumed, _reservation(3))
    with pytest.raises(LedgerError, match="lower"):
        Ledger(ledger.path, Decimal("94.98"))
    existing, = resumed.reconcile()["attempts"]
    assert resumed.record_billed_charge(existing.attempt_id, Decimal(0)).billed_usd == 0
    _reserve(resumed, _reservation(4))


def test_stage_case_caps_idempotence_and_billing_discrepancy(ledger):
    first = _reservation(1)
    _reserve(ledger, first, phase=Decimal("0.01"), case=Decimal("0.01"))
    with pytest.raises(LedgerError, match="limit"):
        _reserve(ledger, _reservation(2), phase=Decimal("0.01"), case=Decimal("0.01"))
    with pytest.raises(LedgerError, match="limit"):
        _reserve(ledger, _reservation(2).model_copy(update={"case_id": first.case_id}), case=Decimal("0.01"))
    receipt = first.model_copy(update={"status": "succeeded", "estimated_usd": Decimal("0.001")})
    assert ledger.settle(first, receipt) == ledger.settle(first, receipt)
    with pytest.raises(LedgerError, match="already"):
        ledger.settle(first, receipt.model_copy(update={"estimated_usd": Decimal("0.002")}))
    verified = ledger.record_billed_charge(first.attempt_id, Decimal("0.02"))
    assert ledger.record_billed_charge(first.attempt_id, Decimal("0.02")) == verified
    report = ledger.reconcile()
    assert report["dispatch_frozen"] and report["totals"]["billed_usd"] == Decimal("0.02")
    assert report["totals"]["estimated_usd"] == Decimal("0.001")
    with pytest.raises(LedgerError, match="paused"):
        _reserve(ledger, _reservation(3))


@pytest.mark.parametrize("usage", [ProviderUsage(), ProviderUsage(input_tokens=0),
                                   ProviderUsage(input_tokens=0, output_tokens=0, total_tokens=0)])
def test_missing_metadata_stays_unknown_and_verified_zero_releases_hold(ledger, usage):
    _, result = interpret(ledger, FakeAdapter(reply(usage=usage)))
    report = ledger.reconcile()
    attempt, = report["attempts"]
    assert result.disposition == "proposed" and attempt.total_tokens is usage.total_tokens
    assert report["totals"]["unreconciled_attempts"] == (usage.total_tokens is None)
    if usage.total_tokens is None:
        assert report["totals"]["unreconciled_exposure_usd"] == attempt.reserved_usd
    else:
        assert report["totals"]["estimated_usd"] == 0


def test_returned_model_or_token_bound_discrepancy_pauses_dispatch(ledger):
    _, result = interpret(ledger, FakeAdapter(reply(model="unapproved-model")))
    record, = ledger.reconcile()["attempts"]
    assert result.disposition == "unresolved" and record.returned_model is None
    assert ledger.reconcile()["dispatch_frozen"]


def test_known_pricing_thresholds_and_invalid_token_totals():
    assert token_cost(100, 20, Decimal("1.2"), Decimal(4)) == Decimal("0.0002")
    limits = BillableLimits(1_050_000, 500, 272_000)
    config = settings(model=FULL, input_usd_per_million=Decimal("2.50"), output_usd_per_million=Decimal(15))
    assert limits.estimate(config, 272_000, 1000) == Decimal("0.695")
    assert limits.estimate(config, 272_001, 1000) == Decimal("1.382505")
    with pytest.raises(ValidationError):
        ProviderUsage(input_tokens=2, output_tokens=3, total_tokens=4)


@pytest.mark.parametrize("status", [200, 401, 429, 500, "timeout"])
def test_direct_sdk_uses_mocked_transport_and_never_retries_internally(monkeypatch, status):
    httpx = pytest.importorskip("httpx")
    pytest.importorskip("openai")
    seen = []
    monkeypatch.setenv("OPENAI_API_KEY", "development-only")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:1")
    monkeypatch.setenv("OPENAI_ORG_ID", "development-only")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "development-only")

    def handle(request):
        seen.append(request)
        assert str(request.url) == "https://api.openai.com/v1/responses"
        assert hashlib.sha256(request.headers["authorization"].encode()).digest() == hashlib.sha256(
            ("Bearer " + PLACEHOLDER).encode()).digest()
        assert "openai-project" not in request.headers and "openai-organization" not in request.headers
        assert request.headers["x-client-request-id"] == "offline-attempt"
        assert request.extensions["timeout"]["read"] == 7
        body = json.loads(request.content)
        assert body["store"] is False and body["tools"] == [] and body["truncation"] == "disabled"
        assert body["reasoning"] == {"effort": "none"} and body["temperature"] == 0.2
        assert body["text"]["format"]["strict"] is True and body["model"] == MINI
        if status == "timeout":
            raise httpx.ReadTimeout("simulated timeout", request=request)
        if status != 200:
            return httpx.Response(status, json={"error": {"message": PLACEHOLDER}}, headers={"retry-after": "2"})
        return httpx.Response(200, headers={"x-request-id": "req_fixture"}, json={
            "id": "resp_fixture", "object": "response", "status": "completed", "model": MINI,
            "usage": {"input_tokens": 30, "output_tokens": 10, "total_tokens": 40,
                      "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}},
            "output": [{"id": "msg_fixture", "type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "annotations": [], "text": json.dumps(SUGGESTION)}]}],
        })

    config = settings(provider="openai", model=MINI, temperature=Decimal("0.2"), timeout_seconds=Decimal(7))
    adapter = inference._OpenAIAdapter(config, SecretStr(PLACEHOLDER), transport=httpx.MockTransport(handle))
    if status == 200:
        result = adapter.invoke("System instructions", "{}", inference._Suggestions.model_json_schema(), "offline-attempt")
        assert result.status == "completed" and result.usage.total_tokens == 40 and result.request_id == "req_fixture"
    else:
        with pytest.raises(ProviderFailure) as caught:
            adapter.invoke("System instructions", "{}", inference._Suggestions.model_json_schema(), "offline-attempt")
        assert caught.value.code == {401: "authentication", 429: "rate_limit", 500: "provider_error",
                                     "timeout": "timeout"}[status]
        assert PLACEHOLDER not in str(caught.value)
    assert len(seen) == 1


@pytest.fixture
def mock_environment(tmp_path, monkeypatch):
    for name in tuple(os.environ):
        if name.startswith("CAMPAIGN_INFERENCE_"):
            monkeypatch.delenv(name)
    path = tmp_path / ".env"
    original = ("CAMPAIGN_INFERENCE_MODE=live\nCAMPAIGN_INFERENCE_AUTHORIZED=1\n"
                f"CAMPAIGN_INFERENCE_API_KEY={PLACEHOLDER}\n"
                "CAMPAIGN_INFERENCE_PRIOR_SPEND_USD=18.50\nCAMPAIGN_INFERENCE_PRICE_VERSION=fixture\n"
                "CAMPAIGN_INFERENCE_INPUT_USD_PER_MILLION=0.75\nCAMPAIGN_INFERENCE_OUTPUT_USD_PER_MILLION=4.50\n")
    path.write_text(original, encoding="utf-8")
    monkeypatch.setattr(inference, "ROOT", tmp_path)

    def start(*responses):
        fake = FakeAdapter(*responses)
        monkeypatch.setattr(inference, "_OpenAIAdapter", lambda config, key: fake)
        service = Interpreter.from_environment("revocation_fixture", path)
        assert service.ledger is not None
        return service, fake

    return path, original, start


@pytest.mark.parametrize(("old", "new"), [
    ("MODE=live", "MODE=off"), ("AUTHORIZED=1", "AUTHORIZED=0"),
    ("AUTHORIZED=1", "AUTHORIZED=invalid"), ("PRICE_VERSION=fixture", "PRICE_VERSION=changed"),
    ("TIMEOUT_SECONDS=20", "TIMEOUT_SECONDS=30"),
    (f"API_KEY={PLACEHOLDER}", f"API_KEY={PLACEHOLDER}-rotated"),
])
def test_effective_revocation_before_first_dispatch(mock_environment, old, new):
    path, original, start = mock_environment
    original += "CAMPAIGN_INFERENCE_TIMEOUT_SECONDS=20\n"
    path.write_text(original, encoding="utf-8")
    service, fake = start(reply(model=MINI))
    path.write_text(original.replace(old, new), encoding="utf-8")
    result = service.interpret(TASK, (FACT,), POLICY)
    assert result.disposition == "unresolved" and not result.usage_ids and not fake.calls
    assert service.usage_report()["totals"]["calls"] == 0


def test_process_precedence_blocks_existing_interpreter_and_cached_proposals(mock_environment, monkeypatch):
    _, _, start = mock_environment
    service, fake = start(reply(model=MINI))
    first = service.interpret(TASK, (FACT,), POLICY)
    assert first.disposition == "proposed"
    monkeypatch.setenv("CAMPAIGN_INFERENCE_AUTHORIZED", "0")
    cached_task = service.interpret(TASK, (FACT,), POLICY)
    new_task = service.interpret(TASK.model_copy(update={"question": "A second approved criterion?"}), (FACT,), POLICY)
    assert cached_task.disposition == new_task.disposition == "unresolved"
    assert not cached_task.usage_ids and not new_task.usage_ids and len(fake.calls) == 1
    assert service.usage_report()["totals"]["cache_hits"] == 0


def test_revocation_during_backoff_keeps_first_hold_and_blocks_retry(mock_environment, monkeypatch):
    path, original, start = mock_environment
    service, fake = start(ProviderFailure("timeout"), reply(model=MINI))
    waits = []

    def revoke(delay):
        waits.append(delay)
        path.write_text(original.replace("AUTHORIZED=1", "AUTHORIZED=0"), encoding="utf-8")

    monkeypatch.setattr(inference, "sleep", revoke)
    result = service.interpret(TASK, (FACT,), POLICY)
    report = service.usage_report()
    assert result.disposition == "unresolved" and waits == [0.5] and len(fake.calls) == 1
    assert len(result.usage_ids) == report["totals"]["calls"] == 1
    attempt, = report["attempts"]
    assert report["totals"]["unreconciled_exposure_usd"] == attempt.reserved_usd


@pytest.mark.parametrize("revoke_on", (0, 1))
def test_revocation_after_reservation_releases_only_undispatched_attempt(mock_environment, monkeypatch, revoke_on):
    path, original, start = mock_environment
    service, fake = start(ProviderFailure("timeout"))
    reserve = service.ledger.reserve

    def reserve_then_revoke(receipt, **kwargs):
        reserve(receipt, **kwargs)
        if receipt.retry_index == revoke_on:
            path.write_text(original.replace("MODE=live", "MODE=off"), encoding="utf-8")

    monkeypatch.setattr(inference, "sleep", lambda delay: None)
    monkeypatch.setattr(service.ledger, "reserve", reserve_then_revoke)
    result = service.interpret(TASK, (FACT,), POLICY)
    report = service.usage_report()
    assert result.disposition == "unresolved"
    assert len(result.usage_ids) == len(fake.calls) == report["totals"]["calls"] == revoke_on
    assert report["totals"]["unreconciled_attempts"] == revoke_on
    assert bool(report["totals"]["exposure_usd"]) == bool(revoke_on)


@pytest.mark.parametrize("secret", [PLACEHOLDER, "OpaqueSyntheticCredentialForM7"])
def test_secret_run_id_is_rejected_without_exposing_it(secret, caplog, capsys):
    with pytest.raises(InferenceConfigurationError) as caught:
        Interpreter(run_id=secret, credential=SecretStr(secret))
    service = Interpreter(credential=SecretStr(secret))
    service.run_id = secret  # The report boundary also protects mutated metadata.
    public = service.usage_report()
    assert public["run_id"] == "[redacted]"
    assert all(secret not in text for text in (str(caught.value), repr(public), caplog.text, capsys.readouterr().out))


def test_offline_clis_do_not_echo_synthetic_application_credential(tmp_path):
    program = """
import sys
class NoProvider:
    def find_spec(self, name, path=None, target=None):
        if name.partition('.')[0] in {'openai', 'httpx', 'anthropic'}:
            raise AssertionError('Unexpected provider import')
def prohibit(event, args):
    if event.startswith('socket.') or event == 'sqlite3.connect':
        raise AssertionError('Unexpected network or ledger access')
sys.addaudithook(prohibit)
sys.meta_path.insert(0, NoProvider())
sys.path.insert(0, sys.argv[1])
import main
from evaluation import main as audit
assert main.main(['--split', 'sample', '--validate-config']) == 0
assert audit.main(['--split', 'sample']) == 0
"""
    env = {name: os.environ[name] for name in ("SystemRoot", "WINDIR", "TEMP", "TMP") if name in os.environ}
    env["CAMPAIGN_INFERENCE_API_KEY"] = PLACEHOLDER
    completed = subprocess.run([sys.executable, "-IB", "-c", program, str(CODE)], cwd=tmp_path,
                               env=env, capture_output=True, timeout=15, text=True)
    assert PLACEHOLDER not in completed.stdout + completed.stderr
    assert completed.returncode == 0, completed.stderr
    assert "inference off" in completed.stdout and "Verified 37 sample request identities" in completed.stdout


@pytest.mark.parametrize("location", ["case_id", "campaign_id", "fact_id", "source", "subject_ids", "cue_id", "read_id"])
def test_credential_bearing_case_task_and_source_identifiers_are_not_admitted(ledger, location):
    task, fact = TASK, FACT
    if location in ("case_id", "campaign_id"):
        key = KEY.model_copy(update={location: PLACEHOLDER})
        task = TASK.model_copy(update={"key": key})
        fact = FACT.model_copy(update={"key": key})
    elif location == "fact_id":
        fact = FACT.model_copy(update={"fact_id": PLACEHOLDER})
    elif location == "source":
        fact = FACT.model_copy(update={"source": FACT.source.model_copy(update={"native_key": (PLACEHOLDER,)})})
    elif location == "read_id":
        action = ResolveReference(key=KEY, action_id=PLACEHOLDER, version="1", obligation_ids=(),
                                  prerequisite_event_ids=(), reason="Peer read", required=False, attempt=1,
                                  tool="resolve_reference", args={"brand": "Peer", "purpose": "inspiration"})
        task = TASK.model_copy(update={"candidate_actions": (action,)})
    else:
        task = TASK.model_copy(update={location: (PLACEHOLDER,) if location == "subject_ids" else PLACEHOLDER})
    fake = FakeAdapter()
    service, result = interpret(ledger, fake, task=task, facts=(fact,))
    assert result.disposition == "unresolved" and not result.usage_ids and not fake.calls
    assert PLACEHOLDER not in result.model_dump_json() and PLACEHOLDER not in repr(service.usage_report())


def test_usage_report_redacts_old_provider_case_and_task_metadata_without_rewriting_ledger(ledger, capsys, caplog):
    record = _reservation(1)
    shared = _reservation(2)
    _reserve(ledger, record)
    _reserve(ledger, shared)
    old = record.model_copy(update={"run_id": PLACEHOLDER, "case_id": PLACEHOLDER, "provider": PLACEHOLDER,
                                    "requested_model": PLACEHOLDER, "shared_task_id": None,
                                    "price_version": PLACEHOLDER, "request_id": PLACEHOLDER})
    old_shared = shared.model_copy(update={"run_id": PLACEHOLDER, "case_id": None, "shared_task_id": PLACEHOLDER})
    with sqlite3.connect(ledger.path) as db:
        db.executemany("UPDATE attempts SET run_id=?, receipt=? WHERE attempt_id=?",
                       [(PLACEHOLDER, value.model_dump_json(), value.attempt_id) for value in (old, old_shared)])
    public = ledger.reconcile(PLACEHOLDER)
    attempt, shared_attempt = public["attempts"]
    assert public["run_id"] == public["models"][0]["provider"] == public["models"][0]["model"] == "[redacted]"
    assert attempt.case_id == attempt.price_version == attempt.request_id == "[redacted]"
    assert shared_attempt.shared_task_id == "[redacted]"
    assert PLACEHOLDER not in repr(public) and PLACEHOLDER not in attempt.model_dump_json()
    print(attempt.model_dump_json())  # Exercise serialization/console display of the already-redacted report.
    captured = capsys.readouterr()
    assert PLACEHOLDER not in captured.out + captured.err + caplog.text
    with sqlite3.connect(ledger.path) as db:
        assert db.execute("SELECT receipt FROM attempts WHERE attempt_id=?", (record.attempt_id,)).fetchone()[0] == old.model_dump_json()


def test_ledger_rejects_known_credential_in_attempt_metadata(tmp_path):
    secret = "FixtureOpaqueSecret"
    book = Ledger(tmp_path / "ledger.sqlite", Decimal("18.50"), credential=SecretStr(secret))
    record = _reservation(1).model_copy(update={"case_id": None, "shared_task_id": secret})
    with pytest.raises(LedgerError) as caught:
        _reserve(book, record)
    assert secret not in str(caught.value) and book.reconcile()["totals"]["calls"] == 0


def test_provider_request_id_and_trace_bound_result_do_not_echo_known_credential(ledger):
    secret = "OpaqueSyntheticModelSecret"
    fake = FakeAdapter(reply(request_id="req_" + secret))
    service, result = interpret(ledger, fake, credential=SecretStr(secret))
    assert result.disposition == "proposed" and len(fake.calls) == 1
    receipt, = service.usage_report()["attempts"]
    assert receipt.request_id is None and secret not in result.model_dump_json()


@pytest.mark.parametrize(("status", "code", "kind", "header", "expected", "delay"), [
    (429, "credit_balance_exhausted", None, "1", "billing_or_quota", None),
    (429, "organization_spend_limit_exceeded", None, "1", "billing_or_quota", None),
    (429, "project_spend_limit_exceeded", "insufficient_quota", "1", "billing_or_quota", None),
    (429, "api_key_spend_limit_exceeded", None, "1", "billing_or_quota", None),
    (429, "organization_usage_limit_exceeded", None, "1", "billing_or_quota", None),
    (429, None, "insufficient_quota", "1", "billing_or_quota", None),
    (402, "billing_not_active", None, "2", "billing_or_quota", None),
    (429, "unknown_terminal_signal", "rate_limit_error", "1", "invalid_request", None),
    (429, None, None, None, "invalid_request", None),
    (429, "rate_limit_exceeded", None, "2", "rate_limit", 2),
    (429, "slow_down", "rate_limit_error", "1.5", "rate_limit", 1.5),
    (503, "server_is_overloaded", None, "3", "provider_error", 3),
    (503, "server_is_overloaded", None, "Wed, 01 Jan 2098 00:00:00 GMT", "provider_error", None),
    (501, None, None, "2", "invalid_request", None),
])
def test_provider_codes_classify_terminal_errors_and_bound_retries(ledger, monkeypatch, caplog,
                                                               status, code, kind, header, expected, delay):
    httpx = pytest.importorskip("httpx")
    pytest.importorskip("openai")
    config = settings(provider="openai", model=MINI)
    calls, waits = [], []
    monkeypatch.setattr(inference, "sleep", waits.append)

    def handle(request):
        calls.append(request.url)
        error = {"message": PLACEHOLDER}
        if code is not None:
            error["code"] = code
        if kind is not None:
            error["type"] = kind
        headers = {} if header is None else {"retry-after": header}
        return httpx.Response(status, json={"error": error}, headers=headers)

    adapter = inference._OpenAIAdapter(config, SecretStr(PLACEHOLDER), transport=httpx.MockTransport(handle))
    service, result = interpret(ledger, adapter, config=config, credential=SecretStr(PLACEHOLDER))
    report = service.usage_report()
    assert result.disposition == "unresolved" and len(calls) == (2 if delay is not None else 1)
    assert waits == ([] if delay is None else [delay])
    assert all(attempt.failure_code == expected for attempt in report["attempts"])
    assert PLACEHOLDER not in caplog.text + result.model_dump_json() + repr(report)


@pytest.mark.parametrize("text", [
    "Contact: example@example.invalid.", "Contact: demo＠example．invalid", "Call 415.555.0199", "+1 (415) 555-0199",
    "ID 000-00-0000", "Card reference 4000 0000 0000 0000", "Customer ID: example", "Customer name: Example Person",
    "12 Example Avenue", "https://example.invalid/path?member=fixture", "<p>document</p>",
    "data:application/octet-stream;base64,AAAA", PLACEHOLDER, "Authorization: Bearer fixturevalue", "Hello\x00world",
    "control\u200bvalue", '{"structured":"body"}', "ü" * 1025,
])
def test_deterministic_admission_withholds_sensitive_or_unsupported_text(text):
    assert not text_admitted(text, "text/plain", EXCERPT_BYTE_LIMIT)


@pytest.mark.parametrize("text", ["Café spend was $145.00 on 2026-02-15.", "Only after audit clears.",
                                 "ROAS 4.25 and 120 orders\nApproved for the UK market."])
def test_deterministic_admission_accepts_bounded_plain_marketing_text(text):
    assert text_admitted(text, "text/plain", EXCERPT_BYTE_LIMIT)
    assert not text_admitted(text, "application/pdf", EXCERPT_BYTE_LIMIT)


@pytest.mark.parametrize("invalid", ["question", "question_mime", "mime", "personal", "span", "oversize"])
def test_inadmissible_batch_withheld_before_any_reservation(ledger, invalid):
    task = TASK
    extra = FACT.model_copy(update={"fact_id": "second"})
    if invalid == "question":
        task = TASK.model_copy(update={"question": "Lead contact demo@example.invalid"})
    elif invalid == "question_mime":
        task = TASK.model_copy(update={"question_content_type": "application/json"})
    elif invalid == "mime":
        extra = extra.model_copy(update={"content_type": "application/pdf"})
    elif invalid == "personal":
        extra = extra.model_copy(update={"excerpt": "Telephone: 555-0100"})
    elif invalid == "span":
        extra = extra.model_copy(update={"source_start": 10, "source_end": 200})
    else:
        extra = extra.model_copy(update={"excerpt": "é" * 1100})
    fake = FakeAdapter()
    service, result = interpret(ledger, fake, task=task, facts=(FACT, extra))
    assert result.disposition == "unresolved" and "screening" in result.issue
    assert not result.usage_ids and not result.evidence and not fake.calls
    assert service.usage_report()["totals"]["calls"] == 0


def test_admitted_excerpt_preserves_unicode_offsets_and_local_provenance(ledger):
    literal = "Café spend was $145.00 on 2026-02-15."
    excerpt = FACT.model_copy(update={"excerpt": literal, "source_start": 37, "source_end": 37 + len(literal)})
    span = {"fact_id": excerpt.fact_id, "start": 0, "end": 4, "quote": "Café"}
    fake = FakeAdapter(reply(SUGGESTION | {"clause": CLAUSE | {"supporting": span, "condition": None}}))
    _, result = interpret(ledger, fake, facts=(excerpt,))
    _, payload, _ = fake.calls[0]
    assert payload["facts"] == [{"id": excerpt.fact_id, "excerpt": literal, "frame_or_card_id": None}]
    assert result.span_proposals[0].supporting.quote == "Café"
    admitted, = result.evidence
    assert (admitted.source, admitted.source_start, admitted.source_end) == (FACT.source, 37, 37 + len(literal))
