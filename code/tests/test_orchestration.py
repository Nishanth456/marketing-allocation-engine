"""M8 Gate B evidence dispatch, isolation and investigation controls."""

from contextlib import closing
import csv
from dataclasses import FrozenInstanceError
from datetime import timedelta
from pathlib import Path
import shutil
import sqlite3

from pydantic import ValidationError
import pytest

from campaign.api import run_batch
from campaign.authority import resolve
from campaign.contracts import (
    ExpandComparisonArgs, InspectAssetArgs, PlayedSegmentsArgs, ResolveReferenceArgs, RunConfig,
)
from campaign.creative import CreativeInspector
from campaign.evidence import EVIDENCE_FILENAMES, EvidenceIntegrityError, EvidenceIOError, EvidenceStore, Reader
from campaign.orchestration import CaseInvestigation, InvestigationError, InvestigationLimits
from campaign.rules import creative_requirements
from campaign.tools import ReadRequest


DATASET = Path(__file__).resolve().parents[2] / "dataset"
COMPARISON = ExpandComparisonArgs(comparison_id="ab-test_71")
SEGMENTS = PlayedSegmentsArgs(delivery_id="delivery_1978")
PEER = ResolveReferenceArgs(delivery_id="delivery_1977", purpose="benchmark")
VIDEO = InspectAssetArgs(ad_id="ad_200", delivery_id="delivery_1978", cue="training story")


def _config(place, split="scored", release=DATASET):
    return RunConfig(dataset=release, split=split, output=place / "unused.csv", run_dir=place / "unused")


@pytest.fixture(scope="module")
def scored(tmp_path_factory):
    with run_batch(_config(tmp_path_factory.mktemp("gate-b-scored"))) as batch:
        yield batch


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    with run_batch(_config(tmp_path_factory.mktemp("gate-b-sample"), "sample")) as batch:
        yield batch


def _read(args, required=True, **fields):
    return ReadRequest(args=args, required=required, reason="Investigate the case obligation.", **fields)


def _step(state, args, required=True, **fields):
    state.enqueue(_read(args, required, **fields))
    return state.step()


def _optional(state, *args):
    for item in args:
        state.enqueue(_read(item, required=False))
    assert state.begin_optional_round()
    return [state.step() for _ in args]


def _authority(state, ad_id):
    raw, clauses = state.snapshot.evidence, state.snapshot.bound.clauses
    return next(item for item in creative_requirements(clauses, resolve(raw, clauses)) if item.pair.ad_id == ad_id)


def test_one_real_baseline_and_causal_events(scored, monkeypatch):
    collected = []
    real = Reader.collect

    def collect(self, request, brief):
        collected.append(request.key)
        return real(self, request, brief)

    monkeypatch.setattr(Reader, "collect", collect)
    state = CaseInvestigation(scored.bind("case_71"))
    start, result = state.snapshot.events
    assert (start.operation, start.event_type, result.event_type) == ("collect", "read_start", "read_result")
    assert result.parent_event_ids == (start.event_id,)
    assert result.arguments[0].value == (
        "scopes", "deliveries", "ads", "outcomes", "reviews", "limits", "assignments",
    )
    assert {"request", "brief", "case_scopes", "delivery_report"} <= {key.source for key in result.source_keys}
    segments = _step(state, SEGMENTS)
    inspected = _step(state, VIDEO, prerequisite_event_ids=(segments.result.event_id,))
    assert inspected.result.disposition == "found"
    events = {event.event_id: event for event in state.freeze().events}
    assert events[inspected.start_event_id].parent_event_ids == (result.event_id, segments.result.event_id)
    assert events[inspected.result.event_id].parent_event_ids == (inspected.start_event_id,)
    assert collected == [state.snapshot.bound.key]


