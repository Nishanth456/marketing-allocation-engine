"""Read the two request splits and compile literal, source-backed obligations."""

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import re

from pydantic import ValidationError

from .contracts import (
    CalendarDay, CampaignBrief, Clause, ClauseCondition, ClauseOperand, ClauseSet,
    ClauseSource, MarketingRequest, REQUEST_FILES, REQUEST_HEADER, Span, Split,
    decimal_from_text,
)


class RequestInputError(ValueError):
    """Malformed or incomplete participant inputs, with source location."""


class MissingBriefError(RequestInputError):
    """A request's campaign has no brief in the release."""


_DECIMALS = ("budget_usd", "outcome_value_usd", "incentive_cost_usd", "secondary_limit_pct")
_NULLABLE = {"outcome_value_usd", "incentive_cost_usd"}


def read_requests(root: Path, split: Split) -> tuple[MarketingRequest, ...]:
    """Read exactly one request CSV in file order, retaining raw question text."""
    if not isinstance(split, str) or split not in REQUEST_FILES:
        raise RequestInputError("request split must be scored or sample")
    dataset = Path(root).resolve()
    path = dataset / REQUEST_FILES[split]
    requests = []
    seen: dict[str, int] = {}
    line = 1
    try:
        if path.resolve() != path:
            raise ValueError("request file redirects to a different path")
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            if tuple(next(reader, ())) != REQUEST_HEADER:
                raise ValueError("unexpected request CSV header")
            while True:
                line = reader.line_num + 1
                cells = next(reader, None)
                if cells is None:
                    break
                if len(cells) != len(REQUEST_HEADER):
                    raise ValueError(f"expected {len(REQUEST_HEADER)} columns, found {len(cells)}")
                raw_fields = dict(zip(REQUEST_HEADER, cells, strict=True))
                fields: dict[str, object] = dict(raw_fields)
                for field in _DECIMALS:
                    cell = raw_fields[field]
                    try:
                        fields[field] = None if field in _NULLABLE and cell == "" else decimal_from_text(cell)
                    except ValueError as exc:
                        raise ValueError(f"{field}: {exc}") from exc
                try:
                    request = MarketingRequest.model_validate(fields)
                except ValidationError as exc:
                    errors = exc.errors(include_input=False, include_context=False, include_url=False)
                    summary = ", ".join(
                        f"{'.'.join(map(str, item['loc'])) or 'request'}: {item['msg']}" for item in errors
                    )
                    raise ValueError(summary) from exc
                if request.case_id in seen:
                    raise ValueError(f"duplicate case ID {request.case_id} (first at line {seen[request.case_id]})")
                seen[request.case_id] = line
                requests.append(request)
    except (OSError, csv.Error, ValueError) as exc:
        raise RequestInputError(f"{path.name}:{line}: {exc}") from exc
    if not requests:
        raise RequestInputError(f"{path.name}: no requests")
    return tuple(requests)


_FIELDS = {
    "Campaign ID": "campaign_id",
    "Primary metric": "primary",
    "Qualifying outcome": "qualifying_definition",
    "Total budget": "total_budget_usd",
    "Testing allowance": "test_allowance_text",
    "Decision deadline": "deadline_text",
}
_FIELD_RE = re.compile(r"(?m)^- \*\*([^*\r\n]+)\*\*[ \t]+([^\r\n]+)")
_OVERVIEW = re.compile(r"(?ms)^## What the campaign is about[ \t]*\r?\n(.*?)(?=^## |\Z)")
_BRIEF_BUDGET = re.compile(r"USD ([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)\.?")


def _span(raw: str, start: int, end: int) -> Span:
    while start < end and raw[start].isspace():
        start += 1
    while end > start and raw[end - 1].isspace():
        end -= 1
    return Span(start=start, end=end, text=raw[start:end])


