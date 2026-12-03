"""Vetted 'golden' queries (specs/03) + the offline keyword router.

These encode the business rules once, are used directly in offline mode, and are
shown to the LLM as few-shot examples in llm mode.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class Golden:
    id: str
    example_question: str
    build_sql: Callable[[dict], str]
    assumptions: list[str] = field(default_factory=list)


def _year_filter(p: dict) -> str:
    return f"AND invoice_year = {int(p['year'])}" if p.get("year") else ""


def _group_year(p: dict) -> tuple[str, str]:
    return ("", "") if p.get("year") else ("invoice_year, ", "GROUP BY invoice_year ORDER BY invoice_year")


def _revenue_year(p: dict) -> str:
    sel, grp = _group_year(p)
    return f"""SELECT {sel}ROUND(SUM(amount_usd), 2) AS paid_revenue_usd, COUNT(*) AS paid_invoices
FROM invoices
WHERE status = 'paid' AND NOT is_future_dated {_year_filter(p)}
{grp}"""


def _net_revenue_year(p: dict) -> str:
    sel, grp = _group_year(p)
    return f"""SELECT {sel}ROUND(SUM(recognized_revenue_usd), 2) AS net_revenue_usd,
       ROUND(SUM(CASE WHEN status = 'paid' THEN amount_usd ELSE 0 END), 2) AS paid_usd,
       ROUND(SUM(CASE WHEN status = 'refunded' THEN amount_usd ELSE 0 END), 2) AS refunds_usd
FROM invoices
WHERE is_recognized {_year_filter(p)}
{grp}"""


def _revenue_month(p: dict) -> str:
    return f"""SELECT ROUND(SUM(amount_usd), 2) AS paid_revenue_usd, COUNT(*) AS paid_invoices,
       SUM(CASE WHEN invoice_date_ambiguous THEN 1 ELSE 0 END) AS invoices_with_ambiguous_date
FROM invoices
WHERE status = 'paid' AND NOT is_future_dated
  AND invoice_year = {int(p['year'])} AND month(invoice_date) = {int(p['month'])}"""


GOLDEN: dict[str, Golden] = {g.id: g for g in [
    Golden(
        "revenue_year",
        "What was our total recognized revenue in USD for paid invoices in 2024?",
        _revenue_year,
        ["Only invoices with status 'paid' count (refunds not netted: the question asks about paid invoices)",
         "Local currency converted to USD by dividing by the reference FX rate (see spec 01 F1)",
         "Duplicates removed; conflicting statuses resolved conservatively (R-DUP-2)",
         "Future-dated invoices excluded"],
    ),
    Golden(
        "net_revenue_year",
        "What was our net revenue in 2024 after refunds?",
        _net_revenue_year,
        ["Net = paid invoices plus refunds (refunds are negative)", "Future-dated invoices excluded"],
    ),
    Golden(
        "revenue_month",
        "What was paid revenue in January 2024?",
        _revenue_month,
        ["Only 'paid' invoices; USD via FX divide",
         "Dates like 05-01-2024 are read day-first; monthly totals carry that ambiguity (see invoices_with_ambiguous_date)"],
    ),
    Golden(
        "region_avg_mrr",
        "Which region has the highest average MRR per account?",
        lambda p: """SELECT region, ROUND(AVG(current_mrr_usd), 2) AS avg_mrr_usd, COUNT(*) AS active_accounts
FROM accounts
WHERE is_active
GROUP BY region
ORDER BY avg_mrr_usd DESC""",
        ["An account is a distinct account_name (account_id is not stable, spec 01 F2)",
         "Account region/plan/MRR taken from its latest non-future invoice",
         "MRR = list price x seats x (1 - discount); annual invoices are not divided from the lump sum",
         "Only active accounts (not churned, latest invoice not void/refunded)"],
    ),
    Golden(
        "refunds_total",
        "How much have we given back in refunds?",
        lambda p: f"""SELECT ROUND(-SUM(amount_usd), 2) AS refunded_usd, COUNT(*) AS refunded_invoices