def test_expand_comparison_keeps_both_case_arms_and_rejects_unknown_selector(scored):
    state = CaseInvestigation(scored.bind("case_71"))
    record = _step(state, COMPARISON)
    comparison = record.result.payload
    assert record.issue is None and comparison.complete
    assert len({row.payload.arm_id for row in comparison.members}) == 2
    assert all(row.owner == state.snapshot.bound.key and row.source_key.reported_on <= row.owner.as_of
               for row in comparison.members)
    wrong, = _optional(state, ExpandComparisonArgs(comparison_id="ab-test_outside"))
    assert wrong.issue == "denied" and wrong.result.payload is None
    assert state.freeze().gaps[-1].code == "denied"


def test_comparison_and_played_reads_belong_to_one_case(scored):
    first = CaseInvestigation(scored.bind("case_71"))
    authorized = _step(first, SEGMENTS)
    assert authorized.result.payload.intervals_ms[0][0] == 400
    assert authorized.result.payload.intervals_ms[-1][-1] == 4400
    assert all(row.source_key.reported_on <= first.snapshot.bound.key.as_of
               for row in authorized.result.payload.segments)
    other = CaseInvestigation(scored.bind("case_37"))
    for record in _optional(other, SEGMENTS, COMPARISON, VIDEO):
        assert record.issue == "denied" and record.result.payload is None
    assert other.snapshot.evidence.segments == ()
    assert other.snapshot.stop_reason == "no_progress"


def test_resolve_ambiguity_does_not_authorize_asset_lookup(sample):
    state = CaseInvestigation(sample.bind("case_33"))
    lookup = _step(state, ResolveReferenceArgs(brand="Meesho", purpose="benchmark"))
    assert lookup.result.disposition == "ambiguous"
    matches = lookup.result.payload.matches
    assert len(matches) == 6 and all(not item.outcomes and not item.reviews for item in matches)
    assert state.snapshot.evidence.references == ()
    asset = InspectAssetArgs(ad_id=matches[0].ad.payload.ad_id,
                            delivery_id=matches[0].delivery.payload.delivery_id, cue="copy")
    denied, = _optional(state, asset)
    assert denied.issue == "denied"
    assert {gap.code for gap in state.freeze().gaps} == {"ambiguous", "denied"}


def test_peer_inspiration_allows_only_its_admitted_catalog_rows(sample):
    context = sample.bind("case_33")
    args = ResolveReferenceArgs(brand="Meesho", purpose="inspiration")
    context.resolve_reference(context.binding.key, args)  # Gate A's reader owns separate admissions.
    state = CaseInvestigation(context)
    assert state.snapshot.evidence.references == ()
    origin = _step(state, args)
    match = next(row for row in origin.result.payload.matches if row.ad.payload.ad_id == "ad_91")
    inspection = _step(state, InspectAssetArgs(
        ad_id="ad_91", delivery_id=match.delivery.payload.delivery_id, cue="copy",
    ), prerequisite_event_ids=(origin.result.event_id,)).result.payload
    assert inspection.ad_copy == match.ad.payload.ad_copy
    assert inspection.key == state.snapshot.bound.key and inspection.view == "served"
    assert all(row.payload.scope_id != match.scope.payload.scope_id for row in state.snapshot.evidence.scopes)
    assert CaseInvestigation(context).snapshot.evidence.references == ()


def test_case_binding_and_causal_links_reject_different_case_and_batch(scored, tmp_path):
    first = CaseInvestigation(scored.bind("case_71"))
    result = _step(first, SEGMENTS).result
    second = CaseInvestigation(scored.bind("case_37"))
    with pytest.raises(InvestigationError) as error:
        second.enqueue(_read(VIDEO, prerequisite_event_ids=(result.event_id,)))
    assert error.value.failure.code == "unauthorized"
    with run_batch(_config(tmp_path)) as another_batch:
        separate = CaseInvestigation(another_batch.bind("case_71"))
        _step(separate, COMPARISON)  # Same event position, different evidence.
        with pytest.raises(InvestigationError) as error:
            separate.enqueue(_read(VIDEO, prerequisite_event_ids=(result.event_id,)))
        assert error.value.failure.code == "unauthorized"
    assert separate.snapshot.evidence.segments == ()


