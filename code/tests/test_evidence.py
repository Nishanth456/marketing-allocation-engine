"""M3 retrieval, authority and cutoff tests."""

from contextlib import closing
from datetime import date, timedelta
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

import pytest

from campaign.authority import resolve
from campaign.contracts import (
    ExpandComparison, ExpandComparisonArgs, Pair, PlayedSegmentsArgs,
    ResolveReferenceArgs, ToolResult,
)
from campaign.evidence import (
    EvidenceDenied, EvidenceIOError, EvidenceIntegrityError, EvidenceStore, Reader, limit_clause_sources,
)
from campaign.requests import build_request_index, extract_clauses


DATASET = Path(__file__).resolve().parents[2] / "dataset"


@pytest.fixture(scope="module")
def indexes():
    return {
        split: build_request_index(DATASET, split)
        for split in ("scored", "sample")
    }


@pytest.fixture(scope="module")
def store():
    with EvidenceStore(DATASET) as opened:
        yield opened


@pytest.fixture
def release_copy(tmp_path):
    release = tmp_path / "pack with spaces"
    release.mkdir()
    for path in DATASET.glob("*.sqlite"):
        shutil.copyfile(path, release / path.name)
    return release


def _reader(store, entry):
    return Reader(store, entry.request.key, request=entry.request)


def _bundle(reader, entry):
    return reader.collect(entry.request, entry.brief)


def _names(rows):
    return tuple(row.source_key.native_key for row in rows)


def _fact(resolved, *series):
    return next(item for item in resolved.facts if item.series == series)


def _raw_connection(root, table):
    return closing(sqlite3.connect(root / f"{table}.sqlite"))


def test_case_37_deliveries_and_reports_keep_their_own_identity(indexes, store):
    entry = indexes["scored"].by_case_id("case_37")
    raw = _bundle(_reader(store, entry), entry)
    assert {row.payload.delivery_id: row.payload.ad_id for row in raw.deliveries} == {
        "delivery_1314": "ad_98", "delivery_1315": "ad_97", "delivery_1316": "ad_98",
    }
    assert len(set(_names(raw.deliveries))) == len(raw.deliveries)
    assert sum(row.payload.stage == "outcome" for row in raw.outcomes) == 3
    assert len(raw.reviews) == 3
    assert raw.scopes[0].source_key.reported_on is None
    assert all(row.owner == entry.request.key and row.role == "client" for row in raw.outcomes)
    for row in raw.outcomes:
        assert row.source_key.reported_on == row.payload.reported_on
        assert row.delivery_id == row.payload.delivery_id
        assert len(row.digest) == 64


def test_keep_empty_ineligible_scopes_and_null_cap_distinct_from_zero(indexes, store):
    entry = indexes["scored"].by_case_id("case_58")
    reader = _reader(store, entry)
    empty, = (row.payload for row in reader.scopes() if row.payload.scope_id == "scope_243")
    assert empty.eligible is False and reader.deliveries(("scope_243",)) == ()
    raw = _bundle(_reader(store, indexes["scored"].by_case_id("case_38")),
                  indexes["scored"].by_case_id("case_38"))
    assert any(row.payload.eligible and row.payload.max_spend_usd is None for row in raw.scopes)
    raw = _bundle(_reader(store, indexes["scored"].by_case_id("case_62")),
                  indexes["scored"].by_case_id("case_62"))
    assert any(row.payload.limit_id == "ad-limit_138" and row.payload.max_spend_usd == 0
               and row.payload.remaining_capacity == 0 for row in raw.limits)


def test_named_reference_remains_a_peer_and_keeps_its_own_measurement(indexes, store):
    entry = indexes["scored"].by_case_id("case_68")
    reader = _reader(store, entry)
    result = reader.resolve_reference(ResolveReferenceArgs(delivery_id="delivery_1977", purpose="benchmark"))
    match, = result.matches
    assert match.ad.payload.brand == "New Balance"
    assert match.delivery.role == "peer" and match.scope.payload.case_id is None
    assert any(row.payload.event == "verified_in_store_footwear_sale" for row in match.outcomes)
    assert all(row.payload.event != entry.request.success_event for row in match.outcomes)
    raw = _bundle(reader, entry)
    assert all(row.payload.delivery_id != "delivery_1977" for row in raw.deliveries)
    assert all(row.pair.ad_id != match.ad.payload.ad_id for row in raw.candidates)
    assert any(row.role == "peer" for row in reader.outcomes(("delivery_1977",)))
    other = indexes["scored"].by_case_id("case_37")
    with pytest.raises(EvidenceDenied, match="literal authorization"):
        _reader(store, other).resolve_reference(ResolveReferenceArgs(delivery_id="delivery_1977", purpose="benchmark"))


