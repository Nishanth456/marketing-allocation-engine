"""Preview or, after separate approval, run one synthetic M7 Responses check."""

import argparse
from decimal import Decimal
from importlib.metadata import version
import json
import os
from pathlib import Path

from campaign.accounting import token_cost
from campaign.contracts import CaseKey, SourceKey
from campaign.inference import (
    AllowedFact, InterpretationPolicy, InterpretationTask, Interpreter, _Suggestions, _digest, _json,
)
from campaign.inference_config import MINI, PREFIX, InferenceSettings, load_application_environment


ROOT = Path(__file__).resolve().parent.parent
RUN_ID = "m7-synthetic-smoke-01"
ENDPOINT = "https://api.openai.com/v1/responses"
KEY = CaseKey(case_id="m7-smoke-synthetic", campaign_id="m7-synthetic", as_of="2026-12-12")
QUESTION = "What condition does the fixture state?"
EXCERPT = "Only after audit clears."
FACT_ID = "smoke_fact"
PROMPT_DIGEST = "6dea620441d6ee8cf4d2bfc7a41e5df311b2b4e38867474d2788ce882eeaf2ac"
SCHEMA_DIGEST = "91e1423fd4b3b224eaaab06e528a9f215e06c160ca7174194e7af44a1feebc97"
CACHED_INPUT_RATE = Decimal("0.075")
SETTINGS = InferenceSettings(
    mode="live", authorized=True, provider="openai", model=MINI, effort="minimal", temperature=None,
    timeout_seconds=Decimal(20), max_output_tokens=256, max_input_bytes=8000, retries=0,
    backoff_seconds=Decimal(0), case_attempts=1, case_limit_usd=Decimal("0.31"), stage="pilot",
    stage_limit_usd=Decimal("0.31"), planned_limit_usd=Decimal(95), price_version="openai-standard-2026-12-12",
    input_usd_per_million=Decimal("0.75"), output_usd_per_million=Decimal("4.50"),
)
RESERVATION = token_cost(400_000, SETTINGS.max_output_tokens, SETTINGS.input_usd_per_million,
                         SETTINGS.output_usd_per_million)


class SmokeBlocked(RuntimeError):
    """Static diagnostic that is safe to display."""


def reviewed_request() -> dict:
    """Return the reviewed complete request body, excluding credential/request headers."""
    path = ROOT / "code" / "prompts" / "clauses.md"
    instructions = path.read_text(encoding="utf-8").strip()
    schema = _Suggestions.model_json_schema()
    if _digest(instructions) != PROMPT_DIGEST or _digest(_json(schema)) != SCHEMA_DIGEST:
        raise SmokeBlocked("The M7 prompt or schema changed since review. No request was made.")
    payload = _json({"route": "clause", "question": QUESTION, "cue_id": None, "subject_ids": [],
                     "facts": [{"id": FACT_ID, "excerpt": EXCERPT, "frame_or_card_id": None}], "reads": []})
    return {
        "model": SETTINGS.model, "instructions": instructions, "input": payload, "store": False,
        "tools": [], "tool_choice": "none", "truncation": "disabled", "service_tier": "default",
        "reasoning": {"effort": "none"}, "max_output_tokens": SETTINGS.max_output_tokens,
        "text": {"format": {"type": "json_schema", "name": "interpretation", "strict": True, "schema": schema}},
    }


def _preview(request: dict) -> dict:
    file_settings = SETTINGS.model_dump(mode="json", exclude={"prior_spend_usd"})
    file_settings["authorized"] = "1"
    file_settings["temperature"] = ""
    return {
        "status": "preview_only", "method": "POST", "endpoint": ENDPOINT, "run_id": RUN_ID,
        "sdk": {"openai": "2.21.0", "httpx": "0.28.1", "max_retries": 0},
        "planned_dispatches": 1, "reserved_usd": str(RESERVATION),
        "file_settings_after_separate_approval": {PREFIX + field.upper(): value for field, value in file_settings.items()},
        "prior_spend_usd_requires_confirmation": True, "request_body": request,
    }


