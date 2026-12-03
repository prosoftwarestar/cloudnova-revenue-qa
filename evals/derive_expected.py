"""Independent reference implementation used to derive eval expected values.

Deliberately does NOT import `app/`: it re-implements the business rules from
docs/BUSINESS_CONTEXT.md + specs/02 in plain pandas, written separately, so that
the eval compares two implementations rather than the app against itself.

Run:  python -m evals.derive_expected      (prints values to paste into cases.yaml)
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

RAW = Path(__file__).resolve().parent.parent / "data" / "raw" / "cloudnova_invoices.csv"
AS_OF = pd.Timestamp("2026-12-03")
PRICE = {"starter": 49, "pro": 99, "enterprise": 299}
FX = {"USD": 1.0, "EUR": 1.08, "GBP": 1.27}
PLAN = {"starter": "starter", "start": "starter", "tier 1": "starter", "pro": "pro", "professional": "pro",
        "tier 2": "pro", "enterprise": "enterprise", "ent": "enterprise", "tier 3": "enterprise"}
STATUS = {**dict.fromkeys(["paid", "complete", "completed", "success"], "paid"),
          **dict.fromkeys(["pending", "in_review", "awaiting"], "pending"),
          **dict.fromkeys(["failed", "declined", "error"], "failed"),
          **dict.fromkeys(["refunded", "refund", "charged_back"], "refunded"),
          **dict.fromkeys(["void", "cancelled", "canceled"], "void")}
PRECEDENCE = {"refunded": 0, "void": 1, "failed": 2, "paid": 3, "pending": 4}


def to_date(s: pd.Series, dash_day_first: bool = True) -> pd.Series:
    s = s.str.strip()
    out = pd.Series(pd.NaT, index=s.index)
    rules = [(r"^\d{4}-\d\d-\d\d$", "%Y-%m-%d"), (r"^\d{4}/\d\d/\d\d$", "%Y/%m/%d"),
             (r"^\d\d/\d\d/\d{4}$", "%m/%d/%Y"), (r"^[A-Za-z]{3} \d{1,2} \d{4}$", "%b %d %Y"),
             (r"^\d\d-\d\d-\d{4}$", "%d-%m-%Y")]
    for pat, fmt in rules:
        m = s.str.match(pat)
        out[m] = pd.to_datetime(s[m], format=fmt, errors="coerce")
    if not dash_day_first:  # re-read only the genuinely ambiguous dash dates month-first
        dash = s.str.match(r"^\d\d-\d\d-\d{4}$")
        a, b = s.str[:2].where(dash, "99").astype(int), s.str[3:5].where(dash, "99").astype(int)
        amb = dash & (a <= 12) & (b <= 12)
        out[amb] = pd.to_datetime(s[amb], format="%m-%d-%Y")
    assert out.notna().all(), s[out.isna()].head()
    return out


def load(dash_day_first: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = pd.read_csv(RAW, dtype=str, keep_default_na=False).apply(lambda c: c.str.strip())
    df = df.drop_duplicates()
    amt = df["amount"].str.replace(r"[$€£,]|USD|EUR|GBP|\s", "", regex=True).astype(float)
    df["usd"] = amt / df["currency"].map(FX)
    df["st"] = df["status"].str.lower().map(STATUS)
    df.loc[(amt < 0) & (df["st"] != "refunded"), "st"] = "refunded"
    df["rk"] = df["st"].map(PRECEDENCE)
    df = df.sort_values(["invoice_id", "rk"]).drop_duplicates("invoice_id")
    df["plan_c"] = df["plan"].str.lower().map(PLAN)
    df["mrr"] = df["plan_c"].map(PRICE) * df["seats"].astype(int) * (1 - df["discount_pct"].astype(float) / 100)
    df["idate"] = to_date(df["invoice_date"], dash_day_first)
    df["future"] = df["idate"] > AS_OF
    df["churn"] = df["churned"].str.lower().isin(["true", "yes", "1", "y"])
    df["csat"] = pd.to_numeric(df["csat_score"].replace("", np.nan))
    df["rev"] = np.where(df["st"].isin(["paid", "refunded"]) & ~df["future"], df["usd"], 0.0)

    cur = df[~df["future"]].sort_values(["account_name", "idate", "invoice_id"])
    last = cur.groupby("account_name").tail(1).set_index("account_name")
    acc = pd.DataFrame({
        "region": last["region"], "plan": last["plan_c"], "churn": last["churn"], "csat": last["csat"],
        "active": ~(last["st"].isin(["void", "refunded"]) | last["churn"]),
        "mrr": last["mrr"],
        "revenue": df.groupby("account_name")["rev"].sum(),
    })
    return df, acc


def main() -> None:
    df, acc = load()
    live = df[~df["future"]]
    paid = live[live["st"] == "paid"]
    y = paid["idate"].dt.year
    print("q1_revenue_2024:", round(paid.loc[y == 2024, "usd"].sum(), 2))
    print("q1b_net_revenue_2024:", round(df.loc[df["idate"].dt.year == 2024, "rev"].sum(), 2))
    act = acc[acc["active"]]
    print("q2_region_mrr:", act.groupby("region")["mrr"].mean().sort_values(ascending=False).round(2).to_dict())
    print("q3_refunds:", round(-live.loc[live["st"] == "refunded", "usd"].sum(), 2))
    churn = acc.groupby("plan")["churn"].mean()
    print("q4_churn:", churn.round(4).to_dict())
    print("q5_top5:", acc["revenue"].sort_values(ascending=False).head(5).round(2).to_dict())
    stuck = live[live["st"].isin(["pending", "failed"])]
    print("q6_stuck:", len(stuck), round(stuck["usd"].sum(), 2))
    jan = paid[(paid["idate"].dt.year == 2024) & (paid["idate"].dt.month == 1)]
    print("jan_2024_day_first:", round(jan["usd"].sum(), 2))

    # Alternative reading of ambiguous DD-MM dates (month-first) -> the xfail expectation
    df2, _ = load(dash_day_first=False)
    p2 = df2[(df2["st"] == "paid") & ~df2["future"]]
    jan2 = p2[(p2["idate"].dt.year == 2024) & (p2["idate"].dt.month == 1)]
    print("xfail_jan_2024_month_first:", round(jan2["usd"].sum(), 2))
    # --- LLM-only generalization cases (not in the few-shot examples) ---
    rev23 = live[live["idate"].dt.year == 2023].groupby("industry")["rev"].sum().sort_values(ascending=False)
    print("llm_industry_2023:", rev23.head(3).round(2).to_dict())
    eur = paid[(y == 2024) & (paid["currency"] == "EUR")]
    print("llm_eur_paid_2024_usd:", round(eur["usd"].sum(), 2))
    ent = acc[acc["active"] & (acc["plan"] == "enterprise")]
    print("llm_active_enterprise_mrr:", round(ent["mrr"].sum(), 2), len(ent))
    print("llm_paraphrase_q1 (same as q1):", round(paid.loc[y == 2024, "usd"].sum(), 2))
    annual = live[live["billing_cycle"].str.lower().isin(["annual", "annually", "yearly"])]
    print("llm_annual_paid_count_2024:", int(((annual["st"] == "paid") & (annual["idate"].dt.year == 2024)).sum()))
    # FX sensitivity: the literal 'multiply' reading of BUSINESS_CONTEXT.md
    raw_local = paid["usd"] * paid["currency"].map(FX)
    print("q1_if_fx_multiplied:", round((raw_local * paid["currency"].map(FX))[y == 2024].sum(), 2))


if __name__ == "__main__":
    main()