def test_brand_lookup_keeps_all_six_and_withholds_ambiguous_benchmark_rows(indexes, store):
    reader = _reader(store, indexes["sample"].by_case_id("case_33"))
    ambiguous = reader.resolve_reference(ResolveReferenceArgs(brand="Meesho", purpose="benchmark"))
    assert ambiguous.ambiguous and len(ambiguous.matches) == 6
    assert all(not item.outcomes and not item.reviews for item in ambiguous.matches)
    with pytest.raises(EvidenceDenied):
        reader.outcomes((ambiguous.matches[0].delivery.payload.delivery_id,))
    inspired = reader.resolve_reference(ResolveReferenceArgs(brand="Meesho", purpose="inspiration"))
    assert not inspired.ambiguous
    assert {match.ad.payload.ad_id for match in inspired.matches} == {"ad_88", "ad_91"}
    assert all(match.outcomes for match in inspired.matches)


@pytest.mark.parametrize("method,target", [
    ("deliveries", ("scope_unknown",)), ("catalog", ("ad_13",)),
    ("outcomes", ("delivery_1978",)), ("reviews", ("delivery_1314", "delivery_1314")),
    ("memberships", ("delivery_1977",)),
])
def test_selection_denies_foreign_or_duplicate_ids(indexes, store, method, target):
    reader = _reader(store, indexes["scored"].by_case_id("case_37"))
    before = _names(reader.deliveries())
    with pytest.raises(EvidenceDenied):
        getattr(reader, method)(target)
    assert _names(reader.deliveries()) == before


def test_limit_pair_is_checked_as_a_pair_and_case_campaign_is_bound(indexes, store):
    entry = indexes["scored"].by_case_id("case_62")
    reader = _reader(store, entry)
    with pytest.raises(EvidenceDenied):
        reader.limits((Pair(scope_id="scope_674", ad_id="ad_136"),))
    wrong = entry.request.key.model_copy(update={"campaign_id": "campaign_03"})
    with pytest.raises(EvidenceIntegrityError, match="wrong campaign"):
        Reader(store, wrong).deliveries()
    with pytest.raises(EvidenceDenied, match="identities differ"):
        Reader(store, wrong, request=entry.request)


def test_future_published_limit_separates_and_signed_quote_replaces_provisional(indexes, store):
    entry = indexes["scored"].by_case_id("case_62")
    resolved = resolve(_bundle(_reader(store, entry), entry), entry.clauses)
    closure = _fact(resolved, "limit", "scope_674", "ad_135", "rollout_limit")
    assert closure.selected.native_key == ("ad-limit_138",)
    assert closure.excluded[0].source.native_key == ("ad-limit_137",)
    pending, = resolved.prospective_limits
    assert pending.payload.limit_id == "ad-limit_139"
    assert pending.source_key.reported_on == entry.request.as_of
    assert pending.source_key.effective_on > entry.request.decision_deadline
    assert pending.source_key not in tuple(f.selected for f in resolved.facts)
    entry = indexes["scored"].by_case_id("case_63")
    resolved = resolve(_bundle(_reader(store, entry), entry), entry.clauses)
    quote = _fact(resolved, "limit", "scope_345", "ad_28", "booking_quote")
    assert quote.selected.native_key == ("ad-limit_707",)
    assert quote.excluded[0].source.native_key == ("ad-limit_708",)


def test_signed_outcome_and_latest_pending_audit_are_selected_with_provenance(indexes, store):
    entry = indexes["scored"].by_case_id("case_164")
    resolved = resolve(_bundle(_reader(store, entry), entry), entry.clauses)
    fact = _fact(resolved, "outcome", "delivery_923", "outcome", entry.request.success_event)
    assert fact.selected.native_key == ("outcome-report_1879",)
    assert fact.excluded[0].source.native_key == ("outcome-report_5212",)
    assert "seven-day" in fact.reason
    entry = indexes["scored"].by_case_id("case_189")
    resolved = resolve(_bundle(_reader(store, entry), entry), entry.clauses)
    fact = _fact(resolved, "secondary", "delivery_947", entry.request.secondary_metric, "7")
    assert fact.selected.native_key == ("secondary-report_2517",)
    assert fact.status == "pending" and fact.excluded[0].source.native_key == ("secondary-report_2518",)
    pending, = (row for row in resolved.raw.reviews if row.source_key == fact.selected)
    assert pending.payload.numerator is None and pending.payload.denominator == 98
    assert pending.settlement_date == date(2026, 11, 18)
    missing = _fact(resolved, "secondary", "delivery_948", entry.request.secondary_metric, "missing")
    assert missing.status == "unavailable" and missing.selected is None