def _parse_brief(root: Path, path: Path) -> CampaignBrief:
    raw_bytes = path.read_bytes()
    raw = raw_bytes.decode("utf-8")
    fields: dict[str, object] = {}
    spans = []
    for match in _FIELD_RE.finditer(raw):
        field = _FIELDS.get(match[1])
        if field is None:
            continue
        if field in fields:
            raise ValueError(f"duplicate {match[1]} field")
        span = _span(raw, *match.span(2))
        fields[field] = span.text
        spans.append(span)
    missing = set(_FIELDS.values()) - fields.keys()
    if missing:
        raise ValueError(f"missing brief fields: {', '.join(sorted(missing))}")
    campaign = str(fields["campaign_id"])
    if len(campaign) < 3 or campaign[0] != "\x60" or campaign[-1] != "\x60" or "\x60" in campaign[1:-1]:
        raise ValueError("expected one embedded Campaign ID in backticks")
    fields["campaign_id"] = campaign[1:-1]
    budget = _BRIEF_BUDGET.fullmatch(str(fields["total_budget_usd"]))
    if budget is None:
        raise ValueError("invalid USD total budget")
    fields["total_budget_usd"] = decimal_from_text(budget[1].replace(",", ""))
    overviews = list(_OVERVIEW.finditer(raw))
    if len(overviews) != 1:
        raise ValueError("expected one campaign overview")
    overview = _span(raw, *overviews[0].span(1))
    # The brief states both goal and audience in its overview. Preserve their
    # shared context, including markets and eligibility qualifiers.
    spans.append(overview)
    return CampaignBrief(
        **fields, path=path.relative_to(root), digest=sha256(raw_bytes).hexdigest(),
        raw_text=raw, goal=overview.text, audience=overview.text,
        source_spans=tuple(sorted(spans, key=lambda span: span.start)),
    )


def _read_briefs(root: Path) -> dict[str, CampaignBrief]:
    dataset = Path(root).resolve()
    directory = dataset / "campaign_briefs"
    if not directory.is_dir() or directory.resolve() != directory:
        raise RequestInputError("missing or redirected campaign_briefs directory")
    briefs: dict[str, CampaignBrief] = {}
    for path in sorted(directory.glob("*.md")):
        try:
            if not path.is_file() or path.resolve() != path:
                raise ValueError("brief is not a regular input file at its declared path")
            brief = _parse_brief(dataset, path)
        except (OSError, ValueError) as exc:
            raise RequestInputError(f"{path.name}: {exc}") from exc
        if brief.campaign_id in briefs:
            raise RequestInputError(
                f"duplicate Campaign ID {brief.campaign_id} in {briefs[brief.campaign_id].path} and {brief.path}"
            )
        briefs[brief.campaign_id] = brief
    return briefs


def read_brief(root: Path, campaign_id: str) -> CampaignBrief:
    """Find a unique brief by its embedded Campaign ID."""
    return _brief_for(_read_briefs(root), campaign_id)


def _brief_for(briefs: dict[str, CampaignBrief], campaign_id: str) -> CampaignBrief:
    try:
        return briefs[campaign_id]
    except KeyError as exc:
        raise MissingBriefError(f"no brief for Campaign ID {campaign_id}") from exc


@dataclass(frozen=True, slots=True)
class RequestEntry:
    request: MarketingRequest
    brief: CampaignBrief
    clauses: ClauseSet


@dataclass(frozen=True, slots=True)
class RequestIndex:
    split: Split
    entries: tuple[RequestEntry, ...]

    def by_case_id(self, case_id: str) -> RequestEntry:
        for entry in self.entries:
            if entry.request.case_id == case_id:
                return entry
        raise KeyError(case_id)


def build_request_index(root: Path, split: Split) -> RequestIndex:
    """Bind each request to its brief and clause inventory without reading answers."""
    requests = read_requests(root, split)
    briefs = _read_briefs(root)
    entries = []
    for request in requests:
        try:
            brief = _brief_for(briefs, request.campaign_id)
        except MissingBriefError as exc:
            raise MissingBriefError(f"{request.case_id}: {exc}") from exc
        entries.append(RequestEntry(request, brief, extract_clauses(request, brief)))
    return RequestIndex(split, tuple(entries))


