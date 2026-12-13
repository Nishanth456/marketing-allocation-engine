"""Offline campaign API for binding, evaluating, and publishing release requests."""

from pathlib import Path
import re
import stat
from threading import get_ident
from typing import TYPE_CHECKING, Literal

from pydantic import ValidationError, model_validator

from .contracts import (
    CampaignBrief, CaseKey, ClauseSet, Contract, Digest, EvidenceBundle, FileDigest, MarketingRequest,
    ReferenceResult, ResolveReferenceArgs, RunConfig, RunManifest, Split, paths_overlap,
)
from .evidence import (
    EVIDENCE_FILENAMES, EvidenceDenied, EvidenceIOError, EvidenceIntegrityError, EvidenceStore, Reader,
)
from .inference import Interpreter
from .requests import MissingBriefError, RequestEntry, RequestInputError, build_request_index

if TYPE_CHECKING:
    from .decision import DecisionOutcome
    from .orchestration import InvestigationLimits
    from .recommendations import RecommendationOutcome


__all__ = ("BindingDiagnostic", "BindingError", "BoundCase", "CaseBatch", "CaseContext",
           "evaluate_case", "plan_case", "publish_batch", "recommend_case", "run_batch")

_CODE = Path(__file__).resolve().parents[1]
_ROOT = _CODE.parent
_SCORED_OUTPUT = _ROOT / "output.csv"
_SCORED_TRACES = _CODE / "evaluation" / "traces"
_SAMPLE = _ROOT / ".runs" / "sample"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")

DiagnosticCode = Literal[
    "invalid_config", "inference_denied", "unsafe_path", "invalid_release", "missing_brief",
    "invalid_request", "unknown_case", "case_mismatch", "evidence_denied", "evidence_integrity",
    "evidence_unavailable", "closed_batch", "wrong_worker",
]
_DETAILS: dict[DiagnosticCode, str] = {
    "invalid_config": "Expected a valid offline run configuration.",
    "inference_denied": "This campaign API requires inference mode off.",
    "unsafe_path": "An input or destination path is missing, redirected, protected, or unsafe.",
    "invalid_release": "The selected request split or campaign brief data could not be validated.",
    "missing_brief": "A campaign in the selected split has no brief.",
    "invalid_request": "A request, case identity, or evidence selector has an invalid format.",
    "unknown_case": "The case is absent from the selected request split.",
    "case_mismatch": "The supplied request or identity differs from the bound release case.",
    "evidence_denied": "The evidence selector is outside the bound case, permissions, or cutoff.",
    "evidence_integrity": "The evidence release or a case relationship failed validation.",
    "evidence_unavailable": "The local evidence could not be read.",
    "closed_batch": "The case's batch has closed.",
    "wrong_worker": "Open a separate batch for work on another thread.",
}


class BindingDiagnostic(Contract):
    code: DiagnosticCode
    detail: str


class BindingError(ValueError):
    """Typed API failure with a message that contains no caller-supplied values."""

    def __init__(self, code: DiagnosticCode):
        self.diagnostic = BindingDiagnostic(code=code, detail=_DETAILS[code])
        super().__init__(self.diagnostic.detail)


class BoundCase(Contract):
    split: Split
    request: MarketingRequest
    brief: CampaignBrief
    clauses: ClauseSet
    evidence_fingerprint: Digest
    inference_mode: Literal["off"] = "off"

    @property
    def key(self) -> CaseKey:
        return self.request.key

    @model_validator(mode="after")
    def validate_binding(self):
        if self.brief.campaign_id != self.request.campaign_id or self.clauses.key != self.request.key:
            raise ValueError("request, brief and clause identities must agree")
        return self


def _check_id(value: str) -> None:
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise BindingError("invalid_request")


def _check_key(key: CaseKey) -> None:
    _check_id(key.case_id)
    _check_id(key.campaign_id)


def _local_path(path: Path) -> Path:
    # Inspect from the anchor down so a redirected ancestor is never followed.
    if (not isinstance(path, Path) or ".." in path.parts
            or (path.drive and not path.root)
            or path.anchor.startswith(("\\\\", "//"))
            or any(":" in part or part.endswith((".", " ")) or Path(part).is_reserved()
                   for part in path.parts if part != path.anchor)):
        raise BindingError("unsafe_path")
    path = path.absolute()
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            break
        except (OSError, ValueError):
            raise BindingError("unsafe_path") from None
        reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        if reparse or stat.S_ISLNK(info.st_mode) or part != path and not stat.S_ISDIR(info.st_mode):
            raise BindingError("unsafe_path")
    try:
        return path.resolve()
    except (OSError, ValueError, RuntimeError):
        raise BindingError("unsafe_path") from None


