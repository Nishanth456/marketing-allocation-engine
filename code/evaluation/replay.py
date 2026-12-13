"""Independent reconstruction of raw evidence identities and publication dates."""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .main import RequestIdentity


class ReplayInputError(ValueError):
    """The original evidence cannot be independently reconstructed."""


# Evaluator-owned file, primary key and date declarations. Files are opened
# separately and related in Python without the campaign reader or its queries.
_FILES = {
    "case_scopes": (("scope_id",), ()),
    "delivery_report": (("delivery_id",), ("delivery_date",)),
    "ads": (("ad_id",), ()),
    "outcome_reports": (("report_id",), ("reported_on", "settles_on")),
    "secondary_reports": (("report_id",), ("reported_on", "settles_on")),
    "ad_limits": (("limit_id",), ("reported_on", "effective_on")),
    "ab_tests": (("comparison_id", "arm_id", "delivery_id"), ("reported_on",)),
    "video_segment_metrics": (("segment_report_id",), ("reported_on",)),
}


@dataclass(frozen=True, slots=True)
class ReplayRecord:
    table: str
    native_key: tuple[str, ...]
    cells: tuple[tuple[str, object], ...]
    reported_on: date | None
    effective_on: date | None
    settles_on: date | None

    def __getitem__(self, field: str):
        for name, value in self.cells:
            if name == field:
                return value
        raise KeyError(field)


def _date(value) -> date:
    if not isinstance(value, str):
        raise ValueError("date field is not text")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("noncanonical date")
    return parsed


def _file_rows(directory: Path, table_name: str) -> tuple[ReplayRecord, ...]:
    path = directory / f"{table_name}.sqlite"
    key_fields, dates = _FILES[table_name]
    seen = set()
    result = []
    try:
        if not path.is_file() or path.resolve() != path:
            raise ValueError("missing or redirected table file")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
            connection.execute("PRAGMA query_only=ON")
            connection.execute("PRAGMA trusted_schema=OFF")
            connection.row_factory = sqlite3.Row
            for item in connection.execute(f"SELECT * FROM {table_name}"):
                cells = dict(item)
                key = tuple(cells[column] for column in key_fields)
                if any(not isinstance(part, str) or not part for part in key) or key in seen:
                    raise ValueError("duplicate or invalid native key")
                seen.add(key)
                temporal = {
                    column: None if column == "settles_on" and cells[column] is None else _date(cells[column])
                    for column in dates
                }
                cells.update(temporal)
                result.append(ReplayRecord(table_name, key, tuple(cells.items()), temporal.get("reported_on"),
                                           temporal.get("effective_on"), temporal.get("settles_on")))
    except (OSError, sqlite3.Error, ValueError, KeyError) as exc:
        raise ReplayInputError(f"{path.name}: {exc}") from exc
    return tuple(sorted(result, key=lambda row: row.native_key))


def _partition(rows, field):
    index = defaultdict(list)
    for row in rows:
        index[row[field]].append(row)
    return {key: tuple(sorted(group, key=lambda row: row.native_key)) for key, group in index.items()}


@dataclass(frozen=True, slots=True)
class ReferenceCase:
    request: RequestIdentity
    scopes: tuple[ReplayRecord, ...]
    deliveries: tuple[ReplayRecord, ...]
    ads: tuple[ReplayRecord, ...]
    outcomes: tuple[ReplayRecord, ...]
    reviews: tuple[ReplayRecord, ...]
    limits: tuple[ReplayRecord, ...]
    assignments: tuple[ReplayRecord, ...]
    segments: tuple[ReplayRecord, ...]


@dataclass(frozen=True, slots=True)
class ReferenceDelivery:
    scope: ReplayRecord
    delivery: ReplayRecord
    ad: ReplayRecord
    outcomes: tuple[ReplayRecord, ...]
    reviews: tuple[ReplayRecord, ...]