def _sentences(raw: str, start: int = 0, end: int | None = None) -> tuple[Span, ...]:
    """Locate sentence and list spans without normalizing source characters."""
    end = len(raw) if end is None else end
    spans = []
    quote = None
    quoted_ending = False
    parentheses = 0
    for pos in range(start, end):
        ch = raw[pos]
        before = raw[pos - 1] if pos else " "
        after = raw[pos + 1] if pos + 1 < end else " "
        apostrophe = ch in "'’" and before.isalnum() and after.isalnum()
        if quote:
            if ch == quote and not apostrophe:
                quote = None
                # A quoted question followed by a capitalized sentence can end
                # the span. A following attribution or period stays attached.
                quoted_ending = before in "?!"
            continue
        if ch in '"“‘' or (ch == "'" and not before.isalnum() and after.isalnum()):
            quote = {"“": "”", "‘": "’"}.get(ch, ch)
            continue
        if ch == "(":
            parentheses += 1
        elif ch == ")" and parentheses:
            parentheses -= 1
        if parentheses:
            continue
        if quoted_ending and ch.isspace() and after.isupper():
            spans.append(_span(raw, start, pos))
            start = pos + 1
        quoted_ending = False
        if ch not in ".?!;\n" or (ch in ".?!" and not after.isspace()):
            continue
        if ch == "." and re.search(r"(?:\b(?:[A-Za-z]\.){2,}|\b(?:Mr|Ms|Dr|vs|St)\.)$", raw[start:pos + 1]):
            continue
        if raw[start:pos + 1].strip():
            spans.append(_span(raw, start, pos + 1))
        start = pos + 1
    if raw[start:end].strip():
        spans.append(_span(raw, start, end))
    return tuple(spans)


_AMOUNT = r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
_MONEY = re.compile(rf"(?P<prefix>-?\$|\bUSD[ \t]+)(?P<value>{_AMOUNT})(?![\w.,]*\d)")
_BAD_MONEY = re.compile(r"(?:\$|\bUSD\s+)\s*(?:[+-]?\d[\d,.]*|[A-Za-z]+)")
_PERCENT = re.compile(rf"(?P<value>{_AMOUNT})\s*(?:%|percent\b)", re.IGNORECASE)
_NUMBER_WORDS = dict(zip("zero one two three four five six seven eight nine ten".split(), range(11)))
_DAYS = re.compile(
    rf"\b(?P<value>[0-9]+|{'|'.join(_NUMBER_WORDS)})[- ]+(?:business |calendar )?days?\b",
    re.IGNORECASE,
)
_COUNTS = re.compile(
    rf"(?<![\w.+-])(?P<value>{_AMOUNT}|{'|'.join(_NUMBER_WORDS)})"
    r"(?=-|\s|[.,;?!]|$)(?![.,]\d)", re.IGNORECASE,
)
_IDENTIFIER = re.compile(r"\b(?:ad-limit|ad|scope|delivery|ab-test|arm|outcome-report|secondary-report)_[0-9]+\b")
_DATE_TOKEN = r"\d{4}-\d{2}-\d{2}"
_MONTHS = {name: index for index, name in enumerate(
    "january february march april may june july august september october november december".split(), 1,
)}
_READOUT = re.compile(
    rf"\b(?:by|no later than)\s+(?:(?P<iso>{_DATE_TOKEN})|"
    rf"(?P<month>{'|'.join(_MONTHS)})\s+(?P<day>[0-9]{{1,2}})(?:,?\s+(?P<year>[0-9]{{4}}))?)\b",
    re.IGNORECASE,
)
_CMP = {
    "at least": ">=", "minimum of": ">=", "at or above": ">=", "at most": "<=", "no more than": "<=",
    "at or below": "<=", "under": "<", "above": ">", "less than": "<", "more than": ">",
}
_COMPARATOR = "|".join(sorted(_CMP, key=len, reverse=True))
_THRESHOLD = re.compile(rf"\b(?P<op>{_COMPARATOR})\s+(?:\$\s*)?(?P<value>{_AMOUNT})(?!\d|\.\d)", re.I)
_CONDITION = re.compile(r"\b(?P<connector>only if|unless|if|when|after|before)\s+(?P<predicate>.+?)(?=[.;?!]\s*$|$)", re.I)
_SETTLED_ZERO = re.compile(
    r"(?:[\w ]+ (?:has|records) a )?(?:settled|confirmed)\s+(?:count\s+of\s+)?(?P<value>zero|0)", re.I,
)
_PENDING = re.compile(r"(?:the )?(?:reconciliation|(?:latest )?audit|result|readout|count)\s+is\s+pending", re.I)