def test_identical_question_preserves_distinct_pending_and_confirmed_zero_dependencies(indexes, store):
    entry1 = indexes["scored"].by_case_id("case_55")
    entry2 = indexes["scored"].by_case_id("case_260")
    assert entry1.request.question == entry2.request.question
    for entry, delivery, identifier, status, count in (
        (entry1, "delivery_828", "outcome-report_1661", "confirmed", 0),
        (entry2, "delivery_1010", "outcome-report_2082", "pending", None),
    ):
        resolved = resolve(_bundle(_reader(store, entry), entry), entry.clauses)
        fact = _fact(resolved, "outcome", delivery, "outcome", entry.request.success_event)
        assert fact.status == status and fact.selected.native_key == (identifier,)
        value, = (row for row in resolved.raw.outcomes if row.source_key == fact.selected)
        assert value.payload.count == count
        dependency, = (item for item in resolved.condition_dependencies if item.clause.kind == "test_trigger")
        assert fact.selected in dependency.linked_sources


@pytest.mark.parametrize("case, ids", [
    ("case_52", ("delivery_621", "delivery_622", "delivery_623")),
    ("case_58", ("delivery_697", "delivery_698", "delivery_699")),
    ("case_107", ("delivery_573", "delivery_574", "delivery_575")),
])
def test_comparison_expansion_preserves_refills_without_pooling(indexes, store, case, ids):
    reader = _reader(store, indexes["scored"].by_case_id(case))
    result = reader.expand_comparison(ExpandComparisonArgs(comparison_id=case.replace("case_", "ab-test_")))
    assert result.complete and tuple(row.payload.delivery_id for row in result.deliveries) == ids
    assert tuple(sorted(row.payload.delivery_id for row in result.members)) == ids
    if case == "case_52":
        assert "repeat shoppers" in result.members[-1].payload.assignment_method
        assert not any(value.scope_id == result.deliveries[-1].payload.scope_id and value.eligible
                       for value in (row.payload for row in reader.scopes()))
    if case == "case_58":
        actual = {row.payload.delivery_id: row.payload.count for row in result.outcomes if
                  row.payload.stage == "outcome" and row.payload.event == "verified_first_sandbox_campaign_published"}
        assert actual["delivery_698"] is None and actual["delivery_699"] is None


def test_typed_comparison_result_and_played_intervals(indexes, store):
    entry = indexes["scored"].by_case_id("case_71")
    reader = _reader(store, entry)
    action = ExpandComparison(
        key=entry.request.key, action_id="action_1", version="1", obligation_ids=(), prerequisite_event_ids=(),
        reason="Expand the discovered test", required=True, attempt=1, tool="expand_comparison",
        args=ExpandComparisonArgs(comparison_id="ab-test_71"),
    )
    result = reader.run_tool(action, event_id="event_1")
    assert isinstance(result, ToolResult) and result.disposition == "found"
    result.require_action(action)
    assert len({key.native_key for key in result.source_keys}) == len(result.source_keys)
    assert reader.run_tool(action, event_id="event_2").digest == result.digest
    assert reader.run_tool(action.model_copy(update={"args": ExpandComparisonArgs(comparison_id="ab-test_58")}),
                           event_id="event_3").disposition == "denied"
    with pytest.raises(EvidenceDenied, match="case"):
        _reader(store, indexes["scored"].by_case_id("case_37")).run_tool(action, event_id="event_1")
    first = reader.played_segments(PlayedSegmentsArgs(delivery_id="delivery_1978"))
    second = reader.played_segments(PlayedSegmentsArgs(delivery_id="delivery_1979"))
    assert first.intervals_ms[0][0] == 400 and second.intervals_ms[0][0] == 31700
    assert _names(first.segments) != _names(second.segments)
    assert len(_bundle(reader, entry).segments) == len(first.segments) + len(second.segments)