def _input_file(path: Path) -> None:
    info = _local_path(path).stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise BindingError("unsafe_path")


def _validated_config(config: RunConfig) -> RunConfig:
    if not isinstance(config, RunConfig):
        raise BindingError("invalid_config")
    if config.mode != "off":
        raise BindingError("inference_denied")
    fields = ("dataset", "output", "run_dir", "ledger")
    paths = {name: _local_path(path) for name in fields if (path := getattr(config, name)) is not None}
    try:
        config = RunConfig.model_validate(config.model_copy(update=paths))
    except (ValidationError, OSError):
        raise BindingError("invalid_config") from None

    protected = tuple(_ROOT / name for name in (
        "dataset", "codex", ".git", ".env", ".env.example", ".venv", "log.txt",
    ))
    private_ledger_dir = _ROOT / ".campaign-private"
    other_split = (_SCORED_OUTPUT, _SCORED_TRACES) if config.split == "sample" else (_SAMPLE,)
    for destination in (config.output, config.run_dir):
        if any(paths_overlap(destination, path) for path in (*protected, private_ledger_dir, *other_split)):
            raise BindingError("unsafe_path")
        if paths_overlap(destination, _CODE) and not (
            config.split == "scored" and destination == config.run_dir
            and destination.is_relative_to(_SCORED_TRACES)
        ):
            raise BindingError("unsafe_path")
    if config.ledger is not None and any(
        paths_overlap(config.ledger, path)
        for path in (*protected, _SCORED_OUTPUT, _SAMPLE, _CODE)
    ):
        raise BindingError("unsafe_path")
    try:
        if config.output.exists() or config.run_dir.exists() and (
            not config.run_dir.is_dir() or any(config.run_dir.iterdir())
        ):
            raise BindingError("unsafe_path")
    except OSError:
        raise BindingError("unsafe_path") from None
    return config


def _check_release(config: RunConfig) -> None:
    brief_dir = _local_path(config.dataset / "campaign_briefs")
    try:
        _input_file(config.request_file)
        if not brief_dir.is_dir():
            raise BindingError("missing_brief")
        for path in brief_dir.glob("*.md"):
            _input_file(path)
        for filename in EVIDENCE_FILENAMES:
            path = config.dataset / filename
            _input_file(path)
            # The store fingerprints the release databases, which must be standalone snapshots.
            for suffix in ("-journal", "-wal", "-shm"):
                if _local_path(path.with_name(filename + suffix)).exists():
                    raise BindingError("unsafe_path")
    except OSError:
        raise BindingError("unsafe_path") from None