def test_invalid_tool_inputs_rejected_by_existing_strict_contracts(scored):
    with pytest.raises(ValidationError):
        InspectAssetArgs(ad_id="ad_200", cue="metadata", interval_ms=(200, 200))
    with pytest.raises(ValidationError):
        ResolveReferenceArgs(brand="brand", delivery_id="delivery_1", purpose="benchmark")
    with pytest.raises(ValidationError):
        ReadRequest(args=SEGMENTS, required=True, reason="invalid", render_requirement_id="render:another")
    state = CaseInvestigation(scored.bind("case_71"))
    malformed = _read(VIDEO).model_copy(update={"args": {"path": "../.env"}})
    with pytest.raises(InvestigationError) as error:
        state.enqueue(malformed)
    assert error.value.failure.code == "invalid_input"
    assert len(state.snapshot.events) == 2


def test_played_window_and_gallery_bounds_are_enforced(scored):
    state = CaseInvestigation(scored.bind("case_71"))
    _step(state, SEGMENTS)
    over = VIDEO.model_copy(update={"interval_ms": (0, 4400)})
    bad_card = VIDEO.model_copy(update={"card": 99})
    wrong_ad = VIDEO.model_copy(update={"ad_id": "ad_201"})
    records = _optional(state, over, bad_card, wrong_ad)
    assert all(record.issue == "denied" for record in records)
    assert all(record.result.payload is None for record in records)


def test_proposed_render_is_authority_bound_and_has_a_distinct_action_key(scored):
    state = CaseInvestigation(scored.bind("case_638"))
    selector = InspectAssetArgs(ad_id="ad_188", delivery_id="delivery_2469", cue="other store address")
    requirement = _authority(state, selector.ad_id)
    historical = _step(state, selector)
    proposed = _step(state, selector, render_requirement_id=requirement.requirement_id)
    assert historical.action.action_id != proposed.action.action_id
    assert historical.result.payload.view == "served" and historical.result.payload.image.crop_pixels[-1] == 600
    assert proposed.result.payload.view == "proposed" and proposed.result.payload.image.crop_pixels[-1] == 456
    assert set(requirement.sources) <= set(proposed.result.source_keys)
    other = CaseInvestigation(scored.bind("case_639"))
    outside = InspectAssetArgs(ad_id="ad_188", delivery_id="delivery_2473", cue="geometry")
    other.enqueue(_read(outside, required=False, render_requirement_id=requirement.requirement_id))
    assert other.begin_optional_round()
    denied = other.step()
    assert denied.issue == "denied"
    correct = _authority(other, outside.ad_id)
    actual = _step(other, outside, render_requirement_id=correct.requirement_id)
    assert actual.result.payload.image.crop_pixels[-1] == 600


def test_unverified_visual_cue_remains_explicit(scored):
    state = CaseInvestigation(scored.bind("case_638"))
    record = _step(state, InspectAssetArgs(
        ad_id="ad_188", delivery_id="delivery_2469", cue="unrecorded storefront lighting",
    ))
    assert record.result.disposition == "ambiguous"
    assert record.result.payload.needs[0].cue == "unrecorded storefront lighting"
    assert all(obs.present is None for obs in record.result.payload.observations if obs.status != "verified")
    assert state.freeze().gaps[-1].code == "ambiguous"


