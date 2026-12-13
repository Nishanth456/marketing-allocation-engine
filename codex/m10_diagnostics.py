"""Private M10 fixture publication and post-execution worked-plan comparison."""

import argparse
from collections import Counter
import csv
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import shutil
import sys
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "dataset"
PROBE = (
    "case_55", "case_260", "case_164", "case_189", "case_54", "case_59",
    "case_82", "case_165", "case_293", "case_442", "case_429", "case_642",
    "case_643", "case_52", "case_58", "case_638", "case_639", "case_640",
    "case_641", "case_50", "case_138", "case_426", "case_433", "case_459", "case_71",
)
M9_FAILURES = (
    "case_145", "case_245", "case_291", "case_307", "case_308", "case_323",
    "case_343", "case_346", "case_518",
)


def _guard(*, producer, split):
    for key in tuple(os.environ):
        if key.upper().startswith("CAMPAIGN_INFERENCE_") or key.upper() in {"CODEX_API_KEY", "OPENAI_API_KEY"}:
            os.environ.pop(key, None)
    forbidden = {".env", "output.csv"}
    if producer:
        forbidden.update({"sample_output.csv", "marketing_requests.csv" if split == "sample" else
                          "sample_marketing_requests.csv"})
    blocked = {"openai", "evaluation" if producer else "campaign"}

    def monitor(event, args):
        if event.startswith("socket.") or event == "import" and args[0].partition(".")[0] in blocked:
            raise AssertionError("Forbidden M10 dependency or network operation")
        if event == "open" and isinstance(args[0], str) and Path(args[0]).name.lower() in forbidden:
            raise AssertionError("Excluded M10 input")

    sys.addaudithook(monitor)