class ReplayInputs:
    """Index original rows once. Per-case results only contain visible records."""

    def __init__(self, root: Path):
        directory = Path(root).resolve()
        tables = {table: _file_rows(directory, table) for table in _FILES}
        self.records = {(row.table, row.native_key): row for rows in tables.values() for row in rows}
        self._scopes = {row["scope_id"]: row for row in tables["case_scopes"]}
        self._by_case = _partition(tables["case_scopes"], "case_id")
        self._ads = {row["ad_id"]: row for row in tables["ads"]}
        self._deliveries = {row["delivery_id"]: row for row in tables["delivery_report"]}
        self._scope_deliveries = _partition(tables["delivery_report"], "scope_id")
        self._ad_deliveries = _partition(tables["delivery_report"], "ad_id")
        self._limits = _partition(tables["ad_limits"], "scope_id")
        self._children = {
            table: _partition(tables[table], "delivery_id")
            for table in ("outcome_reports", "secondary_reports", "ab_tests", "video_segment_metrics")
        }

    def admissible_records(self, case):
        """Recover permitted client rows and literally requested peer families."""
        allowed = {(row.table, row.native_key): row for family in (
            case.scopes, case.deliveries, case.ads, case.outcomes, case.reviews,
            case.limits, case.assignments, case.segments,
        ) for row in family}
        request = case.request
        question = request.cells[2]
        peer_ads = tuple(ad for ad in self._ads.values()
                         if ad["campaign_id"] == request.campaign_id and ad["ad_source"] == "peer")
        references = {}
        for brand in sorted({ad["brand"] for ad in peer_ads}):
            if re.search(rf"(?<!\w){re.escape(brand)}(?!\w)", question, re.I):
                for match in self.reference_deliveries(request, brand=brand):
                    references[match.delivery["delivery_id"]] = match
        for identifier in set(re.findall(r"(?<!\w)delivery_[0-9]+(?!\w)", question)):
            for match in self.reference_deliveries(request, delivery_id=identifier):
                references[identifier] = match
        for match in references.values():
            identifier = (match.delivery["delivery_id"],)
            segments = self._visible("video_segment_metrics", identifier, request.as_of)
            for row in (match.scope, match.delivery, match.ad, *match.outcomes, *match.reviews, *segments):
                allowed[row.table, row.native_key] = row
        return allowed

    def _visible(self, table, ids, cutoff):
        chosen = []
        for identifier in ids:
            chosen.extend(row for row in self._children[table].get(identifier, ()) if row.reported_on <= cutoff)
        return tuple(sorted(chosen, key=lambda row: row.native_key))

    def _ad(self, delivery):
        try:
            return self._ads[delivery["ad_id"]]
        except KeyError as exc:
            raise ReplayInputError("visible delivery has no catalog ad") from exc

    def reconstruct(self, request: RequestIdentity) -> ReferenceCase:
        scopes = self._by_case.get(request.case_id, ())
        if not scopes:
            raise ReplayInputError("no case scopes in original release")
        deliveries = []
        ads = {}
        pairs = set()
        for scope in scopes:
            for delivery in self._scope_deliveries.get(scope["scope_id"], ()):
                if delivery["delivery_date"] > request.as_of:
                    continue
                ad = self._ad(delivery)
                if ad["campaign_id"] != request.campaign_id or ad["ad_source"] != "campaign":
                    raise ReplayInputError("case exposure has an unrelated catalog identity")
                deliveries.append(delivery)
                ads[ad["ad_id"]] = ad
                pairs.add((scope["scope_id"], ad["ad_id"]))
        limits = (
            limit for scope in scopes for limit in self._limits.get(scope["scope_id"], ())
            if limit.reported_on <= request.as_of and (limit["scope_id"], limit["ad_id"]) in pairs
        )
        ids = [delivery["delivery_id"] for delivery in deliveries]
        return ReferenceCase(
            request, scopes, tuple(sorted(deliveries, key=lambda row: row.native_key)),
            tuple(ads[key] for key in sorted(ads)), self._visible("outcome_reports", ids, request.as_of),
            self._visible("secondary_reports", ids, request.as_of), tuple(sorted(limits, key=lambda row: row.native_key)),
            self._visible("ab_tests", ids, request.as_of),
            self._visible("video_segment_metrics", ids, request.as_of),
        )

    def reference_deliveries(self, request: RequestIdentity, *, delivery_id: str | None = None,
                             brand: str | None = None) -> tuple[ReferenceDelivery, ...]:
        if (delivery_id is None) == (brand is None):
            raise ReplayInputError("one reference selector is required")
        selector = delivery_id if delivery_id is not None else brand
        if re.search(rf"(?<!\w){re.escape(selector)}(?!\w)", request.cells[2], re.I) is None:
            raise ReplayInputError("selector is not named in the original request")
        if delivery_id is not None:
            candidates = () if delivery_id not in self._deliveries else (self._deliveries[delivery_id],)
        else:
            candidates = (
                delivery for ad in self._ads.values()
                if ad["campaign_id"] == request.campaign_id and ad["ad_source"] == "peer"
                and ad["brand"].lower() == brand.lower()
                for delivery in self._ad_deliveries.get(ad["ad_id"], ())
            )
        admitted = []
        for delivery in candidates:
            if delivery["delivery_date"] > request.as_of:
                continue
            ad = self._ad(delivery)
            scope = self._scopes.get(delivery["scope_id"])
            if scope is None or ad["campaign_id"] != request.campaign_id:
                continue
            if not (ad["ad_source"] == "peer" and scope["case_id"] is None or
                    ad["ad_source"] == "campaign" and scope["case_id"] == request.case_id):
                continue
            identifier = (delivery["delivery_id"],)
            admitted.append(ReferenceDelivery(
                scope, delivery, ad, self._visible("outcome_reports", identifier, request.as_of),
                self._visible("secondary_reports", identifier, request.as_of),
            ))
        return tuple(sorted(admitted, key=lambda match: match.delivery.native_key))


