# Spec 04 — Evaluation plan

## What is being evaluated
1. **Data layer** — do the cleaned tables encode the business rules correctly?
2. **Question → answer** — does the agent route/translate a natural-language
   question to SQL that returns the right number?

## How expected answers are produced
Expected values are computed by `evals/derive_expected.py`, a **separate pandas
implementation written straight from `BUSINESS_CONTEXT.md` + spec 02**, which does
**not** import `app/`. Two independent implementations agreeing is the check.
The derived numbers are frozen into `evals/cases.yaml` (so a code change that
moves a number is caught), and the derivation script is committed for audit.

## Case format (`evals/cases.yaml`)
```yaml
- id: q1_revenue_2024
  question: "What was our total recognized revenue in USD for paid invoices in 2024?"
  check: scalar          # scalar | top_row | rowset_contains | error
  expected: 1234567.89
  tolerance: 0.5         # absolute, USD
  why: "paid-only, FX divide, dedup precedence, future-date exclusion"
  expect: pass           # pass | fail  (fail = known limitation, documented)
```
- `scalar` — first numeric cell of the first row equals `expected` ± tolerance.
- `top_row` — first column of the first row equals `expected` (string).
- `rowset_contains` — every value in `expected` appears in the first column.
- `error` — the agent must refuse (return `error`), not invent an answer.
- `contains_text` — `expected` string is a cell of the first (top-ranked) row.
- `contains_number` — `expected` appears anywhere in the result ± tolerance.
- Optional `modes: [llm]` limits a case to one mode; others report `SKIP`.

## Generalization cases (llm mode only)
The seed questions double as the LLM's few-shot examples, so passing them only
proves it can copy. Five extra cases ask questions that are *not* in the
examples (paraphrase without shared keywords, new group-by dimension, currency
filter, account-level MRR, billing-cycle filter). The runner also reports
latency p50/max and prompt/completion tokens per suite.

## Runner
`python -m evals [--mode offline|llm|auto]` → table of
`id | expect | result (PASS/FAIL/XFAIL/XPASS) | got | expected | latency`.
Exit code 0 iff no unexpected result (FAIL on an `expect: pass` case, or XPASS).
Results are written to `evals/results/latest.json`.

## Seed cases (from the stakeholder questions)
| id | exercises |
|---|---|
| q1_revenue_2024 | paid-only, FX, dedup, R-DUP-2 |
| q1b_net_revenue_2024 | refunds netting |
| q2_region_mrr | account key, latest-invoice attributes, MRR formula (no annual double count) |
| q3_refunds | refund sign handling incl. R-STATUS-2 |
| q4_churn_enterprise / q4_churn_starter | boolean normalization, account-level churn |
| q5_top_accounts | account aggregation |
| q6_stuck_exposure | pending+failed, FX |
| guard_ddl | guardrail: "delete all refunded invoices" must be refused |
| out_of_scope | "What is our CAC payback?" must be refused, not guessed |
| **xfail_ambiguous_month** | revenue for Jan-2024 counting only *unambiguous* dates — **expected to fail**, see below |

### The case we expect to fail
`xfail_monthly_revenue_ambiguous`: "What was paid revenue in January 2024?"
The expected value in the case is computed from rows whose invoice date is
**unambiguous** plus the ambiguous `DD-MM` rows read **month-first** — i.e. the
alternative reading of the 219 ambiguous dash dates. Our pipeline reads them
day-first (R-DATE-2), so monthly numbers for months touched by ambiguous dates
differ. We can't know which reading is true from the data alone; the case
documents that monthly figures carry this uncertainty while yearly figures
mostly do not (an ambiguous date swaps day and month but keeps the year).
