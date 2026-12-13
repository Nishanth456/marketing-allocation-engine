"""Gate G sample repeatability, representative trajectories, and handoff measurements."""

from collections import Counter
from hashlib import sha256
import json
from time import perf_counter

import pytest

from campaign import api, publication
from campaign.contracts import RunManifest
from campaign.decision import CaseDecision, DecisionFailure
from campaign.inference import Interpreter
from campaign.orchestration import InvestigationLimits
from campaign.trace import CaseEnvelope, FailureEnvelope, build_case, build_failure, parse_trace, trace_text, verify_case
from campaign.writer import csv_bytes, parse_csv
from test_publication import DATASET, _audit, _cli, _config


# This test-only bootstrap runs inside the same guarded process as the real CLI.
# The timings are cumulative observations at existing call boundaries and may overlap.
_TIMED_CLI = """
import atexit
from collections import Counter, defaultdict
from functools import wraps
import json
from math import ceil
from statistics import median
from time import perf_counter_ns

from campaign import allocation, api, authority, creative, metrics, orchestration, publication
from campaign.decision import CaseDecision
from campaign.inference import Interpreter

timings = defaultdict(list)
counts = Counter()

def measure(owner, attribute, label):
    original = getattr(owner, attribute)
    @wraps(original)
    def wrapped(*args, **kwargs):
        start = perf_counter_ns()
        try:
            return original(*args, **kwargs)
        finally:
            timings[label].append((perf_counter_ns() - start) / 1_000_000)
    setattr(owner, attribute, wrapped)

def deny_inference(*args, **kwargs):
    raise AssertionError("unexpected inference dispatch")

Interpreter.interpret = deny_inference
for owner, attribute, label in (
    (orchestration.CaseInvestigation, "_load_baseline", "baseline_read"),
    (orchestration.CaseInvestigation, "_run_read", "selectable_read"),
    (creative.CreativeInspector, "_image", "image_lookup"),
    (creative.CreativeInspector, "_decode_video", "video_decode"),
    (creative, "check_render", "render_check"),
    (authority, "resolve", "authority"),
    (metrics, "calculate", "metrics"),
    (allocation, "solve", "allocation"),
    (publication, "build_case", "envelope"),
    (publication, "_verify_files", "staged_verification"),
    (publication, "_install", "artifact_install"),
    (publication, "publish", "publication_total"),
):
    measure(owner, attribute, label)

evaluate = api.evaluate_case
def count_case(request, *, context):
    result = evaluate(request, context=context)
    if isinstance(result, CaseDecision):
        snapshot = result.completion.snapshot
        counts["logical_reads"] += result.completion.limits.max_reads - snapshot.reads_remaining
        counts["optional_rounds"] += result.completion.limits.optional_rounds - snapshot.optional_rounds_remaining
        counts["required_obligations"] += sum(item.required for item in result.completion.obligations)
        counts["required_closed"] += sum(item.required and item.status in {"satisfied", "unavailable", "unresolved"}
                                          for item in result.completion.obligations)
        counts["unresolved_obligations"] += sum(item.status in {"unavailable", "unresolved"}
                                               for item in result.completion.obligations)
        counts["read_retries"] += sum(event.event_type == "read_start"
                                     and any(arg.name == "attempt" and arg.value == 2 for arg in event.arguments)
                                     for event in snapshot.events)
        counts["read_reuses"] += sum(event.event_type == "read_reuse" for event in snapshot.events)
        counts["read_issues"] += sum(record.issue is not None for record in snapshot.attempts)
        counts["search_nodes"] += result.allocation.search.bounded_nodes
    return result
api.evaluate_case = count_case

close = api.CaseBatch.close
def count_media(self):
    inspector = self._inspector
    if inspector is not None:
        counts.update({name: getattr(inspector, name) for name in ("file_reads", "image_decodes", "video_decodes")})
    return close(self)
api.CaseBatch.close = count_media

@atexit.register
def report():
    phases = {}
    for label, samples in sorted(timings.items()):
        ordered = sorted(samples)
        phases[label] = dict(calls=len(samples), p50_ms=round(median(ordered), 2),
                             p95_ms=round(ordered[ceil(len(ordered) * .95) - 1], 2),
                             max_ms=round(ordered[-1], 2))
    print("GATE_G_TIMING " + json.dumps(dict(phases=phases, counts=counts), sort_keys=True))
"""


