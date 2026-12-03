# Spec 02 — Cleaned schema & transformation rules

Input: `data/raw/cloudnova_invoices.csv` (read as all-string).
Output: DuckDB file `data/processed/cloudnova.duckdb` with tables `invoices`,
`accounts`, and view-free plain tables; plus `data/processed/dq_report.json`.
All parameters come from `config.yaml`. Rule ids (R-*) must appear in code comments.

## Pipeline order
1. Load raw as strings; strip whitespace on every cell (R-GEN-1).
2. Drop exact duplicate rows (R-DUP-1).
3. Parse/normalize every column (rules below). **Unknown category values raise**
   an error naming the column and value (R-GEN-2) — no silent `other` bucket.
4. Resolve near-duplicates on `invoice_id` (R-DUP-2, R-DUP-3).
5. Derive USD, MRR, revenue flags (R-FX, R-MRR, R-REV).
6. Validate (R-AMT-3, constraints below); write tables + DQ report.

## Rules

### General
- **R-GEN-1** Trim whitespace on all string cells; empty string → NULL.
- **R-GEN-2** Category mapping is case-insensitive against `config.yaml` maps;
  an unmapped non-null value is a hard error.

### Categories
- **R-PLAN-1** `plan` → `Starter | Pro | Enterprise` via `plan_map`
  (`Tier 1/2/3` = Starter/Pro/Enterprise, `Start`, `Professional`, `ENT`).
