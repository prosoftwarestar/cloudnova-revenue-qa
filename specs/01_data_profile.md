# Spec 01 — Raw data profile (evidence before rules)

Profiled `data/raw/cloudnova_invoices.csv` before writing any cleaning rule, so
that every rule in `02_cleaned_schema.md` is backed by what the data actually does,
not only by what `BUSINESS_CONTEXT.md` says.

**Shape:** 5,125 rows × 19 columns. 5,000 distinct `invoice_id`.

## Confirmed from the briefing
| Issue | Evidence |
|---|---|
| Plan variants | 17 spellings incl. leading/trailing spaces (1,023 rows): `starter`, ` Starter`, `Start`, `Tier 1`, `PRO`, `Professional`, `Tier 2`, `ENT`, `Tier 3`, … |
| Billing cycle | `Monthly`, `monthly`, `Annual`, `annual`, `annually`, `yearly` |
| Status variants | 25 spellings, all covered by the briefing's table |
| Payment method | `ACH/ach`, `credit_card/Credit Card`, `wire/Wire Transfer`, `invoice`, blank (637) |
| Booleans | `churned` ∈ `0,N,FALSE,false,No` / `1,Y,TRUE,true,Yes` |
| Nulls | `industry` blank 422, `csat_score` blank 623, `contact_email` blank or `_at_` 434 |
| Full duplicates | 82 rows identical to another row |
| Near-duplicates | 43 `invoice_id`s with 2 rows that differ **only in `status`** (after removing full dupes) |
| Amount formats | `4900.00`, `$4,900.00`, `31432`, `4,165.00 USD`, `€529.20`, `£9,999.99`, `$-4,900.00` — all parse; embedded symbol/code always agrees with `currency` (0 mismatches) |

## Findings NOT in the briefing (these drive decisions)

### F1 — FX direction is the inverse of the briefing's wording
Every one of the 5,125 rows satisfies, to within 1 unit of currency:

```
|amount| = list_price[plan] × seats × (1 − discount_pct/100) × months_billed × rate[currency]
         with rate = {USD: 1, EUR: 1.08, GBP: 1.27}
```
e.g. Starter, 10 seats, annual, EUR → `5292.00` = 4,900 × 1.08.
So the generator produced *local = USD × rate*. Recovering USD therefore means
**dividing** by the rate. Reading "EUR→USD 1.08" literally (multiply) would
overstate EUR rows by ~17% (1.08²) and GBP rows by ~61% (1.27²).
→ Decision R-FX-1. Question sent to the client.

### F2 — `account_id` is not a stable customer key
- 3,815 distinct `account_id`, but only **200** distinct `account_name`.
- Each name appears under 13–37 different ids; one id maps to up to 5 names
  (in different regions/plans).
- `(account_id, account_name)` gives 4,992 combos ≈ one per invoice.
- Within the same `account_id`, `churned` conflicts for 334 ids.
→ Decision R-ACCT-1: the customer is `account_name`. Question sent to the client.

### F3 — Ambiguous `NN-NN-YYYY` dates are day-first
- `NN-NN-YYYY` (dash): first part > 12 in 151 invoice / 162 signup rows; second
  part > 12 in **0** rows → the format is `DD-MM-YYYY`.
- `NN/NN/YYYY` (slash): second part > 12 in 786 rows, first part never → `MM/DD/YYYY`.
- 88 invoice-date and 131 signup-date dash values have both parts ≤ 12: genuinely
  ambiguous, parsed day-first for consistency and **flagged**.
- With these rules all 10,250 dates parse; no invoice precedes its signup date.
→ Rules R-DATE-1..3.

### F4 — Future-dated invoices
Invoice dates run 2021-01-19 … **2027-07-23**. 63 rows are dated 2027; after
dedup, 92 invoices fall after the as-of date 2026-12-03. Paid invoices cannot be
in the future.
→ Rule R-DATE-4: flag, exclude from recognized revenue.

### F5 — Near-duplicate status conflicts
Of the 43 conflicting pairs: 27 are two spellings of `paid` (harmless), 7 are
`paid` vs `pending/in_review`, 7 are `paid` vs `void/cancelled/failed/error`,
2 are `paid` vs `refunded`. The amount is identical within every pair. In both refund pairs the amount is **negative** on
both rows, i.e. the "paid" row is the stale one.
Two rows overall have a negative amount with a `paid`-family status; both belong
to those refund pairs.
→ Rules R-DUP-1..3, R-STATUS-2.

### F6 — Every invoice reconciles to list price
Because F1's identity holds for every row, there are no amount outliers to
quarantine. MRR derived from list price equals the invoice amount
÷ (months × rate). The pipeline still checks this (R-AMT-3) so a future export
that breaks it is caught.