@pytest.fixture(scope="module")
def published_sample(tmp_path_factory):
    config = _config(tmp_path_factory.mktemp("g-sample"), DATASET)
    process = _cli(config, bootstrap=_TIMED_CLI, run_id="gate_g_cli", timeout=420)
    assert process.returncode == 0, process.stderr
    assert "Published 37 sample cases (gate_g_cli, inference off)." in process.stdout
    report, = (line.removeprefix("GATE_G_TIMING ") for line in process.stdout.splitlines()
               if line.startswith("GATE_G_TIMING "))
    timings = json.loads(report)
    manifest = RunManifest.model_validate_json((config.run_dir / publication.MANIFEST).read_bytes())
    csv_data = config.output.read_bytes()
    trace_data = (config.run_dir / publication.CASES).read_bytes()
    usage = (config.run_dir / publication.USAGE).read_bytes()
    assert manifest.split == "sample" and manifest.run_id == "gate_g_cli" and manifest.case_count == 37
    assert manifest.request_ids and not manifest.model_versions and usage == b""
    assert (manifest.csv_digest, manifest.cases_digest, manifest.usage_digest) == tuple(
        sha256(data).hexdigest() for data in (csv_data, trace_data, usage)
    )
    expected = parse_csv(csv_data, expected_case_ids=manifest.request_ids)
    lines = trace_data.split(b"\n")
    assert lines.pop() == b"" and len(lines) == 37
    return config, manifest, timings, csv_data, expected, lines


def test_gate_g_full_sample_repeatability_and_phases(published_sample, tmp_path, monkeypatch):
    config, manifest, timings, csv_data, expected, lines = published_sample

    def deny_inference(*_args, **_kwargs):
        pytest.fail("unexpected inference dispatch in API replay")

    monkeypatch.setattr(Interpreter, "interpret", deny_inference)
    replay = _config(tmp_path, DATASET)
    started = perf_counter()
    rows, review, infeasible, blocking, proposed, unresolved_tests = [], [], [], [], [], []
    statuses, gap_codes = Counter(), Counter()
    with api.run_batch(replay) as batch:
        assert batch.case_ids == manifest.request_ids
        for case_id, csv_row, line in zip(batch.case_ids, expected, lines, strict=True):
            published = parse_trace(line.decode("utf-8"))
            assert isinstance(published, CaseEnvelope), case_id
            assert published.row == csv_row and published.trace.run.run_id == manifest.run_id
            assert published.trace.run.inference_mode == "off" and not published.usage_ids
            context = batch.bind(case_id)
            request = context.binding.request
            run = published.trace.run
            assert run.policy_digest == manifest.policy_digest
            verify_case(published, published.encoded, request, run)
            decision = api.evaluate_case(request, context=context)
            if isinstance(decision, DecisionFailure):
                failure = build_failure(decision, request, run).failure
                pytest.fail(f"{case_id}: {failure.phase}/{failure.code}")
            assert isinstance(decision, CaseDecision), case_id
            reproduced = build_case(decision, run.model_copy(update={"run_id": "gate_g_replay"}))
            assert reproduced.encoded == published.encoded
            # Both envelopes passed Gate E checks under their own run ID. Normalize only
            # identity before comparing every trace field, including the optimizer proof.
            assert reproduced.trace.model_copy(update={"run_id": run.run_id, "run": run}) == published.trace
            assert reproduced.trace.decisions == decision.allocation
            assert reproduced.trace.held_cents == decision.allocation.portfolio.held_cents
            rows.append(reproduced.row)
            trace = published.trace
            decision_status = trace.decisions.status
            statuses[decision_status] += 1
            gap_codes.update(gap.code for gap in trace.gaps)
            if decision_status == "review_required":
                review.append(case_id)
            if decision_status == "infeasible":
                infeasible.append(case_id)
            if any(gap.blocks_rollout for gap in trace.gaps):
                blocking.append(case_id)
            if trace.tests.options:
                proposed.append(case_id)
            if any(item.feasibility.status == "unresolved" for item in trace.tests.options):
                unresolved_tests.append(case_id)
    assert csv_bytes(rows, expected_case_ids=manifest.request_ids) == csv_data
    assert not replay.output.exists() and not replay.run_dir.exists()
    assert timings["phases"]["baseline_read"]["calls"] == 37
    assert timings["phases"]["allocation"]["calls"] == 37
    assert timings["phases"]["envelope"]["calls"] == 37
    assert timings["phases"]["artifact_install"]["calls"] == 4
    assert timings["counts"]["required_closed"] == timings["counts"]["required_obligations"]
    print("GATE_G_ACCEPTANCE " + json.dumps(dict(
        timings, api_replay_seconds=round(perf_counter() - started, 2), statuses=statuses, gaps=gap_codes,
        review=review, infeasible=infeasible, blocking=blocking, test_cases=proposed,
        unresolved_tests=unresolved_tests,
    ), sort_keys=True))

    checked = _audit(config)
    assert checked.returncode == 0, checked.stderr
    assert "Verified 37 sample request identities." in checked.stdout