def _operand(raw: str, span: Span, start: int, end: int, unit: str,
             value: Decimal | int, member_id: str | None = None) -> ClauseOperand:
    return ClauseOperand(span=_span(raw, span.start + start, span.start + end), unit=unit,
                         value=value, member_id=member_id)


def _money_operands(raw: str, span: Span, kind: str) -> tuple[list[ClauseOperand], list[str]]:
    operands = []
    problems = []
    matches = list(_MONEY.finditer(span.text))
    for match in matches:
        tail = span.text[match.end():]
        member_id = None
        if kind == "signed_contribution":
            unit = "USD_per_qualifying_unit"
            member = re.match(r"(?: per [\w -]+?)?\s+for\s+(ad_\d+)\b", tail, re.I)
            if member is not None:
                member_id = member[1]
        elif kind == "test_price" and re.search(r"(?:setup|one-time) fee", tail.split(" plus ")[0], re.I):
            unit = "USD_setup_fee"
        elif kind == "test_price" and re.search(r"\b(?:per|for each)\s+arm\b|^-per-arm\b", tail.split(" plus ")[0], re.I):
            unit = "USD_per_arm"
        else:
            unit = "USD"
            if kind == "offer":
                member = re.match(r"\s+on\s+(?:[A-Z][\w-]*\s+){0,3}(ad_\d+)\b", tail)
                if member:
                    member_id = member[1]
        text_value = match["value"].replace(",", "")
        if match["prefix"].startswith("-"):
            text_value = "-" + text_value
        try:
            operands.append(_operand(raw, span, *match.span(), unit, decimal_from_text(text_value), member_id))
        except ValueError:
            problems.append("Unrecognized or invalid USD amount.")
    for token in _BAD_MONEY.finditer(span.text):
        end = token.start() + len(token[0].rstrip(".,"))
        if not any(match.start() <= token.start() and match.end() >= end for match in matches):
            problems.append("Monetary text has no supported exact value.")
    return operands, problems


def _other_operands(raw: str, span: Span, operands: list[ClauseOperand], kind: str) -> list[str]:
    problems = []
    for pattern, unit in ((_PERCENT, "percent"), (_DAYS, "days")):
        for match in pattern.finditer(span.text):
            try:
                number = match["value"].replace(",", "").lower()
                value = _NUMBER_WORDS[number] if number in _NUMBER_WORDS else decimal_from_text(number)
                operands.append(_operand(raw, span, *match.span(), unit, value))
            except ValueError:
                problems.append(f"Invalid {unit} operand.")
    if kind in {"minimum_outcomes", "offer", "eligibility", "secondary_limit", "unknown", "economics"}:
        excluded = [match.span() for match in re.finditer(_DATE_TOKEN, span.text)]
        excluded += [(op.span.start - span.start, op.span.end - span.start) for op in operands]
        for match in _COUNTS.finditer(span.text):
            if any(low <= match.start() < high for low, high in excluded):
                continue
            segment = match["value"].lower()
            value = _NUMBER_WORDS[segment] if segment in _NUMBER_WORDS else decimal_from_text(segment.replace(",", ""))
            tail = span.text[match.end():]
            is_count = re.match(r"[- ]+(?:(?:confirmed|qualifying|complete|reviewed|expected|"
                                r"additional|adjudicated|live-mode) )*"
                                r"(?:outcomes?|orders?|installs?|uninstalls?|misroutes?|checkouts?|blocks?|"
                                r"requests?|workflows?|lines?|placements?|households?)\b", tail, re.I)
            if is_count or segment not in _NUMBER_WORDS:
                end = match.end() + (is_count.end() if is_count else 0)
                try:
                    operands.append(_operand(raw, span, match.start(), end, "count" if is_count else "number", value))
                except ValueError:
                    problems.append("Count operand is not a nonnegative whole number.")
    return problems


