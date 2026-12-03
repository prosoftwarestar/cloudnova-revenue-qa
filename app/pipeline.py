"""Raw CSV -> cleaned DuckDB tables (`invoices`, `accounts`) + DQ report.

Implements specs/02_cleaned_schema.md. Rule ids are cited inline.
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from pathlib import Path

import duckdb
import pandas as pd

from .config import Settings
from .parsing import (
    DataQualityError,
    build_lookup,
    clean_email,
    clean_str,
    normalize_category,
    parse_amount,
    parse_bool,
    parse_date,
)

log = logging.getLogger(__name__)

RAW_COLUMNS = [
    "invoice_id", "account_id", "account_name", "contact_email", "region", "industry",
    "plan", "billing_cycle", "seats", "currency", "amount", "discount_pct", "status",
    "payment_method", "signup_date", "invoice_date", "churned", "csat_score", "support_tickets",
]
REGIONS = {"NA", "EMEA", "APAC", "LATAM"}


def load_raw(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Raw CSV not found: {path}")
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = set(RAW_COLUMNS) - set(df.columns)
    if missing:
        raise DataQualityError(f"Raw CSV missing columns: {sorted(missing)}")
    # R-GEN-1: trim every cell, empty -> None (object dtype so missing is None, not NaN)
    df = df[RAW_COLUMNS].astype(object).apply(lambda col: col.map(clean_str))
    return df.astype(object).where(df.notna(), None)


def normalize(df: pd.DataFrame, cfg: Settings) -> pd.DataFrame:
    """Row-level parsing/normalization (everything except dedup and account rollup)."""
    plan_lk = build_lookup(cfg["plan_map"])
    cycle_lk = build_lookup(cfg["billing_cycle_map"])
    status_lk = build_lookup(cfg["status_map"])
    pay_lk = build_lookup(cfg["payment_method_map"])
    bool_lk = build_lookup(cfg["boolean_map"])
    prices = cfg["list_price_usd"]
    months = cfg["months_billed"]
    rates = cfg["fx"]["rates"]
    fx_mode = cfg["fx"]["local_to_usd"]
    if fx_mode not in ("divide", "multiply"):
        raise ValueError(f"fx.local_to_usd must be divide|multiply, got {fx_mode!r}")

    out = pd.DataFrame(index=df.index)
    out["invoice_id"] = df["invoice_id"]
    out["account_name"] = df["account_name"]
    out["source_account_id"] = df["account_id"]
    out["account_key"] = df[cfg["account_key"]]  # R-ACCT-1

    emails = df["contact_email"].map(clean_email)  # R-EMAIL-1
    out["contact_email"] = emails.map(lambda t: t[0])
    out["email_repaired"] = emails.map(lambda t: t[1])
    out["email_invalid"] = df["contact_email"].notna() & out["contact_email"].isna()

    bad_regions = set(df["region"].dropna()) - REGIONS
    if bad_regions:
        raise DataQualityError(f"Unknown regions {bad_regions}")
    out["region"] = df["region"]
    out["industry"] = df["industry"]

    out["plan"] = df["plan"].map(lambda v: normalize_category(v, plan_lk, "plan"))  # R-PLAN-1
    out["billing_cycle"] = df["billing_cycle"].map(lambda v: normalize_category(v, cycle_lk, "billing_cycle"))  # R-CYCLE-1
    out["months_billed"] = out["billing_cycle"].map(months).astype(int)  # R-CYCLE-2
    out["seats"] = df["seats"].astype(int)
    out["currency"] = df["currency"].str.upper()
    unknown_ccy = set(out["currency"]) - set(rates)
    if unknown_ccy:
        raise DataQualityError(f"Unknown currencies {unknown_ccy}")

    parsed = df["amount"].map(parse_amount)  # R-AMT-1
    out["amount_local"] = parsed.map(lambda p: p.value)
    embedded = parsed.map(lambda p: p.embedded_currency)
    mismatch = embedded.notna() & (embedded != out["currency"])  # R-AMT-2
    if mismatch.any():
        raise DataQualityError(f"{int(mismatch.sum())} amounts embed a currency different from `currency`")

    rate = out["currency"].map(rates)
    out["amount_usd"] = out["amount_local"] / rate if fx_mode == "divide" else out["amount_local"] * rate  # R-FX-1
    out["discount_pct"] = df["discount_pct"].astype(float)
    if not out["discount_pct"].between(0, 100).all():
        raise DataQualityError("discount_pct outside 0-100")

    status = df["status"].map(lambda v: normalize_category(v, status_lk, "status"))  # R-STATUS-1
    neg_not_refund = (out["amount_local"] < 0) & (status != "refunded")  # R-STATUS-2
    out["status"] = status.where(~neg_not_refund, "refunded")
    out["status_from_sign"] = neg_not_refund

    out["payment_method"] = df["payment_method"].map(lambda v: normalize_category(v, pay_lk, "payment_method"))  # R-PAY-1

    sd = df["signup_date"].map(parse_date)  # R-DATE-1/2
    idt = df["invoice_date"].map(parse_date)
    out["signup_date"] = pd.to_datetime(sd.map(lambda p: p.value))
    out["invoice_date"] = pd.to_datetime(idt.map(lambda p: p.value))
    out["signup_date_ambiguous"] = sd.map(lambda p: p.ambiguous)  # R-DATE-3
    out["invoice_date_ambiguous"] = idt.map(lambda p: p.ambiguous)
    out["invoice_year"] = out["invoice_date"].dt.year
    out["is_future_dated"] = out["invoice_date"] > pd.Timestamp(cfg["as_of_date"])  # R-DATE-4

    out["churned"] = df["churned"].map(lambda v: parse_bool(v, bool_lk))  # R-BOOL-1
    out["csat_score"] = pd.to_numeric(df["csat_score"], errors="raise").astype("Int64")
    if not out["csat_score"].dropna().between(1, 5).all():
        raise DataQualityError("csat_score outside 1-5")
    out["support_tickets"] = df["support_tickets"].astype(int)

    out["list_price_usd"] = out["plan"].map(prices).astype(float)
    out["mrr_usd"] = out["list_price_usd"] * out["seats"] * (1 - out["discount_pct"] / 100)  # R-MRR-1
    out["expected_amount_usd"] = out["mrr_usd"] * out["months_billed"]  # R-AMT-3
    out["amount_reconciles"] = (out["amount_usd"].abs() - out["expected_amount_usd"]).abs() <= 1.0
    return out


def dedupe(raw: pd.DataFrame, norm: pd.DataFrame, cfg: Settings, dq: dict) -> pd.DataFrame:
    """R-DUP-1 (exact) then R-DUP-2/3 (near-duplicates on invoice_id)."""
    exact = raw.duplicated(keep="first")  # R-DUP-1
    dq["exact_duplicates_dropped"] = int(exact.sum())
    df = norm.loc[~exact].copy()

    rank = {s: i for i, s in enumerate(cfg["status_precedence"])}  # lower = wins
    df["_rank"] = df["status"].map(rank)
    groups = df.groupby("invoice_id")["status"]
    n_status = groups.transform("nunique")
    df["had_status_conflict"] = n_status > 1  # R-DUP-3

    dup_ids = df.loc[df["invoice_id"].duplicated(keep=False), "invoice_id"].unique()
    pairs = Counter(
        "/".join(sorted(set(g))) for _, g in df[df["invoice_id"].isin(dup_ids)].groupby("invoice_id")["status"]
    )
    dq["near_duplicate_groups"] = int(len(dup_ids))
    dq["near_duplicate_status_pairs"] = dict(pairs)

    # Sensitivity: what if "paid" always won instead? (R-DUP-3)
    conflict = df[df["had_status_conflict"]]
    alt_rank = dict(rank, paid=-1)
    winners_alt = conflict.loc[conflict["status"].map(alt_rank).groupby(conflict["invoice_id"]).idxmin()]
    df_sorted = df.sort_values(["invoice_id", "_rank"], kind="stable")
    kept = df_sorted.drop_duplicates("invoice_id", keep="first")  # R-DUP-2
    winners = kept[kept["had_status_conflict"]]

    def recognized(frame: pd.DataFrame) -> float:
        ok = frame["status"].isin(["paid", "refunded"]) & ~frame["is_future_dated"]
        return float(frame.loc[ok, "amount_usd"].sum())

    dq["revenue_impact_paid_wins_usd"] = round(recognized(winners_alt) - recognized(winners), 2)
    return kept.drop(columns="_rank").reset_index(drop=True)


def derive_revenue(df: pd.DataFrame) -> pd.DataFrame:
    df["is_recognized"] = df["status"].isin(["paid", "refunded"]) & ~df["is_future_dated"]  # R-REV-1
    df["recognized_revenue_usd"] = df["amount_usd"].where(df["is_recognized"], 0.0)  # R-REV-2
    return df


def build_accounts(inv: pd.DataFrame) -> pd.DataFrame:
    """R-ACCT-1..3, R-MRR-2"""
    current = inv[~inv["is_future_dated"]].sort_values(["account_key", "invoice_date", "invoice_id"])
    latest = current.groupby("account_key").tail(1).set_index("account_key")  # R-ACCT-2
    attrs = ["account_name", "region", "industry", "plan", "billing_cycle", "seats", "discount_pct", "churned", "csat_score"]
    acc = latest[attrs].copy()
    acc["latest_invoice_date"] = latest["invoice_date"]
    inactive = latest["status"].isin(["void", "refunded"]) | latest["churned"].fillna(False).astype(bool)
    acc["is_active"] = ~inactive  # R-MRR-2
    acc["current_mrr_usd"] = latest["mrr_usd"].where(acc["is_active"], 0.0)

    g = inv.groupby("account_key")
    acc["signup_date"] = g["signup_date"].min()  # R-ACCT-3
    acc["n_invoices"] = g.size()
    acc["n_source_account_ids"] = g["source_account_id"].nunique()
    acc["lifetime_revenue_usd"] = g["recognized_revenue_usd"].sum().round(2)
    acc["total_support_tickets"] = g["support_tickets"].sum()
    # accounts whose only invoices are future-dated still get a row
    missing = acc.index.symmetric_difference(g.size().index)
    if len(missing):
        log.warning("%d accounts have only future-dated invoices", len(missing))
    return acc.reset_index()


def validate(inv: pd.DataFrame, acc: pd.DataFrame) -> None:
    assert inv["invoice_id"].is_unique, "invoice_id must be unique after dedup"
    for col in ["account_key", "plan", "billing_cycle", "status", "invoice_date", "signup_date", "amount_usd"]:
        assert inv[col].notna().all(), f"{col} must be NOT NULL"
    assert (inv["seats"] > 0).all(), "seats must be > 0"
    assert set(inv["account_key"]) <= set(acc["account_key"]), "every invoice needs an account"
    assert acc["account_key"].is_unique


INVOICE_COLUMNS = [
    "invoice_id", "account_key", "account_name", "source_account_id", "contact_email", "region", "industry",
    "plan", "billing_cycle", "months_billed", "seats", "currency", "amount_local", "amount_usd", "discount_pct",
    "status", "payment_method", "signup_date", "invoice_date", "invoice_year", "churned", "csat_score",
    "support_tickets", "list_price_usd", "mrr_usd", "expected_amount_usd", "amount_reconciles", "is_future_dated",
    "is_recognized", "recognized_revenue_usd", "had_status_conflict", "status_from_sign",
    "invoice_date_ambiguous", "signup_date_ambiguous", "email_repaired",
]


def write_duckdb(inv: pd.DataFrame, acc: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.duckdb")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    try:
        con.register("inv_df", inv[INVOICE_COLUMNS])
        con.register("acc_df", acc)
        con.execute("""
            CREATE TABLE invoices AS
            SELECT * REPLACE (signup_date::DATE AS signup_date, invoice_date::DATE AS invoice_date,
                              invoice_year::INTEGER AS invoice_year, csat_score::INTEGER AS csat_score)
            FROM inv_df""")
        con.execute("""
            CREATE TABLE accounts AS
            SELECT * REPLACE (signup_date::DATE AS signup_date, latest_invoice_date::DATE AS latest_invoice_date,
                              csat_score::INTEGER AS csat_score)
            FROM acc_df""")
        con.execute("ALTER TABLE invoices ADD PRIMARY KEY (invoice_id)")
        con.execute("ALTER TABLE accounts ADD PRIMARY KEY (account_key)")
    finally:
        con.close()
    path.unlink(missing_ok=True)  # atomic-ish swap: never leave a half-built DB in place
    tmp.replace(path)


def build(cfg: Settings) -> dict:
    dq: dict = {}
    raw = load_raw(cfg.path("raw_csv"))
    dq["rows_in"] = len(raw)
    norm = normalize(raw, cfg)
    inv = derive_revenue(dedupe(raw, norm, cfg, dq))
    acc = build_accounts(inv)
    validate(inv, acc)

    dq.update({
        "rows_out": len(inv),
        "accounts_out": len(acc),
        "status_from_sign": int(inv["status_from_sign"].sum()),
        "emails_repaired": int(inv["email_repaired"].sum()),
        "emails_missing_or_invalid": int(inv["contact_email"].isna().sum()),
        "invoice_dates_ambiguous": int(inv["invoice_date_ambiguous"].sum()),
        "signup_dates_ambiguous": int(inv["signup_date_ambiguous"].sum()),
        "future_dated_invoices": int(inv["is_future_dated"].sum()),
        "amounts_not_reconciling": int((~inv["amount_reconciles"]).sum()),
        "fx_mode": cfg["fx"]["local_to_usd"],
        "account_key": cfg["account_key"],
        "status_counts": inv["status"].value_counts().to_dict(),
    })
    write_duckdb(inv, acc, cfg.path("duckdb"))
    report = cfg.path("dq_report")
    report.write_text(json.dumps(dq, indent=2, default=str), encoding="utf-8")
    return dq