def test_read_identity_deduplicates_across_reason_case_of_brand_and_obligations(sample, monkeypatch):
    seen = []
    original = Reader.resolve_reference

    def tracked(self, args):
        seen.append(args)
        return original(self, args)

    monkeypatch.setattr(Reader, "resolve_reference", tracked)
    state = CaseInvestigation(sample.bind("case_33"))
    first = _step(state, ResolveReferenceArgs(brand="Meesho", purpose="benchmark"), obligation_ids=("first",))
    state.enqueue(ReadRequest(args=ResolveReferenceArgs(brand="MEESHO", purpose="benchmark"),
                              required=True, reason="Different wording.", obligation_ids=("second",)))
    second = state.step()
    assert len(seen) == 1 and first == second
    assert len(state.snapshot.attempts) == 1 and state.snapshot.events[-1].event_type == "read_reuse"
    assert {value.name: value.value for value in state.snapshot.events[-1].arguments}["obligation_ids"] == ("second",)
    assert state.snapshot.gaps[-1].obligation_ids == ("second",)
    assert state.snapshot.reads_remaining == 127


def test_required_preempts_optional_and_optional_rounds_have_finite_admission(scored):
    state = CaseInvestigation(scored.bind("case_71"))
    state.enqueue(_read(VIDEO, required=False))
    state.enqueue(_read(COMPARISON))
    assert state.next_read().args == COMPARISON
    with pytest.raises(InvestigationError, match="pending required"):
        state.begin_optional_round()
    assert state.step().action.tool == "expand_comparison"
    assert state.step() is None
    assert state.begin_optional_round()
    state.enqueue(_read(SEGMENTS))
    state.enqueue(_read(VIDEO.model_copy(update={"cue": "copy"}), required=False))
    assert state.step().action.tool == "played_segments"
    assert state.step().action.args == VIDEO
    assert state.step() is None
    assert state.begin_optional_round()
    assert state.step().action.args.cue == "copy"
    state.enqueue(_read(VIDEO.model_copy(update={"cue": "cta"}), required=False))
    assert not state.begin_optional_round()
    frozen = state.freeze()
    assert frozen.optional_rounds_remaining == 0 and frozen.stop_reason == "optional_limit"
    assert frozen.gaps[-1].code == "optional_limit"


def test_duplicate_optional_round_stops_without_consuming_another_round(scored):
    state = CaseInvestigation(scored.bind("case_71"))
    record = _step(state, COMPARISON)
    assert _optional(state, COMPARISON) == [record]
    state.enqueue(_read(SEGMENTS, required=False))
    assert not state.begin_optional_round()
    assert state.freeze().stop_reason == "no_progress"
    assert len(state.snapshot.attempts) == 1


def test_read_bound_fails_closed_for_required_and_preserves_optional_gaps(scored):
    limits = InvestigationLimits(max_reads=1)
    required = CaseInvestigation(scored.bind("case_71"), limits)
    record = _step(required, COMPARISON)
    assert _step(required, COMPARISON) == record  # Duplication cannot consume another slot.
    assert _step(required, SEGMENTS) is None
    assert required.snapshot.failure.code == "incomplete"
    with pytest.raises(InvestigationError, match="exhausted the read budget"):
        required.freeze()

    optional = CaseInvestigation(scored.bind("case_71"), limits)
    _step(optional, COMPARISON)
    optional.enqueue(_read(SEGMENTS, required=False))
    assert not optional.begin_optional_round()
    assert optional.freeze().gaps[-1].code == "read_limit"
    assert len(optional.snapshot.attempts) == 1


def test_freeze_requires_required_reads_and_rejects_mutation(scored):
    state = CaseInvestigation(scored.bind("case_71"), InvestigationLimits(optional_rounds=0))
    state.enqueue(_read(COMPARISON))
    with pytest.raises(InvestigationError, match="Required evidence reads remain"):
        state.freeze()
    state.step()
    state.enqueue(_read(VIDEO, required=False))
    assert not state.begin_optional_round()
    snapshot = state.freeze()
    assert snapshot.frozen and state.freeze() is snapshot
    assert snapshot.events[-1].event_type == "evidence_frozen"
    assert snapshot.gaps[-1].code == "optional_limit"
    assert state.next_read() is None and snapshot.pending_optional == ()
    for mutate in (lambda: state.enqueue(_read(SEGMENTS)), state.step, state.begin_optional_round):
        with pytest.raises(InvestigationError, match="frozen"):
            mutate()
    with pytest.raises(FrozenInstanceError):
        snapshot.revision = 0
    with pytest.raises(ValidationError):
        snapshot.evidence.segments = ()