def _dates(text: str, kind: str) -> dict[str, object]:
    values = {}
    both = re.search(rf"\bpublished and effective on ({_DATE_TOKEN})\b", text, re.I)
    if both:
        values.update(reported_on=date.fromisoformat(both[1]), effective_on=date.fromisoformat(both[1]))
    else:
        for phrase, field in (
            (r"(?:published|reported)(?: on)?", "reported_on"),
            (r"effective(?: on| from)?", "effective_on"),
        ):
            match = re.search(rf"\b{phrase} ({_DATE_TOKEN})\b", text, re.I)
            if match:
                values[field] = date.fromisoformat(match[1])
    expiry = re.search(
        rf"\b(?:effective(?: (?:on|from) {_DATE_TOKEN})? (?:until|through)|expires(?: on)?) ({_DATE_TOKEN})\b",
        text, re.I,
    )
    if expiry:
        values["effective_until"] = date.fromisoformat(expiry[1])
    if "effective_on" in values and "effective_until" in values and values["effective_until"] < values["effective_on"]:
        raise ValueError("effective interval ends before it starts")
    deadline = _READOUT.search(text) if kind in {"test_deadline", "timing"} else None
    if deadline:
        if deadline["iso"]:
            values["deadline"] = date.fromisoformat(deadline["iso"])
        else:
            month, day = _MONTHS[deadline["month"].lower()], int(deadline["day"])
            values["deadline"] = (
                date(int(deadline["year"]), month, day) if deadline["year"]
                else CalendarDay(month=month, day=day)
            )
    return values


