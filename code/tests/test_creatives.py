"""M5 release and synthetic media inspection tests."""

from fractions import Fraction
from pathlib import Path
import os
import shutil
import sqlite3
import subprocess
import sys

from PIL import Image
import pytest

from campaign.authority import resolve
from campaign.comparisons import compare_treatments
from campaign.contracts import Ad, InspectAssetArgs, PlayedSegmentsArgs, ResolveReferenceArgs
from campaign.creative import CreativeAccessError, CreativeInspector, CreativeReadError, OCRCandidate, check_render
from campaign.evidence import EvidenceStore, Reader
from campaign.requests import build_request_index
from campaign.rules import compile_terms, creative_requirements


DATASET = Path(__file__).resolve().parents[2] / "dataset"


@pytest.fixture(scope="module")
def release():
    with EvidenceStore(DATASET) as store:
        yield store, {split: build_request_index(DATASET, split) for split in ("sample", "scored")}


def _read(release, name, split="scored", *, videos=()):
    store, indexes = release
    entry = indexes[split].by_case_id(name)
    reader = Reader(store, entry.request.key, request=entry.request)
    for identifier in videos:
        reader.played_segments(PlayedSegmentsArgs(delivery_id=identifier))
    raw = reader.collect(entry.request, entry.brief)
    return raw, resolve(raw, entry.clauses), entry.clauses


def _inspect(inspector, raw, delivery_id, cue="metadata", *, window=None, prospective=None, card=None):
    delivery, = (row.payload for row in raw.deliveries if row.payload.delivery_id == delivery_id)
    selector = InspectAssetArgs(ad_id=delivery.ad_id, delivery_id=delivery_id, cue=cue, interval_ms=window, card=card)
    return inspector.inspect_asset(selector, raw, prospective=prospective)


def _fraction(value):
    return Fraction(value.numerator, value.denominator)


def _render(term, facts):
    return check_render(facts, (term,))[0]


def _compile_checks(clauses, resolved, proofs):
    rules = compile_terms(clauses, resolved, proofs)
    return {row.constraint_id: row.status for row in rules.open_checks}


def _creative_ad(name):
    return Ad(
        ad_id="test-ad", campaign_id="campaign_1", ad_copy="Image copy.", cta="Learn More",
        media_path=name, ad_source="campaign", brand="Test",
    )