class CaseBatch:
    """One local evidence store and request index owned by the creating thread."""

    def __init__(self, config: RunConfig):
        self._config = _validated_config(config)
        _check_release(self._config)
        try:
            index = build_request_index(self._config.dataset, self._config.split)
        except MissingBriefError:
            raise BindingError("missing_brief") from None
        except (RequestInputError, ValidationError):
            raise BindingError("invalid_release") from None
        self._entries = {entry.request.case_id: entry for entry in index.entries}
        for entry in index.entries:
            _check_key(entry.request.key)
        try:
            self._store = EvidenceStore(self._config.dataset)
        except EvidenceIntegrityError:
            raise BindingError("evidence_integrity") from None
        except EvidenceIOError:
            raise BindingError("evidence_unavailable") from None
        self._worker = get_ident()
        self._closed = False
        self._inspector = None

    @property
    def config(self) -> RunConfig:
        return self._config

    @property
    def case_ids(self) -> tuple[str, ...]:
        return tuple(self._entries)

    @property
    def brief_digests(self) -> tuple[FileDigest, ...]:
        self._require_open()
        briefs = {entry.brief.path.as_posix(): entry.brief.digest for entry in self._entries.values()}
        return tuple(FileDigest(relative_name=name, digest=digest) for name, digest in sorted(briefs.items()))

    def _require_worker(self) -> None:
        if self._worker != get_ident():
            raise BindingError("wrong_worker")

    def _require_open(self) -> None:
        self._require_worker()
        if self._closed:
            raise BindingError("closed_batch")

    def _entry(self, case_id: str) -> RequestEntry:
        self._require_open()
        _check_id(case_id)
        try:
            return self._entries[case_id]
        except KeyError:
            raise BindingError("unknown_case") from None

    def bind(self, case_id: str) -> "CaseContext":
        return CaseContext(self, case_id)

    def _asset_inspector(self):
        from .creative import CreativeInspector

        self._require_open()
        if self._inspector is None:
            self._inspector = CreativeInspector(self._config.dataset)
        return self._inspector

    def close(self) -> None:
        self._require_worker()
        if not self._closed:
            self._store.close()
            self._closed = True

    def __enter__(self) -> "CaseBatch":
        self._require_open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class CaseContext:
    """Case-bound access to canonical inputs and fixed M3 reads."""

    def __init__(self, batch: CaseBatch, case_id: str):
        self._batch = batch
        entry = batch._entry(case_id)
        self._interpreter = Interpreter()
        self._binding = BoundCase(
            split=batch.config.split, request=entry.request, brief=entry.brief,
            clauses=entry.clauses, evidence_fingerprint=batch._store.fingerprint,
            inference_mode=self._interpreter.settings.mode,
        )
        self._reader = self._new_reader()

    def _new_reader(self) -> Reader:
        self._batch._require_open()
        return Reader(self._batch._store, self._binding.key, request=self._binding.request)

    def _asset_inspector(self):
        return self._batch._asset_inspector()

    @property
    def binding(self) -> BoundCase:
        return self._binding

    def _require_key(self, key: CaseKey) -> None:
        self._batch._require_open()
        try:
            key = CaseKey.model_validate(key)
        except ValidationError:
            raise BindingError("invalid_request") from None
        _check_key(key)
        if key != self._binding.key:
            raise BindingError("case_mismatch")

    def collect_evidence(self, key: CaseKey) -> EvidenceBundle:
        """Read the canonical case bundle at its release cutoff."""
        self._require_key(key)
        try:
            return self._reader.collect(self._binding.request, self._binding.brief)
        except EvidenceDenied:
            raise BindingError("evidence_denied") from None
        except (EvidenceIntegrityError, ValidationError):
            raise BindingError("evidence_integrity") from None
        except EvidenceIOError:
            raise BindingError("evidence_unavailable") from None

    def resolve_reference(self, key: CaseKey, selector: ResolveReferenceArgs) -> ReferenceResult:
        """Use M3's literal reference permission and case/cutoff restrictions."""
        self._require_key(key)
        try:
            selector = ResolveReferenceArgs.model_validate(selector)
        except ValidationError:
            raise BindingError("invalid_request") from None
        if selector.delivery_id is not None:
            _check_id(selector.delivery_id)
        try:
            return self._reader.resolve_reference(selector)
        except EvidenceDenied:
            raise BindingError("evidence_denied") from None
        except (EvidenceIntegrityError, ValidationError):
            raise BindingError("evidence_integrity") from None
        except EvidenceIOError:
            raise BindingError("evidence_unavailable") from None


def run_batch(config: RunConfig) -> CaseBatch:
    """Open the selected release split and its scoped resources for case binding."""
    return CaseBatch(config)


def publish_batch(config: RunConfig, *, run_id: str | None = None) -> RunManifest:
    """Produce a complete offline batch or raise publication.PublicationError."""
    from .publication import publish

    return publish(config, run_id=run_id)


def plan_case(request: MarketingRequest, *, context: CaseContext) -> BoundCase:
    """Bind an exact release request. Allocation planning is a later integration step."""
    if not isinstance(context, CaseContext) or not isinstance(request, MarketingRequest):
        raise BindingError("invalid_request")
    try:
        request = MarketingRequest.model_validate(request)
    except ValidationError:
        raise BindingError("invalid_request") from None
    context._require_key(request.key)
    if request != context.binding.request:
        raise BindingError("case_mismatch")
    return context.binding


def evaluate_case(request: MarketingRequest, *, context: CaseContext, limits: "InvestigationLimits | None" = None,
                  node_limit: int | None = None) -> "DecisionOutcome":
    """Complete evidence and return a typed, deterministic decision or diagnostic."""
    from .decision import evaluate_bound
    from .orchestration import InvestigationLimits

    return evaluate_bound(request, context=context, limits=InvestigationLimits() if limits is None else limits,
                          node_limit=node_limit)


def recommend_case(decision: "DecisionOutcome") -> "RecommendationOutcome":
    """Explain the frozen decision and check future tests entirely in memory."""
    from .recommendations import recommend

    return recommend(decision)
