"""Case-bound, read-only access to the eight published evidence databases."""

from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import sqlite3

from pydantic import ValidationError

from .contracts import (
    Ad, Assignment, CampaignBrief, CaseKey, ClauseSource, ComparisonResult, Contract,
    Delivery, EvidenceBundle, EvidenceRecord, ExpandComparison, ExpandComparisonArgs,
    Limit, MarketingRequest, Outcome, Pair, PlayedSegments, PlayedSegmentsArgs,
    ReferenceMatch, ReferenceResult, ResolveReference, ResolveReferenceArgs, Review,
    Scope, Segment, SegmentResult, SourceKey, ToolResult,
)


class EvidenceError(ValueError):
    """Base class for denied or failed evidence reads."""


class EvidenceDenied(EvidenceError):
    """An operation fell outside the reader's admitted case or selectors."""


class EvidenceIntegrityError(EvidenceError):
    """The release or its case relationships failed validation."""


class EvidenceIOError(EvidenceError):
    def __init__(self, message: str, *, transient: bool = False):
        super().__init__(message)
        self.transient = transient


@dataclass(frozen=True, slots=True)
class _Table:
    model: type[Contract]
    keys: tuple[str, ...]
    dates: tuple[str, ...] = ()


_TABLES = {
    "case_scopes": _Table(Scope, ("scope_id",)),
    "delivery_report": _Table(Delivery, ("delivery_id",), ("delivery_date",)),
    "ads": _Table(Ad, ("ad_id",)),
    "outcome_reports": _Table(Outcome, ("report_id",), ("reported_on", "settles_on")),
    "secondary_reports": _Table(Review, ("report_id",), ("reported_on", "settles_on")),
    "ad_limits": _Table(Limit, ("limit_id",), ("reported_on", "effective_on")),
    "ab_tests": _Table(Assignment, ("comparison_id", "arm_id", "delivery_id"), ("reported_on",)),
    "video_segment_metrics": _Table(Segment, ("segment_report_id",), ("reported_on",)),
}
EVIDENCE_FILENAMES = tuple(f"{name}.sqlite" for name in _TABLES)


def _digest(value: object) -> str:
    body = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256(body.encode("utf-8")).hexdigest()


def _read_error(exc: sqlite3.Error) -> EvidenceIOError:
    code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
    return EvidenceIOError(str(exc), transient=code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED})