@pytest.mark.parametrize("fault,times,issue", [
    ("transient_once", 2, None), ("transient_always", 2, "transient_io"), ("schema", 1, "integrity"),
])
def test_retry_only_once_for_transient_io(scored, monkeypatch, fault, times, issue):
    original = Reader.run_tool
    attempts = []

    def fail(self, action, *, event_id):
        attempts.append((action.action_id, action.attempt))
        if fault == "schema":
            raise EvidenceIntegrityError("simulated schema failure")
        if fault == "transient_always" or len(attempts) == 1:
            raise EvidenceIOError("simulated transient I/O", transient=True)
        return original(self, action, event_id=event_id)

    monkeypatch.setattr(Reader, "run_tool", fail)
    state = CaseInvestigation(scored.bind("case_71"))
    record = _step(state, COMPARISON)
    assert record.issue == issue
    assert len(attempts) == times and len({identity for identity, _ in attempts}) == 1
    assert [attempt for _, attempt in attempts] == list(range(1, times + 1))
    assert state.snapshot.reads_remaining == 127
    if issue:
        assert state.snapshot.failure.code == "required_read"
    else:
        assert state.freeze().attempts[0].issue == "transient_io"


class _Clock:
    time = 100.0

    def __call__(self):
        return self.time


def test_late_peer_response_cannot_admit_references_or_retry(scored, monkeypatch):
    clock = _Clock()
    original = Reader.run_tool
    calls = []

    def slow_reference(self, action, *, event_id):
        result = original(self, action, event_id=event_id)
        calls.append(action.tool)
        clock.time += 1.5
        return result

    monkeypatch.setattr(Reader, "run_tool", slow_reference)
    state = CaseInvestigation(scored.bind("case_68"), InvestigationLimits(read_timeout_seconds=1.0), clock=clock)
    timed_out, denied = _optional(state, PEER, PlayedSegmentsArgs(delivery_id=PEER.delivery_id))
    assert timed_out.issue == "timeout" and timed_out.result.payload is None
    assert denied.issue == "denied"
    assert calls == ["resolve_reference"]
    assert state.freeze().evidence.references == ()


def test_asset_cooperative_timeout_discards_result_and_never_retries(scored, monkeypatch):
    clock = _Clock()
    original = CreativeInspector.inspect_asset
    calls = []

    def slow(self, *args, **kwargs):
        calls.append(args)
        clock.time += 1.5
        return original(self, *args, **kwargs)

    monkeypatch.setattr(CreativeInspector, "inspect_asset", slow)
    state = CaseInvestigation(scored.bind("case_71"), InvestigationLimits(read_timeout_seconds=1.0), clock=clock)
    _step(state, SEGMENTS)
    record = _step(state, VIDEO)
    assert record.issue == "timeout" and record.result.payload is None
    assert len(calls) == 1 and state.snapshot.failure.code == "required_read"


def test_sqlite_deadline_interrupts_work_and_restores_worker_connection():
    class ExpiringClock:
        checks = 0

        def __call__(self):
            self.checks += 1
            return 0.0 if self.checks < 3 else 2.0

    with EvidenceStore(DATASET) as store:
        connection = store._connection
        before, = connection.execute("PRAGMA busy_timeout").fetchone()
        with pytest.raises(sqlite3.OperationalError, match="interrupted"):
            with store.read_deadline(1.0, ExpiringClock()):
                connection.execute(
                    "WITH RECURSIVE counter(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM counter WHERE n < 50000) "
                    "SELECT sum(n) FROM counter"
                ).fetchone()
        after, = connection.execute("PRAGMA busy_timeout").fetchone()
        assert before == after and connection.execute("SELECT 1").fetchone()[0] == 1


