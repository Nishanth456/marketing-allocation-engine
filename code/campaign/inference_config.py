"""Application-only inference settings and credential loading."""

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
import os
from pathlib import Path
import re
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, SecretStr, ValidationError, model_validator

from .contracts import Contract, Effort, ID, Number, PLANNED_API_CEILING_USD, USD, decimal_from_text


ROOT = Path(__file__).resolve().parents[2]
PREFIX = "CAMPAIGN_INFERENCE_"
MINI = "gpt-5.4-mini-2026-03-17"
FULL = "gpt-5.4-2026-03-05"
Rate = Annotated[Number, Field(gt=0, le=1000, decimal_places=3)]


class InferenceSettings(Contract):
    model_config = ConfigDict(hide_input_in_errors=True)
    mode: Literal["off", "live"] = "off"
    authorized: bool = False
    provider: ID = "openai"
    model: ID = MINI
    effort: Effort = "minimal"
    temperature: Annotated[Number, Field(ge=0, le=2)] | None = None
    timeout_seconds: Annotated[Number, Field(gt=0, le=120)] = Decimal(20)
    max_output_tokens: Annotated[int, Field(ge=16, le=1500)] = 500
    max_input_bytes: Annotated[int, Field(ge=1, le=16000)] = 8000
    retries: Annotated[int, Field(ge=0, le=1)] = 1
    backoff_seconds: Annotated[Number, Field(ge=0, le=10)] = Decimal("0.5")
    case_attempts: Annotated[int, Field(ge=1, le=4)] = 4
    case_limit_usd: USD = Decimal(2)
    stage: Literal["pilot", "rehearsal", "final", "correction", "maintenance"] = "pilot"
    stage_limit_usd: USD = Decimal(5)
    planned_limit_usd: USD = PLANNED_API_CEILING_USD
    prior_spend_usd: USD | None = None
    price_version: ID | None = None
    input_usd_per_million: Rate | None = None
    output_usd_per_million: Rate | None = None

    @model_validator(mode="after")
    def validate_limits(self):
        if self.planned_limit_usd > PLANNED_API_CEILING_USD:
            raise ValueError("planned inference limit exceeds the project ceiling")
        if not self.case_limit_usd <= self.stage_limit_usd <= self.planned_limit_usd:
            raise ValueError("case, stage and planned limits must be in ascending order")
        if self.provider == "openai" and self.temperature is not None and self.effort != "minimal":
            raise ValueError("the OpenAI temperature setting requires minimal effort")
        prices = (self.price_version, self.input_usd_per_million, self.output_usd_per_million)
        if any(value is not None for value in prices) and any(value is None for value in prices):
            raise ValueError("price version and both rates must be supplied together")
        return self


class InferenceConfigurationError(ValueError):
    """A safe configuration diagnostic without environment values."""


def _dotenv(path: Path) -> dict[str, str]:
    try:
        contents = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError):
        raise InferenceConfigurationError("Cannot read application inference environment file.") from None
    values = {}
    for line in contents.splitlines():
        line = line.strip()
        if not line.startswith(PREFIX):
            continue
        name, separator, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not separator or not re.fullmatch(PREFIX + r"[A-Z_]+", name) or name in values:
            raise InferenceConfigurationError("Invalid or duplicate application environment assignment.")
        if len(value) >= 2 and value[0] in "\"'" and value[-1] == value[0]:
            value = value[1:-1]
        values[name] = value
    return values


def load_application_environment(
    env_file: Path = ROOT / ".env", environ: Mapping[str, str] | None = None,
) -> tuple[InferenceSettings, SecretStr | None]:
    """Read only the application namespace, with process settings taking precedence."""
    values = _dotenv(env_file)
    process = os.environ if environ is None else environ
    values.update((name, value) for name, value in process.items() if name.startswith(PREFIX))
    known = {PREFIX + field.upper(): field for field in InferenceSettings.model_fields}
    key_name = PREFIX + "API_KEY"
    if values.keys() - (known.keys() | {key_name}):
        raise InferenceConfigurationError("Unknown application inference environment setting.")
    parsed = {}
    numerics = {"timeout_seconds", "temperature", "backoff_seconds", "case_limit_usd", "stage_limit_usd",
                "planned_limit_usd", "prior_spend_usd", "input_usd_per_million", "output_usd_per_million"}
    integers = {"max_output_tokens", "max_input_bytes", "case_attempts", "retries"}
    optional = {"temperature", "prior_spend_usd", "price_version", "input_usd_per_million", "output_usd_per_million"}
    for env_name, field in known.items():
        if env_name not in values:
            continue
        value = values[env_name]
        if not value and field in optional:
            continue
        try:
            if field == "authorized":
                value = {"0": False, "1": True}[value]
            elif field in numerics:
                value = decimal_from_text(value)
            elif field in integers:
                if re.fullmatch(r"[0-9]{1,8}", value) is None:
                    raise ValueError
                value = int(value)
        except (ValueError, KeyError, InvalidOperation):
            raise InferenceConfigurationError(f"Invalid setting {env_name}.") from None
        parsed[field] = value
    try:
        settings = InferenceSettings.model_validate(parsed)
    except ValidationError:
        raise InferenceConfigurationError("Invalid application inference configuration.") from None
    raw_key = values.get(key_name)
    credential = SecretStr(raw_key) if settings.mode == "live" and settings.authorized and raw_key else None
    return settings, credential
