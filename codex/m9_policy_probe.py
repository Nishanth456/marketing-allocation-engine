"""Run the four M9 policy interpretations in memory and record exact changes."""

from collections import Counter
from itertools import product
import json
import os
from pathlib import Path
import sqlite3
import sys


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "dataset"
CAPS = ("omit_missing", "block_missing")
SCALING = ("linear_when_supported", "explicit_only")


def run(destination):
    for key in tuple(os.environ):
        if key.upper().startswith("CAMPAIGN_INFERENCE_") or key.upper() in {"OPENAI_API_KEY", "CODEX_API_KEY"}:
            os.environ.pop(key, None)

    def guard(event, args):
        if event.startswith("socket.") or event == "import" and args[0].partition(".")[0] == "openai":
            raise AssertionError("External inference or network access is forbidden")
        if event == "open" and isinstance(args[0], str) and Path(args[0]).name in {".env", "sample_output.csv", "output.csv"}:
            raise AssertionError("Excluded input")

    sys.addaudithook(guard)
    sys.path.insert(0, str(ROOT / "code"))
    from campaign.api import evaluate_case, run_batch
    from campaign.contracts import Policy, RunConfig
    from campaign.decision import CaseDecision

    diagnostic = destination.parent / "memory-only"
    rows = {}
    with sqlite3.connect((DATASET / "case_scopes.sqlite").as_uri() + "?mode=ro", uri=True) as connection:
        for case_id, scope_id, cap in connection.execute(
            "SELECT case_id, scope_id, max_spend_usd FROM case_scopes WHERE eligible = 1 ORDER BY case_id, scope_id"
        ):
            rows.setdefault(case_id, []).append((scope_id, cap))
    results = {}
    for split in ("sample", "scored"):
        runs = {}
        for cap, scale in product(CAPS, SCALING):
            config = RunConfig(dataset=DATASET, output=diagnostic / "plans.csv", run_dir=diagnostic / "traces",
                               split=split, policy=Policy(scope_cap_mode=cap, projection_mode=scale))
            case_results = {}
            with run_batch(config) as batch:
                for identifier in batch.case_ids:
                    case = batch.bind(identifier)
                    outcome = evaluate_case(case.binding.request, context=case)
                    if not isinstance(outcome, CaseDecision):
                        case_results[identifier] = {"status": "technical_failure", "code": outcome.failure.code}
                        continue
                    value = outcome.allocation
                    case_results[identifier] = {
                        "status": value.status, "held_cents": value.portfolio.held_cents,
                        "lines": sorted([line.pair.scope_id, line.pair.ad_id, line.spend_cents]
                                        for line in value.portfolio.lines),
                    }
            runs[f"{cap}/{scale}"] = case_results
            print(split, cap, scale, dict(Counter(row["status"] for row in case_results.values())), flush=True)
        base = runs[f"{CAPS[0]}/{SCALING[0]}"]
        exposure = {key: [scope for scope, cap in rows.get(key, ()) if cap is None] for key in base}
        results[split] = {
            "eligible_null_scope_cases": {key: values for key, values in exposure.items() if values},
            "all_eligible_caps_null_count": sum(bool(values) and len(values) == len(rows[key])
                                                for key, values in exposure.items()),
            "runs": runs,
            "changed_case_ids": {name: [key for key, value in result.items() if value != base[key]]
                                 for name, result in runs.items()},
            "changed_cash_or_routes": {name: [key for key, value in result.items() if
                                             (value.get("held_cents"), value.get("lines")) !=
                                             (base[key].get("held_cents"), base[key].get("lines"))]
                                       for name, result in runs.items()},
            "allocated_cents": {name: sum(line[2] for value in result.values() for line in value.get("lines", ()))
                                for name, result in runs.items()},
        }
    with destination.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(results, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        stream.write("\n")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Supply one new diagnostic JSON path outside the original dataset.")
    target = Path(sys.argv[1]).resolve()
    if target.is_relative_to(DATASET) or target.suffix != ".json":
        raise SystemExit("Select a fresh JSON path outside the release inputs.")
    run(target)
