"""Independent M2 input and manifest checks."""

import csv
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from evaluation.main import (
    InputAuditError,
    read_manifest_identity,
    read_request_inventory,
    verify_manifest_requests,
)


CODE = Path(__file__).resolve().parents[1]
DATASET = CODE.parent / "dataset"
REFERENCE_HEADER = (
    "case_id", "campaign_id", "question", "as_of", "decision_deadline",
    "budget_usd", "objective", "success_event", "outcome_value_usd",
    "incentive_cost_usd", "secondary_metric", "secondary_operator", "secondary_limit_pct",
)
REFERENCE_IDENTITIES = (
    ("case_997", "campaign_03", date(2026, 6, 5), date(2026, 6, 7)),
    ("case_101", "campaign_02", date(2026, 2, 1), date(2026, 2, 3)),
)


@pytest.mark.parametrize(
    ("passed", "settles_on", "separate", "funded", "expect_failure"),
    [(93, None, True, True, True), (94, None, True, True, False), (None, None, True, True, False),
     (93, date(2026, 10, 24), True, True, False), (93, None, False, True, False),
     (93, None, True, False, False)],
)
def test_independent_first_attempt_floor_before_decision_review(passed, settles_on, separate, funded, expect_failure):
    from decimal import Decimal
    from types import SimpleNamespace

    from evaluation.decision_review import evaluate_booking
    from evaluation.replay import ReplayRecord

    def record(table, key, *, settlement=None, **cells):
        return ReplayRecord(table, (key,), tuple(cells.items()), None, None, settlement)

    pair = "scope_999", "ad_999"
    scope = record("case_scopes", pair[0], eligible=True, max_spend_usd=150)
    delivery = record("delivery_report", "delivery_999", spend_usd=100)
    outcome = record("outcome_reports", "outcome-report_999", count=50, measurement_definition=None)
    review = record("secondary_reports", "secondary-report_999", settlement=settles_on,
                    numerator=passed, denominator=100)
    case = SimpleNamespace(scopes=(scope,), limits=(), request=SimpleNamespace(as_of=date(2026, 10, 23)))
    question = "Fund a route only after its routing checks clear."
    if separate:
        question += " The first-attempt floor and the zero-misroute requirement apply separately."
    request = {
        "question": question, "objective": "cost_per_outcome", "budget_usd": 100,
        "as_of": "2026-10-23", "secondary_metric": "first_attempt_assigned_test_link_share",
        "secondary_operator": ">=", "secondary_limit_pct": Decimal(94),
    }
    row = SimpleNamespace(funding=((pair, 10000),) if funded else ())
    trace = {"policy": {"scope_cap_mode": "omit_missing"}, "decisions": {}}
    evidence = ({pair: (delivery,)}, {"delivery_999": outcome}, {("delivery_999", 7): review})
    findings = []

    assert evaluate_booking(case, row, trace, request, evidence, lambda *item: findings.append(item)) == "review_required"
    assert ("decision_requires_replay", "decision", "REVIEW") in [item[:3] for item in findings]
    failures = [item for item in findings if item[2] == "FAIL"]
    assert bool(failures) == expect_failure
    if expect_failure:
        assert failures[0][0] == "secondary_limit"
        assert failures[0][4] == (*pair, "secondary-report_999")


@pytest.fixture
def audit_files(tmp_path):
    """Evaluator-owned fixture with out-of-order IDs and a multiline question."""
    request_csv = tmp_path / "marketing_requests.csv"
    with request_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(REFERENCE_HEADER)
        for case_id, campaign_id, cutoff, deadline in REFERENCE_IDENTITIES:
            writer.writerow((
                case_id, campaign_id, 'Keep this.\nQuoted "detail", café.', cutoff, deadline,
                "0.00", "cost_per_outcome", "order", "", "0", "returns", "<=", "8.0",
            ))
    manifest = tmp_path / "manifest.json"
    base = {
        "schema_version": "1", "run_id": "test_1", "split": "scored",
        "request_ids": ["case_997", "case_101"], "case_count": 2,
        "input_files": [{"relative_name": request_csv.name, "digest": sha256(request_csv.read_bytes()).hexdigest()}],
        "source_digest": "a" * 64, "dependency_digest": "b" * 64,
        "config_digest": "c" * 64, "policy_digest": "d" * 64, "model_versions": [],
        "prompts": [], "platform": "fixture", "runtime": "CPython 3.12",
        "csv_digest": "e" * 64, "cases_digest": "f" * 64, "usage_digest": "0" * 64, "complete": True,
    }
    manifest.write_text(json.dumps(base), encoding="utf-8")
    return request_csv, manifest, base