def subset(target, ids):
    """Copy original evidence and select original requests before planner import."""
    selected = set(ids)
    target.mkdir(parents=True)
    source = DATASET / "marketing_requests.csv"
    with source.open(encoding="utf-8", newline="") as handle:
        source_rows = csv.reader(handle)
        header = next(source_rows)
        rows = [row for row in source_rows if row[0] in selected]
    if {row[0] for row in rows} != selected or len(rows) != len(ids):
        raise ValueError("Probe requests do not reconcile")
    with (target / source.name).open("x", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    for path in DATASET.glob("*.sqlite"):
        shutil.copyfile(path, target / path.name)
    for name in ("campaign_briefs", "media"):
        shutil.copytree(DATASET / name, target / name)
    return target


def publish(root, series, stage):
    split = "sample" if series == "sample" else "scored"
    _guard(producer=True, split=split)
    from campaign.api import publish_batch
    from campaign.contracts import RunConfig
    from campaign.inference import Interpreter

    def deny_inference(*args, **kwargs):
        raise AssertionError("Live inference is not authorized")

    Interpreter.interpret = deny_inference
    base = DATASET if series == "sample" else root / f"{series}-release"
    if not base.exists():
        subset(base, PROBE if series == "probe" else M9_FAILURES)
    target = root / stage / series
    started = perf_counter()
    manifest = publish_batch(RunConfig(dataset=base, split=split, output=target / "plans.csv",
                                       run_dir=target / "traces"), run_id=f"m10_{stage}_{series}")
    print(series, manifest.case_count, manifest.csv_digest, round(perf_counter() - started, 2), flush=True)


def _metrics(row):
    return {(item["scope"]["scope_id"], item["ad_variant_id"]): item
            for item in row.values["decision_metrics_json"]}


def _metric_differences(actual, worked):
    observed, reference = _metrics(actual), _metrics(worked)
    shared = observed.keys() & reference.keys()
    differences, rounding = [], []
    for pair in sorted(shared):
        left, right = observed[pair], reference[pair]
        for field in ("primary", "secondary"):
            a, b = left[field], right[field]
            if a["name"] != b["name"]:
                differences.append((*pair, field, "name"))
                continue
            for name in ("status", "unit", "operator", "limit", "meets_limit"):
                if name in a and name in b and a[name] != b[name]:
                    differences.append((*pair, field, name))
            if a["value"] != b["value"]:
                values = a["value"], b["value"]
                target = (rounding if all(type(value) in (int, Decimal) for value in values)
                          and abs(a["value"] - b["value"]) <= Decimal("0.01") else differences)
                target.append((*pair, field, "value"))
            for name in ("numerator", "denominator"):
                if name in a and name in b and a[name] != b[name]:
                    differences.append((*pair, field, name))
    return shared, differences, rounding


def _comparisons(row):
    def item(value):
        return (value["status"], value.get("comparison_id") or "",
                tuple(sorted(value["arms"])) if value["status"] == "analyzed" else len(value["arms"]))
    return sorted(item(value) for value in row.values["comparisons_json"])


def _test_differences(row, answer):
    names = ("estimated_cost_usd", "available_for_test_usd", "fits_budget", "fits_deadline", "readout_date")
    observed = [item for item in row.values["comparisons_json"] if item["status"] == "proposed"]
    expected = [item for item in answer.values["comparisons_json"] if item["status"] == "proposed"]
    return [name for name in names if [item.get(name) for item in observed] !=
            [item.get(name) for item in expected]]


def _usd(cents):
    return f"{Decimal(cents) / 100:.2f}"


def _capacity_explanation(actual, worked, original, trace):
    """Recognize a source-supported hold when the only difference is unidentified capacity."""
    observed, expected = dict(actual.funding), dict(worked.funding)
    if not observed.keys() < expected.keys() or any(expected[pair] != amount for pair, amount in observed.items()):
        return ()
    excuses = []
    for scope, ad in sorted(expected.keys() - observed.keys()):
        if f"{scope}/{ad}: positive capacity has no verified qualifying-outcome unit" not in trace["decisions"]["exclusions"]:
            return ()
        active = [item for item in original.limits if (item["scope_id"], item["ad_id"]) == (scope, ad)
                  and item.effective_on <= original.request.as_of]
        if len(active) != 1:
            return ()
        limit, = active
        if (not limit["remaining_capacity"] or limit["max_spend_usd"] is None
                or expected[scope, ad] > Decimal(str(limit["max_spend_usd"])) * 100
                or re.search(r"\b(?:capacity|outcomes?|orders?|units?)\b", limit["reason"], re.I)):
            return ()
        excuses.append(f"{limit['limit_id']} states a cash cap but leaves the unit for capacity "
                       f"{limit['remaining_capacity']} unspecified")
    return tuple(excuses)


def _write_matrix(target, series, run_id, records, tally):
    lines = [f"# M10 {series} review", "", f"Producing run {run_id}.", ""]
    lines.extend(f"- {label.replace('_', ' ')} {count}" for label, count in sorted(tally.items()))
    if series == "sample":
        lines += ["", "| Case | Actual USD | Worked USD | Held USD actual / worked | Outcome | Justified detail | Other open detail |",
                  "| --- | ---: | ---: | ---: | --- | --- | --- |"]
        for entry in records:
            actual_cash = _usd(sum(item[1] for item in entry["funded"]))
            worked_cash = _usd(sum(item[1] for item in entry["worked_funded"]))
            detail = ". ".join(entry["justified_differences"])
            open_fields = ". ".join(entry["outstanding_details"])
            lines.append(f"| {entry['case_id']} | {actual_cash} | {worked_cash} | {_usd(entry['held_cents'])} / "
                         f"{_usd(entry['worked_held_cents'])} | {entry['assessment'].replace('_', ' ')} "
                         f"| {detail} | {open_fields} |")
    else:
        lines += ["", "| Case | Objective | Producing decision | Funded route and cents | Held cents | Verdict |",
                  "| --- | --- | --- | --- | ---: | --- |"]
        for entry in records:
            routes = ", ".join(f"{scope}/{ad} at {amount}" for (scope, ad), amount in entry["funded"])
            lines.append(f"| {entry['case_id']} | {entry['objective']} | {entry['status']} | {routes} "
                         f"| {entry['held_cents']} | {entry['verdict']} |")
    with (target / "review.md").open("x", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n")


def review(root, series, stage):
    """Audit immutable publications in a separate process before opening answers."""
    split = "sample" if series == "sample" else "scored"
    _guard(producer=False, split=split)
    from evaluation.artifacts import canonical, file_hash, load_csv, load_traces, parse_json
    from evaluation.main import read_request_inventory
    from evaluation.replay import ReplayInputs
    from evaluation.runner import audit_and_write

    base = DATASET if series == "sample" else root / f"{series}-release"
    target = root / stage / series
    csv_file = target / "plans.csv"
    trace_dir = target / "traces"
    summary = audit_and_write(base, split, csv_file, trace_dir, target / "audit")
    published = csv_file.read_bytes()
    trace_data = (trace_dir / "cases.jsonl").read_bytes()
    manifest = parse_json((trace_dir / "manifest.json").read_bytes())
    if manifest["csv_digest"] != file_hash(published) or manifest["cases_digest"] != file_hash(trace_data):
        raise ValueError("Produced artifacts changed after independent intake")
    traces, errors = load_traces(trace_data)
    actual, bad_rows = load_csv(published)
    expected = tuple(manifest["request_ids"])
    if errors or bad_rows or tuple(actual) != expected or tuple(traces) != expected:
        raise ValueError("Produced rows and traces do not reconcile")
    verdicts = {record["case_id"]: record for record in (
        parse_json(line) for line in (target / "audit" / "verdicts.jsonl").read_bytes().splitlines()
    )}
    worked = {}
    originals = {}
    reader = None
    if series == "sample":
        worked, bad = load_csv((DATASET / "sample_output.csv").read_bytes())
        if bad or worked.keys() != actual.keys():
            raise ValueError("Worked plans do not account for every produced sample")
        originals = {case.case_id: case for case in read_request_inventory(DATASET, "sample").requests}
        reader = ReplayInputs(DATASET)

    records = []
    for case_id, row in actual.items():
        trace = traces[case_id]["trace"]
        decision = trace["decisions"]
        record = {
            "case_id": case_id, "status": decision["status"], "objective": decision["objective"],
            "funded": row.funding, "held_cents": row.held,
            "verdict": verdicts[case_id]["verdict"], "findings": verdicts[case_id]["findings"],
            "score": decision["score"], "score_unit": decision["score_unit"],
            "blocking_gaps": sorted({item["code"] for item in trace["gaps"] if item["blocks_rollout"]}),
        }
        if worked:
            answer = worked[case_id]
            shared, metrics, rounding = _metric_differences(row, answer)
            same_allocation = (dict(row.funding), row.held) == (dict(answer.funding), answer.held)
            comparison = _comparisons(row) != _comparisons(answer)
            creative_count = len(row.values["creative_recommendations_json"]) - len(answer.values["creative_recommendations_json"])
            test_fields = _test_differences(row, answer)
            raw = reader.reconstruct(originals[case_id])
            capacity_note = _capacity_explanation(row, answer, raw, trace)
            ineligible = {scope["scope_id"] for scope in raw.scopes if not scope["eligible"]}
            actual_only = _metrics(row).keys() - _metrics(answer).keys()
            extra_ineligible = sorted(pair for pair in actual_only if pair[0] in ineligible)
            justified, open_details = [], []
            if extra_ineligible:
                justified.append(f"{len(extra_ineligible)} extra metric pairs are from originally ineligible scopes")
            if rounding:
                justified.append(f"{len(rounding)} numeric differences within one display cent or percentage point hundredth")
            justified.extend(capacity_note)
            if len(extra_ineligible) < len(actual_only):
                open_details.append("Additional eligible metric pairs")
            if metrics:
                open_details.append("Comparable metric fields differ")
            if comparison:
                open_details.append("Comparison structure differs")
            if test_fields:
                open_details.append("Test fields differ " + ", ".join(test_fields))
            if creative_count:
                open_details.append("Creative recommendation coverage differs")
            if record["verdict"] == "FAIL":
                assessment = "independent_failure"
            elif capacity_note:
                assessment = "justified_capacity_hold"
            elif not same_allocation:
                assessment = "source_supported_alternative" if record["verdict"] == "PASS" else "unexplained_allocation"
                open_details.append("Funding or held cash differs")
            elif open_details:
                assessment = "allocation_matches_detail_review"
            else:
                assessment = "allocation_matches"
            record.update(worked_funded=answer.funding, worked_held_cents=answer.held, assessment=assessment,
                          compared_pairs=len(shared), actual_metric_pairs=len(_metrics(row)),
                          worked_metric_pairs=len(_metrics(answer)), material_metric_differences=metrics,
                          rounding_differences=rounding, comparison_structure_differs=comparison,
                          creative_count_delta=creative_count, test_differences=test_fields,
                          justified_differences=justified, additional_ineligible_pairs=extra_ineligible,
                          outstanding_details=open_details)
        records.append(record)
    tally = Counter(item.get("assessment", item["verdict"]) for item in records)
    output = target / "review.json"
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(canonical(dict(run=manifest["run_id"], verdicts=summary["verdicts"], tally=tally, cases=records)) + "\n")
    _write_matrix(target, series, manifest["run_id"], records, tally)
    print(series, len(records), dict(tally), summary["verdicts"], flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("stage", choices=("before", "after", "verified"))
    parser.add_argument("series", choices=("sample", "probe", "failures"))
    parser.add_argument("--review", action="store_true", help="Audit an already produced set without loading the planner")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not root.is_relative_to(ROOT / ".runs"):
        parser.error("Select a private destination under .runs.")
    sys.path.insert(0, str(ROOT / "code"))
    if args.review:
        review(root, args.series, args.stage)
    else:
        publish(root, args.series, args.stage)


if __name__ == "__main__":
    main()