def _execute(request: dict) -> tuple[int, dict]:
    if any(name.startswith(PREFIX) for name in os.environ):
        raise SmokeBlocked("This smoke check requires application settings and the dedicated credential from .env only.")
    path = ROOT / ".env"
    settings = load_application_environment(path, {})[0]
    if settings.prior_spend_usd is None or settings != SETTINGS.model_copy(update={
        "prior_spend_usd": settings.prior_spend_usd,
    }):
        raise SmokeBlocked("The .env settings do not match the authorized smoke plan, or prior spending is unset.")
    if version("openai") != "2.21.0" or version("httpx") != "0.28.1":
        raise SmokeBlocked("The installed optional SDK dependencies do not match the reviewed versions.")
    service = Interpreter.from_environment(RUN_ID, path)
    if service.settings != settings or service.ledger is None:
        raise SmokeBlocked("Application configuration changed, or its dedicated credential or ledger is unavailable.")
    if service.usage_report()["totals"]["calls"]:
        raise SmokeBlocked("This smoke check already has a recorded attempt. Inspect the ledger without repeating it.")
    task = InterpretationTask(key=KEY, route="clause", question=QUESTION)
    fact = AllowedFact(key=KEY, fact_id=FACT_ID, source=SourceKey(source="synthetic_fixture", native_key=(FACT_ID,)),
                       excerpt=EXCERPT, external_allowed=True, source_start=0, source_end=len(EXCERPT))
    result = service.interpret(task, (fact,), InterpretationPolicy(external_allowed=True))
    report = service.usage_report()
    if not result.usage_ids:
        raise SmokeBlocked("No attempt was released by the inference and spending gates. Review the configuration and ledger.")
    if len(report["attempts"]) != 1 or result.usage_ids != (report["attempts"][0].attempt_id,):
        raise SmokeBlocked("The smoke receipt could not be attributed to exactly one attempt. Do not repeat the request.")
    attempt = report["attempts"][0]
    matched = (
        report["totals"]["calls"] == 1 and report["totals"]["retries"] == 0 and attempt.reserved_usd == RESERVATION
        and attempt.prompt_digest == _digest(request["instructions"] + "\n" + request["input"])
        and attempt.schema_digest == SCHEMA_DIGEST and attempt.provider == "openai"
        and attempt.requested_model == MINI and attempt.returned_model == MINI
        and attempt.request_id is not None and attempt.latency_ms is not None
        and not report["dispatch_frozen"] and report["totals"]["unreconciled_attempts"] == 0
    )
    estimated = None
    list_price = None
    if attempt.input_tokens is not None and attempt.output_tokens is not None:
        estimated = token_cost(attempt.input_tokens, attempt.output_tokens, SETTINGS.input_usd_per_million,
                               SETTINGS.output_usd_per_million)
        if attempt.cached_tokens is not None:
            list_price = token_cost(attempt.input_tokens - attempt.cached_tokens, attempt.output_tokens,
                                    SETTINGS.input_usd_per_million, SETTINGS.output_usd_per_million)
            list_price += token_cost(attempt.cached_tokens, 0, CACHED_INPUT_RATE, SETTINGS.output_usd_per_million)
        matched = (matched and attempt.total_tokens == attempt.input_tokens + attempt.output_tokens
                   and attempt.estimated_usd == estimated == report["totals"]["exposure_usd"])
    else:
        matched = False
    grounded = result.disposition == "proposed" and any(
        proposal.kind == "condition" and proposal.supporting.fact_id == FACT_ID
        for proposal in result.span_proposals
    )
    passed = matched and grounded and attempt.status == "succeeded"
    return (0 if passed else 1), {
        "status": "passed" if passed else "failed_or_inconclusive_do_not_repeat",
        "run_id": RUN_ID, "ledger_entry": attempt.model_dump(mode="json"), "grounded_condition": grounded,
        "local_usage_reconciled": matched, "provider_standard_list_price_estimate_usd": str(list_price) if list_price is not None else None,
        "verified_provider_charge_usd": str(attempt.billed_usd) if attempt.billed_usd is not None else None,
        "reservation_exposure_usd": str(report["totals"]["exposure_usd"]),
        "unreconciled_attempts": report["totals"]["unreconciled_attempts"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="M7 synthetic inference smoke check. Defaults to offline preview.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preview", action="store_true", help="show the synthetic request without loading .env or making a request")
    mode.add_argument("--execute", action="store_true", help="permit the one reviewed attempt after separate live approval")
    args = parser.parse_args(argv)
    try:
        request = reviewed_request()
        status, result = _execute(request) if args.execute else (0, _preview(request))
    except SmokeBlocked as exc:
        status, result = 1, {"status": "blocked", "reason": str(exc)}
    except KeyboardInterrupt:
        status, result = 130, {"status": "interrupted_do_not_repeat", "reason": "Inspect the private ledger before any further action."}
    except Exception:
        # Dependencies, parsing, or storage errors can contain private configuration or responses.
        status, result = 1, {"status": "preflight_or_execution_error_do_not_repeat",
                             "reason": "No raw exception details are shown. Inspect the private ledger."}
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