def test_group_revisions_and_newly_retrieved_clause_provenance(indexes, store):
    for case, expected in (("case_82", 110), ("case_165", 125)):
        entry = indexes["scored"].by_case_id(case)
        result = resolve(_bundle(_reader(store, entry), entry), entry.clauses)
        term, = result.selected_group_terms
        assert term.operands[0].value == expected
        assert term.member_ids == ("ad_135", "ad_136")
        assert _fact(result, "shared_cap", "ad_135", "ad_136").excluded
    entry = indexes["scored"].by_case_id("case_59")
    raw = _bundle(_reader(store, entry), entry)
    additional = limit_clause_sources(raw)
    assert any(source.source_id == "ad-limit_737" and "$9.20" in source.raw_text for source in additional)
    with_notes = extract_clauses(entry.request, entry.brief, additional)
    resolved = resolve(raw, with_notes)
    assert any(fact.series[-1] == "contribution" and fact.selected.native_key == ("ad-limit_737",)
               for fact in resolved.facts)
    replaced = additional[0].model_copy(update={"raw_text": "unrelated"})
    with pytest.raises(ValueError):
        resolve(raw, with_notes.model_copy(update={"sources": (*entry.clauses.sources, replaced)}))


def test_missing_invalid_or_duplicate_native_rows_fail_explicitly(indexes, release_copy):
    entry = indexes["scored"].by_case_id("case_62")
    with EvidenceStore(release_copy) as copying:
        reader = _reader(copying, entry)
        rows = copying._rows("case_scopes", "case_id = ?", ("case_62",))
        row = dict(rows[0])
        with pytest.raises(EvidenceIntegrityError, match="duplicate"):
            reader._records("case_scopes", (row, row))
        with pytest.raises(EvidenceIntegrityError, match="conflicting"):
            reader._records("case_scopes", (row, row | {"eligible": 0 if row["eligible"] == 1 else 1}))
        unknown = entry.request.key.model_copy(update={"case_id": "case_missing"})
        with pytest.raises(EvidenceIntegrityError, match="no scope"):
            Reader(copying, unknown).scopes()
    with _raw_connection(release_copy, "outcome_reports") as connection, connection:
        connection.execute("UPDATE outcome_reports SET reported_on = ? WHERE report_id = ?",
                           ("2026-02-30", "outcome-report_1931"))
    with pytest.raises(EvidenceIntegrityError, match="ISO calendar date"):
        EvidenceStore(release_copy)


def test_sqlite_rejects_mutation_and_fingerprint_mismatch(release_copy):
    with EvidenceStore(release_copy) as store:
        assert store._connection.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            store._connection.execute("DELETE FROM case_scopes.case_scopes")
        store._connection.execute("PRAGMA query_only=OFF")
        with pytest.raises(sqlite3.OperationalError):
            store._connection.execute("DELETE FROM case_scopes.case_scopes")
        with pytest.raises(EvidenceIntegrityError, match="fingerprint"):
            EvidenceStore(release_copy, expected_fingerprint="0" * 64)
    with pytest.raises(EvidenceIOError):
        store._rows("case_scopes", "case_id = ?", ("case_62",))


