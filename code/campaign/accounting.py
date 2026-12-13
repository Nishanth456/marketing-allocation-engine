"""Private transactional ledger for application inference attempts."""

from collections import defaultdict
from contextlib import contextmanager
from decimal import Decimal
from fractions import Fraction
import json
from pathlib import Path
import sqlite3

from pydantic import SecretStr

from .contracts import PLANNED_API_CEILING_USD, UsageRecord
from .inference_safety import contains_credential, redact_metadata


_SCALE = 1_000_000_000


class LedgerError(RuntimeError):
    pass


def _units(value: Decimal) -> int:
    if not isinstance(value, Decimal) or not value.is_finite() or not 0 <= value <= 1_000_000:
        raise LedgerError("Invalid amount for inference accounting.")
    numerator, denominator = (Fraction(value) * _SCALE).as_integer_ratio()
    return -(-numerator // denominator)


def _usd(value: int) -> Decimal:
    return Decimal(value).scaleb(-9)


def _load_receipt(payload: str) -> UsageRecord:
    fields = json.loads(payload)
    for name in ("reserved_usd", "estimated_usd", "billed_usd"):
        if fields[name] is not None:
            fields[name] = Decimal(fields[name])
    return UsageRecord.model_validate(fields)


def token_cost(input_tokens: int, output_tokens: int, input_rate: Decimal, output_rate: Decimal) -> Decimal:
    """Compute standard USD cost using the supplied rates per million tokens."""
    return (input_tokens * input_rate + output_tokens * output_rate).scaleb(-6)


def empty_usage_report(run_id: str, credential: SecretStr | None = None) -> dict:
    return {"scope": "application_inference", "run_id": redact_metadata(run_id, credential),
            "prior_external_spend_usd": None,
            "dispatch_frozen": False, "totals": _totals(()), "models": (), "attempts": ()}


def _redact_attempt(record: UsageRecord, credential: SecretStr | None) -> UsageRecord:
    redacted = {name: redact_metadata(value, credential) for name, value in record if isinstance(value, str)}
    return record.model_copy(update=redacted)


class Ledger:
    def __init__(self, path: Path, prior_spend_usd: Decimal, *, credential: SecretStr | None = None):
        self.path = path
        self._credential = credential
        if not 0 <= _units(prior_spend_usd) <= _units(PLANNED_API_CEILING_USD):
            raise LedgerError("Prior spending already exceeds the planned project ceiling.")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise LedgerError("Private inference ledger is unavailable.") from None
        with self._transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS project (
                id INTEGER PRIMARY KEY CHECK (id = 1), prior INTEGER NOT NULL, frozen INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                attempt_id TEXT PRIMARY KEY, reservation_id TEXT UNIQUE NOT NULL, run_id TEXT NOT NULL,
                owner TEXT NOT NULL, stage TEXT NOT NULL, exposure INTEGER NOT NULL,
                closed INTEGER NOT NULL, pending_usage INTEGER NOT NULL, receipt TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS run_owner ON attempts (run_id, owner)")
            db.execute("""CREATE TABLE IF NOT EXISTS cache_hits (
                attempt_id TEXT PRIMARY KEY REFERENCES attempts(attempt_id), hits INTEGER NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO project VALUES (1, ?, 0)", (_units(prior_spend_usd),))
            initial = db.execute("SELECT prior FROM project WHERE id=1").fetchone()[0]
            if initial > _units(prior_spend_usd):
                raise LedgerError("Prior spending is lower than the persisted project balance.")
            db.execute("UPDATE project SET prior=? WHERE id=1", (_units(prior_spend_usd),))

    @contextmanager
    def _transaction(self, *, write: bool = True):
        db = None
        try:
            db = sqlite3.connect(self.path, timeout=5)
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except (OSError, sqlite3.Error):
            raise LedgerError("Private inference ledger is unavailable or has conflicting records.") from None
        finally:
            if db is not None:
                db.close()

    def reserve(self, record: UsageRecord, *, stage: str, planned_limit: Decimal, stage_limit: Decimal,
                case_limit: Decimal, case_attempts: int) -> None:
        if (contains_credential(stage, self._credential) or any(
            contains_credential(value, self._credential) for _, value in record if isinstance(value, str)
        )):
            raise LedgerError("Inference reservation metadata contains a credential.")
        if record.status != "unreconciled" or record.reserved_usd <= 0 or not 1 <= case_attempts <= 4:
            raise LedgerError("An inference attempt needs a positive open reservation.")
        if not 0 < _units(case_limit) <= _units(stage_limit) <= _units(planned_limit) <= _units(PLANNED_API_CEILING_USD):
            raise LedgerError("The inference spending limits do not permit a reservation.")
        amount = _units(record.reserved_usd)
        owner = "case:" + record.case_id if record.case_id is not None else "shared:" + record.shared_task_id
        with self._transaction() as db:
            prior, frozen = db.execute("SELECT prior, frozen FROM project WHERE id=1").fetchone()
            if frozen:
                raise LedgerError("Inference spending is paused for a billing discrepancy.")
            whole = db.execute("SELECT COALESCE(SUM(exposure), 0) FROM attempts").fetchone()[0]
            phase = db.execute("SELECT COALESCE(SUM(exposure), 0) FROM attempts WHERE stage=?", (stage,)).fetchone()[0]
            case_cost, count = db.execute(
                "SELECT COALESCE(SUM(exposure), 0), COUNT(*) FROM attempts WHERE run_id=? AND owner=?",
                (record.run_id, owner),
            ).fetchone()
            if (prior + whole + amount > _units(planned_limit) or phase + amount > _units(stage_limit)
                    or case_cost + amount > _units(case_limit) or count >= case_attempts):
                raise LedgerError("Inference attempt exceeds a case, stage or project limit.")
            db.execute("INSERT INTO attempts VALUES (?, ?, ?, ?, ?, ?, 0, 1, ?)", (
                record.attempt_id, record.reservation_id, record.run_id, owner, stage, amount, record.model_dump_json(),
            ))

    def cancel_undispatched(self, reservation: UsageRecord) -> None:
        """Release an open reservation whose owner has not invoked the provider."""
        with self._transaction() as db:
            saved = db.execute("SELECT closed, receipt FROM attempts WHERE attempt_id=? AND reservation_id=?",
                               (reservation.attempt_id, reservation.reservation_id)).fetchone()
            if saved is None or saved[0] or _load_receipt(saved[1]) != reservation:
                raise LedgerError("An undispatched inference reservation could not be released.")
            db.execute("DELETE FROM attempts WHERE attempt_id=?", (reservation.attempt_id,))

    def settle(self, reservation: UsageRecord, receipt: UsageRecord, *, freeze: bool = False) -> UsageRecord:
        if any(contains_credential(value, self._credential) for _, value in receipt if isinstance(value, str)):
            raise LedgerError("Inference receipt metadata contains a credential.")
        mutable = {"returned_model", "request_id", "status", "input_tokens", "output_tokens", "total_tokens",
                   "cached_tokens", "image_tokens", "reasoning_tokens", "estimated_usd", "billed_usd",
                   "latency_ms", "failure_code"}
        if (reservation.model_dump(exclude=mutable) != receipt.model_dump(exclude=mutable)
                or receipt.status == "cached"):
            raise LedgerError("Receipt does not match its inference reservation.")
        with self._transaction() as db:
            saved = db.execute("SELECT closed, receipt FROM attempts WHERE attempt_id=? AND reservation_id=?",
                               (reservation.attempt_id, reservation.reservation_id)).fetchone()
            if saved is None:
                raise LedgerError("Inference reservation was not found.")
            closed, stored_json = saved
            stored = _load_receipt(stored_json)
            if closed:
                if stored == receipt:
                    return stored
                raise LedgerError("A different receipt has already been recorded.")
            if stored != reservation:
                raise LedgerError("Inference reservation contents changed.")
            known = receipt.billed_usd if receipt.billed_usd is not None else receipt.estimated_usd
            exposure = receipt.reserved_usd if known is None else known
            billing_mismatch = (receipt.billed_usd is not None and receipt.estimated_usd is not None
                                and receipt.billed_usd > receipt.estimated_usd)
            if freeze or exposure > receipt.reserved_usd or billing_mismatch:
                db.execute("UPDATE project SET frozen=1 WHERE id=1")
                if freeze:
                    exposure = max(exposure, receipt.reserved_usd)
            db.execute("UPDATE attempts SET exposure=?, closed=1, pending_usage=?, receipt=? WHERE attempt_id=?",
                       (_units(exposure), int(known is None or freeze), receipt.model_dump_json(), receipt.attempt_id))
            return receipt

    def record_billed_charge(self, attempt_id: str, billed_usd: Decimal) -> UsageRecord:
        """Apply a charge verified from provider billing, including a verified zero."""
        charge = _units(billed_usd)
        with self._transaction() as db:
            found = db.execute("SELECT receipt FROM attempts WHERE attempt_id=?", (attempt_id,)).fetchone()
            if found is None:
                raise LedgerError("Inference attempt was not found.")
            receipt = _load_receipt(found[0])
            if receipt.billed_usd is not None:
                if receipt.billed_usd == billed_usd:
                    return _redact_attempt(receipt, self._credential)
                raise LedgerError("A different provider charge has already been recorded.")
            if charge > _units(receipt.reserved_usd) or (
                receipt.estimated_usd is not None and charge > _units(receipt.estimated_usd)
            ):
                db.execute("UPDATE project SET frozen=1 WHERE id=1")
            receipt = UsageRecord.model_validate(receipt.model_dump() | {"billed_usd": billed_usd})
            db.execute("UPDATE attempts SET exposure=?, closed=1, pending_usage=0, receipt=? WHERE attempt_id=?",
                       (charge, receipt.model_dump_json(), attempt_id))
            return _redact_attempt(receipt, self._credential)

    def record_cache_hit(self, record: UsageRecord) -> None:
        with self._transaction() as db:
            db.execute("""INSERT INTO cache_hits VALUES (?, 1)
                ON CONFLICT (attempt_id) DO UPDATE SET hits=hits+1""", (record.attempt_id,))

    def reconcile(self, run_id: str | None = None, *, credential: SecretStr | None = None) -> dict:
        """Report committed attempts and unknown exposure without writing a run artifact."""
        known = credential if credential is not None else self._credential
        where, params = ("", ()) if run_id is None else ("WHERE run_id=?", (run_id,))
        with self._transaction(write=False) as db:
            prior, frozen = db.execute("SELECT prior, frozen FROM project WHERE id=1").fetchone()
            rows = db.execute(f"""SELECT receipt, exposure, pending_usage, COALESCE(hits, 0)
                FROM attempts LEFT JOIN cache_hits USING (attempt_id) {where}
                ORDER BY attempts.rowid""", params).fetchall()
        groups = defaultdict(list)
        actual = []
        for payload, exposure, pending, hits in rows:
            row = (_redact_attempt(_load_receipt(payload), known), exposure, pending, hits)
            groups[(row[0].provider, row[0].requested_model)].append(row)
            actual.append(row)
        return {
            "scope": "application_inference", "run_id": redact_metadata(run_id, known) if run_id is not None else None,
            "prior_external_spend_usd": _usd(prior),
            "dispatch_frozen": bool(frozen), "totals": _totals(actual),
            "models": tuple({"provider": provider, "model": model, **_totals(items)}
                            for (provider, model), items in sorted(groups.items())),
            "attempts": tuple(item[0] for item in actual),
        }


def _totals(rows):
    result = {
        "calls": len(rows), "succeeded": sum(row.status == "succeeded" for row, *_ in rows),
        "refusals": sum(row.status == "refused" for row, *_ in rows),
        "failed_or_unresolved": sum(row.status in {"failed", "unreconciled"} for row, *_ in rows),
        "retries": sum(row.retry_index > 0 for row, *_ in rows),
        "cache_hits": sum(item[3] for item in rows),
        "exposure_usd": _usd(sum(item[1] for item in rows)),
        "unreconciled_attempts": sum(item[2] for item in rows),
        "unreconciled_exposure_usd": _usd(sum(item[1] for item in rows if item[2])),
    }
    fields = ("input_tokens", "output_tokens", "total_tokens", "cached_tokens", "reasoning_tokens",
              "estimated_usd", "billed_usd", "latency_ms")
    for field in fields:
        measured = [getattr(row, field) for row, *_ in rows if getattr(row, field) is not None]
        result[field] = sum(measured) if measured else None if rows else 0
        result[f"unknown_{field}_attempts"] = len(rows) - len(measured)
    return result
