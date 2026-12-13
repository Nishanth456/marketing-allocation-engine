"""Exercise the proposed one-shot command exclusively with mocked HTTP transport."""

from decimal import Decimal
import json
import os

import pytest

import m7_inference_smoke as smoke
from campaign import inference
from campaign.accounting import Ledger


MOCK_KEY = "sk-fixture-synthetic-smoke-not-a-credential"


@pytest.fixture
def fixture_config(tmp_path, monkeypatch):
    for key in tuple(os.environ):
        if key.startswith("CAMPAIGN_INFERENCE_"):
            monkeypatch.delenv(key)
    prompt = smoke.ROOT / "code" / "prompts" / "clauses.md"
    target = tmp_path / "code" / "prompts" / "clauses.md"
    target.parent.mkdir(parents=True)
    target.write_bytes(prompt.read_bytes())
    monkeypatch.setattr(smoke, "ROOT", tmp_path)
    monkeypatch.setattr(inference, "ROOT", tmp_path)
    settings = smoke._preview(smoke.reviewed_request())["file_settings_after_separate_approval"]
    settings.update(CAMPAIGN_INFERENCE_API_KEY=MOCK_KEY, CAMPAIGN_INFERENCE_PRIOR_SPEND_USD="18.50")

    def configure(**changes):
        (tmp_path / ".env").write_text(
            "".join(f"{key}={value}\n" for key, value in (settings | changes).items()), encoding="utf-8",
        )

    return configure


def sdk_response(*, usage=True, malformed=False):
    quote = {"fact_id": smoke.FACT_ID, "start": 0, "end": len(smoke.EXCERPT), "quote": smoke.EXCERPT}
    content = {"clause": {"kind": "condition", "subject_ids": [], "authority": "context", "supporting": quote,
                          "condition": quote, "confidence": "high"}, "observation": None, "read": None}
    return {
        "id": "resp_smoke", "object": "response", "status": "completed", "model": smoke.SETTINGS.model,
        "output": [{"id": "msg_smoke", "type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "annotations": [],
                                 "text": json.dumps({"unexpected": MOCK_KEY} if malformed else content)}]}],
        "usage": {"input_tokens": 50, "output_tokens": 40, "total_tokens": 90,
                  "input_tokens_details": {"cached_tokens": 5},
                  "output_tokens_details": {"reasoning_tokens": 0}} if usage else None,
    }


def mock_transport(monkeypatch, outcome="success"):
    httpx = pytest.importorskip("httpx")
    pytest.importorskip("openai")
    original_adapter = inference._OpenAIAdapter
    monkeypatch.setenv("OPENAI_API_KEY", "dummy-unrelated-developer-credential")
    calls = []

    def handle(request):
        calls.append(request.headers["x-client-request-id"])
        assert request.method == "POST" and str(request.url) == smoke.ENDPOINT
        assert request.headers["authorization"] == "Bearer " + MOCK_KEY
        assert request.extensions["timeout"]["read"] == 20
        assert json.loads(request.content) == smoke.reviewed_request()
        if outcome == "timeout":
            raise httpx.ReadTimeout(MOCK_KEY, request=request)
        if outcome == "quota":
            return httpx.Response(429, json={"error": {"code": "credit_balance_exhausted", "message": MOCK_KEY}})
        return httpx.Response(200, headers={"x-request-id": "req_smoke"}, json=sdk_response(
            usage=outcome != "missing_usage", malformed=outcome == "malformed"))

    monkeypatch.setattr(inference, "_OpenAIAdapter", lambda config, key: original_adapter(
        config, key, transport=httpx.MockTransport(handle)))
    return calls


