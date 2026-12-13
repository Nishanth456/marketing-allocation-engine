"""Local inspection of case-admitted catalog material and played media."""

from collections import OrderedDict
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Callable, Protocol
import unicodedata

import av
from PIL import Image, ImageOps, __version__ as pillow_version
from pydantic import TypeAdapter, ValidationError, model_validator

from .contracts import (
    Ad, AssetInspection, AssetReference, ConstraintResult, Contract, Digest,
    EvidenceBundle, ExactRatio, ID, ImageInspection, InspectAssetArgs, InterpretationNeed,
    Observation, Pair, PixelBox, RenderRequirement, SegmentResult, SourceKey, Span, Text, VideoFrameEvidence,
    VideoInspection, VideoMetadata,
)


class CreativeAccessError(ValueError):
    """The selector exceeds the authorized asset, playback or render."""


class CreativeReadError(ValueError):
    """Required source bytes or decoder evidence could not be read."""


def _no_deadline() -> None:
    pass


class OCRCandidate(Contract):
    text: Text
    box_pixels: PixelBox


class LocalOCR(Protocol):
    @property
    def version(self) -> str: ...

    def read(self, image: Image.Image) -> tuple[OCRCandidate, ...]: ...


class _VisualReview(Contract):
    review_id: ID
    asset_digest: Digest
    cue: ID
    finding: Text
    present: bool
    crop_pixels: PixelBox | None = None
    pixel_bounds: PixelBox | None = None
    time_seconds: str | None = None

    @model_validator(mode="after")
    def validate_scope(self):
        if (self.crop_pixels is None) == (self.time_seconds is None):
            raise ValueError("review requires exactly an oriented crop or an exact frame time")
        if self.time_seconds is not None and (Fraction(self.time_seconds) < 0 or not self.present):
            raise ValueError("frame review must record a visible cue at a nonnegative time")
        if self.pixel_bounds is not None and (
            self.crop_pixels is None or not _contains(self.crop_pixels, self.pixel_bounds)
        ):
            raise ValueError("review box lies outside its reviewed crop")
        return self


def _contains(outer, inner) -> bool:
    x, y, right, bottom = outer
    left, top, inner_right, inner_bottom = inner
    return x <= left < inner_right <= right and y <= top < inner_bottom <= bottom


def _ratio(value) -> ExactRatio:
    exact = Fraction(value)
    return ExactRatio(numerator=exact.numerator, denominator=exact.denominator)


def _fraction(value: ExactRatio) -> Fraction:
    return Fraction(value.numerator, value.denominator)


def _digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def _pixel_digest(image: Image.Image) -> str:
    return _digest(f"{image.mode}:{image.width}:{image.height}:".encode("ascii") + image.tobytes())


def _media_kind(path: PurePosixPath) -> str:
    suffix = path.suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png"}:
        return "image"
    if suffix == ".mp4":
        return "video"
    raise CreativeAccessError("unsupported catalog media format")


def _catalog_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if (
        path.is_absolute() or PureWindowsPath(name).anchor or "\\" in name
        or ".." in path.parts or path.as_posix() != name or len(path.parts) < 2
        or path.parts[0] != "media" or any(not ch.isprintable() for ch in name)
    ):
        raise CreativeAccessError("catalog path must stay within the release media directory")
    return path


def _copy_script(copy: str | None) -> str:
    if not copy:
        return "unknown"
    scripts = set()
    for char in copy:
        if not char.isalpha():
            continue
        named = unicodedata.name(char, "")
        for label in ("LATIN", "TELUGU", "DEVANAGARI"):
            if named.startswith(label):
                scripts.add(label.lower())
                break
        else:
            scripts.add("other")
    if len(scripts) > 1:
        return "mixed"
    return next(iter(scripts)) if scripts and "other" not in scripts else "unknown"


def merged_intervals(intervals):
    """Merge touching intervals without changing any recorded outer boundary."""
    merged = []
    for start, end in sorted(set(intervals)):
        if start >= end:
            raise CreativeAccessError("invalid played interval")
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            left, right = merged[-1]
            merged[-1] = (left, max(right, end))
    return tuple(merged)