- **R-CYCLE-1** `billing_cycle` → `monthly | annual` via `billing_cycle_map`.
- **R-CYCLE-2** `months_billed` = 1 (monthly) or 10 (annual).
- **R-STATUS-1** `status` → `paid | pending | failed | refunded | void` via `status_map`.
- **R-STATUS-2** If `amount < 0` and the canonical status is not `refunded`,
  set status to `refunded` and flag `status_from_sign`. (A negative amount is a
  refund regardless of which source system's label won.)
- **R-PAY-1** `payment_method` → `credit_card | ach | wire | invoice | NULL`.
- **R-BOOL-1** `churned` → BOOLEAN via `boolean_map`.

### Dates
- **R-DATE-1** Accepted formats, tried in order:
  `YYYY-MM-DD`, `YYYY/MM/DD`, `MM/DD/YYYY`, `Mon D YYYY`, `DD-MM-YYYY`.
  Anything else is a hard error.
- **R-DATE-2** `NN-NN-YYYY` is **day-first** (evidence: spec 01 F3). Slash
  `NN/NN/YYYY` is **month-first**.
- **R-DATE-3** A dash date whose day and month are both ≤ 12 and differ sets
  `invoice_date_ambiguous` / `signup_date_ambiguous` = TRUE.
- **R-DATE-4** `is_future_dated` = `invoice_date > as_of_date`.

### Amounts & money
- **R-AMT-1** Parse `amount`: strip `$ € £`, trailing ` USD|EUR|GBP`, thousands
  commas; keep sign. Result `amount_local` DOUBLE.
- **R-AMT-2** If the amount embeds a currency (symbol or code) that differs from
  `currency`, hard error.
- **R-FX-1** `amount_usd = amount_local / rate[currency]` when
  `fx.local_to_usd = divide` (default; spec 01 F1), else `× rate`.
- **R-AMT-3** `expected_amount_usd = list_price × seats × (1 − discount_pct/100)
  × months_billed`. `amount_reconciles` = `|abs(amount_usd) − expected_amount_usd| ≤ 1.0`.
  Count of non-reconciling rows is reported in the DQ report (expected 0).

### Contacts
- **R-EMAIL-1** Replace `_at_` with `@` (flag `email_repaired`). After repair, a
  value not matching `^[^@\s]+@[^@\s]+\.[^@\s]+$` → NULL (flag `email_invalid`).

### Deduplication
- **R-DUP-1** Exact duplicate raw rows (after R-GEN-1) → keep one.
- **R-DUP-2** Rows sharing `invoice_id` after R-DUP-1 are near-duplicates. Keep
  one row, chosen by canonical status using `status_precedence`
  (`refunded > void > failed > paid > pending`). Rationale: finance should not
  recognize revenue that one source system says didn't settle; `paid` beats
  `pending` because pending is an earlier lifecycle state.
- **R-DUP-3** The kept row gets `had_status_conflict = TRUE` when the group's
  canonical statuses differ. The DQ report lists the revenue impact of R-DUP-2
  versus the alternative "paid wins" rule.

### Accounts
- **R-ACCT-1** Customer identity = `account_name` (config `account_key`).
  `account_id` is kept on invoices as `source_account_id` for traceability.
- **R-ACCT-2** Account attributes (`region`, `industry`, `plan`, `billing_cycle`,
  `seats`, `discount_pct`, `churned`, `csat_score`) are taken from the account's
  **latest non-future invoice** (ties → highest `invoice_id`).
- **R-ACCT-3** `signup_date` = earliest signup date seen for the account.

### Derived metrics
- **R-MRR-1** Invoice-level `mrr_usd = list_price × seats × (1 − discount_pct/100)`
  — same for monthly and annual (annual is *not* divided from the lump sum).
- **R-MRR-2** Account-level `current_mrr_usd` = `mrr_usd` of the latest
  non-future invoice. If that invoice's status is `void` or `refunded`, or the
  account is churned, `current_mrr_usd` = 0 and `is_active` = FALSE.
- **R-REV-1** `is_recognized` = status ∈ {`paid`, `refunded`} AND NOT `is_future_dated`.
- **R-REV-2** `recognized_revenue_usd` = `amount_usd` if `is_recognized` else 0.
  (Refunds are negative, so summing nets them out.)

## Table: `invoices` (one row per `invoice_id`)
| column | type | constraint / note |
|---|---|---|
| invoice_id | VARCHAR | PK, NOT NULL |
| account_key | VARCHAR | NOT NULL, FK → accounts |
| account_name | VARCHAR | NOT NULL |
| source_account_id | VARCHAR | raw `account_id` |
| contact_email | VARCHAR | NULL if missing/invalid |
| region | VARCHAR | NA/EMEA/APAC/LATAM |
| industry | VARCHAR | nullable |
| plan | VARCHAR | Starter/Pro/Enterprise |
| billing_cycle | VARCHAR | monthly/annual |
| months_billed | INTEGER | 1 or 10 |
| seats | INTEGER | > 0 |
| currency | VARCHAR | USD/EUR/GBP |
| amount_local | DOUBLE | signed |
| amount_usd | DOUBLE | signed |
| discount_pct | DOUBLE | 0–100 |
| status | VARCHAR | paid/pending/failed/refunded/void |
| payment_method | VARCHAR | nullable |
| signup_date | DATE | NOT NULL |
| invoice_date | DATE | NOT NULL |
| invoice_year | INTEGER | from invoice_date |
| churned | BOOLEAN | as recorded on this invoice |
| csat_score | INTEGER | 1–5, nullable |
| support_tickets | INTEGER | ≥ 0 |
| list_price_usd | DOUBLE | |
| mrr_usd | DOUBLE | R-MRR-1 |
| expected_amount_usd | DOUBLE | R-AMT-3 |
| amount_reconciles | BOOLEAN | R-AMT-3 |
| is_future_dated | BOOLEAN | R-DATE-4 |
| is_recognized | BOOLEAN | R-REV-1 |
| recognized_revenue_usd | DOUBLE | R-REV-2 |
| had_status_conflict | BOOLEAN | R-DUP-3 |
| status_from_sign | BOOLEAN | R-STATUS-2 |
| invoice_date_ambiguous | BOOLEAN | R-DATE-3 |
| signup_date_ambiguous | BOOLEAN | R-DATE-3 |
| email_repaired | BOOLEAN | R-EMAIL-1 |

## Table: `accounts` (one row per `account_key`)
| column | type | note |
|---|---|---|
| account_key | VARCHAR | PK |
| account_name | VARCHAR | |
| region, industry, plan, billing_cycle | VARCHAR | R-ACCT-2 |
| seats | INTEGER | R-ACCT-2 |
| discount_pct | DOUBLE | R-ACCT-2 |
| churned | BOOLEAN | R-ACCT-2 |
| csat_score | INTEGER | R-ACCT-2, nullable |
| signup_date | DATE | R-ACCT-3 |
| latest_invoice_date | DATE | |
| current_mrr_usd | DOUBLE | R-MRR-2 |
| is_active | BOOLEAN | R-MRR-2 |
| n_invoices | INTEGER | |
| n_source_account_ids | INTEGER | how many raw ids collapsed into this account |
| lifetime_revenue_usd | DOUBLE | sum of recognized_revenue_usd |
| total_support_tickets | INTEGER | |

## DQ report (`dq_report.json`)
Counts per rule: rows in, exact dupes dropped, near-dupe groups, conflicts by
status pair, status_from_sign, emails repaired/invalid, ambiguous dates,
future-dated invoices, non-reconciling amounts, rows out, accounts out, and
`revenue_impact_paid_wins_usd` (R-DUP-3 sensitivity).