def test_gate_g_peer_trajectory_and_failure_envelope(published_sample, tmp_path):
    _, _, _, _, rows, lines = published_sample
    index = next(index for index, row in enumerate(rows) if row.case_id == "case_33")
    published = parse_trace(lines[index].decode("utf-8"))
    assert isinstance(published, CaseEnvelope)
    with api.run_batch(_config(tmp_path, DATASET)) as batch:
        context = batch.bind("case_33")
        request = context.binding.request
        required = api.evaluate_case(request, context=context, limits=InvestigationLimits(optional_rounds=0))
        assert isinstance(required, CaseDecision)
        assert required.allocation == published.trace.decisions
        attempt, = required.completion.snapshot.attempts
        assert attempt.action.required and attempt.action.args.purpose == "benchmark"
        assert attempt.result.disposition == "ambiguous"
        assert not required.completion.inspections
        assert any(gap.code == "unresolved_reference" for gap in published.trace.gaps)
        assert any(item.selector.ad_id == "ad_91" for item in published.trace.creative_records)

        failed = api.evaluate_case(request, context=context, limits=InvestigationLimits(max_reads=0))
        assert isinstance(failed, DecisionFailure)
        failure = parse_trace(trace_text(build_failure(failed, request, published.trace.run)))
        assert isinstance(failure, FailureEnvelope) and failure.failure.key == request.key
        assert failure.failure.code == "incomplete" and not failure.usage_ids


def test_gate_g_scored_required_video_trajectory_in_memory(tmp_path):
    config = _config(tmp_path, DATASET, split="scored")
    with api.run_batch(config) as batch:
        context = batch.bind("case_71")
        result = api.evaluate_case(context.binding.request, context=context, limits=InvestigationLimits(optional_rounds=0))
        assert isinstance(result, CaseDecision)
        snapshot = result.completion.snapshot
        comparison, left, right, first, second = snapshot.attempts
        assert comparison.action.tool == "expand_comparison"
        played = {record.action.args.delivery_id: record for record in (left, right)}
        for inspection in (first, second):
            segment = played[inspection.action.args.delivery_id]
            assert segment.action.tool == "played_segments" and inspection.action.tool == "inspect_asset"
            assert comparison.result.event_id in segment.action.prerequisite_event_ids
            assert segment.result.event_id in inspection.action.prerequisite_event_ids
        windows = {item.delivery_id: item.video.reported_intervals_ms for item in result.completion.inspections}
        assert set(windows) == {"delivery_1978", "delivery_1979"}
        assert {key: (spans[0][0], spans[-1][-1]) for key, spans in windows.items()} == {
            "delivery_1978": (400, 4400), "delivery_1979": (31700, 35800),
        }
        assert snapshot.frozen and all(item.action.required for item in snapshot.attempts)
        assert result.allocation.status == "review_required" and result.allocation.portfolio.held_cents == 15000
    assert not config.output.exists() and not config.run_dir.exists()


def test_gate_g_source_digest_tracks_creative_annotations(tmp_path, monkeypatch):
    (tmp_path / "main.py").touch()
    (tmp_path / "campaign").mkdir()
    annotations = tmp_path / "campaign" / "creative_annotations.json"
    annotations.write_bytes(b"[]\n")
    monkeypatch.setattr(publication, "_CODE", tmp_path)
    original = publication._source_inventory()
    annotations.write_bytes(b"[{}]\n")
    updated = publication._source_inventory()
    assert {item.relative_name for item in original} == {"main.py", "campaign/creative_annotations.json"}
    assert publication._inventory_digest(original) != publication._inventory_digest(updated)