@dataclass(frozen=True)
class _Bound:
    ad: object
    delivery: object | None
    scope: object | None
    segments: tuple


@dataclass(frozen=True)
class _VideoDecode:
    metadata: VideoMetadata
    frames: tuple[VideoFrameEvidence, ...]
    # Retained only when an explicitly configured local OCR engine needs the pixels.
    frame_images: tuple[tuple[Fraction, bytes], ...]
    decoded_count: int
    stream_end_gap: bool


class CreativeInspector:
    """Inspect approved selectors and cache only intrinsic content geometry."""

    def __init__(self, dataset: Path, *, reviews_path: Path | None = None,
                 ocr: LocalOCR | None = None, cache_entries: int = 32):
        if cache_entries < 1:
            raise ValueError("cache must hold at least one entry")
        self._root = Path(dataset).resolve()
        self._media = self._root / "media"
        if not self._media.is_dir() or self._media.resolve() != self._media:
            raise CreativeAccessError("missing or redirected release media directory")
        self._ocr = ocr
        self._cache_entries = cache_entries
        self._files = OrderedDict()
        self._images = OrderedDict()
        self._videos = OrderedDict()
        self._ocr_cache = OrderedDict()
        self.image_decodes = 0
        self.video_decodes = 0
        self.file_reads = 0
        self.ocr_reads = 0
        source = reviews_path if reviews_path is not None else Path(__file__).with_name("creative_annotations.json")
        try:
            reviews = TypeAdapter(tuple[_VisualReview, ...]).validate_json(source.read_bytes())
        except (OSError, ValidationError) as exc:
            raise CreativeReadError("could not validate the local visual review inventory") from exc
        if len({review.review_id for review in reviews}) != len(reviews):
            raise CreativeReadError("duplicate content review identifier")
        self._reviews = {}
        for review in reviews:
            self._reviews.setdefault(review.asset_digest, []).append(review)

    def _cached(self, cache, key, load):
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
        value = load()
        cache[key] = value
        if len(cache) > self._cache_entries:
            cache.popitem(last=False)
        return value

    def _read_ref(self, name: str, card: int):
        path = _catalog_path(name)
        kind = _media_kind(path)
        file = (self._root / Path(*path.parts)).resolve()
        if not file.is_relative_to(self._media):
            raise CreativeAccessError("catalog path resolves outside release media")
        try:
            stat = file.stat()
            if not file.is_file() or stat.st_size == 0:
                raise CreativeReadError(f"catalog asset is empty or is not a regular file: {name}")

            def load():
                data = file.read_bytes()
                if len(data) != stat.st_size:
                    raise CreativeReadError(f"catalog asset changed while being read: {name}")
                self.file_reads += 1
                return _digest(data), data

            key = (file, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            digest, data = self._cached(self._files, key, load)
        except OSError as exc:
            raise CreativeReadError(f"could not read required catalog asset: {name}") from exc
        return AssetReference(relative_path=name, content_digest=digest, card=card,
                              media_kind=kind, size_bytes=len(data)), data

    def _catalog(self, ad: Ad, *, card: int | None = None, check_deadline=_no_deadline):
        names = tuple(line.strip() for line in ad.media_path.splitlines() if line.strip())
        if card is not None and card > len(names):
            raise CreativeAccessError("requested gallery card does not exist")
        results = []
        for index, name in enumerate(names, start=1):
            check_deadline()
            results.append(self._read_ref(name, index))
        return tuple(results)

    def resolve_catalog(self, ad: Ad) -> tuple[AssetReference, ...]:
        """Inventory an already admitted catalog record in its original card order."""
        return tuple(asset for asset, _ in self._catalog(ad))

    @staticmethod
    def _bind(selector: InspectAssetArgs, raw: EvidenceBundle,
              peer_segments: SegmentResult | None = None) -> _Bound:
        ads = {row.payload.ad_id: row for row in raw.ads}
        deliveries = {row.payload.delivery_id: row for row in raw.deliveries}
        scopes = {row.payload.scope_id: row for row in raw.scopes}
        for ref in raw.references:
            ads[ref.ad.payload.ad_id] = ref.ad
            deliveries[ref.delivery.payload.delivery_id] = ref.delivery
            scopes[ref.scope.payload.scope_id] = ref.scope
        ad = ads.get(selector.ad_id)
        delivery = deliveries.get(selector.delivery_id) if selector.delivery_id is not None else None
        if ad is None or ad.owner != raw.key:
            raise CreativeAccessError("catalog ad was not admitted for this case")
        if selector.delivery_id is not None and (
            delivery is None or delivery.payload.ad_id != selector.ad_id or delivery.owner != raw.key
        ):
            raise CreativeAccessError("delivery is not admitted for the selected ad")
        if peer_segments is not None and (
            delivery is None or delivery.role != "peer" or peer_segments.delivery_id != selector.delivery_id
            or any(
                row.owner != raw.key or row.role != "peer"
                or row.payload.delivery_id != selector.delivery_id or row.payload.reported_on > raw.key.as_of
                or row.source_key.source != "video_segment_metrics"
                or row.source_key.native_key != (row.payload.segment_report_id,)
                or row.source_key.reported_on != row.payload.reported_on
                for row in peer_segments.segments
            )
        ):
            raise CreativeAccessError("peer segment evidence must match the admitted delivery and cutoff")
        if delivery is None:
            return _Bound(ad, None, None, ())
        scope = scopes[delivery.payload.scope_id]
        segments = (peer_segments.segments if peer_segments is not None
                    else tuple(row for row in raw.segments if row.payload.delivery_id == selector.delivery_id))
        return _Bound(ad, delivery, scope, segments)

    def inspect_asset(self, selector: InspectAssetArgs, raw: EvidenceBundle, *,
                      prospective: RenderRequirement | None = None,
                      peer_segments: SegmentResult | None = None,
                      check_deadline: Callable[[], None] = _no_deadline) -> AssetInspection:
        check_deadline()
        bound = self._bind(selector, raw, peer_segments)
        ad = bound.ad.payload
        pair = Pair(scope_id=bound.scope.payload.scope_id, ad_id=ad.ad_id) if bound.scope is not None else None
        if prospective is not None and (
            prospective.key != raw.key or prospective.pair != pair or prospective.mode not in {"crop", "full"}
        ):
            raise CreativeAccessError("a prospective crop or full render needs its exact case, pair and requirement")

        catalog = self._catalog(ad, card=selector.card, check_deadline=check_deadline)
        card = selector.card or 1
        asset, data = catalog[card - 1] if catalog else (None, None)
        sources = _source_keys(bound.ad.source_key, *(row.source_key for row in (bound.delivery, bound.scope) if row))
        observations = self._text(bound, sources)
        needs = []
        still = clip = None
        if asset is None:
            if selector.interval_ms is not None or prospective is not None:
                raise CreativeAccessError("text-only creative has no crop or playback")
            observations.append(Observation(
                status="verified", modality="metadata", cue="text_only", present=True,
                finding="Catalog contains no associated media asset.", sources=sources,
            ))
            if selector.cue.casefold() not in {"copy", "cta", "text", "asset type", "text-only"}:
                self._add_need(observations, needs, selector.cue, asset, sources, (), None,
                               "There is no media asset for a visual cue.", unavailable=True)
        elif asset.media_kind == "image":
            if selector.interval_ms is not None:
                raise CreativeAccessError("still image has no playback interval")
            percent = prospective.top_percent if prospective is not None and prospective.mode == "crop" else 100
            check_deadline()
            still, pixels = self._image(asset, data, percent)
            observations.extend(self._review_image(asset, still, sources))
            observations.extend(self._read_ocr(asset, pixels, still.crop_pixels, selector.cue, sources))
        else:
            if prospective is not None:
                raise CreativeAccessError("signed image crop or full-image requirement cannot be applied to video")
            clip, video_observations = self._video(bound, asset, data, selector, sources, check_deadline)
            observations.extend(video_observations)
        if asset is not None and selector.cue.casefold() not in {"copy", "cta", "text", "metadata", "asset type", "geometry"}:
            slug = selector.cue.casefold().replace(" ", "_")
            if not any(obs.cue == slug and obs.status == "verified" for obs in observations):
                self._add_need(
                    observations, needs, selector.cue, asset, sources,
                    clip.inspected_intervals_ms if clip else (), still.crop_pixels if still else None,
                    "No local review establishes this cue in the selected render or playback window."
                    if still or clip and clip.frames else "The served pixels are unavailable for this cue.",
                    unavailable=bool(clip and not clip.frames),
                )
        check_deadline()
        return AssetInspection(
            key=raw.key, ad_id=ad.ad_id, delivery_id=selector.delivery_id, scope_id=pair.scope_id if pair else None,
            view="proposed" if prospective else "served" if bound.delivery is not None else "asset",
            selector=selector, asset=asset, cards=tuple(ref for ref, _ in catalog), ad_copy=ad.ad_copy, cta=ad.cta,
            audience_language=bound.scope.payload.language if bound.scope else None, copy_script=_copy_script(ad.ad_copy),
            image=still, video=clip, observations=tuple(observations), needs=tuple(needs),
        )

    @staticmethod
    def _text(bound, sources):
        values = []
        for label, value in (("copy", bound.ad.payload.ad_copy), ("cta", bound.ad.payload.cta)):
            values.append(Observation(
                status="verified" if value and value.strip() else "unavailable", modality="text", cue=label,
                finding=value if value and value.strip() else "Catalog field is missing or blank.",
                sources=sources, span=Span(start=0, end=len(value), text=value) if value and value.strip() else None,
                uncertainty=None if value and value.strip() else "No literal field was supplied.",
            ))
        return values

    @staticmethod
    def _add_need(observations, needs, cue, asset, sources, intervals, crop, explanation, *, unavailable):
        observations.append(Observation(
            status="unavailable" if unavailable else "ambiguous", modality=asset.media_kind if asset else "metadata",
            cue="cue_review", finding=f"Review needed for {cue}.", sources=sources,
            asset_digest=asset.content_digest if asset else None, card=asset.card if asset else None,
            crop_pixels=crop, uncertainty=explanation,
        ))
        needs.append(InterpretationNeed(
            cue=cue, reason=explanation, allowed_asset=asset.content_digest if asset else None,
            allowed_intervals_ms=intervals, allowed_crop_pixels=crop,
        ))

    def _image(self, asset, data, percent):
        def decode():
            self.image_decodes += 1
            try:
                with Image.open(BytesIO(data)) as photo:
                    if photo.format not in {"JPEG", "PNG"}:
                        raise CreativeReadError("catalog image decoded to an unsupported format")
                    orientation = photo.getexif().get(274, 1)
                    oriented = ImageOps.exif_transpose(photo).convert("RGB")
                    width, height = oriented.size
                    crop = (0, 0, width, height * percent // 100)
                    rendered = oriented.crop(crop)
                    result = ImageInspection(
                        width=width, height=height, exif_orientation=orientation,
                        crop_pixels=crop, rendered_digest=_pixel_digest(rendered),
                        decoder=f"Pillow {pillow_version}",
                    )
            except (ValueError, OSError, Image.DecompressionBombError) as exc:
                if isinstance(exc, CreativeReadError):
                    raise
                raise CreativeReadError(f"required image could not be decoded: {asset.relative_path}") from exc
            return result, rendered

        key = (asset.content_digest, pillow_version, asset.card, percent, "exif-transpose")
        return self._cached(self._images, key, decode)

    @staticmethod
    def _review_source(review):
        return SourceKey(source="visual_review", native_key=(review.asset_digest, review.review_id))

    def _review_image(self, asset, inspection, sources):
        return tuple(Observation(
            status="verified", modality="image", cue=review.cue, finding=review.finding,
            sources=_source_keys(*sources, self._review_source(review)), asset_digest=asset.content_digest,
            card=asset.card, crop_pixels=inspection.crop_pixels, pixel_bounds=review.pixel_bounds,
            present=review.present, recorded_by=review.review_id,
        ) for review in self._reviews.get(asset.content_digest, ()) if review.crop_pixels == inspection.crop_pixels)

    def _read_ocr(self, asset, pixels, crop, cue, sources, *, time=None, interval=None):
        if self._ocr is None:
            return ()
        key = (asset.content_digest, asset.card, _pixel_digest(pixels), crop, time, interval, cue, self._ocr.version)

        def read():
            self.ocr_reads += 1
            try:
                candidates = tuple(self._ocr.read(pixels.copy()))
                if any(not isinstance(candidate, OCRCandidate) or not _contains(
                    (0, 0, pixels.width, pixels.height), candidate.box_pixels,
                ) for candidate in candidates):
                    raise ValueError("OCR returned invalid crop-local coordinates")
                return True, candidates
            except (OSError, ValueError):
                return False, ()

        ok, candidates = self._cached(self._ocr_cache, key, read)
        detail = dict(
            sources=sources, asset_digest=asset.content_digest, card=asset.card, crop_pixels=crop, interval_ms=interval,
            presentation_time=_ratio(time) if time is not None else None,
        )
        if not ok or not candidates:
            return (Observation(
                **detail, status="unavailable", modality="ocr", cue="ocr_text",
                finding="Local OCR did not supply a readable candidate.",
                uncertainty="No absence or approval is inferred from the OCR result.",
            ),)
        position = (crop[0], crop[1]) if crop is not None else (0, 0)
        return tuple(Observation(
            **detail, status="ambiguous", modality="ocr", cue="ocr_text", finding=item.text,
            pixel_bounds=tuple(value + position[index % 2] for index, value in enumerate(item.box_pixels)),
            uncertainty="OCR candidate requires a visual check before use as clearance evidence.",
        ) for item in candidates)

    def _video(self, bound, asset, data, selector, sources, check_deadline):
        reported = tuple(sorted({(row.payload.segment_start_ms, row.payload.segment_end_ms) for row in bound.segments}))
        if selector.interval_ms is not None:
            start, end = selector.interval_ms
            if bound.delivery is not None and not any(
                low <= start < end <= high for low, high in merged_intervals(reported)
            ):
                raise CreativeAccessError("requested window is outside the admitted played portion")
            intervals = (selector.interval_ms,)
        else:
            intervals = reported
        reviews = [review for review in self._reviews.get(asset.content_digest, ()) if review.time_seconds is not None]
        targets = tuple(sorted({Fraction(review.time_seconds) for review in reviews}))
        cache_key = (asset.content_digest, asset.card, _av_version(), intervals, targets, self._ocr is not None)
        decode = self._cached(
            self._videos, cache_key,
            lambda: self._decode_video(asset, data, intervals, targets, check_deadline),
        )
        clip = VideoInspection(
            metadata=decode.metadata, reported_intervals_ms=reported, inspected_intervals_ms=intervals,
            segments=bound.segments, frames=decode.frames, decoded_frame_count=decode.decoded_count,
            stream_end_gap=decode.stream_end_gap,
        )
        observations = []
        points = {_fraction(frame.time_seconds): frame for frame in clip.frames}
        for review in reviews:
            t = Fraction(review.time_seconds)
            window = _window_for(t, intervals)
            if t not in points or window is None:
                continue
            subset = _window_sources(bound.segments, window, t)
            observations.append(Observation(
                status="verified", modality="video", cue=review.cue, finding=review.finding,
                sources=_source_keys(*sources, *subset, self._review_source(review)),
                asset_digest=asset.content_digest, card=asset.card, interval_ms=window,
                presentation_time=_ratio(t), present=review.present, recorded_by=review.review_id,
            ))
        for time, png in decode.frame_images:
            window = _window_for(time, intervals)
            if window is None:
                continue
            with Image.open(BytesIO(png)) as frame:
                observations.extend(self._read_ocr(
                    asset, frame, None, selector.cue,
                    _source_keys(*sources, *_window_sources(bound.segments, window, time)),
                    time=time, interval=window,
                ))
        if decode.stream_end_gap:
            observations.append(Observation(
                status="verified", modality="metadata", cue="stream_end_gap",
                finding="The reported window continues beyond the video stream end. The original bounds are preserved.",
                sources=_source_keys(*sources, *(row.source_key for row in bound.segments)),
                asset_digest=asset.content_digest, card=asset.card,
            ))
        if decode.metadata.audio_streams and selector.cue.casefold() in {"audio", "dialogue", "speech"}:
            observations.append(Observation(
                status="unavailable", modality="metadata", cue="audio_content",
                finding="An audio stream exists. Its content has not been established.",
                sources=sources, asset_digest=asset.content_digest, card=asset.card,
                uncertainty="Stream metadata and video frames do not establish audible wording.",
            ))
        return clip, observations

    def _decode_video(self, asset, data, intervals, targets, check_deadline):
        self.video_decodes += 1
        try:
            check_deadline()
            with av.open(BytesIO(data), mode="r") as container:
                if len(container.streams.video) != 1:
                    raise CreativeReadError("catalog video does not have one identifiable video stream")
                stream = container.streams.video[0]
                if stream.time_base is None or stream.time_base <= 0:
                    raise CreativeReadError("video stream lacks an exact time base")
                tick = Fraction(stream.time_base)
                origin = (Fraction(container.start_time, av.time_base) if container.start_time is not None
                          else (stream.start_time or 0) * tick)
                start = stream.start_time * tick - origin if stream.start_time is not None else Fraction(0)
                stream_end = start + stream.duration * tick if stream.duration is not None else None
                container_end = Fraction(container.duration, av.time_base) if container.duration is not None else None
                metadata = VideoMetadata(
                    codec=stream.codec_context.name, width=stream.codec_context.width, height=stream.codec_context.height,
                    time_base_seconds=_ratio(tick), timeline_origin_seconds=_ratio(origin),
                    stream_start_seconds=_ratio(start), stream_end_seconds=_ratio(stream_end) if stream_end is not None else None,
                    container_duration_seconds=_ratio(container_end) if container_end is not None else None,
                    audio_streams=len(container.streams.audio), decoder=_av_version(),
                )
                if not intervals:
                    return _VideoDecode(metadata, (), (), 0, False)
                bound = max(end for _, end in intervals)
                file_end = container_end if container_end is not None else stream_end
                if file_end is not None and Fraction(bound, 1000) > file_end:
                    raise CreativeReadError("recorded or requested video window extends beyond the container extent")
                lower = Fraction(min(begin for begin, _ in intervals), 1000)
                clipping = tuple((Fraction(lo, 1000), Fraction(hi, 1000)) for lo, hi in intervals)
                if lower > max(start, 0) and (stream_end is None or lower < stream_end):
                    offset = (lower + origin) // tick
                    container.seek(offset, backward=True, any_frame=False, stream=stream)
                picks, count = _sample_frames(
                    container, stream, origin, clipping, targets, stream_end, check_deadline,
                )
                if not picks and (stream_end is None or lower < stream_end):
                    raise CreativeReadError("no decodable frame for the admitted video window")
                samples, pixels = [], []
                for time, (frame, display_end) in sorted(picks.items()):
                    check_deadline()
                    picture = frame.to_image().convert("RGB")
                    samples.append(VideoFrameEvidence(
                        pts=frame.pts, time_seconds=_ratio(time), pixel_digest=_pixel_digest(picture),
                        display_end_seconds=_ratio(display_end) if display_end is not None else None,
                    ))
                    if self._ocr is not None:
                        output = BytesIO()
                        picture.save(output, format="PNG")
                        pixels.append((time, output.getvalue()))
                return _VideoDecode(metadata, tuple(samples), tuple(pixels), count,
                                    stream_end is not None and Fraction(bound, 1000) > stream_end)
        except TimeoutError:
            raise
        except (av.error.FFmpegError, OSError, ValueError) as exc:
            if isinstance(exc, CreativeReadError):
                raise
            raise CreativeReadError(f"required video could not be decoded: {asset.relative_path}") from exc


def _av_version():
    codec_version = av.library_versions.get("libavcodec", ())
    return f"PyAV {av.__version__} / libavcodec {'.'.join(map(str, codec_version))}"


def _window_for(time, intervals):
    return next(((lo, hi) for lo, hi in intervals if lo <= time * 1000 < hi), None)


def _window_sources(segments, window, timestamp):
    if window is None:
        return ()
    return tuple(row.source_key for row in segments
                 if row.payload.segment_start_ms <= timestamp * 1000 < row.payload.segment_end_ms)


def _sample_frames(container, stream, origin, clipping, targets, stream_end, check_deadline):
    """Keep boundary, midpoint, largest local change and reviewed presentation points."""
    states = [[None, None, None, None] for _ in clipping]
    previous_pixels = [None for _ in clipping]
    changes = [0 for _ in clipping]
    review_matches = {}
    count = 0
    last = None
    points = set(targets)
    ceiling = max(end for _, end in clipping)

    def handle(frame, time, end):
        nonlocal count
        any_active = False
        sample = (time, frame, end)
        thumbnail = None
        for index, (low, high) in enumerate(clipping):
            visible = time < high and (time >= low or end is not None and end > low)
            if not visible:
                continue
            any_active = True
            slots = states[index]
            center = (low + high) / 2
            if slots[0] is None:
                slots[0] = sample
            if slots[1] is None or abs(time - center) < abs(slots[1][0] - center):
                slots[1] = sample
            slots[2] = sample
            if thumbnail is None:
                sample_plane = frame.reformat(width=16, height=16, format="gray").planes[0]
                padded = bytes(sample_plane)
                thumbnail = b"".join(padded[row:row + 16] for row in range(0, 16 * sample_plane.line_size,
                                                                         sample_plane.line_size))
            prior = previous_pixels[index]
            if prior is not None:
                change = sum(abs(after - before) for before, after in zip(prior, thumbnail, strict=True))
                if change > changes[index]:
                    changes[index] = change
                    slots[3] = sample
            previous_pixels[index] = thumbnail
        if any_active:
            count += 1
            if time in points:
                review_matches[time] = (frame, end)

    for frame in container.decode(stream):
        check_deadline()
        if frame.pts is None or frame.time_base is None:
            raise CreativeReadError("frame lacks an exact presentation timestamp")
        timestamp = frame.pts * Fraction(frame.time_base) - origin
        if last is not None:
            prior_time, prior_frame = last
            if timestamp <= prior_time:
                raise CreativeReadError("non-increasing presentation timestamps in the selected stream")
            handle(prior_frame, prior_time, timestamp)
        if timestamp >= ceiling:
            last = None
            break
        last = timestamp, frame
    if last is not None:
        time, frame = last
        handle(frame, time, stream_end if stream_end is not None and stream_end > time else None)
    picks = {time: (frame, end) for choices in states for item in choices if item is not None
             for time, frame, end in (item,)}
    picks.update(review_matches)
    return picks, count


def _source_keys(*sources):
    return tuple(dict.fromkeys(sources))


def _verified_cues(inspection: AssetInspection):
    asset = inspection.asset
    if asset is None:
        return ()
    frames = {_fraction(frame.time_seconds) for frame in inspection.video.frames} if inspection.video else set()
    available = []
    for observation in inspection.observations:
        if (
            observation.status != "verified" or observation.present is None
            or observation.asset_digest != asset.content_digest or observation.card != asset.card
            or not any(key.source == "visual_review" and key.native_key[0] == asset.content_digest
                       for key in observation.sources)
        ):
            continue
        if inspection.image and observation.modality == "image" and (
            observation.crop_pixels == inspection.image.crop_pixels
        ):
            available.append(observation)
        if inspection.video and observation.modality == "video" and observation.presentation_time is not None:
            instant = _fraction(observation.presentation_time)
            if instant in frames and observation.interval_ms == _window_for(
                instant, inspection.video.inspected_intervals_ms,
            ) and _window_for(instant, inspection.video.reported_intervals_ms) is not None:
                available.append(observation)
    return tuple(available)


def _storefront_result(inspection, term, cues):
    still = inspection.image
    if inspection.view != "proposed" or still is None:
        return "unknown", "The exact prospective still-image render is required.", ()
    fraction = term.top_percent if term.mode == "crop" else 100
    required = (0, 0, still.width, still.height * fraction // 100)
    if still.crop_pixels != required:
        return "fail", "The supplied render differs from the authorized image bounds.", ()
    if (inspection.ad_copy, inspection.cta) != (term.original_copy, term.original_cta):
        return "fail", "The supplied render changes catalog copy or the CTA.", ()
    address = tuple(cue for cue in cues if cue.cue == "other_store_address")
    if any(cue.present for cue in address):
        return "fail", "The authorized image bounds display a different store address.", address
    if term.require_storefront_copy:
        copy = (inspection.ad_copy or "").casefold()
        confirms_copy = (
            ("panchvati" in copy and "nashik" in copy)
            or ("पंचवटी" in copy and "नाशिक" in copy)
        )
        if not confirms_copy or not inspection.cta:
            return "unknown", "The unchanged copy and CTA do not establish the required storefront context.", address
    if address and all(cue.present is False for cue in address):
        return "pass", "The exact authorized crop was reviewed and excludes the other visible store address.", address
    return "unknown", "There is no verified address review for these exact image bounds.", ()


def _playback_result(inspection, term, cues):
    video = inspection.video
    if inspection.view != "served" or video is None or not video.reported_intervals_ms or not video.frames:
        return "unknown", "No verified frames establish the served portion.", ()
    coverage = merged_intervals(video.reported_intervals_ms)
    first = coverage[0][0]
    envelope_ms = coverage[-1][1] - first
    if term.maximum_ms is not None and envelope_ms > term.maximum_ms:
        return "fail", "Recorded playback bounds exceed the signed duration limit.", ()
    if term.maximum_ms is not None and len(coverage) > 1:
        return "unknown", "Playback gaps prevent verification of the complete duration.", ()
    if (inspection.ad_copy, inspection.cta) != (term.original_copy, term.original_cta):
        return "fail", "The inspected package differs from catalog copy or CTA.", ()
    if not inspection.ad_copy or not inspection.cta:
        return "unknown", "Required catalog copy or CTA is unavailable.", ()
    prohibited = tuple(cue for cue in cues if cue.cue == term.forbidden_cue and cue.present)
    if prohibited:
        return "fail", "A verified frame shows a presentation prohibited by the signed placement rule.", prohibited
    shown = tuple(
        cue for cue in cues if cue.cue == term.required_cue and cue.present and (
            term.first_ms is None or _fraction(cue.presentation_time) * 1000 < first + term.first_ms
        )
    )
    if not shown:
        return "unknown", "The required visible cue is unverified in the authorized playback window.", ()
    return "pass", "The required cue appears at a verified presentation time in the admitted playback.", shown


def check_render(observations: AssetInspection,
                 terms: tuple[RenderRequirement, ...]) -> tuple[ConstraintResult, ...]:
    """Return only render proof for a bound rule. Other gates belong to rules."""
    results = []
    for term in terms:
        subject = (term.pair.scope_id, term.pair.ad_id)
        if observations.key != term.key or (observations.scope_id, observations.ad_id) != subject:
            raise CreativeAccessError("render proof is bound to a different case or pair")
        cues = _verified_cues(observations)
        if term.mode in {"full", "crop"}:
            status, why, used = _storefront_result(observations, term, cues)
        elif term.mode == "video":
            status, why, used = _playback_result(observations, term, cues)
        else:
            status, why, used = "unknown", "The selected creative requirement needs further interpretation.", ()
        sources = _source_keys(
            *term.sources, *(source for item in used for source in item.sources),
            *(segment.source_key for segment in observations.video.segments if observations.video),
        ) if observations.video else _source_keys(*term.sources, *(source for item in used for source in item.sources))
        results.append(ConstraintResult(
            constraint_id=term.requirement_id, subject_ids=subject, stage="local",
            status=status, reason=why, sources=sources,
        ))
    return tuple(results)