# Patterns classify literal requests and source statements. They never decide
# that an approval is valid or select a controlling version.
_CLAUSE_PATTERNS = {
    "qualifying_definition": r"^(?:count|credit|treat|judge the edit on)\b|"
                             r"^(?:An?|One) [^.!?]+\bcounts? (?:once|only if|when|after)\b",
    "goal": r"\b(?:maximiz\w+|lowest cost per|optimizing for|goal is|objective is)\b",
    "shared_cap": r"\b(?:shared cap|shared ceiling|combined spend cap)\b",
    "signed_contribution": r"\bsigned contribution\b.*(?:\$|\bUSD\b)",
    "minimum_outcomes": r"\b(?:at least|minimum of) \d+ confirmed outcomes?\b",
    "test_price": r"\b(?:per|for each) arm\b|(?:\d-per-arm\b)|\b(?:setup|one-time) fee\b",
    "test_deadline": r"\b(?:report|readout|settle|results?)\b.*\b(?:by|no later than)\b",
    "test_trigger": r"\b(?:comparison|creative test|follow-up test)\b.*\b(?:only if|unless)\b",
    "offer": r"\b(?:no partial blocks?|(?:fixed|signed|complete) (?:block|booking|reservation)|full-budget alternatives?|"
             r"(?:book|buy) at most|cannot be prorated|(?:bundle|standalone) (?:overlaps|projects)|"
             r"spend .+\bon (?:\w+ )?ad_\d+|run one more .+ block)\b",
    "secondary_limit": r"\b(?:at least|at or below|at most) \d+(?:\.\d+)?%|\b(?:ceiling|floor|cap|limit)\b.*\d+(?:\.\d+)?%",
    "economics": r"\b(?:net (?:value|contribution)|incentive\w*|historical ad dollar|historical spend|"
                 r"round(?:ing)? .* down|prorat\w+|calculate value|already reflect returns)\b",
    "budget": r"\b(?:budget|on hand|available|left|unallocated)\b.*(?:\$|\bUSD\b)|"
              r"(?:\$|\bUSD\b).*\b(?:budget|on hand|available|left|unallocated)\b",
    "eligibility": r"\b(?:no (?:other|alternate|partial)|must run|locked until|is closed for|"
                   r"(?:format|variant|placement|audience) is blocked|spend only if|before (?:authorizing spend|funding)|"
                   r"out of .{1,60} slots|cannot (?:be booked|pass)|is approved|approval|clearance|"
                   r"require zero|only eligible|fund only|can be booked|bookable|"
                   r"approved (?:return cohorts|markets?|audiences?)|separate exclusion)\b",
    "authority": r"\b(?:signed|latest published|reconciliation|supersed\w+|replaces?|operational (?:export|report)|"
                 r"settled historical|audit before booking)\b",
    "timing": r"\b(?:booking deadline|reporting cutoff|until after the deadline|review window ends)\b",
    "test_design": r"\b(?:propos\w+|design|recommend|sketch|specify|draft|what .* test|how .* test)\b.*"
                   r"\b(?:test|experiment|comparison|rerun)\b|\b(?:keep|hold) .* fixed\b|"
                   r"\b(?:what would justify|would make you) switch\w*\b",
    "comparison": r"\b(?:both (?:arms|completed arms)|what (?:actually )?(?:changed|establish\w+)|"
                  r"(?:reconstruct|rebuild|summarize) (?:the |a )?(?:comparison|readout|assigned-arm)|"
                  r"(?:use|using) (?:the )?(?:completed|historical|finished) (?:\w+ )?(?:test|comparison)|"
                  r"compare|credit to|can be credited|what .* claim|review the A/B report|"
                  r"finished A/B result|which breakdown matters)\b",
    "creative": r"\b(?:actual (?:creative|product image)|image detail|timestamp|what played|"
                r"(?:preserve|keep|edit|inspect|check) (?:the )?(?:image|video|copy|creative|asset|actual)|"
                r"asset changes|creative handoff|which .* (?:creative|cut) .* run|"
                r"look at the framing|actual (?:copy|clips?)|draft creative question)\b",
    "allocation": r"\b(?:fund\w*|rollout|book\w*|buy|commit\w*|reserve|spend|allocate|allocation|"
                  r"should lead|available room|split (?:the )?\$|where should the next)\b",
    "reference": r"\b(?:benchmark|reference extract|peer creative|past campaign report|"
                 r"find the delivery|set an engagement target)\b|\bdelivery_\d+\b",
}
_CLAUSE_PATTERNS = {name: re.compile(pattern, re.I) for name, pattern in _CLAUSE_PATTERNS.items()}
_CONTEXT = re.compile(
    r"^(?:The (?:client|account team|dashboard|treatment|edit|creative|deck|campaign|pilot|video|test) "
    r"(?:wants|has|looks|credits|shows|was|is)|Both arms (?:used|use)|"
    r"The (?:dashboard|sheet|chart) (?:counts|shows)|The edits came from the same master)\b",
    re.I,
)
_MATERIAL = re.compile(
    r"\b(?:must|should|require\w*|only|unless|cannot|never|no|signed|expire\w*|supersed\w*)\b|[$%?]|\d",
    re.I,
)
_ANSWER = re.compile(
    r"^(?:(?:And |Then )?(?:explain|report|state|show|identify|compute|calculate|give|"
    r"tell (?:me|the)|work out|find|which|what|where|why|how (?:much|many))\b)", re.I,
)
_LEVELS = {
    "shared_cap": "group", "allocation": "portfolio", "budget": "portfolio",
    "offer": "portfolio", "signed_contribution": "pair", "secondary_limit": "portfolio",
    "test_trigger": "test", "test_price": "test", "test_deadline": "test",
    "test_design": "test", "comparison": "arm", "eligibility": "scope",
    "creative": "pair", "minimum_outcomes": "pair",
}