def test_release_catalog_resolves_every_ordered_reference():
    inspector = CreativeInspector(DATASET)
    with sqlite3.connect((DATASET / "ads.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        ads = tuple(Ad.model_validate(dict(row)) for row in db.execute("SELECT * FROM ads ORDER BY ad_id"))
    by_id = {ad.ad_id: inspector.resolve_catalog(ad) for ad in ads}
    references = tuple(item for values in by_id.values() for item in values)
    assert len(references) == 240 and len({item.relative_path for item in references}) == 88
    assert sum(not values for values in by_id.values()) == 8
    ad = next(ad for ad in ads if ad.ad_id == "ad_33")
    assert tuple(item.relative_path for item in by_id[ad.ad_id]) == tuple(ad.media_path.splitlines())
    assert tuple(item.card for item in by_id[ad.ad_id]) == tuple(range(1, len(by_id[ad.ad_id]) + 1))
    assert inspector.image_decodes == inspector.video_decodes == 0


@pytest.mark.parametrize("media_path", [
    "../media/a.jpg", "media/../ads.sqlite", "C:/outside/a.jpg", "media\\a.jpg",
    "/media/a.jpg", "media/foo.gif", "media//foo.jpg",
])
def test_catalog_path_and_format_escape_is_denied(tmp_path, media_path):
    (tmp_path / "media").mkdir()
    with pytest.raises(CreativeAccessError):
        CreativeInspector(tmp_path).resolve_catalog(_creative_ad(media_path))


def test_missing_or_corrupt_required_media_is_technical_failure(release, tmp_path):
    (tmp_path / "media").mkdir()
    inspector = CreativeInspector(tmp_path)
    with pytest.raises(CreativeReadError, match="could not read"):
        inspector.resolve_catalog(_creative_ad("media/missing.jpg"))

    raw, _, _ = _read(release, "case_638")
    expected = next(row.payload.media_path for row in raw.ads if row.payload.ad_id == "ad_71")
    path = tmp_path / expected
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a jpeg")
    with pytest.raises(CreativeReadError, match="could not be decoded"):
        _inspect(inspector, raw, "delivery_2468")

    video, _, _ = _read(release, "case_71", videos=("delivery_1978",))
    expected = next(row.payload.media_path for row in video.ads if row.payload.ad_id == "ad_200")
    path = tmp_path / expected
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a video")
    with pytest.raises(CreativeReadError, match="could not be decoded"):
        _inspect(inspector, video, "delivery_1978")


def test_text_only_unknown_and_cross_case_selectors(release):
    raw, _, _ = _read(release, "case_249")
    inspector = CreativeInspector(DATASET)
    text = _inspect(inspector, raw, "delivery_1534", "image cue")
    assert text.asset is None and text.image is None and text.video is None
    assert any(obs.cue == "text_only" and obs.status == "verified" for obs in text.observations)
    assert any(obs.cue == "cue_review" and obs.status == "unavailable" for obs in text.observations)
    assert text.ad_copy and text.cta == "Install Now"
    assert text.needs[0].allowed_asset is None
    assert inspector.file_reads == 0
    with pytest.raises(CreativeAccessError, match="not admitted"):
        inspector.inspect_asset(InspectAssetArgs(ad_id="ad_71", delivery_id="delivery_1534", cue="metadata"), raw)
    with pytest.raises(CreativeAccessError, match="does not exist"):
        _inspect(inspector, raw, "delivery_1534", card=1)


def test_authorized_peer_catalog_asset_remains_bound_to_reference(release):
    store, indexes = release
    entry = indexes["sample"].by_case_id("case_33")
    reader = Reader(store, entry.request.key, request=entry.request)
    before = reader.collect(entry.request, entry.brief)
    inspector = CreativeInspector(DATASET)
    selector = InspectAssetArgs(ad_id="ad_91", cue="copy")
    with pytest.raises(CreativeAccessError):
        inspector.inspect_asset(selector, before)
    matches = reader.resolve_reference(ResolveReferenceArgs(brand="Meesho", purpose="inspiration")).matches
    match = next(row for row in matches if row.ad.payload.ad_id == "ad_91")
    after = reader.collect(entry.request, entry.brief)
    inspected = inspector.inspect_asset(selector.model_copy(update={"delivery_id": match.delivery.payload.delivery_id}), after)
    assert inspected.ad_id == "ad_91" and inspected.key == entry.request.key
    assert inspected.ad_copy == match.ad.payload.ad_copy
    assert any(key.native_key == ("ad_91",) for item in inspected.observations for key in item.sources)


@pytest.mark.parametrize(("case_id", "delivery", "crop_height", "status"), [
    ("case_638", "delivery_2469", 456, "pass"),
    ("case_639", "delivery_2473", 600, "fail"),
])
def test_storefront_history_and_prospective_clearance_remain_distinct(release, case_id, delivery, crop_height, status):
    raw, resolved, clauses = _read(release, case_id)
    inspector = CreativeInspector(DATASET)
    term = next(item for item in creative_requirements(clauses, resolved) if item.pair.ad_id == "ad_188")
    unknown = _compile_checks(clauses, resolved, ())
    assert unknown[term.requirement_id] == "unknown"
    past = _inspect(inspector, raw, delivery, "other_store_address")
    approved = _inspect(inspector, raw, delivery, "other_store_address", prospective=term)
    assert past.image.crop_pixels == (0, 0, 480, 600)
    assert approved.image.crop_pixels == (0, 0, 480, crop_height)
    assert past.asset.content_digest == approved.asset.content_digest
    assert past.ad_copy == approved.ad_copy and past.cta == approved.cta
    assert past.view == "served" and approved.view == "proposed"
    address, = (item for item in past.observations if item.cue == "other_store_address")
    assert address.status == "verified" and address.present is True
    assert "SAMBHAJINAGAR" in address.finding and address.pixel_bounds[1] > 456
    proof = _render(term, approved)
    assert proof.status == status and _compile_checks(clauses, resolved, (proof,))[term.requirement_id] == status
    assert inspector.image_decodes == (2 if status == "pass" else 1)
    assert _render(term, past).status == "unknown"
    other = _inspect(inspector, raw, "delivery_2468" if case_id == "case_638" else "delivery_2472", "other_store_address")
    assert other.asset.content_digest == past.asset.content_digest and other.ad_copy != past.ad_copy
    assert other.delivery_id != past.delivery_id
    with pytest.raises(CreativeAccessError, match="different case or pair"):
        _render(term, other)


def test_storefront_approval_is_not_reused_across_cases(release):
    raw, resolved, clauses = _read(release, "case_638")
    inspector = CreativeInspector(DATASET)
    term = next(item for item in creative_requirements(clauses, resolved) if item.pair.ad_id == "ad_188")
    evidence = _inspect(inspector, raw, "delivery_2469", "other store address", prospective=term)
    proof = _render(term, evidence)
    _, locked, locked_clauses = _read(release, "case_639")
    current = next(item for item in creative_requirements(locked_clauses, locked) if item.pair.ad_id == term.pair.ad_id)
    assert current.mode == "full"
    assert _compile_checks(locked_clauses, locked, (proof,))[current.requirement_id] == "unknown"


@pytest.mark.parametrize(("case_id", "expected", "differences"), [
    ("case_640", "language_only", ("copy_language",)),
    ("case_641", "package", ("copy_language", "cta")),
])
def test_translation_and_cta_are_observed_separately(release, case_id, expected, differences):
    raw, resolved, _ = _read(release, case_id)
    inspector = CreativeInspector(DATASET)
    inspections = tuple(_inspect(inspector, raw, item.payload.delivery_id) for item in raw.assignments)
    comparison = compare_treatments(resolved, raw.assignments[0].payload.comparison_id, inspections)
    assert comparison.status == expected and comparison.observed_differences == differences
    assert comparison.copy_scripts == ("latin", "telugu")
    assert comparison.audience_languages == ("te-IN", "te-IN")
    assert comparison.ctas == ("Shop Now", "Shop Now" if expected == "language_only" else "Learn More")
    assert inspector.image_decodes == 1 and inspections[0].asset.content_digest == inspections[1].asset.content_digest


def test_chagee_cup_count_and_flavour_vary_together(release):
    raw, resolved, _ = _read(release, "case_32", "sample")
    inspector = CreativeInspector(DATASET)
    observations = tuple(_inspect(inspector, raw, item.payload.delivery_id, "cup composition") for item in raw.assignments)
    result = compare_treatments(resolved, raw.assignments[0].payload.comparison_id, observations)
    assert result.status == "package"
    assert {"media", "cup_composition", "featured_flavor"} <= set(result.observed_differences)
    assert result.ctas == (None, None)
    assert any(row.source == "visual_review" for row in result.sources)


def test_jbl_shared_master_keeps_two_original_windows_and_separate_cache_keys(release):
    raw, resolved, clauses = _read(release, "case_71", videos=("delivery_1978", "delivery_1979"))
    inspector = CreativeInspector(DATASET)
    terms = {item.pair.ad_id: item for item in creative_requirements(clauses, resolved)}
    first = _inspect(inspector, raw, "delivery_1978", "training_story")
    second = _inspect(inspector, raw, "delivery_1979", "training_story")
    assert first.asset.content_digest == second.asset.content_digest
    assert first.video.reported_intervals_ms[0][0] == 400 and first.video.reported_intervals_ms[-1][-1] == 4400
    assert second.video.reported_intervals_ms[0][0] == 31700 and second.video.reported_intervals_ms[-1][-1] == 35800
    early, = [item for item in first.observations if item.cue == "training_story"]
    late, = [item for item in second.observations if item.cue == "fit_profile"]
    assert _fraction(early.presentation_time) == Fraction(3, 5)
    assert _fraction(late.presentation_time) == Fraction(1013, 30)
    assert all(item.cue != "training_story" for item in second.observations)
    assert second.needs[0].cue == "training_story"
    paths = (_render(terms["ad_200"], first), _render(terms["ad_201"], second))
    assert [item.status for item in paths] == ["pass", "unknown"]
    assert _compile_checks(clauses, resolved, paths)[terms["ad_200"].requirement_id] == "pass"
    assert compare_treatments(resolved, "ab-test_71", (first, second)).status == "playback_only"
    assert inspector.video_decodes == 2 and inspector.file_reads == 1
    assert _inspect(inspector, raw, "delivery_1978", "training_story") == first
    assert inspector.video_decodes == 2
    with pytest.raises(CreativeAccessError, match="outside"):
        _inspect(inspector, raw, "delivery_1978", window=(31700, 32500))
    middle = _inspect(inspector, raw, "delivery_1978", window=(1600, 1700))
    assert middle.video.inspected_intervals_ms == ((1600, 1700),)
    assert middle.video.decoded_frame_count > 0 and inspector.video_decodes == 3


def test_starbucks_preserves_container_tail_and_cta_confounds(release):
    raw, resolved, clauses = _read(release, "case_249", videos=("delivery_1531", "delivery_1532"))
    inspector = CreativeInspector(DATASET)
    terms = {item.pair.ad_id: item for item in creative_requirements(clauses, resolved)}
    short = _inspect(inspector, raw, "delivery_1531", "order_ahead")
    full = _inspect(inspector, raw, "delivery_1532", "order_ahead")
    assert short.video.reported_intervals_ms[-1][1] == 3900
    assert full.video.reported_intervals_ms[-1][1] == 10005
    assert _fraction(full.video.metadata.stream_end_seconds) == 10
    assert _fraction(full.video.metadata.container_duration_seconds) == Fraction(2001, 200)
    assert full.video.stream_end_gap and not short.video.stream_end_gap
    assert all(_fraction(frame.time_seconds) < 10 for frame in full.video.frames)
    assert any(item.cue == "pickup_selector" for item in full.observations)
    assert not any(item.cue == "pickup_selector" for item in short.observations)
    assert _render(terms["ad_192"], short).status == "pass"
    assert _render(terms["ad_193"], full).status == "fail"
    treatment = compare_treatments(resolved, "ab-test_249", (short, full))
    assert treatment.status == "package" and set(treatment.observed_differences) == {"cta", "playback_window"}
    with pytest.raises(ValueError, match="historical comparison"):
        compare_treatments(resolved, "ab-test_249", (short.model_copy(update={"view": "proposed"}), full))
    altered = tuple(
        row.model_copy(update={"payload": row.payload.model_copy(update={"segment_end_ms": 10006})})
        if row.payload.delivery_id == "delivery_1532" and row.payload.segment_end_ms == 10005 else row for row in raw.segments
    )
    with pytest.raises(CreativeReadError, match="container extent"):
        _inspect(inspector, raw.model_copy(update={"segments": altered}), "delivery_1532")


def test_sound_off_rule_uses_visible_text_and_does_not_infer_audio_content(release):
    raw, resolved, clauses = _read(release, "case_237", videos=("delivery_2100", "delivery_2101"))
    inspector = CreativeInspector(DATASET)
    terms = {item.pair.ad_id: item for item in creative_requirements(clauses, resolved)}
    booth = _inspect(inspector, raw, "delivery_2100", "dialogue")
    graphic = _inspect(inspector, raw, "delivery_2101", "gift_and_search")
    assert booth.video.metadata.audio_streams and graphic.video.metadata.audio_streams
    assert any(item.cue == "audio_content" and item.status == "unavailable" for item in booth.observations)
    assert _render(terms["ad_21"], booth).status == "fail"
    gift, = [item for item in graphic.observations if item.cue == "gift_and_search"]
    assert _fraction(gift.presentation_time) == Fraction(18, 25)
    assert gift.status == "verified" and "Search Cadbury Secret Santa" in gift.finding
    assert _render(terms["ad_23"], graphic).status == "pass"


def test_image_exif_crop_geometry_and_optional_ocr_candidate(release, tmp_path):
    raw, _, _ = _read(release, "case_638")
    folder = tmp_path / "media"
    folder.mkdir()
    original = Image.new("RGB", (12, 20), "white")
    exif = original.getexif()
    exif[274] = 6
    image = folder / "one.jpg"
    original.save(image, exif=exif)
    shutil.copyfile(image, folder / "alias.jpg")
    ads = tuple(row.model_copy(update={"payload": row.payload.model_copy(update={
        "media_path": "media/one.jpg" if row.payload.ad_id == "ad_71" else "media/alias.jpg",
    })}) for row in raw.ads)
    fixture = raw.model_copy(update={"ads": ads})

    class FakeLocalOCR:
        version = "fixture-1"

        def read(self, pixels):
            assert pixels.size == (20, 12)
            return (OCRCandidate(text="Unverified lettering", box_pixels=(1, 2, 9, 7)),)

    inspector = CreativeInspector(tmp_path, ocr=FakeLocalOCR())
    a = _inspect(inspector, fixture, "delivery_2468", "address")
    b = _inspect(inspector, fixture, "delivery_2469", "address")
    assert a.image.exif_orientation == 6 and a.image.crop_pixels == (0, 0, 20, 12)
    assert inspector.image_decodes == 1 and inspector.ocr_reads == 1 and inspector.file_reads == 2
    assert a.asset.relative_path != b.asset.relative_path and a.asset.content_digest == b.asset.content_digest
    assert a.ad_id != b.ad_id and a.delivery_id != b.delivery_id
    candidate, = (item for item in b.observations if item.modality == "ocr")
    assert candidate.status == "ambiguous" and candidate.present is None
    assert candidate.pixel_bounds == (1, 2, 9, 7)
    assert b.needs[0].allowed_crop_pixels == (0, 0, 20, 12)


def test_media_imports_offline_without_database_or_provider():
    code = DATASET.parent / "code"
    program = """
import sys

def block(event, args):
    if event.startswith("socket.") or event == "sqlite3.connect":
        raise AssertionError("IO during import")

class NoProvider:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.partition(".")[0] in {"openai", "anthropic", "httpx", "requests"}:
            raise AssertionError("provider imported")

sys.addaudithook(block)
sys.meta_path.insert(0, NoProvider())
sys.path.insert(0, sys.argv[1])
import campaign.creative, campaign.comparisons, campaign.rules
import evaluation.replay
"""
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    result = subprocess.run(
        [sys.executable, "-IB", "-c", program, str(code)], capture_output=True,
        text=True, env=env, timeout=15, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_video_without_played_segments_stays_asset_metadata_only(release):
    raw, _, _ = _read(release, "case_71")
    inspector = CreativeInspector(DATASET)
    geometry = _inspect(inspector, raw, "delivery_1978", "training_story")
    assert geometry.video.metadata.audio_streams and not geometry.video.frames
    assert geometry.video.reported_intervals_ms == ()
    assert geometry.needs and any(obs.status == "unavailable" for obs in geometry.observations if obs.cue == "cue_review")
    with pytest.raises(CreativeAccessError, match="outside"):
        _inspect(inspector, raw, "delivery_1978", window=(500, 800))


def test_gapped_playback_does_not_admit_frames_from_a_missing_interval(release):
    raw, _, _ = _read(release, "case_71", videos=("delivery_1978",))
    revision = tuple(row for row in raw.segments if row.payload.segment_start_ms != 1679)
    fixture = raw.model_copy(update={"segments": revision})
    inspector = CreativeInspector(DATASET)
    video = _inspect(inspector, fixture, "delivery_1978")
    assert video.video.reported_intervals_ms == ((400, 1679), (3239, 4400))
    assert all(_fraction(frame.time_seconds) < Fraction(1679, 1000)
               or _fraction(frame.time_seconds) >= Fraction(3239, 1000) - Fraction(1, 30)
               for frame in video.video.frames)
    with pytest.raises(CreativeAccessError, match="outside"):
        _inspect(inspector, fixture, "delivery_1978", window=(1600, 3300))


def test_opening_caption_audit_keeps_refill_excluded_and_historical_image_full(release):
    raw, resolved, clauses = _read(release, "case_52")
    inspector = CreativeInspector(DATASET)
    assigned = tuple(_inspect(inspector, raw, delivery, "other_store_address")
                     for delivery in ("delivery_621", "delivery_622"))
    comparison = compare_treatments(resolved, "ab-test_52", assigned)
    assert comparison.status == "copy_only" and comparison.excluded_delivery_ids == ("delivery_623",)
    term = next(item for item in creative_requirements(clauses, resolved) if item.pair.ad_id == "ad_167")
    prospect = _inspect(inspector, raw, "delivery_622", "other_store_address", prospective=term)
    assert prospect.image.crop_pixels != assigned[1].image.crop_pixels
    assert _render(term, prospect).status == "pass"


def test_inventory_checks_all_reported_stream_container_tail_discrepancies():
    import av
    from contextlib import closing

    with closing(sqlite3.connect(":memory:", uri=True)) as db:
        for table in ("video_segment_metrics", "delivery_report", "ads"):
            db.execute(f"ATTACH DATABASE ? AS {table}", ((DATASET / f"{table}.sqlite").as_uri() + "?mode=ro",))
        rows = db.execute("""
            SELECT d.delivery_id, a.media_path, MAX(m.segment_end_ms)
            FROM video_segment_metrics m JOIN delivery_report d USING(delivery_id)
            JOIN ads a USING(ad_id) GROUP BY d.delivery_id, a.media_path
        """).fetchall()
    endpoints = {}
    for _, relative, _ in rows:
        if relative in endpoints:
            continue
        with av.open(str(DATASET / relative), mode="r") as media:
            stream, = media.streams.video
            start = (stream.start_time or 0) * stream.time_base
            origin = Fraction(media.start_time, av.time_base) if media.start_time is not None else start
            endpoints[relative] = (
                start + stream.duration * stream.time_base - origin,
                Fraction(media.duration, av.time_base),
            )
    tails = [(relative, Fraction(bound, 1000), endpoints[relative])
             for _, relative, bound in rows if Fraction(bound, 1000) > endpoints[relative][0]]
    assert len(rows) == 270 and len(tails) == 10
    assert all(end == container for _, end, (_, container) in tails)
