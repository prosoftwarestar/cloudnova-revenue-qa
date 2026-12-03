import pytest

from app.golden import extract_params, route
from app.guardrails import UnsafeSQLError, check_sql


@pytest.mark.parametrize("sql", [
    "SELECT 1; DROP TABLE invoices",
    "DELETE FROM invoices",
    "UPDATE invoices SET amount_usd = 0",
    "SELECT * FROM read_csv('secrets.csv')",
    "SELECT * FROM 'https://evil.example/x.parquet'",
    "SELECT * FROM information_schema.tables",
    "ATTACH 'other.db'",
    "",
])
def test_guardrails_reject(sql):
    with pytest.raises(UnsafeSQLError):
        check_sql(sql, 100)


def test_guardrails_allow_and_wrap_with_limit():
    sql = "WITH t AS (SELECT * FROM invoices) SELECT COUNT(*) FROM t JOIN accounts USING (account_key)"
    wrapped = check_sql(sql + ";", 50)
    assert wrapped.endswith("LIMIT 50") and "invoices" in wrapped


def test_string_literal_with_keyword_is_not_rejected():
    check_sql("SELECT * FROM invoices WHERE status = 'delete me'", 10)


@pytest.mark.parametrize("question,golden_id", [
    ("What was our total recognized revenue in USD for paid invoices in 2024?", "revenue_year"),
    ("What was our net revenue in 2024 after refunds?", "net_revenue_year"),
    ("How much have we given back in refunds?", "refunds_total"),
    ("Which region has the highest average MRR per account?", "region_avg_mrr"),
    ("What's the churn rate among Enterprise accounts vs Starter?", "churn_by_plan"),
    ("List the top 5 accounts by revenue", "top_accounts"),
    ("How many invoices are stuck in pending/failed?", "stuck_invoices"),
    ("What was paid revenue in January 2024?", "revenue_month"),
])
def test_router(question, golden_id):
    g, _ = route(question)
    assert g.id == golden_id


def test_router_returns_none_for_unknown():
    assert route("What is our CAC payback period?") is None


def test_params():
    assert extract_params("revenue in May 2024") == {"year": 2024, "month": 5}
    assert extract_params("may I see top 3 customers") == {"n": 3}
    assert extract_params("declined invoices in 2023") == {"year": 2023}