def test_evaluator_inventory_preserves_release_identity_and_order(audit_files):
    csv_path, manifest, _ = audit_files
    inventory = read_request_inventory(csv_path.parent, "scored")
    actual = tuple(
        (row.case_id, row.campaign_id, row.as_of, row.decision_deadline)
        for row in inventory.requests
    )
    assert actual == REFERENCE_IDENTITIES
    assert inventory.requests[0].cells[2] == 'Keep this.\nQuoted "detail", café.'
    assert inventory.requests[0].cells[8:10] == ("", "0")
    verify_manifest_requests(inventory, read_manifest_identity(manifest))


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        ("case_id,campaign_id", "campaign_id,case_id", "header"),
        ("case_101,campaign_02", "case_997,campaign_02", "duplicate request"),
        ("case_101,campaign_02", "case_101,campaign 02", "invalid request identity"),
        ("2026-02-01,2026-02-03", "20260201,2026-02-03", "canonical"),
        ("2026-02-01,2026-02-03", "2026-02-01,2026-01-30", "precedes"),
        (",returns,<=,8.0", ",returns,<=,8.0,extra", "column count"),
    ],
)
def test_independent_reader_detects_csv_mutations(audit_files, old, new, error):
    csv_path, _, _ = audit_files
    csv_path.write_text(csv_path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    with pytest.raises(InputAuditError, match=error):
        read_request_inventory(csv_path.parent, "scored")


@pytest.mark.parametrize(
    ("mutation", "error"),
    [
        ({"request_ids": ["case_997", "case_997"]}, "duplicate manifest request"),
        ({"request_ids": ["case_997"], "case_count": 1}, "coverage differs"),
        ({"request_ids": ["case_997", "case_101", "case_102"], "case_count": 3}, "coverage differs"),
        ({"request_ids": ["case_101", "case_997"]}, "order differs"),
        ({"request_ids": ["case_101", "case_03"]}, "coverage differs"),
        ({"case_count": 10}, "count"),
        ({"case_count": True}, "count"),
        ({"split": "sample"}, "splits differ"),
        ({"split": "all"}, "unknown manifest split"),
        ({"complete": False}, "incomplete"),
        ({"complete": 1}, "incomplete"),
        ({"unexpected": True}, "unexpected manifest fields"),
        ({"source_digest": "not-a-hash"}, "invalid manifest digest"),
        ({"input_files": []}, "CSV digest differs"),
        ({"input_files": [{"relative_name": "marketing_requests.csv", "digest": "a" * 64}]}, "CSV digest differs"),
        ({"input_files": [{"relative_name": "../marketing_requests.csv", "digest": "a" * 64}]}, "relative"),
    ],
)
def test_independent_manifest_audit_rejects_mutations(audit_files, mutation, error):
    request_csv, manifest, data = audit_files
    manifest.write_text(json.dumps(data | mutation), encoding="utf-8")
    request_inventory = read_request_inventory(request_csv.parent, "scored")
    with pytest.raises(InputAuditError, match=error):
        verify_manifest_requests(request_inventory, read_manifest_identity(manifest))


@pytest.mark.parametrize("filename", ["sample_marketing_requests.csv", "sample_output.csv", "output.csv"])
def test_manifest_cannot_bind_other_split_or_answer_files(audit_files, filename):
    request_csv, manifest, data = audit_files
    data["input_files"].append({"relative_name": filename, "digest": "f" * 64})
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(InputAuditError, match="answer file or a request file from the other split"):
        verify_manifest_requests(
            read_request_inventory(request_csv.parent, "scored"), read_manifest_identity(manifest),
        )


@pytest.mark.parametrize("level", ["root", "nested", "file-name"])
def test_manifest_duplicate_detection(audit_files, level):
    _, manifest, data = audit_files
    if level == "file-name":
        data["input_files"] *= 2
        payload = json.dumps(data)
    elif level == "root":
        payload = json.dumps(data).replace('"complete": true', '"complete": false, "complete": true')
    else:
        payload = json.dumps(data).replace(
            '"relative_name": "marketing_requests.csv"',
            '"relative_name": "elsewhere.csv", "relative_name": "marketing_requests.csv"',
        )
    manifest.write_text(payload, encoding="utf-8")
    with pytest.raises(InputAuditError, match="duplicate"):
        read_manifest_identity(manifest)


def test_changed_request_contents_break_manifest_binding_even_when_ids_match(audit_files):
    request_csv, manifest, _ = audit_files
    request_csv.write_text(request_csv.read_text(encoding="utf-8").replace("campaign_03", "campaign_04"),
                           encoding="utf-8")
    with pytest.raises(InputAuditError, match="CSV digest differs"):
        verify_manifest_requests(
            read_request_inventory(request_csv.parent, "scored"), read_manifest_identity(manifest),
        )


def test_release_inventory_independent_known_ids_and_disjoint_splits():
    scored = read_request_inventory(DATASET, "scored")
    sample = read_request_inventory(DATASET, "sample")
    assert len(scored.requests) == 500
    assert len(sample.requests) == 37
    assert not {item.case_id for item in scored.requests} & {item.case_id for item in sample.requests}
    assert (scored.requests[0].case_id, scored.requests[0].campaign_id, scored.requests[0].as_of) == (
        "case_36", "campaign_02", date(2026, 12, 16),
    )
    assert (sample.requests[0].case_id, sample.requests[0].campaign_id, sample.requests[0].as_of) == (
        "case_01", "campaign_03", date(2026, 6, 5),
    )


def test_entire_release_identity_agrees_with_agent_reader():
    from campaign.requests import read_requests

    for split in ("scored", "sample"):
        evaluator = read_request_inventory(DATASET, split)
        planner = read_requests(DATASET, split)
        assert [
            (item.case_id, item.campaign_id, item.as_of, item.decision_deadline)
            for item in evaluator.requests
        ] == [
            (item.case_id, item.campaign_id, item.as_of, item.decision_deadline)
            for item in planner
        ]


def test_evaluator_cli_requires_no_campaign_imports_network_or_credentials(audit_files):
    request_csv, _, _ = audit_files
    program = """
import runpy
import sys

class BlockApplication:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.partition(".")[0] in {"campaign", "pydantic", "openai", "anthropic", "httpx"}:
            raise AssertionError("Unexpected application dependency")

def reject_network(event, args):
    if event.startswith("socket."):
        raise AssertionError("Unexpected network operation")

sys.meta_path.insert(0, BlockApplication())
sys.addaudithook(reject_network)
filename, *args = sys.argv[1:]
sys.argv = [filename, *args]
runpy.run_path(filename, run_name="__main__")
"""
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    for args, expected in (
        (["--help"], "Audit request identities"),
        (["--dataset", str(request_csv.parent), "--run-dir", str(request_csv.parent)], "Verified 2 scored"),
    ):
        result = subprocess.run(
            [sys.executable, "-IB", "-c", program, str(CODE / "evaluation/main.py"), *args],
            capture_output=True, text=True, check=False, env=env, timeout=15,
        )
        assert result.returncode == 0, result.stderr
        assert expected in result.stdout


def test_independent_replay_parity_and_clause_review_for_every_release_request():
    from campaign.authority import resolve
    from campaign.contracts import PlayedSegmentsArgs
    from campaign.evidence import EvidenceStore, Reader
    from campaign.requests import build_request_index
    from evaluation.replay import ReplayInputs

    evaluator = ReplayInputs(DATASET)
    with EvidenceStore(DATASET) as store:
        for split, expected_count, expected_flags in (("scored", 500, 299), ("sample", 37, 39)):
            app = build_request_index(DATASET, split)
            inventory = read_request_inventory(DATASET, split)
            flags = 0
            assert len(app.entries) == len(inventory.requests) == expected_count
            for request, entry in zip(inventory.requests, app.entries, strict=True):
                reference = evaluator.reconstruct(request)
                reader = Reader(store, entry.request.key, request=entry.request)
                assert request.case_id == entry.request.case_id
                for identifier in sorted({row["delivery_id"] for row in reference.segments}):
                    reader.played_segments(PlayedSegmentsArgs(delivery_id=identifier))
                raw = reader.collect(entry.request, entry.brief)
                for family in ("scopes", "deliveries", "ads", "outcomes", "reviews", "limits", "assignments", "segments"):
                    independent = getattr(reference, family)
                    actual = getattr(raw, family)
                    assert tuple(
                        (row.table, row.native_key, row.reported_on, row.effective_on, row.settles_on)
                        for row in independent
                    ) == tuple(
                        (row.source_key.source, row.source_key.native_key, row.source_key.reported_on,
                         row.source_key.effective_on, row.settlement_date)
                        for row in actual
                    ), (request.case_id, family)
                assert tuple(row["delivery_date"] for row in reference.deliveries) == tuple(
                    row.payload.delivery_date for row in raw.deliveries
                )
                selected = resolve(raw, entry.clauses)
                unresolved = tuple(clause for clause in entry.clauses.clauses if clause.disposition == "unresolved")
                assert tuple(item.clause for item in selected.unresolved_clauses) == unresolved
                flags += sum(clause.source_id == request.case_id for clause in unresolved)
            assert flags == expected_flags


def test_reference_replay_recovers_named_peer_and_all_brand_matches():
    from evaluation.replay import ReplayInputs

    replay = ReplayInputs(DATASET)
    scored = {r.case_id: r for r in read_request_inventory(DATASET, "scored").requests}
    sample = {r.case_id: r for r in read_request_inventory(DATASET, "sample").requests}
    match, = replay.reference_deliveries(scored["case_68"], delivery_id="delivery_1977")
    assert match.scope["case_id"] is None
    assert match.ad["brand"] == "New Balance"
    assert any(row["event"] == "verified_in_store_footwear_sale" for row in match.outcomes)
    matches = replay.reference_deliveries(sample["case_33"], brand="Meesho")
    assert len(matches) == 6 and {match.ad["ad_id"] for match in matches} == {"ad_88", "ad_91"}


def test_replay_import_and_read_with_agent_imports_and_network_blocked():
    program = """
import sys
from pathlib import Path

class BlockApplication:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.partition(".")[0] in {"campaign", "pydantic", "openai", "anthropic", "httpx"}:
            raise AssertionError("Unexpected application dependency")

def prohibit_network(event, args):
    if event.startswith("socket."):
        raise AssertionError("Network operation attempted")

sys.meta_path.insert(0, BlockApplication())
sys.addaudithook(prohibit_network)
sys.path.insert(0, sys.argv[1])
from evaluation.main import read_request_inventory
from evaluation.replay import ReplayInputs
dataset = Path(sys.argv[2])
request = read_request_inventory(dataset, "sample").requests[0]
assert ReplayInputs(dataset).reconstruct(request).deliveries
"""
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    completed = subprocess.run(
        [sys.executable, "-IB", "-c", program, str(CODE), str(DATASET)], capture_output=True,
        text=True, check=False, env=env, timeout=15,
    )
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize(
    ("numerator", "denominator", "operator", "limit", "expected"),
    [
        (82, 1025, "<=", "8", True), (82, 1024, "<=", "8", False),
        (80, 100, ">=", "80", True), (79, 100, ">=", "80", False),
        (0, 318, "<=", "0", True), (0, 0, "<=", "0", None),
        (None, 100, "<=", "2", None), (1, None, ">=", "2", None),
    ],
)
def test_m4_independent_exact_review_boundary(numerator, denominator, operator, limit, expected):
    from decimal import Decimal
    from evaluation.checks import review_pass
    assert review_pass(numerator, denominator, operator, Decimal(limit)) is expected


def test_m4_independent_objectives_and_bounds():
    from decimal import Decimal
    from fractions import Fraction
    from evaluation.checks import audit_bounds, floor_quote, objective_value

    assert objective_value("cost_per_outcome", 100736, 384) == Fraction(100736, 38400)
    assert objective_value("cost_per_outcome", 100736, 0) is None
    assert objective_value("cost_per_outcome", 100736, None) is None
    assert objective_value("max_confirmed_outcomes", 100736, 0) == 0
    assert objective_value("max_confirmed_outcomes", 100736, None) is None
    assert objective_value("net_value", 13500, 21, 920, 55) == Fraction(4665, 100)
    assert objective_value("net_value", 13500, 0, 920, 55) == -135
    assert objective_value("net_value", 13500, 21, None, 55) is None
    assert floor_quote(41416, 48, 13100) == 15
    assert floor_quote(41416, 64, 6200) == 9
    assert floor_quote(0, 64, 6200) is None
    assert audit_bounds(0, 100, 2, Decimal("2")) == (0, 2, 2, True)
    assert audit_bounds(1, 100, 2, Decimal("2")) == (1, 3, 1, False)


def test_m4_independent_raw_case_replay_reconciles_primary_and_secondary():
    from decimal import Decimal
    from fractions import Fraction
    from evaluation.checks import objective_value, review_pass
    from evaluation.replay import ReplayInputs

    request = next(row for row in read_request_inventory(DATASET, "scored").requests
                   if row.case_id == "case_38")
    original = ReplayInputs(DATASET).reconstruct(request)
    delivery = next(row for row in original.deliveries if row["delivery_id"] == "delivery_814")
    outcome = next(row for row in original.outcomes if row["report_id"] == "outcome-report_1628")
    review = next(row for row in original.reviews if row["report_id"] == "secondary-report_883")
    cents = int(Decimal(str(delivery["spend_usd"])) * 100)
    assert outcome["delivery_id"] == review["delivery_id"] == delivery["delivery_id"]
    assert objective_value(request.cells[6], cents, outcome["count"]) == Fraction(100736, 38400)
    assert review_pass(review["numerator"], review["denominator"], request.cells[11],
                       Decimal(request.cells[12])) is True


def test_m4_tiny_cent_oracle_checks_crossing_groups_and_caps():
    from evaluation.checks import BookingBounds, booking_violations, tiny_feasible_bookings

    a, b, c, peer = ("scope_1", "ad_1"), ("scope_1", "ad_2"), ("scope_2", "ad_3"), ("scope_3", "peer")
    bounds = BookingBounds(
        budget_cents=4, eligible=frozenset((a, b, c)), scope_caps=(("scope_1", 3),),
        pair_caps=((c, 2),),
        group_caps=((frozenset((a, c)), 2), (frozenset((b, c)), 3)),
    )
    feasible = set(tiny_feasible_bookings(bounds, (a, b, c, peer)))
    expected = {
        (x, y, z, 0) for x in range(5) for y in range(5) for z in range(3)
        if x + y + z <= 4 and x + y <= 3 and x + z <= 2 and y + z <= 3
    }
    assert feasible == expected and (0, 1, 2, 0) in feasible
    assert booking_violations(bounds, ((a, 2), (b, 2), (c, 1)), held_cents=0) == {
        "scope", "group", "budget",
    }
    assert booking_violations(bounds, ((a, 1), (a, 1), (peer, 1)), held_cents=1) == {
        "duplicate-pair", "ineligible",
    }


def test_m4_tiny_oracle_agrees_with_production_constraint_checks():
    from decimal import Decimal
    from itertools import product
    from campaign.authority import resolve
    from campaign.comparisons import audit
    from campaign.contracts import BookingProblem, Portfolio, PortfolioLine
    from campaign.evidence import Reader
    from campaign.metrics import calculate
    from campaign.requests import build_request_index
    from campaign.rules import assess, check_portfolio, compile_terms
    from evaluation.checks import BookingBounds, tiny_feasible_bookings

    entry = build_request_index(DATASET, "scored").by_case_id("case_82")
    with Reader(DATASET, entry.request.key, request=entry.request) as reader:
        raw = reader.collect(entry.request, entry.brief)
    resolved = resolve(raw, entry.clauses)
    constraints = compile_terms(entry.clauses, resolved)
    metrics = calculate(resolved, constraints, audit(resolved))
    first, second = constraints.pairs
    limits = tuple(item.model_copy(update={"cap_cents": 2 if item.pair == first else 3})
                   for item in constraints.pair_limits)
    scopes = tuple(item.model_copy(update={"cap_cents": 3}) for item in constraints.scopes)
    group, = constraints.groups
    rules = constraints.model_copy(update={
        "request": constraints.request.model_copy(update={"budget_usd": Decimal("0.04")}),
        "pair_limits": limits, "scopes": scopes, "groups": (group.model_copy(update={"cap_cents": 3}),),
    })
    eligible = assess(rules.pairs, metrics, rules)
    problem = BookingProblem(rules=rules, metrics=metrics, eligibility=eligible)
    ids = ((first.scope_id, first.ad_id), (second.scope_id, second.ad_id))
    bounds = BookingBounds(budget_cents=4, eligible=frozenset(ids), scope_caps=tuple((pair[0], 3) for pair in ids),
                           pair_caps=((ids[0], 2), (ids[1], 3)), group_caps=((frozenset(ids), 3),))
    oracle = set(tiny_feasible_bookings(bounds, ids))
    actual = set()
    for amounts in product(range(5), repeat=2):
        if sum(amounts) > 4:
            continue
        lines = tuple(PortfolioLine(pair=pair, spend_cents=amount)
                      for pair, amount in zip((first, second), amounts, strict=True) if amount)
        checks = check_portfolio(Portfolio(lines=lines, held_cents=4 - sum(amounts)), problem)
        if all(check.status == "pass" for check in checks):
            actual.add(amounts)
    assert actual == oracle


def test_independent_media_inventory_and_gallery_order():
    from evaluation.replay import replay_media_inventory

    assets = replay_media_inventory(DATASET)
    assert len(assets) == 240 and len({asset.relative_path for asset in assets}) == 88
    assert len({asset.digest for asset in assets}) <= 88
    assert sum(asset.card > 1 for asset in assets) == 27


@pytest.mark.parametrize(("case_id", "delivery_id", "height"), [
    ("case_638", "delivery_2469", 456),
    ("case_639", "delivery_2473", 600),
])
def test_independent_crop_replay_rejects_one_pixel_and_retroactive_changes(case_id, delivery_id, height):
    from hashlib import sha256
    from evaluation.replay import ReplayInputError, ReplayInputs, verify_crop_bounds

    request = next(row for row in read_request_inventory(DATASET, "scored").requests if row.case_id == case_id)
    case = ReplayInputs(DATASET).reconstruct(request)
    file = DATASET / "media/amul/nashik-scooping-parlour-1931441694681199.jpg"
    digest = sha256(file.read_bytes()).hexdigest()
    verify_crop_bounds(DATASET, case, delivery_id, 1, digest, "served", (0, 0, 480, 600))
    verify_crop_bounds(DATASET, case, delivery_id, 1, digest, "proposed", (0, 0, 480, height))
    with pytest.raises(ReplayInputError, match="crop differs"):
        verify_crop_bounds(DATASET, case, delivery_id, 1, digest, "proposed", (0, 0, 480, height + 1))
    with pytest.raises(ReplayInputError, match="crop differs"):
        verify_crop_bounds(DATASET, case, delivery_id, 1, digest, "served", (0, 0, 480, 456))


def test_independent_video_replay_rejects_swapped_cuts_and_invented_tail_frames():
    from hashlib import sha256
    from evaluation.replay import ReplayInputError, ReplayInputs, verify_frame_bounds

    inputs = ReplayInputs(DATASET)
    requests = {row.case_id: row for row in read_request_inventory(DATASET, "scored").requests}
    jbl = inputs.reconstruct(requests["case_71"])
    digest = sha256((DATASET / "media/jbl/soundgear-sisters-training-1022795287549995.mp4").read_bytes()).hexdigest()
    first = ((400, 1679), (1679, 3239), (3239, 4400))
    second = ((31700, 33011), (33011, 34610), (34610, 35800))
    verify_frame_bounds(DATASET, jbl, "delivery_1978", 1, digest, first, ((3, 5, (400, 1679)),))
    verify_frame_bounds(DATASET, jbl, "delivery_1979", 1, digest, second, ((1013, 30, (33011, 34610)),))
    with pytest.raises(ReplayInputError, match="original delivery"):
        verify_frame_bounds(DATASET, jbl, "delivery_1978", 1, digest, second, ((1013, 30, (33011, 34610)),))
    with pytest.raises(ReplayInputError, match="absent"):
        verify_frame_bounds(DATASET, jbl, "delivery_1979", 1, digest, second, ((3, 5, (31700, 33011)),))

    starbucks = inputs.reconstruct(requests["case_249"])
    digest = sha256((DATASET / "media/starbucks/scheduled-pickup-1094349916323568.mp4").read_bytes()).hexdigest()
    full = ((0, 3201), (3201, 7102), (7102, 10005))
    verify_frame_bounds(DATASET, starbucks, "delivery_1532", 1, digest, full, ((299, 30, (7102, 10005)),))
    with pytest.raises(ReplayInputError, match="absent"):
        verify_frame_bounds(DATASET, starbucks, "delivery_1532", 1, digest, full, ((2001, 200, (7102, 10005)),))


def test_m6_independent_oracle_finds_crossing_cap_counterexample():
    from fractions import Fraction
    from evaluation.checks import BookingBounds, OracleRoute, exhaustive_booking_oracle

    a, b, c = ("s0", "a"), ("s1", "b"), ("s2", "c")
    bounds = BookingBounds(2, frozenset((a, b, c)),
                           group_caps=((frozenset((a, b)), 1), (frozenset((a, c)), 1)))
    routes = (OracleRoute(a, 1, 1, 4), OracleRoute(b, 1, 1, 3), OracleRoute(c, 1, 1, 3))
    result = exhaustive_booking_oracle(bounds, "max_confirmed_outcomes", routes, ())
    assert result.best_score == Fraction(6)
    assert result.optimal_lines == frozenset({((b, 1, None), (c, 1, None))})
    assert result.examined == 8


def test_m6_independent_oracle_checks_complete_pooled_portfolio():
    from decimal import Decimal
    from evaluation.checks import BookingBounds, OracleOffer, OracleQuoteLine, exhaustive_booking_oracle

    a, b = ("s0", "a"), ("s1", "b")
    bounds = BookingBounds(4, frozenset((a, b)))
    offers = (
        OracleOffer("weak-alone", (OracleQuoteLine(a, 2, 6, projected_review=(3, 10)),)),
        OracleOffer("strong-alone", (OracleQuoteLine(b, 2, 2, projected_review=(0, 10)),)),
    )
    result = exhaustive_booking_oracle(bounds, "max_confirmed_outcomes", (), offers,
                                       pooled_limit=("<=", Decimal(15)))
    assert result.best_score == 8 and result.feasible_positive
    assert result.optimal_lines == frozenset({((a, 2, "weak-alone"), (b, 2, "strong-alone"))})