def test_future_only_perturbation_does_not_change_admitted_sources(indexes, store, release_copy):
    entry = indexes["scored"].by_case_id("case_71")
    original_reader = _reader(store, entry)
    args = PlayedSegmentsArgs(delivery_id="delivery_1978")
    assert original_reader.played_segments(args).segments
    original = _bundle(original_reader, entry)
    future = (entry.request.as_of + timedelta(days=1)).isoformat()
    inserts = {
        "delivery_report": ("INSERT INTO delivery_report VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            ("after-cutoff", original.deliveries[0].payload.scope_id, future, 1, 1, None, None, 1, "ad_missing")),
        "outcome_reports": ("INSERT INTO outcome_reports VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            ("future-outcome", "delivery_1978", entry.request.success_event, "outcome", 999999, future, None, None)),
        "secondary_reports": ("INSERT INTO secondary_reports VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                              ("future-review", "delivery_1978", entry.request.secondary_metric, 1, 1, 7, future, None)),
        "ad_limits": ("INSERT INTO ad_limits VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                      ("future-limit", original.deliveries[0].payload.scope_id, original.deliveries[0].payload.ad_id,
                       999999, None, future, future, "Current approved ceiling for this delivery line.")),
        "ab_tests": ("INSERT INTO ab_tests VALUES (?, ?, ?, ?, ?, ?, ?)",
                     ("ab-test_71", "arm_future", "delivery_1978", "Future assignment", "copy", "market", future)),
        "video_segment_metrics": ("INSERT INTO video_segment_metrics VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                  ("future-segment", "delivery_1978", 10000, 11000, 1, 1, 1, future)),
    }
    for table, (sql, values) in inserts.items():
        with _raw_connection(release_copy, table) as connection, connection:
            connection.execute(sql, values)
    with EvidenceStore(release_copy) as revised:
        assert revised.fingerprint != store.fingerprint
        updated = _reader(revised, entry)
        updated.played_segments(args)
        actual = _bundle(updated, entry)
        assert actual == original
        assert resolve(actual, entry.clauses) == resolve(original, entry.clauses)


def test_conflicting_current_terms_and_incompatible_outcome_definitions(indexes, release_copy):
    entry = indexes["scored"].by_case_id("case_62")
    with _raw_connection(release_copy, "ad_limits") as connection, connection:
        connection.execute(
            "INSERT INTO ad_limits VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
                "conflicting-limit", "scope_674", "ad_135", 120, None, "2026-10-06", "2026-10-06",
                "Updated operations approval for the same placement.",
            ),
        )
    with _raw_connection(release_copy, "outcome_reports") as connection, connection:
        connection.execute("UPDATE outcome_reports SET measurement_definition = ? WHERE report_id = ?",
                           ("Seven-day eligible reviews.", "outcome-report_2833"))
        connection.execute("INSERT INTO outcome_reports VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
            "unrelated-outcome", "delivery_1345", entry.request.success_event, "outcome",
            998, "2026-09-24", None, "Fourteen-day rolling sessions.",
        ))
    with EvidenceStore(release_copy) as revised:
        resolved = resolve(_bundle(_reader(revised, entry), entry), entry.clauses)
    term = _fact(resolved, "limit", "scope_674", "ad_135", "rollout_limit")
    observed = _fact(resolved, "outcome", "delivery_1345", "outcome", entry.request.success_event)
    assert term.status == observed.status == "unresolved"
    assert term.selected is None and observed.selected is None
    assert {item.source.native_key[0] for item in observed.excluded} == {"outcome-report_2833", "unrelated-outcome"}


def test_seven_documented_sql_probes_agree_with_keyed_reads(indexes, store):
    connection = store._connection
    entry = indexes["scored"].by_case_id("case_71")
    cutoff = entry.request.as_of.isoformat()
    values = {"case_id": entry.request.case_id, "campaign_id": entry.request.campaign_id,
              "as_of": cutoff, "delivery_id": "delivery_1978", "comparison_id": "ab-test_71"}
    reader = _reader(store, entry)

    anchors = connection.execute("""
        SELECT s.scope_id, d.delivery_id, d.ad_id, a.campaign_id, a.ad_source
        FROM case_scopes s LEFT JOIN delivery_report d
            ON s.scope_id = d.scope_id AND d.delivery_date <= :as_of
        LEFT JOIN ads a ON a.ad_id = d.ad_id
        WHERE s.case_id = :case_id ORDER BY s.scope_id, d.delivery_id
    """, values).fetchall()
    assert {(row[0], row[1], row[2]) for row in anchors if row[1] is not None} == {
        (row.payload.scope_id, row.payload.delivery_id, row.payload.ad_id) for row in reader.deliveries()
    }
    assert {row[0] for row in anchors} == {row.payload.scope_id for row in reader.scopes()}
    for table, records in (
        ("outcome_reports", reader.outcomes(("delivery_1978",))),
        ("secondary_reports", reader.reviews(("delivery_1978",))),
    ):
        keys = connection.execute(f"""
            SELECT report_id FROM {table}
            WHERE delivery_id = :delivery_id AND reported_on <= :as_of ORDER BY report_id
        """, values)
        assert tuple(tuple(row) for row in keys) == _names(records)
    terms = connection.execute("""
        SELECT l.limit_id, l.effective_on <= :as_of AS active_by_date
        FROM ad_limits l JOIN case_scopes s ON s.scope_id = l.scope_id
        JOIN ads a ON a.ad_id = l.ad_id
        WHERE s.case_id = :case_id AND a.campaign_id = :campaign_id AND a.ad_source = 'campaign'
          AND l.reported_on <= :as_of AND EXISTS (
            SELECT 1 FROM delivery_report d WHERE d.scope_id = l.scope_id AND d.ad_id = l.ad_id
              AND d.delivery_date <= :as_of
          )
    """, values)
    assert dict(tuple(row) for row in terms) == {
        row.payload.limit_id: row.payload.effective_on <= entry.request.as_of for row in reader.limits()
    }
    memberships = connection.execute("""
        SELECT b.comparison_id, b.arm_id, b.delivery_id
        FROM ab_tests b JOIN delivery_report d ON d.delivery_id = b.delivery_id
        JOIN case_scopes s ON s.scope_id = d.scope_id
        JOIN ads a ON a.ad_id = d.ad_id
        WHERE b.comparison_id = :comparison_id AND b.reported_on <= :as_of
          AND s.case_id = :case_id AND a.campaign_id = :campaign_id AND d.delivery_date <= :as_of
        ORDER BY b.arm_id, b.delivery_id
    """, values)
    comparison = reader.expand_comparison(ExpandComparisonArgs(comparison_id="ab-test_71"))
    assert tuple(tuple(row) for row in memberships) == _names(comparison.members)
    segment_keys = connection.execute("""
        SELECT segment_report_id FROM video_segment_metrics
        WHERE delivery_id = :delivery_id AND reported_on <= :as_of
        ORDER BY segment_start_ms, segment_end_ms, reported_on, segment_report_id
    """, values)
    assert tuple(tuple(row) for row in segment_keys) == _names(
        reader.played_segments(PlayedSegmentsArgs(delivery_id="delivery_1978")).segments
    )

    peer = indexes["scored"].by_case_id("case_68")
    reference = connection.execute("""
        SELECT d.delivery_id, a.ad_id, s.scope_id
        FROM delivery_report d JOIN ads a ON d.ad_id = a.ad_id
        JOIN case_scopes s ON d.scope_id = s.scope_id
        WHERE d.delivery_id = ? AND d.delivery_date <= ? AND a.campaign_id = ?
          AND ((a.ad_source = 'peer' AND s.case_id IS NULL)
            OR (a.ad_source = 'campaign' AND s.case_id = ?))
    """, ("delivery_1977", peer.request.as_of.isoformat(), peer.request.campaign_id, peer.request.case_id))
    match, = _reader(store, peer).resolve_reference(
        ResolveReferenceArgs(delivery_id="delivery_1977", purpose="benchmark")
    ).matches
    assert tuple(tuple(row) for row in reference) == (
        (match.delivery.payload.delivery_id, match.ad.payload.ad_id, match.scope.payload.scope_id),
    )


def test_reordering_physical_rows_does_not_change_fact_selection(indexes, store, release_copy):
    entry = indexes["scored"].by_case_id("case_189")
    expected = resolve(_bundle(_reader(store, entry), entry), entry.clauses)
    with _raw_connection(release_copy, "secondary_reports") as connection, connection:
        rows = connection.execute("SELECT * FROM secondary_reports ORDER BY report_id DESC").fetchall()
        connection.execute("DELETE FROM secondary_reports")
        connection.executemany("INSERT INTO secondary_reports VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    with EvidenceStore(release_copy) as reordered:
        assert resolve(_bundle(_reader(reordered, entry), entry), entry.clauses) == expected


def test_comparison_incomplete_when_one_arm_has_not_published(indexes, release_copy):
    entry = indexes["scored"].by_case_id("case_71")
    with _raw_connection(release_copy, "ab_tests") as connection, connection:
        connection.execute(
            "UPDATE ab_tests SET reported_on = ? WHERE comparison_id = ? AND arm_id = ?",
            ((entry.request.as_of + timedelta(days=1)).isoformat(), "ab-test_71", "arm_02"),
        )
    with EvidenceStore(release_copy) as source:
        tool = _reader(source, entry).expand_comparison(ExpandComparisonArgs(comparison_id="ab-test_71"))
    assert not tool.complete
    assert _names(tool.members) == (("ab-test_71", "arm_01", "delivery_1978"),)


def test_reader_and_authority_import_with_database_and_network_access_blocked():
    program = """
import sys

def prohibit_io(event, args):
    if event.startswith("socket.") or event == "sqlite3.connect":
        raise AssertionError("Database or network use on import")

sys.addaudithook(prohibit_io)
sys.path.insert(0, sys.argv[1])
import campaign.evidence
import campaign.authority
"""
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    completed = subprocess.run(
        [sys.executable, "-IB", "-c", program, str(DATASET.parent / "code")],
        capture_output=True, text=True, env=env, timeout=15, check=False,
    )
    assert completed.returncode == 0, completed.stderr
