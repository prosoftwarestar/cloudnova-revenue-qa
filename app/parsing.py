"""Pure parsing helpers. Each function implements one spec rule (specs/02)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime


class DataQualityError(ValueError):
    """Raised for values the spec says must not be silently guessed (R-GEN-2)."""


def clean_str(value: object) -> str | None:
    """R-GEN-1: trim; empty -> None."""
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def build_lookup(mapping: dict[str, list[str]]) -> dict[str, str]:
    """Invert a config map {canonical: [variants]} to {variant_lower: canonical}."""
    lookup: dict[str, str] = {}
    for canonical, variants in mapping.items():
        lookup[str(canonical).lower()] = canonical
        for v in variants:
            lookup[str(v).strip().lower()] = canonical
    return lookup


def normalize_category(value: str | None, lookup: dict[str, str], column: str) -> str | None:
    """R-GEN-2: case-insensitive map; unknown non-null value is a hard error."""
    if value is None:
        return None
    key = value.strip().lower()
    if key not in lookup:
        raise DataQualityError(f"Unmapped value {value!r} in column {column!r}; add it to config.yaml")
    return lookup[key]


# --- amounts -------------------------------------------------------------
_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP"}
_CODE_SUFFIX = re.compile(r"\s*(USD|EUR|GBP)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedAmount:
    value: float
    embedded_currency: str | None


def parse_amount(raw: str) -> ParsedAmount:
    """R-AMT-1: strip symbols / code suffix / thousands separators, keep sign."""
    if raw is None:
        raise DataQualityError("amount is null")
    s = raw.strip()
    embedded = None
    m = _CODE_SUFFIX.search(s)
    if m:
        embedded = m.group(1).upper()
        s = s[: m.start()]
    for sym, code in _SYMBOLS.items():
        if sym in s:
            embedded = embedded or code
            s = s.replace(sym, "")
    s = s.replace(",", "").replace(" ", "")
    try:
        return ParsedAmount(float(s), embedded)
    except ValueError as exc:
        raise DataQualityError(f"Unparseable amount {raw!r}") from exc


# --- dates ---------------------------------------------------------------
# R-DATE-1 / R-DATE-2: order matters; dash NN-NN-YYYY is day-first, slash is month-first.
_DATE_FORMATS = [
    (re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$"), "%Y-%m-%d"),
    (re.compile(r"^\d{4}/\d{1,2}/\d{1,2}$"), "%Y/%m/%d"),
    (re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$"), "%m/%d/%Y"),
    (re.compile(r"^[A-Za-z]{3}\s+\d{1,2}\s+\d{4}$"), "%b %d %Y"),
    (re.compile(r"^\d{1,2}-\d{1,2}-\d{4}$"), "%d-%m-%Y"),
]
_DASH_DMY = re.compile(r"^(\d{1,2})-(\d{1,2})-\d{4}$")


@dataclass(frozen=True)
class ParsedDate:
    value: date
    ambiguous: bool


def parse_date(raw: str) -> ParsedDate:
    if raw is None:
        raise DataQualityError("date is null")
    s = re.sub(r"\s+", " ", raw.strip())
    for pattern, fmt in _DATE_FORMATS:
        if pattern.match(s):
            try:
                d = datetime.strptime(s, fmt).date()
            except ValueError as exc:
                raise DataQualityError(f"Invalid date {raw!r} for format {fmt}") from exc
            m = _DASH_DMY.match(s)
            # R-DATE-3: day and month both <= 12 -> could be either way round
            ambiguous = bool(m and int(m.group(1)) <= 12 and int(m.group(2)) <= 12 and m.group(1) != m.group(2))
            return ParsedDate(d, ambiguous)
    raise DataQualityError(f"Unrecognized date format {raw!r}")


# --- booleans / emails ------------------------------------------------------
def parse_bool(raw: str | None, lookup: dict[str, str]) -> bool | None:
    """R-BOOL-1"""
    v = normalize_category(raw, lookup, "churned")
    return None if v is None else v == "true"


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean_email(raw: str | None) -> tuple[str | None, bool]:
    """R-EMAIL-1: returns (email_or_None, repaired)."""
    if raw is None:
        return None, False
    repaired = "_at_" in raw and "@" not in raw
    email = raw.replace("_at_", "@") if repaired else raw
    email = email.lower()
    return (email if _EMAIL_RE.match(email) else None), repaired
