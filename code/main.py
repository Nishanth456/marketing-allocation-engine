"""Validate configuration or publish an offline campaign run."""

import argparse
from decimal import Decimal
from pathlib import Path
import tomllib

from pydantic import ValidationError

from campaign.contracts import RunConfig, paths_overlap


CODE_ROOT = Path(__file__).resolve().parent
ROOT = CODE_ROOT.parent
DATASET = ROOT / "dataset"
SCORED_OUTPUT = ROOT / "output.csv"
SCORED_RUN_DIR = CODE_ROOT / "evaluation" / "traces"
SAMPLE_ROOT = ROOT / ".runs" / "sample"
DESTINATIONS = {
    "scored": (SCORED_OUTPUT, SCORED_RUN_DIR),
    "sample": (SAMPLE_ROOT / "sample_output.csv", SAMPLE_ROOT / "traces"),
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate configuration or publish an offline campaign run.")
    parser.add_argument("--config", type=Path, help="TOML configuration file")
    parser.add_argument("--split", choices=tuple(DESTINATIONS), help="request split (default: scored)")
    parser.add_argument("--dataset", type=Path, help="directory containing the supplied release")
    parser.add_argument("--output", type=Path, help="destination CSV path")
    parser.add_argument("--run-dir", type=Path, help="destination trace directory")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--validate-config", action="store_true", help="check settings without executing a batch")
    actions.add_argument("--run", action="store_true", help="evaluate and publish the selected split offline")
    parser.add_argument("--run-id", help="optional identifier for a producing run")
    return parser


def load_config(args: argparse.Namespace) -> RunConfig:
    settings = {}
    if args.config is not None:
        with args.config.open("rb") as source:
            settings = tomllib.load(source, parse_float=Decimal)
        if isinstance(settings.get("approved_model_ids"), list):
            settings["approved_model_ids"] = tuple(settings["approved_model_ids"])
    for name in ("split", "dataset", "output", "run_dir"):
        value = getattr(args, name)
        if value is not None:
            settings[name] = value
    split = settings.get("split", "scored")
    if not isinstance(split, str) or split not in DESTINATIONS:
        raise ValueError("split must be scored or sample")
    output, run_dir = DESTINATIONS[split]
    settings.setdefault("dataset", DATASET)
    settings.setdefault("output", output)
    settings.setdefault("run_dir", run_dir)
    config = RunConfig.model_validate(settings)
    validate_destinations(config)
    return config


def validate_destinations(config: RunConfig) -> None:
    dataset = config.dataset.resolve()
    if not dataset.is_dir():
        raise ValueError("dataset must be an existing directory")
    if not config.request_file.is_file() or not config.request_file.resolve().is_relative_to(dataset):
        raise ValueError(f"missing or out-of-dataset request file: {config.request_file.name}")
    if config.split == "sample":
        reserved = (SCORED_OUTPUT, SCORED_RUN_DIR)
    else:
        reserved = (SAMPLE_ROOT,)
    protected = (DATASET, ROOT / "codex", *reserved)
    for destination in (config.output, config.run_dir):
        path = destination.resolve()
        if any(paths_overlap(path, item.resolve()) for item in protected):
            raise ValueError("destination overlaps protected inputs or the other split")
        if any(parent.exists() and not parent.is_dir() for parent in path.parents):
            raise ValueError("destination has a non-directory parent")
    if config.output.exists() or config.output.is_symlink():
        raise ValueError("output must be a new CSV path")
    if config.run_dir.exists() and (
        not config.run_dir.is_dir() or any(config.run_dir.iterdir())
    ):
        raise ValueError("run directory must be absent or empty")
    if config.ledger is not None:
        ledger = config.ledger.resolve()
        if any(paths_overlap(ledger, path.resolve()) for path in (*protected, CODE_ROOT)):
            raise ValueError("ledger overlaps protected inputs, artifacts or code")


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if not (args.run or args.validate_config):
        parser.error("choose --run or --validate-config")
    if args.run_id is not None and not args.run:
        parser.error("--run-id requires --run")
    try:
        config = load_config(args)
    except ValidationError as exc:
        # Avoid echoing unexpected input values that might contain credentials.
        problems = exc.errors(include_input=False, include_context=False, include_url=False)
        parser.error("; ".join(f"{'.'.join(map(str, item['loc'])) or 'config'}: {item['msg']}" for item in problems))
    except tomllib.TOMLDecodeError:
        parser.error("config file is not valid TOML")
    except OSError:
        parser.error("a configuration or destination path could not be accessed")
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    if args.validate_config:
        print(f"Configuration valid ({config.split}, inference {config.mode}).")
        return 0
    from campaign.api import publish_batch
    from campaign.publication import PublicationError

    try:
        manifest = publish_batch(config, run_id=args.run_id)
    except PublicationError as exc:
        failure = exc.diagnostic
        case = f" for {failure.case_id}" if failure.case_id else ""
        cause = f" ({failure.cause_code})" if failure.cause_code else ""
        parser.exit(1, f"Run failed at {failure.stage}{case}: {failure.code}{cause}. {failure.detail}\n")
    print(f"Published {manifest.case_count} {manifest.split} cases ({manifest.run_id}, inference off).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