FROM invoices
WHERE status = 'refunded' AND NOT is_future_dated {_year_filter(p)}""",
        ["Refund rows carry negative amounts; reported here as a positive total",
         "Includes charged_back; a negative amount is treated as a refund whatever its label (R-STATUS-2)"],
    ),
    Golden(
        "churn_by_plan",
        "What's the churn rate among Enterprise accounts vs Starter?",
        lambda p: """SELECT plan, ROUND(AVG(CASE WHEN churned THEN 1.0 ELSE 0.0 END), 4) AS churn_rate,
       SUM(CASE WHEN churned THEN 1 ELSE 0 END) AS churned_accounts, COUNT(*) AS accounts
FROM accounts
GROUP BY plan
ORDER BY CASE plan WHEN 'Enterprise' THEN 1 WHEN 'Pro' THEN 2 ELSE 3 END""",
        ["Account = distinct account_name; plan and churned flag from its latest non-future invoice"],
    ),
    Golden(
        "top_accounts",
        "List the top 5 accounts by revenue, and flag any with CSAT <= 2.",
        lambda p: f"""SELECT account_name, ROUND(lifetime_revenue_usd, 2) AS revenue_usd, csat_score,
       COALESCE(csat_score <= 2, FALSE) AS low_csat_flag
FROM accounts
ORDER BY lifetime_revenue_usd DESC
LIMIT {int(p.get('n', 5))}""",
        ["Revenue = net recognized revenue (paid minus refunds), all time, USD",
         "CSAT is the account's latest recorded score (NULL if not recorded)"],
    ),
    Golden(
        "stuck_invoices",
        "How many invoices are stuck in pending/failed and what's the exposed $?",
        lambda p: """SELECT COALESCE(status, 'total') AS bucket, COUNT(*) AS invoices, ROUND(SUM(amount_usd), 2) AS exposed_usd
FROM invoices
WHERE status IN ('pending', 'failed') AND NOT is_future_dated
GROUP BY ROLLUP (status)
ORDER BY GROUPING(status) DESC, status""",
        ["Exposed $ = face value in USD of pending + failed invoices", "Future-dated invoices excluded"],
    ),
]}

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m and m.lower() != "may"})
MONTHS["sept"] = 9
_MONTH_RE = re.compile(r"\b(" + "|".join(sorted((m for m in MONTHS if m != "may"), key=len, reverse=True)) + r")\b")
_MAY_RE = re.compile(r"\bmay\s+(?:of\s+)?20\d\d\b")  # 'may' only as a month when followed by a year

# Ordered: first match wins. Each entry: (golden id, all-of keyword regexes)
_ROUTES: list[tuple[str, list[str]]] = [
    ("stuck_invoices", [r"\b(pending|failed|stuck)\b"]),
    # before refunds: "net revenue after refunds" mentions refunds but asks for net revenue (caught by eval q1b)
    ("net_revenue_year", [r"\bnet\b|after refund", r"\brevenue\b"]),
    ("refunds_total", [r"\brefund"]),
    ("churn_by_plan", [r"\bchurn"]),
    ("region_avg_mrr", [r"\bregion", r"\bmrr\b|recurring"]),
    ("top_accounts", [r"\btop\b|\bbiggest\b|\blargest\b", r"\baccount|customer"]),
    ("revenue_month", [r"\brevenue\b", "MONTH"]),
    ("revenue_year", [r"\brevenue\b"]),
]


def extract_params(question: str) -> dict:
    q = question.lower()
    params: dict = {}
    if m := re.search(r"\b(20\d\d)\b", q):
        params["year"] = int(m.group(1))
    if m := re.search(r"\btop\s+(\d+)\b", q):
        params["n"] = int(m.group(1))
    if m := _MONTH_RE.search(q):
        params["month"] = MONTHS[m.group(1)]
    elif _MAY_RE.search(q):
        params["month"] = 5
    return params


def route(question: str) -> tuple[Golden, dict] | None:
    q = question.lower()
    params = extract_params(question)
    for gid, patterns in _ROUTES:
        ok = True
        for pat in patterns:
            if pat == "MONTH":
                ok = ok and "month" in params and "year" in params
            else:
                ok = ok and re.search(pat, q) is not None
        if ok:
            return GOLDEN[gid], params
    return None
