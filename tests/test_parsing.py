"""Unit tests for spec rules in app/parsing.py."""
from datetime import date

import pytest

from app.parsing import (
    DataQualityError,
    build_lookup,
    clean_email,
    normalize_category,
    parse_amount,
    parse_date,
)


@pytest.mark.parametrize("raw,value,ccy", [
    ("4900.00", 4900.0, None),
    ("$4,900.00", 4900.0, "USD"),
    ("31432", 31432.0, None),
    ("1,200.00 EUR", 1200.0, "EUR"),
    ("€529.20", 529.2, "EUR"),
    ("£9,999.99", 9999.99, "GBP"),
    ("$-4,900.00", -4900.0, "USD"),
    ("-1495.00", -1495.0, None),
])
def test_parse_amount(raw, value, ccy):  # R-AMT-1
    p = parse_amount(raw)
    assert p.value == pytest.approx(value) and p.embedded_currency == ccy


def test_parse_amount_rejects_garbage():
    with pytest.raises(DataQualityError):
        parse_amount("about 5k")


@pytest.mark.parametrize("raw,expected,ambiguous", [
    ("2024-01-05", date(2024, 1, 5), False),
    ("01/05/2024", date(2024, 1, 5), False),     # slash = month-first (R-DATE-2)
    ("2024/01/05", date(2024, 1, 5), False),
    ("Jan 5 2024", date(2024, 1, 5), False),
    ("19-07-2023", date(2023, 7, 19), False),    # dash = day-first, unambiguous
    ("05-01-2024", date(2024, 1, 5), True),      # dash, both <= 12 -> flagged (R-DATE-3)
    ("05-05-2024", date(2024, 5, 5), False),     # same either way -> not ambiguous
])
def test_parse_date(raw, expected, ambiguous):
    p = parse_date(raw)
    assert p.value == expected and p.ambiguous is ambiguous


def test_parse_date_rejects_unknown_format():
    with pytest.raises(DataQualityError):
        parse_date("5th of Jan")


def test_category_mapping_is_case_insensitive_and_strict():  # R-GEN-2
    lk = build_lookup({"Pro": ["pro", "professional", "tier 2"]})
    assert normalize_category(" PRO ", lk, "plan") == "Pro"
    assert normalize_category("Tier 2", lk, "plan") == "Pro"
    assert normalize_category(None, lk, "plan") is None
    with pytest.raises(DataQualityError, match="Unmapped"):
        normalize_category("Platinum", lk, "plan")


@pytest.mark.parametrize("raw,expected,repaired", [
    ("billing@acme.com", "billing@acme.com", False),
    ("billing_at_acme.com", "billing@acme.com", True),   # R-EMAIL-1
    ("not-an-email", None, False),
    (None, None, False),
])
def test_clean_email(raw, expected, repaired):
    assert clean_email(raw) == (expected, repaired)