def _literal_kinds(text: str) -> tuple[str, ...]:
    kinds = tuple(name for name, pattern in _CLAUSE_PATTERNS.items() if pattern.search(text))
    if kinds:
        return kinds
    if _CONDITION.search(text):
        return ("condition",)
    if _ANSWER.search(text) and not re.search(r"\b(?:must|cannot|only if|unless|require)\b", text, re.I):
        return ("answer",)
    if _CONTEXT.search(text) and not _MATERIAL.search(text):
        return ("context",)
    return ("unknown",)


def _force(text: str, kind: str, condition: ClauseCondition | None) -> str:
    if re.match(r"^(?:No (?:other|alternate|partial|spending)|Do not|Never)\b", text, re.I) or re.search(
        r"\b(?:must not|cannot (?:be booked|pass|be prorated)|is not approved)\b", text, re.I,
    ):
        return "forbidden"
    if condition is not None:
        return "conditional"
    if re.match(r"^(?:May|(?:A rollout ad|The creative team) can|Allow)\b", text, re.I):
        return "allowed"
    return "explanatory" if kind in {"context", "brief_term"} else "required"


def _get_condition(raw: str, span: Span) -> ClauseCondition | None:
    match = _CONDITION.search(span.text)
    if match is None:
        return None
    predicate = match["predicate"].split(", ", 1)[0]
    start = span.start + match.start("predicate")
    predicate_span = _span(raw, start, start + len(predicate))
    operand = None
    operator = None
    status = None
    settled = _SETTLED_ZERO.fullmatch(predicate)
    limit = _THRESHOLD.search(predicate)
    if settled and not re.search(r"\b(?:not|never)\b", predicate[:settled.start()], re.I):
        operand = _operand(raw, predicate_span, *settled.span("value"), "count", 0)
        operator, status = "=", "settled"
    elif _PENDING.fullmatch(predicate):
        status = "pending"
    elif limit and not re.search(r"\b(?:not|never)\b", predicate[:limit.start()], re.I) and re.fullmatch(
        r"\s+(?:confirmed|qualifying)\s+outcomes?", predicate[limit.end():], re.I,
    ):
        operand = _operand(raw, predicate_span, *limit.span("value"), "count",
                           decimal_from_text(limit["value"].replace(",", "")))
        operator = _CMP[limit["op"].lower()]
        status = "settled" if re.search(r"\bconfirmed\b", predicate, re.I) else None
    return ClauseCondition(span=predicate_span, connector=match["connector"].lower(),
                           operator=operator, operand=operand, evidence_status=status)


def _objective(text: str):
    if re.search(r"\bmaximiz\w+\s+(?:the )?(?:net )?(?:contribution|net value)\b", text, re.I):
        return "net_value"
    if re.search(r"\bmaximiz\w+\s+(?:the )?(?:expected |confirmed )?first fulfilled app orders\b", text, re.I):
        return "max_confirmed_outcomes"
    if re.search(r"\blowest cost per\b", text, re.I):
        return "cost_per_outcome"
    return None