def read_brief_texts(root):
    briefs = {}
    for path in sorted((root / "campaign_briefs").glob("*.md")):
        if path.resolve() != path or not path.is_file():
            raise ReplayInputError("redirected campaign brief")
        content = path.read_bytes()
        text = content.decode("utf-8")
        ids = re.findall(r"(?m)^- \*\*Campaign ID\*\* `([^`]+)`[ \t]*\r?$", text)
        if len(ids) != 1 or ids[0] in briefs:
            raise ReplayInputError("ambiguous campaign brief identity")
        briefs[ids[0]] = text, sha256(content).hexdigest()
    return briefs


def native_payload(row):
    """Convert SQLite types to the evidence record's published hash representation."""
    values = dict(row.cells)
    for field in ("max_spend_usd", "spend_usd"):
        if values.get(field) is not None:
            values[field] = str(Decimal(str(values[field])))
    for field, value in values.items():
        if isinstance(value, date):
            values[field] = value.isoformat()
    if row.table == "case_scopes" and values["eligible"] is not None:
        values["eligible"] = bool(values["eligible"])
    return {"table": row.table, "row": values}


@dataclass(frozen=True, slots=True)
class ReplayAsset:
    relative_path: str
    card: int
    digest: str


def replay_catalog_assets(root: Path, ad: ReplayRecord) -> tuple[ReplayAsset, ...]:
    from hashlib import sha256
    from pathlib import PurePosixPath, PureWindowsPath

    root = Path(root).resolve()
    directory = root / "media"
    items = []
    for card, name in enumerate((line.strip() for line in ad["media_path"].splitlines() if line.strip()), start=1):
        relative = PurePosixPath(name)
        path = (root / Path(*relative.parts)).resolve()
        if (relative.is_absolute() or PureWindowsPath(name).anchor or "\\" in name or ".." in relative.parts
            or name != relative.as_posix() or len(relative.parts) < 2 or relative.parts[0] != "media"
            or not path.is_relative_to(directory) or directory.resolve() != directory):
            raise ReplayInputError("media path leaves the original release")
        try:
            with path.open("rb") as handle:
                digest = sha256(handle.read()).hexdigest()
        except OSError as exc:
            raise ReplayInputError("could not independently read a referenced asset") from exc
        items.append(ReplayAsset(name, card, digest))
    return tuple(items)


def replay_media_inventory(root: Path) -> tuple[ReplayAsset, ...]:
    directory = Path(root).resolve()
    return tuple(asset for ad in _file_rows(directory, "ads") for asset in replay_catalog_assets(directory, ad))


def _replay_media_for_delivery(root, case, delivery_id, card, asset_digest):
    deliveries = [row for row in case.deliveries if row["delivery_id"] == delivery_id]
    if len(deliveries) != 1:
        raise ReplayInputError("creative observation delivery is outside the original case")
    delivery, = deliveries
    ad, = (row for row in case.ads if row["ad_id"] == delivery["ad_id"])
    media = replay_catalog_assets(root, ad)
    if not 1 <= card <= len(media) or media[card - 1].digest != asset_digest:
        raise ReplayInputError("creative observation does not identify the delivered catalog asset and card")
    return delivery, Path(root) / media[card - 1].relative_path


def _reviewed_windows(case, delivery_id):
    return sorted({(row["segment_start_ms"], row["segment_end_ms"]) for row in case.segments
                   if row["delivery_id"] == delivery_id})