def test_invalid_result_and_changed_cutoff_are_rejected_before_admission(scored, monkeypatch):
    original = Reader.run_tool

    def forged(self, action, *, event_id):
        result = original(self, action, event_id=event_id)
        different = result.key.model_copy(update={"as_of": result.key.as_of + timedelta(days=1)})
        return result.model_copy(update={"key": different})

    monkeypatch.setattr(Reader, "run_tool", forged)
    state = CaseInvestigation(scored.bind("case_71"))
    record, = _optional(state, SEGMENTS)
    assert record.issue == "invalid_result" and record.result.payload is None
    assert state.snapshot.evidence.segments == ()
    with pytest.raises(InvestigationError) as error:
        state.freeze()
    assert error.value.failure.code == "invalid_result"


def test_reproducible_results_and_event_ids_across_batches(scored, tmp_path):
    def investigation(batch):
        state = CaseInvestigation(batch.bind("case_71"))
        for args in (COMPARISON, SEGMENTS, VIDEO):
            _step(state, args)
        return state.freeze()

    first = investigation(scored)
    with run_batch(_config(tmp_path)) as second:
        assert investigation(second) == first


@pytest.fixture
def peer_video_release(tmp_path, scored):
    """Give an existing literal peer reference a local video and dated segment rows."""
    root = tmp_path / "release"
    shutil.copytree(DATASET / "campaign_briefs", root / "campaign_briefs")
    for name in EVIDENCE_FILENAMES:
        shutil.copyfile(DATASET / name, root / name)
    with (DATASET / "marketing_requests.csv").open(encoding="utf-8", newline="") as source:
        requests = csv.DictReader(source)
        with (root / "marketing_requests.csv").open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, requests.fieldnames)
            writer.writeheader()
            writer.writerows(row for row in requests if row["case_id"] == "case_68")
    cutoff = scored.bind("case_68").binding.key.as_of
    with closing(sqlite3.connect(root / "delivery_report.sqlite")) as connection:
        peer_ad, = connection.execute(
            "SELECT ad_id FROM delivery_report WHERE delivery_id = ?", (PEER.delivery_id,),
        ).fetchone()
    with closing(sqlite3.connect(root / "ads.sqlite")) as connection:
        path, = connection.execute("SELECT media_path FROM ads WHERE ad_id = ?", (VIDEO.ad_id,)).fetchone()
        connection.execute("UPDATE ads SET media_path = ? WHERE ad_id = ?", (path, peer_ad))
        connection.commit()
    file = root / path
    file.parent.mkdir(parents=True)
    shutil.copyfile(DATASET / path, file)
    with closing(sqlite3.connect(root / "video_segment_metrics.sqlite")) as connection:
        connection.row_factory = sqlite3.Row
        row = dict(connection.execute(
            "SELECT * FROM video_segment_metrics WHERE delivery_id = ? ORDER BY segment_start_ms",
            (SEGMENTS.delivery_id,),
        ).fetchone())
        # Insert one visible segment and one otherwise identical revision published after the cutoff.
        row.update(delivery_id=PEER.delivery_id, reported_on=cutoff.isoformat(), segment_report_id="visible-peer")
        future = row | {"reported_on": (cutoff + timedelta(days=1)).isoformat(), "segment_report_id": "future-peer"}
        placeholders = ", ".join("?" for _ in row)
        connection.executemany(f"INSERT INTO video_segment_metrics ({', '.join(row)}) VALUES ({placeholders})",
                               (tuple(row.values()), tuple(future.values())))
        connection.commit()
    return root, peer_ad


