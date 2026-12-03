"""Integration tests: build the real DB once and check spec invariants."""
import duckdb
import pytest

from app.config import load_settings
from app.pipeline import build


@pytest.fixture(scope="module")
def built():
    cfg = load_settings()
    dq = build(cfg)
    con = duckdb.connect(str(cfg.path("duckdb")), read_only=True)
    yield dq, con
    con.close()


def q(con, sql):
    return con.execute(sql).fetchone()[0]


def test_dedup_counts(built):  # R-DUP-1/2
    dq, con = built
    assert dq["rows_in"] == 5125
    assert dq["exact_duplicates_dropped"] == 82
    assert dq["near_duplicate_groups"] == 43
    assert q(con, "SELECT COUNT(*) FROM invoices") == 5000


def test_every_amount_reconciles_to_list_price(built):  # R-AMT-3 / spec 01 F6
    dq, _ = built
    assert dq["amounts_not_reconciling"] == 0


def test_canonical_categories_only(built):
    _, con = built
    assert {r[0] for r in con.execute("SELECT DISTINCT status FROM invoices").fetchall()} == \
        {"paid", "pending", "failed", "refunded", "void"}
    assert {r[0] for r in con.execute("SELECT DISTINCT plan FROM invoices").fetchall()} == {"Starter", "Pro", "Enterprise"}


def test_refunds_are_negative_and_only_refunds(built):  # R-STATUS-2
    _, con = built
    assert q(con, "SELECT COUNT(*) FROM invoices WHERE amount_usd < 0 AND status <> 'refunded'") == 0
    assert q(con, "SELECT COUNT(*) FROM invoices WHERE status = 'refunded' AND amount_usd >= 0") == 0


def test_conservative_conflict_resolution(built):  # R-DUP-2
    _, con = built
    # INV-100630 appears as Complete and void in the raw file -> void wins
    assert q(con, "SELECT status FROM invoices WHERE invoice_id = 'INV-100630'") == "void"
    assert q(con, "SELECT had_status_conflict FROM invoices WHERE invoice_id = 'INV-100630'") is True


def test_annual_mrr_not_double_counted(built):  # R-MRR-1
    _, con = built
    bad = q(con, """SELECT COUNT(*) FROM invoices
                    WHERE billing_cycle = 'annual' AND abs(abs(amount_usd) - mrr_usd * 10) > 1""")
    assert bad == 0


def test_no_recognized_future_revenue(built):  # R-REV-1
    _, con = built
    assert q(con, "SELECT COUNT(*) FROM invoices WHERE is_future_dated AND is_recognized") == 0
