"""Deterministic, fail-closed admission for text and metadata sent by M7."""

from collections.abc import Iterable
import re
import unicodedata

from pydantic import SecretStr


QUESTION_BYTE_LIMIT = 1200
EXCERPT_BYTE_LIMIT = 2048

_OPAQUE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_CREDENTIAL = re.compile(
    r"(?:sk[-_][A-Z0-9_-]{10,}|(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[A-Z0-9_-]{20,}"
    r"|gh[pousr]_[A-Z0-9]{12,}|github_pat_[A-Z0-9_]{12,}|xox[baprs]-[A-Z0-9-]{10,}"
    r"|(?:glpat-|hf_|npm_)[A-Z0-9_-]{12,}"
    r"|eyJ[A-Z0-9_-]+\.eyJ[A-Z0-9_-]+\.[A-Z0-9_-]+|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    r"|\b(?:api[ _-]?key|password|access[ _-]?token|secret[ _-]?key|authorization)\s*[:=]\s*\S+"
    r"|\bbearer\s+[A-Z0-9_.~+/-]{8,})", re.IGNORECASE,
)
_PERSONAL = re.compile(
    r"(?:[\w.!#$%&'*+/=?^`{|}~-]+\s*@\s*[\w-]+(?:\.[\w-]+)+"
    r"|(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"
    r"|\b(?:e-?mail(?: address)?|(?:mobile|phone|telephone)(?: number)?|(?:full |first |last |customer )name"
    r"|date of birth|d\.o\.b\.|dob|ssn|social security(?: number)?|passport(?: number)?|street address"
    r"|(?:bank|customer|patient|member|tax|national)[ _-](?:account|id|number))\s*[:=]\s*\S"
    r"|\b\d{1,6}\s+[\w.'-]+(?:\s+[\w.'-]+){0,3}\s+"
    r"(?:street|avenue|road|lane|boulevard|drive|court|way)\b)", re.IGNORECASE,
)
_NUMBER = re.compile(r"(?<![\w.])(?:\+\s*)?(?:\(\d{2,4}\)|\d)(?:[(). -]*\d){6,18}(?![\w.])")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2})?\b")
_URL = re.compile(r"(?:\b(?:https?|ftp|file)://|\bmailto:|\bwww\.|\bdata:[\w.+-]+/)", re.IGNORECASE)
_MARKUP = re.compile(r"<\s*/?\s*[A-Za-z][\w:-]*(?:\s[^<>]*)?/?>|^\s*[\[{]\s*\"", re.MULTILINE)
_OBSCURED = re.compile(r"(?:[A-Za-z0-9+/]{80,}={0,2}|(?:%[0-9A-F]{2}){4,})", re.IGNORECASE)


def contains_credential(value: str, credential: SecretStr | None = None) -> bool:
    if credential is not None:
        known = credential.get_secret_value()
        if known and known in value:
            return True
    return bool(_CREDENTIAL.search(unicodedata.normalize("NFKC", value)))


def redact_metadata(value: str, credential: SecretStr | None = None) -> str:
    """Suppress a whole metadata field so partial or contextual clues do not leak."""
    return "[redacted]" if contains_credential(value, credential) else value


def admitted_ids(values: Iterable[str], credential: SecretStr | None = None) -> bool:
    return all(_OPAQUE_ID.fullmatch(value) and not contains_credential(value, credential)
               and not _PERSONAL.search(value) and not _personal_number(value) for value in values)


def _personal_number(value: str) -> bool:
    for match in _NUMBER.finditer(_DATE.sub(" ", value)):
        token = match.group()
        digits = sum(character.isdecimal() for character in token)
        if digits >= 13 or (10 <= digits <= 15 and (
            any(symbol in token for symbol in "+()- ") or token.isdecimal() or token.count(".") > 1
        )):
            return True
    return False


def text_admitted(value: str, content_type: str, byte_limit: int,
                  credential: SecretStr | None = None) -> bool:
    """Admit a whole UTF-8 text slice or withhold it, with no normalization on the wire."""
    if (content_type != "text/plain" or not value.strip() or len(value) > byte_limit
            or any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} and char not in "\t\r\n"
                   for char in value)
            or len(value.encode("utf-8")) > byte_limit
            or contains_credential(value, credential)):
        return False
    inspected = unicodedata.normalize("NFKC", value)
    return not (_PERSONAL.search(inspected) or _personal_number(inspected) or _URL.search(inspected)
                or _MARKUP.search(inspected) or _OBSCURED.search(inspected))