class EvidenceStore:
    """One private connection and one schema/fingerprint check per worker."""

    def __init__(self, root: Path, *, expected_fingerprint: str | None = None):
        dataset = Path(root).resolve()
        files = {}
        for filename in EVIDENCE_FILENAMES:
            path = dataset / filename
            try:
                if not path.is_file() or path.resolve() != path:
                    raise EvidenceIntegrityError(f"missing or redirected evidence file {path.name}")
                with path.open("rb") as stream:
                    files[path.name] = file_digest(stream, "sha256").hexdigest()
            except OSError as exc:
                raise EvidenceIOError(f"cannot read evidence file {path.name}") from exc
        self.fingerprint = _digest(files)
        if expected_fingerprint is not None and self.fingerprint != expected_fingerprint:
            raise EvidenceIntegrityError("evidence release fingerprint differs")

        self._connection = sqlite3.connect(":memory:", uri=True)
        self._connection.row_factory = sqlite3.Row
        self._closed = False
        try:
            self._connection.execute("PRAGMA trusted_schema=OFF")
            self._connection.execute("PRAGMA temp_store=MEMORY")
            for name in _TABLES:
                # The alias comes from the fixed schema registry. The path is bound.
                path = dataset / f"{name}.sqlite"
                self._connection.execute(
                    f"ATTACH DATABASE ? AS {name}", (path.as_uri() + "?mode=ro",),
                )
            self._connection.execute("PRAGMA query_only=ON")
            self._connection.execute("BEGIN")
            for name, spec in _TABLES.items():
                self._validate_schema(name, spec)
        except sqlite3.Error as exc:
            self.close()
            raise _read_error(exc) from exc
        except BaseException:
            self.close()
            raise

    def _validate_schema(self, name: str, spec: _Table) -> None:
        entry = self._connection.execute(
            f"SELECT type FROM {name}.sqlite_schema WHERE name = ?", (name,),
        ).fetchone()
        if entry is None or entry[0] != "table":
            raise EvidenceIntegrityError(f"{name}: expected a physical table")
        fields = self._connection.execute(f"PRAGMA {name}.table_info({name})").fetchall()
        keys = tuple(row["name"] for row in sorted((row for row in fields if row["pk"]), key=lambda row: row["pk"]))
        if set(spec.model.model_fields) != {row["name"] for row in fields} or keys != spec.keys:
            raise EvidenceIntegrityError(f"{name}: schema or native key differs")
        for field in spec.dates:
            # Check shape independently of a case cutoff without materializing
            # any future identifiers, facts or even row counts.
            bad_date = self._connection.execute(
                f"SELECT 1 FROM {name}.{name} WHERE {field} IS NOT NULL AND "
                f"(typeof({field}) <> 'text' OR date({field}, '+0 days') IS NOT {field}) LIMIT 1"
            ).fetchone()
            if bad_date:
                raise EvidenceIntegrityError(f"{name}.{field}: invalid ISO calendar date")

    def close(self) -> None:
        if not self._closed:
            self._connection.close()
            self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    @contextmanager
    def read_deadline(self, deadline, clock):
        """Bound SQLite work on this worker's connection for a single read."""
        remaining = deadline - clock()
        if remaining <= 0:
            raise TimeoutError
        connection = self._connection
        prior_ms, = connection.execute("PRAGMA busy_timeout").fetchone()
        timeout_ms = min(prior_ms, int(remaining * 1000))
        connection.execute(f"PRAGMA busy_timeout={timeout_ms}")
        connection.set_progress_handler(lambda: int(clock() >= deadline), 1000)
        try:
            yield
        finally:
            connection.set_progress_handler(None, 0)
            connection.execute(f"PRAGMA busy_timeout={prior_ms}")

    def _rows(self, name: str, where: str, values: tuple) -> tuple[sqlite3.Row, ...]:
        spec = _TABLES[name]
        columns = ", ".join(spec.model.model_fields)
        order = ", ".join(spec.keys)
        try:
            return tuple(self._connection.execute(
                f"SELECT {columns} FROM {name}.{name} WHERE {where} ORDER BY {order}", values,
            ))
        except sqlite3.Error as exc:
            raise _read_error(exc) from exc

    def _chunks(self, values: tuple, width: int = 1, reserved: int = 2):
        try:
            limit = self._connection.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)
        except sqlite3.Error as exc:
            raise _read_error(exc) from exc
        size = min(128, (limit - reserved) // width)
        if size < 1:
            raise EvidenceIOError("SQLite variable limit is too low for evidence retrieval")
        for start in range(0, len(values), size):
            yield values[start:start + size]


class Reader:
    """Authorize fixed selectors through one case's visible delivery anchors."""

    def __init__(self, root: Path | EvidenceStore, key: CaseKey, *, request: MarketingRequest | None = None):
        if request is not None and request.key != key:
            raise EvidenceDenied("request and reader identities differ")
        self.key = key
        self._request = request
        self._owns_store = not isinstance(root, EvidenceStore)
        self._store = EvidenceStore(root) if self._owns_store else root
        self._cutoff = key.as_of.isoformat()
        self._scopes = None
        self._deliveries = None
        self._ads = None
        self._references: dict[str, ReferenceMatch] = {}
        self._segments: dict[str, SegmentResult] = {}

    def close(self):
        if self._owns_store:
            self._store.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def fork(self) -> "Reader":
        """Stage admissions for one attempt while reusing immutable client anchors."""
        trial = Reader(self._store, self.key, request=self._request)
        trial._scopes, trial._deliveries, trial._ads = self._scopes, self._deliveries, self._ads
        trial._references = self._references.copy()
        trial._segments = self._segments.copy()
        return trial

    def read_deadline(self, deadline, clock):
        return self._store.read_deadline(deadline, clock)

    def _records(self, name: str, rows, role="client") -> tuple:
        spec = _TABLES[name]
        records = []
        seen = {}
        for sqlite_row in rows:
            raw = dict(sqlite_row)
            native = tuple(raw[field] for field in spec.keys)
            if native in seen:
                detail = "conflicting payloads" if raw != seen[native] else "duplicate row"
                raise EvidenceIntegrityError(f"{name}: {detail} for native key {native}")
            seen[native] = raw.copy()
            for field in ("max_spend_usd", "spend_usd"):
                if field in raw and type(raw[field]) in {int, float}:
                    # SQLite stores REAL; recover the declared decimal amount
                    # from SQLite's displayed numeric value without float arithmetic.
                    raw[field] = Decimal(str(raw[field]))
            if name == "case_scopes" and type(raw["eligible"]) is int and raw["eligible"] in (0, 1):
                raw["eligible"] = bool(raw["eligible"])
            try:
                payload = spec.model.model_validate(raw)
                reported = getattr(payload, "reported_on", None)
                delivery_date = getattr(payload, "delivery_date", None)
                if any(day is not None and day > self.key.as_of for day in (reported, delivery_date)):
                    raise EvidenceIntegrityError(f"{name}: read returned data beyond the cutoff")
                record_type = EvidenceRecord[spec.model]
                record = record_type(
                    source_key=SourceKey(source=name, native_key=native, reported_on=reported,
                                         effective_on=getattr(payload, "effective_on", None)),
                    owner=self.key, role=role, delivery_id=getattr(payload, "delivery_id", None),
                    settlement_date=getattr(payload, "settles_on", None),
                    payload=payload, digest=_digest({"table": name, "row": payload.model_dump(mode="json")}),
                )
            except ValidationError as exc:
                raise EvidenceIntegrityError(f"{name}: invalid record {native}: {exc}") from exc
            records.append(record)
        return tuple(sorted(records, key=lambda record: record.source_key.native_key))

    def _query(self, table, where, params, role="client"):
        return self._records(table, self._store._rows(table, where, params), role)

    def _by_ids(self, table, field, ids, *, where="1", params=(), role="client"):
        if not ids:
            return ()
        rows = []
        for chunk in self._store._chunks(tuple(ids), reserved=len(params)):
            placeholders = ",".join("?" for _ in chunk)
            rows.extend(self._store._rows(
                table, f"{field} IN ({placeholders}) AND ({where})", (*chunk, *params),
            ))
        return self._records(table, rows, role)

    @staticmethod
    def _allowed(requested, allowed, label):
        ids = tuple(allowed) if requested is None else tuple(requested)
        if any(not isinstance(item, str) for item in ids) or len(set(ids)) != len(ids):
            raise EvidenceDenied(f"invalid or duplicate {label} selectors")
        if not set(ids) <= set(allowed):
            raise EvidenceDenied(f"{label} selector is not admitted for this case")
        return tuple(sorted(ids))

    def scopes(self) -> tuple[EvidenceRecord[Scope], ...]:
        if self._scopes is None:
            rows = self._query("case_scopes", "case_id = ?", (self.key.case_id,))
            if not rows:
                raise EvidenceIntegrityError("case has no scope records")
            if any(row.payload.case_id != self.key.case_id for row in rows):
                raise EvidenceIntegrityError("scope ownership differs")
            self._scopes = rows
        return self._scopes

    def _anchors(self):
        if self._deliveries is None:
            scopes = tuple(row.payload.scope_id for row in self.scopes())
            deliveries = self._by_ids(
                "delivery_report", "scope_id", scopes, where="delivery_date <= ?", params=(self._cutoff,),
            )
            ad_ids = tuple(sorted({row.payload.ad_id for row in deliveries}))
            ads = self._by_ids("ads", "ad_id", ad_ids)
            if {row.payload.ad_id for row in ads} != set(ad_ids):
                raise EvidenceIntegrityError("a visible delivery has no catalog record")
            if any(row.payload.campaign_id != self.key.campaign_id or row.payload.ad_source != "campaign"
                   for row in ads):
                raise EvidenceIntegrityError("visible delivery has wrong campaign or catalog role")
            self._deliveries, self._ads = deliveries, ads
        return self._deliveries, self._ads

    def deliveries(self, scope_ids: tuple[str, ...] | None = None) -> tuple[EvidenceRecord[Delivery], ...]:
        scope_ids = self._allowed(scope_ids, tuple(row.payload.scope_id for row in self.scopes()), "scope")
        deliveries, _ = self._anchors()
        return tuple(row for row in deliveries if row.payload.scope_id in scope_ids)

    def catalog(self, ad_ids: tuple[str, ...] | None = None) -> tuple[EvidenceRecord[Ad], ...]:
        _, ads = self._anchors()
        ids = self._allowed(ad_ids, tuple(row.payload.ad_id for row in ads), "ad")
        return tuple(row for row in ads if row.payload.ad_id in ids)

    def _reports(self, table, delivery_ids=None):
        anchors = {row.payload.delivery_id for row in self.deliveries()}
        all_ids = anchors | self._references.keys()
        ids = self._allowed(delivery_ids, all_ids if delivery_ids is not None else anchors, "delivery")
        return (
            *self._by_ids(table, "delivery_id", tuple(value for value in ids if value in anchors),
                          where="reported_on <= ?", params=(self._cutoff,)),
            *self._by_ids(table, "delivery_id", tuple(value for value in ids if value not in anchors),
                          where="reported_on <= ?", params=(self._cutoff,), role="peer"),
        )

    def outcomes(self, delivery_ids: tuple[str, ...] | None = None) -> tuple[EvidenceRecord[Outcome], ...]:
        return self._reports("outcome_reports", delivery_ids)

    def reviews(self, delivery_ids: tuple[str, ...] | None = None) -> tuple[EvidenceRecord[Review], ...]:
        return self._reports("secondary_reports", delivery_ids)

    def limits(self, pairs: tuple[Pair, ...] | None = None) -> tuple[EvidenceRecord[Limit], ...]:
        authorized = {(row.payload.scope_id, row.payload.ad_id) for row in self.deliveries()}
        wanted = tuple(sorted(authorized)) if pairs is None else tuple((pair.scope_id, pair.ad_id) for pair in pairs)
        if len(set(wanted)) != len(wanted) or not set(wanted) <= authorized:
            raise EvidenceDenied("invalid limit pair selector")
        rows = []
        for chunk in self._store._chunks(wanted, width=2, reserved=1):
            keys = " OR ".join("(scope_id = ? AND ad_id = ?)" for _ in chunk)
            values = tuple(value for pair in chunk for value in pair)
            rows.extend(self._store._rows("ad_limits", f"reported_on <= ? AND ({keys})", (self._cutoff, *values)))
        return self._records("ad_limits", rows)

    def memberships(self, delivery_ids: tuple[str, ...] | None = None) -> tuple[EvidenceRecord[Assignment], ...]:
        allowed = tuple(row.payload.delivery_id for row in self.deliveries())
        ids = self._allowed(delivery_ids, allowed, "assignment delivery")
        return self._by_ids("ab_tests", "delivery_id", ids, where="reported_on <= ?", params=(self._cutoff,))

    def expand_comparison(self, args: ExpandComparisonArgs) -> ComparisonResult:
        members = tuple(row for row in self.memberships() if row.payload.comparison_id == args.comparison_id)
        if not members:
            raise EvidenceDenied("comparison was not discovered through admitted deliveries")
        ids = tuple(sorted({row.payload.delivery_id for row in members}))
        deliveries = tuple(row for row in self.deliveries() if row.payload.delivery_id in ids)
        ad_ids = tuple(sorted({row.payload.ad_id for row in deliveries}))
        return ComparisonResult(
            comparison_id=args.comparison_id, members=members, deliveries=deliveries, ads=self.catalog(ad_ids),
            outcomes=self.outcomes(ids), reviews=self.reviews(ids),
            complete=len({row.payload.arm_id for row in members}) >= 2,
        )

    def _reference_match(self, scope, delivery, ad, *, include_reports=True) -> ReferenceMatch:
        identifier = delivery.payload.delivery_id
        kwargs = dict(where="reported_on <= ?", params=(self._cutoff,), role=delivery.role)
        return ReferenceMatch(
            scope=scope, delivery=delivery, ad=ad,
            outcomes=self._by_ids("outcome_reports", "delivery_id", (identifier,), **kwargs) if include_reports else (),
            reviews=self._by_ids("secondary_reports", "delivery_id", (identifier,), **kwargs) if include_reports else (),
        )

    def resolve_reference(self, args: ResolveReferenceArgs) -> ReferenceResult:
        selector = args.delivery_id if args.delivery_id is not None else args.brand
        if self._request is None or not re.search(
            rf"(?<!\w){re.escape(selector)}(?!\w)", self._request.question, re.IGNORECASE,
        ):
            raise EvidenceDenied("reference selector has no literal authorization in this request")
        if args.delivery_id is not None:
            matches = self._reference_by_id(args.delivery_id)
        else:
            matches = self._references_by_brand(args.brand, args.purpose)
        ambiguous = args.purpose == "benchmark" and len(matches) > 1
        if not ambiguous:
            self._references.update((match.delivery.payload.delivery_id, match) for match in matches)
        return ReferenceResult(purpose=args.purpose, matches=matches, ambiguous=ambiguous)

    def _reference_by_id(self, identifier):
        deliveries = self._query("delivery_report", "delivery_id = ? AND delivery_date <= ?",
                                 (identifier, self._cutoff), "peer")
        if not deliveries:
            raise EvidenceDenied("reference is outside the admitted scope or cutoff")
        delivery = deliveries[0]
        live = next((row for row in self.deliveries() if row.payload.delivery_id == identifier), None)
        if live is not None:
            scope = next(row for row in self.scopes() if row.payload.scope_id == live.payload.scope_id)
            return (self._reference_match(scope, live, self.catalog((live.payload.ad_id,))[0]),)
        ads = self._query(
            "ads", "ad_id = ? AND campaign_id = ? AND ad_source = 'peer'",
            (delivery.payload.ad_id, self.key.campaign_id), "peer",
        )
        if not ads:
            raise EvidenceDenied("reference is outside the admitted scope or cutoff")
        scopes = self._query("case_scopes", "scope_id = ? AND case_id IS NULL",
                             (delivery.payload.scope_id,), "peer")
        if not scopes:
            raise EvidenceDenied("reference is outside the admitted scope or cutoff")
        return (self._reference_match(scopes[0], delivery, ads[0]),)

    def _references_by_brand(self, brand, purpose):
        ads = self._query(
            "ads", "campaign_id = ? AND ad_source = 'peer' AND brand = ? COLLATE NOCASE",
            (self.key.campaign_id, brand), "peer",
        )
        by_ad = {row.payload.ad_id: row for row in ads}
        deliveries = self._by_ids("delivery_report", "ad_id", tuple(by_ad),
                                  where="delivery_date <= ?", params=(self._cutoff,), role="peer")
        scope_ids = tuple(sorted({row.payload.scope_id for row in deliveries}))
        scopes = self._by_ids("case_scopes", "scope_id", scope_ids, where="case_id IS NULL", role="peer")
        by_scope = {row.payload.scope_id: row for row in scopes}
        if set(by_scope) != set(scope_ids):
            raise EvidenceIntegrityError("visible peer delivery has no unowned peer scope")
        include_reports = purpose == "inspiration" or len(deliveries) == 1
        return tuple(self._reference_match(
            by_scope[row.payload.scope_id], row, by_ad[row.payload.ad_id], include_reports=include_reports,
        ) for row in deliveries)

    def played_segments(self, args: PlayedSegmentsArgs) -> SegmentResult:
        anchors = {row.payload.delivery_id: row for row in self.deliveries()}
        identifier = args.delivery_id
        if identifier in anchors:
            delivery = anchors[identifier]
            ad = self.catalog((delivery.payload.ad_id,))[0]
        elif identifier in self._references:
            ad = self._references[identifier].ad
        else:
            raise EvidenceDenied("segment delivery was not admitted")
        if Path(ad.payload.media_path).suffix.lower() != ".mp4":
            raise EvidenceDenied("segment selector is not an admitted video")
        segments = self._query(
            "video_segment_metrics", "delivery_id = ? AND reported_on <= ?", (identifier, self._cutoff), ad.role,
        )
        segments = tuple(sorted(segments, key=lambda row: (
            row.payload.segment_start_ms, row.payload.segment_end_ms, row.payload.reported_on,
            row.payload.segment_report_id,
        )))
        intervals = tuple(sorted({(row.payload.segment_start_ms, row.payload.segment_end_ms) for row in segments}))
        gaps, overlaps = _interval_discontinuities(intervals)
        result = SegmentResult(delivery_id=identifier, segments=segments, intervals_ms=intervals,
                               gaps_ms=gaps, overlaps_ms=overlaps)
        self._segments[identifier] = result
        return result

    def collect(self, request: MarketingRequest, brief: CampaignBrief) -> EvidenceBundle:
        if request.key != self.key or brief.campaign_id != self.key.campaign_id:
            raise EvidenceDenied("request or brief identity differs from reader")
        if self._request is not None and self._request != request:
            raise EvidenceDenied("reader request changed")
        self._request = request
        segments = tuple(sorted(
            (row for result in self._segments.values() for row in result.segments if row.role == "client"),
            key=lambda row: row.source_key.native_key,
        ))
        return EvidenceBundle(
            key=self.key, request=request, brief=brief, scopes=self.scopes(), deliveries=self.deliveries(),
            ads=self.catalog(), outcomes=self.outcomes(), reviews=self.reviews(), limits=self.limits(),
            assignments=self.memberships(), segments=segments,
            references=tuple(self._references[key] for key in sorted(self._references)),
        )

    def run_tool(self, action: ResolveReference | ExpandComparison | PlayedSegments,
                 *, event_id: str) -> ToolResult:
        """Run one typed read and bind its result to an event owned by the caller."""
        table = (
            (ResolveReference, ReferenceResult, self.resolve_reference),
            (ExpandComparison, ComparisonResult, self.expand_comparison),
            (PlayedSegments, SegmentResult, self.played_segments),
        )
        for action_type, payload_type, read in table:
            if isinstance(action, action_type):
                break
        else:
            raise EvidenceDenied("action does not belong to the evidence reader")
        if action.key != self.key:
            raise EvidenceDenied("action case, campaign or cutoff differs from reader")
        payload = None
        try:
            payload = read(action.args)
            disposition = evidence_disposition(payload)
        except EvidenceDenied:
            disposition = "denied"
        except EvidenceIOError as exc:
            disposition = "transient_error" if exc.transient else "fatal_error"
        except EvidenceIntegrityError:
            disposition = "fatal_error"
        value = payload.model_dump(mode="json") if payload is not None else None
        return ToolResult[payload_type](
            key=self.key, action_id=action.action_id, disposition=disposition, payload=payload,
            source_keys=_tool_source_keys(payload), digest=_digest({"disposition": disposition, "payload": value}),
            event_id=event_id,
        )


def _interval_discontinuities(intervals):
    gaps, overlaps = [], []
    last = None
    for start, end in intervals:
        if last is not None and start != last:
            if start > last:
                gaps.append((last, start))
            else:
                overlaps.append((start, min(last, end)))
        last = max(last, end) if last is not None else end
    return tuple(gaps), tuple(overlaps)


def evidence_disposition(payload: ReferenceResult | SegmentResult | ComparisonResult):
    if isinstance(payload, ReferenceResult):
        return "ambiguous" if payload.ambiguous else "found" if payload.matches else "empty"
    if isinstance(payload, SegmentResult):
        return "found" if payload.segments else "empty"
    return "found" if payload.complete else "ambiguous"


def evidence_rows(payload: ReferenceResult | SegmentResult | ComparisonResult | None) -> tuple[EvidenceRecord, ...]:
    if isinstance(payload, ReferenceResult):
        return tuple(
            row for match in payload.matches
            for row in (match.scope, match.delivery, match.ad, *match.outcomes, *match.reviews)
        )
    if isinstance(payload, ComparisonResult):
        return (*payload.members, *payload.deliveries, *payload.ads, *payload.outcomes, *payload.reviews)
    if isinstance(payload, SegmentResult):
        return payload.segments
    return ()


def _tool_source_keys(payload):
    keys = {(row.source_key.source, row.source_key.native_key): row.source_key for row in evidence_rows(payload)}
    return tuple(keys[identity] for identity in sorted(keys))


def limit_clause_sources(bundle: EvidenceBundle) -> tuple[ClauseSource, ...]:
    """Expose verbatim reasons from current-by-date published pair records."""
    return tuple(
        ClauseSource(source_id=row.payload.limit_id, source_type="visible", raw_text=row.payload.reason,
                     digest=sha256(row.payload.reason.encode("utf-8")).hexdigest())
        for row in bundle.limits if row.payload.effective_on <= bundle.key.as_of
    )