def _make_clause(source: ClauseSource, span: Span, kind: str, clause_id: str,
                 groups: tuple[Clause, ...] = ()) -> Clause:
    raw = source.raw_text
    members = tuple(dict.fromkeys(_IDENTIFIER.findall(span.text)))
    operands, problems = _money_operands(raw, span, kind)
    problems.extend(_other_operands(raw, span, operands, kind))
    try:
        condition = _get_condition(raw, span)
    except ValueError:
        condition = None
        problems.append("Condition contains an invalid operand.")
    try:
        dates = _dates(span.text, kind)
    except ValueError:
        dates = {}
        problems.append("Invalid calendar date in source.")
    depends_on = ()
    if kind == "shared_cap" and operands and not members:
        if len(groups) == 1:
            members = groups[0].member_ids
            depends_on = (groups[0].clause_id,)
        else:
            problems.append("Shared-cap group is not uniquely identified in this source.")
    if kind == "signed_contribution" and (
        not operands or any(operand.unit == "USD_per_qualifying_unit" and operand.member_id is None
                            for operand in operands)
    ):
        problems.append("Signed contribution requires the governing terms or unambiguous per-ad amounts.")
    if kind == "test_deadline" and "deadline" not in dates:
        problems.append("Test readout date requires an explicit date or further clarification.")
    if condition is not None and (
        kind in {"condition", "test_trigger"}
        or kind == "eligibility" and condition.connector in {"only if", "unless"}
    ) and (
        condition.operand is None and condition.evidence_status is None
    ):
        problems.append("Condition retained verbatim for review.")
    if kind == "unknown":
        problems.append("No supported interpretation for this sentence.")
    threshold = _THRESHOLD.search(span.text)
    operator = None
    if threshold is not None:
        if re.search(r"\b(?:not|never)\b", span.text[:threshold.start()], re.I):
            problems.append("Negated threshold retained for review.")
        else:
            operator = _CMP[threshold["op"].lower()]
    if operator is None and kind == "shared_cap" and operands:
        operator = "<="
    return Clause(
        clause_id=clause_id, source_id=source.source_id, span=span, kind=kind,
        level=_LEVELS.get(kind, "campaign"), force=_force(span.text, kind, condition),
        disposition="unresolved" if problems else "context" if kind == "context" else "parsed",
        member_ids=members, objective=_objective(span.text) if kind == "goal" else None,
        operator=operator, operands=tuple(sorted(operands, key=lambda item: item.span.start)),
        condition=condition, depends_on=depends_on, issue=" ".join(dict.fromkeys(problems)) or None,
        **dates,
    )


def _brief_clauses(brief: CampaignBrief, source: ClauseSource) -> tuple[tuple[Span, str], ...]:
    fields = {match.start(2): _FIELDS.get(match[1]) for match in _FIELD_RE.finditer(source.raw_text)}
    kind_by_field = {
        "campaign_id": "brief_term", "primary": "goal", "qualifying_definition": "qualifying_definition",
        "total_budget_usd": "budget", "test_allowance_text": "brief_term", "deadline_text": "timing",
    }
    items = []
    for span in brief.source_spans:
        kind = kind_by_field.get(fields.get(span.start))
        if kind is None:
            items.extend((part, "brief_term") for part in _sentences(source.raw_text, span.start, span.end))
        else:
            items.append((span, kind))
    return tuple(items)


def extract_clauses(request: MarketingRequest, brief: CampaignBrief,
                    visible_spans: tuple[ClauseSource, ...] = ()) -> ClauseSet:
    """Inventory literal statements. Selecting authority and enforcing rules come later."""
    if request.campaign_id != brief.campaign_id:
        raise RequestInputError(f"{request.case_id}: brief campaign ID does not match request")
    if any(source.source_type != "visible" for source in visible_spans):
        raise RequestInputError("additional clause sources must be marked visible")
    question = ClauseSource(
        source_id=request.case_id, source_type="request", raw_text=request.question,
        digest=sha256(request.question.encode("utf-8")).hexdigest(),
    )
    briefing = ClauseSource(source_id=brief.campaign_id, source_type="brief",
                            raw_text=brief.raw_text, digest=brief.digest)
    documents = (question, briefing, *visible_spans)
    clauses = []
    for source in documents:
        groups: list[Clause] = []
        items = (
            _brief_clauses(brief, source) if source.source_type == "brief"
            else tuple((span, kind) for span in _sentences(source.raw_text) for kind in _literal_kinds(span.text))
        )
        for span, kind in items:
            clause_id = f"{source.source_id}:{span.start}:{kind}"
            clause = _make_clause(source, span, kind, clause_id, tuple(groups))
            if kind == "shared_cap" and clause.member_ids and not clause.operands:
                groups.append(clause)
            clauses.append(clause)
    return ClauseSet(key=request.key, sources=documents, clauses=tuple(clauses))