def verify_frame_bounds(root: Path, case: ReferenceCase, delivery_id: str, card: int, asset_digest: str,
                        claimed_played: tuple[tuple[int, int], ...],
                        frame_claims: tuple[tuple[int, int, tuple[int, int]], ...]) -> None:
    """Verify frame PTS against original file and independent window rows.

    Each frame claim gives its rational original-file time and the requested
    subwindow. Decode from the start independently of any planner seek or cache.
    """
    from fractions import Fraction
    import av

    _, path = _replay_media_for_delivery(root, case, delivery_id, card, asset_digest)
    actual = _reviewed_windows(case, delivery_id)
    if list(claimed_played) != actual:
        raise ReplayInputError("claimed playback differs from original delivery segments")
    requested = []
    for numerator, denominator, (lower, upper) in frame_claims:
        position = lower
        for begin, end in actual:
            if begin > position:
                break
            if end > position:
                position = end
            if position >= upper:
                break
        if lower >= upper or position < upper:
            raise ReplayInputError("frame observation window is not covered by the original played intervals")
        if denominator <= 0:
            raise ReplayInputError("invalid frame time denominator")
        requested.append((Fraction(numerator, denominator), Fraction(lower, 1000), Fraction(upper, 1000)))
    if not requested:
        return
    try:
        with av.open(str(path), mode="r") as container:
            stream, = container.streams.video
            origin = (Fraction(container.start_time, av.time_base) if container.start_time is not None
                      else (stream.start_time or 0) * stream.time_base)
            times = [frame.pts * frame.time_base - origin for frame in container.decode(stream)
                     if frame.pts is not None and frame.time_base is not None]
            if len(set(times)) != len(times) or times != sorted(times):
                raise ReplayInputError("original video has inconsistent presentation times")
            duration = stream.duration * stream.time_base if stream.duration is not None else None
            end = None if duration is None else (
                (stream.start_time * stream.time_base - origin if stream.start_time is not None else 0) + duration
            )
    except (ValueError, av.error.FFmpegError, OSError) as exc:
        if isinstance(exc, ReplayInputError):
            raise
        raise ReplayInputError("could not independently decode the original video") from exc
    presentation_end = dict(zip(times, (*times[1:], end), strict=True)) if times else {}
    for time, lower, upper in requested:
        if time not in presentation_end or time >= upper or (
            time < lower and (presentation_end[time] is None or presentation_end[time] <= lower)
        ):
            raise ReplayInputError("frame is absent from the original presented interval")


def verify_crop_bounds(root: Path, case: ReferenceCase, delivery_id: str, card: int, asset_digest: str,
                       view: str, claimed_crop: tuple[int, int, int, int]) -> None:
    """Verify original orientation and historical or authorized prospective crop."""
    from PIL import Image, ImageOps

    delivery, path = _replay_media_for_delivery(root, case, delivery_id, card, asset_digest)
    if view not in {"served", "proposed"}:
        raise ReplayInputError("crop view must identify historical or prospective rendering")
    try:
        with Image.open(path) as original:
            width, height = ImageOps.exif_transpose(original).size
    except OSError as exc:
        raise ReplayInputError("could not independently decode the original image") from exc
    expected = (0, 0, width, height)
    if view == "proposed":
        request = case.request.cells[2]
        locked = "The storefront image must run in full because production is locked" in request
        approved = re.search(r"signed placement crop before the deadline: display only the top ([0-9]+)%", request)
        terms = [
            match for row in case.limits if row["ad_id"] == delivery["ad_id"] and row["scope_id"] == delivery["scope_id"]
            and row.effective_on <= case.request.as_of
            for match in [re.search(r"only cleared render of the common storefront photo is the top ([0-9]+)%", row["reason"])]
            if match
        ]
        amounts = {int(match[1]) for match in terms}
        if approved:
            amounts.add(int(approved[1]))
        if locked and amounts or len(amounts) > 1:
            raise ReplayInputError("prospective crop authority conflicts")
        if amounts:
            percent, = amounts
            if not 0 < percent <= 100:
                raise ReplayInputError("invalid signed crop percentage")
            expected = (0, 0, width, height * percent // 100)
        elif not locked and claimed_crop != expected:
            raise ReplayInputError("original request does not authorize the stated crop")
    if claimed_crop != expected:
        raise ReplayInputError("crop differs from independently verified original or authorized bounds")