def test_peer_served_segments_are_separate_and_future_rows_excluded(peer_video_release, tmp_path):
    release, peer_ad = peer_video_release
    with run_batch(_config(tmp_path, release=release)) as batch:
        state = CaseInvestigation(batch.bind("case_68"))
        reference = _step(state, PEER)
        segments = _step(state, PlayedSegmentsArgs(delivery_id=PEER.delivery_id),
                         prerequisite_event_ids=(reference.result.event_id,))
        kept, = segments.result.payload.segments
        assert kept.role == "peer" and kept.payload.segment_report_id == "visible-peer"
        inspected = _step(state, InspectAssetArgs(
            ad_id=peer_ad, delivery_id=PEER.delivery_id, cue="training story",
            interval_ms=segments.result.payload.intervals_ms[0],
        ), prerequisite_event_ids=(segments.result.event_id,))
        assert inspected.issue is None and inspected.result.payload.view == "served"
        assert inspected.result.payload.video.segments == (kept,)
        assert kept.source_key in inspected.result.source_keys
        assert state.freeze().evidence.segments == ()


def test_missing_peer_windows_are_an_empty_read_and_review_gap(peer_video_release, tmp_path):
    release, peer_ad = peer_video_release
    with closing(sqlite3.connect(release / "video_segment_metrics.sqlite")) as connection:
        connection.execute("DELETE FROM video_segment_metrics WHERE segment_report_id = 'visible-peer'")
        connection.commit()
    with run_batch(_config(tmp_path, release=release)) as batch:
        state = CaseInvestigation(batch.bind("case_68"))
        _step(state, PEER)
        record = _step(state, PlayedSegmentsArgs(delivery_id=PEER.delivery_id))
        assert record.result.disposition == "empty" and record.result.payload.intervals_ms == ()
        asset = _step(state, InspectAssetArgs(ad_id=peer_ad, delivery_id=PEER.delivery_id, cue="training story"))
        assert asset.result.disposition == "empty" and not asset.result.payload.video.frames
        assert [gap.code for gap in state.freeze().gaps] == ["empty", "empty"]


def test_overlapping_windows_keep_both_rows_and_an_explicit_conflict(peer_video_release, tmp_path):
    release, _ = peer_video_release
    with closing(sqlite3.connect(release / "video_segment_metrics.sqlite")) as connection:
        connection.execute(
            "UPDATE video_segment_metrics SET segment_report_id = 'overlap-peer', "
            "reported_on = date(reported_on, '-1 day'), segment_start_ms = segment_start_ms + 1 "
            "WHERE segment_report_id = 'future-peer'"
        )
        connection.commit()
    with run_batch(_config(tmp_path, release=release)) as batch:
        state = CaseInvestigation(batch.bind("case_68"))
        _step(state, PEER)
        record = _step(state, PlayedSegmentsArgs(delivery_id=PEER.delivery_id))
        assert record.result.disposition == "found" and record.result.payload.overlaps_ms
        assert {row.payload.segment_report_id for row in record.result.payload.segments} == {
            "visible-peer", "overlap-peer",
        }
        assert state.freeze().gaps[-1].code == "segment_discontinuity"


def test_catalog_traversal_is_denied_through_inspection(peer_video_release, tmp_path):
    release, peer_ad = peer_video_release
    with closing(sqlite3.connect(release / "ads.sqlite")) as connection:
        connection.execute("UPDATE ads SET media_path = ? WHERE ad_id = ?",
                           ("media/../campaign_briefs/nike.md", peer_ad))
        connection.commit()
    with run_batch(_config(tmp_path, release=release)) as batch:
        state = CaseInvestigation(batch.bind("case_68"))
        _step(state, PEER)
        outcome, = _optional(state, InspectAssetArgs(ad_id=peer_ad, delivery_id=PEER.delivery_id, cue="copy"))
        assert outcome.issue == "denied" and outcome.result.payload is None
        assert outcome.result.source_keys == ()