def test_default_preview_has_no_credential_or_adapter_dependency(monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail("Offline preview must not load credentials or construct an interpreter")

    monkeypatch.setattr(smoke, "load_application_environment", forbidden)
    monkeypatch.setattr(smoke.Interpreter, "from_environment", forbidden)
    assert smoke.main([]) == 0
    out = capsys.readouterr()
    plan = json.loads(out.out)
    assert plan["status"] == "preview_only" and plan["sdk"]["max_retries"] == 0
    assert plan["planned_dispatches"] == 1 and Decimal(plan["reserved_usd"]) == Decimal("0.301152")
    assert "CAMPAIGN_INFERENCE_API_KEY" not in out.out and not out.err


@pytest.mark.parametrize("override", [
    {"CAMPAIGN_INFERENCE_MODE": "off", "CAMPAIGN_INFERENCE_AUTHORIZED": "0"},
    {"CAMPAIGN_INFERENCE_RETRIES": "1"},
    {"CAMPAIGN_INFERENCE_PRIOR_SPEND_USD": ""},
])
def test_execute_refuses_inactive_or_different_smoke_settings(fixture_config, monkeypatch, capsys, override):
    fixture_config(**override)

    def forbidden(*args, **kwargs):
        pytest.fail("Unreviewed settings must be refused before constructing an interpreter")

    monkeypatch.setattr(smoke.Interpreter, "from_environment", forbidden)
    assert smoke.main(["--execute"]) == 1
    out = capsys.readouterr()
    assert json.loads(out.out)["status"] == "blocked" and MOCK_KEY not in out.out + out.err


def test_execute_rejects_named_process_credential_before_loading_settings(fixture_config, monkeypatch, capsys):
    fixture_config()
    monkeypatch.setenv("CAMPAIGN_INFERENCE_API_KEY", MOCK_KEY)
    assert smoke.main(["--execute"]) == 1
    out = capsys.readouterr()
    result = json.loads(out.out)
    assert result["status"] == "blocked" and ".env only" in result["reason"]
    assert MOCK_KEY not in out.out + out.err


def test_mocked_success_reconciles_receipt_and_refuses_repeat(fixture_config, monkeypatch, capsys):
    fixture_config()
    calls = mock_transport(monkeypatch)
    assert smoke.main(["--execute"]) == 0
    out = capsys.readouterr()
    result = json.loads(out.out)
    assert result["status"] == "passed" and result["local_usage_reconciled"] and result["grounded_condition"]
    attempt = result["ledger_entry"]
    assert attempt["attempt_id"] == calls[0] and attempt["request_id"] == "req_smoke"
    assert attempt["retry_index"] == 0 and attempt["total_tokens"] == 90 and attempt["cached_tokens"] == 5
    assert Decimal(attempt["estimated_usd"]) == Decimal("0.0002175")
    assert Decimal(result["provider_standard_list_price_estimate_usd"]) == Decimal("0.000214125")
    assert result["verified_provider_charge_usd"] is None
    assert not any(value in out.out + out.err for value in (MOCK_KEY, smoke.EXCERPT, smoke.QUESTION))
    assert smoke.main(["--execute"]) == 1 and len(calls) == 1
    assert "already has a recorded attempt" in capsys.readouterr().out


@pytest.mark.parametrize(("outcome", "pending"), [
    ("timeout", 1), ("quota", 1), ("missing_usage", 1), ("malformed", 0),
])
def test_mocked_uncertain_or_failed_attempt_never_repeats(fixture_config, monkeypatch, capsys, outcome, pending):
    fixture_config()
    calls = mock_transport(monkeypatch, outcome)
    assert smoke.main(["--execute"]) == 1
    out = capsys.readouterr()
    result = json.loads(out.out)
    assert result["status"] == "failed_or_inconclusive_do_not_repeat"
    assert result["unreconciled_attempts"] == pending and len(calls) == 1
    if pending:
        assert Decimal(result["reservation_exposure_usd"]) == smoke.RESERVATION
    assert MOCK_KEY not in out.out + out.err
    assert smoke.main(["--execute"]) == 1 and len(calls) == 1
    assert "already has a recorded attempt" in capsys.readouterr().out


def test_project_limit_blocks_before_transport(fixture_config, monkeypatch, capsys):
    fixture_config(CAMPAIGN_INFERENCE_PRIOR_SPEND_USD="94.99")
    calls = mock_transport(monkeypatch)
    assert smoke.main(["--execute"]) == 1 and not calls
    assert json.loads(capsys.readouterr().out)["status"] == "blocked"
    ledger = Ledger(inference.ROOT / ".campaign-private" / "ledger.sqlite3", Decimal("94.99"))
    assert ledger.reconcile(smoke.RUN_ID)["totals"]["calls"] == 0
