# Spec 03 — Natural-language query agent (contract)

## Goal
A finance user types a question in plain English and gets back:
the **answer**, the **SQL that produced it**, the **result rows**, and the
**assumptions** applied — so they can check it, not just trust it.

## Interface (CLI — single entry point `python -m app`)
| Command | Behaviour |
|---|---|
| `python -m app build` | Run the pipeline (spec 02). Prints DQ summary. |
| `python -m app ask "<question>" [--mode offline\|llm\|auto] [--json]` | Answer one question. Builds the DB first if missing. |
| `python -m app demo` | Build, then answer the six stakeholder questions. |

### Answer object (`--json` output)
```json
{
  "question": "str",
  "mode": "offline | llm",
  "route": "golden:<id> | llm",
  "sql": "SELECT ...",
  "columns": ["..."],
  "rows": [[...]],
  "answer": "human-readable summary built from rows",
  "assumptions": ["Only paid invoices count as revenue", "..."],
  "latency_ms": 123,
  "error": null
}
```
`error` is a message string when the question could not be answered; in that
case `sql`/`rows` may be empty. The CLI exits non-zero on error.

## Modes
- **offline** — no network. The question is matched (keyword rules) to one of
  the vetted *golden queries* below. No match → a clear "I can't answer that
  offline; here are the questions I support" error. Never guesses.
- **llm** — OpenAI chat model (`OPENAI_MODEL`, default `gpt-5-mini`) receives:
  the cleaned schema with column meanings, the business rules (R-REV, R-MRR,
  R-ACCT), and the golden queries as few-shot examples. It returns JSON
  `{"sql": ..., "assumptions": [...]}`. On a DuckDB error it is retried once with
  the error text (`agent.llm_retries`).
- **auto** — `llm` if `OPENAI_API_KEY` is set, otherwise `offline`.

## Guardrails (`app/guardrails.py`) — applied to every SQL string before execution
- G1 Exactly one statement; must start with `SELECT` or `WITH`.
- G2 Reject keywords: INSERT, UPDATE, DELETE, DROP, CREATE, ALTER, ATTACH,
  COPY, PRAGMA, INSTALL, LOAD, EXPORT, IMPORT, CALL, SET.
- G3 Reject file/URL table functions (`read_csv`, `read_parquet`, `'http`, …).
- G4 Only tables `invoices` and `accounts` may be referenced.
- G5 Wrap with an outer `LIMIT agent.max_rows`.
- G6 Database is opened **read-only** for querying.

## Answer formatting
Python, not the LLM, writes `answer` from the result: a single-cell result is
stated directly (money formatted as USD); multi-row results are shown as a table.
This keeps every number traceable to the SQL.

## Golden queries (vetted, used offline and as few-shot examples)
| id | Stakeholder question (BUSINESS_CONTEXT #) | Definition |
|---|---|---|
| `revenue_year` | #1 total recognized revenue in USD for paid invoices in YEAR | `SUM(amount_usd)` where `status='paid'` and `invoice_year=YEAR` and not future-dated. *Paid only*, refunds not netted, because the question says "paid invoices". |
| `net_revenue_year` | net recognized revenue in YEAR | `SUM(recognized_revenue_usd)` for the year (paid + refunds). |
| `revenue_month` | paid revenue in MONTH YEAR | as `revenue_year`, filtered to one calendar month. Subject to ambiguous-date risk (R-DATE-3) — the answer includes how many ambiguous-date invoices it contains. |
| `region_avg_mrr` | #2 region with highest average MRR per account | `AVG(current_mrr_usd)` over **active** accounts, grouped by account region, ordered desc. |
| `refunds_total` | #3 how much given back in refunds | `SUM(amount_usd)` where `status='refunded'` and not future-dated, reported as a positive amount + count. |
| `churn_by_plan` | #4 churn rate Enterprise vs Starter (all plans shown) | Per account plan (R-ACCT-2): `AVG(churned::INT)`, count. |
| `top_accounts` | #5 top 5 accounts by revenue, flag CSAT ≤ 2 | `accounts` ordered by `lifetime_revenue_usd` desc limit N, `csat_score <= 2` → flag. |
| `stuck_invoices` | #6 invoices stuck in pending/failed + exposed $ | Count and `SUM(amount_usd)` where status in (pending, failed), by status + total. Future-dated excluded. |

Parameters the offline router extracts: a 4-digit year (if absent, the revenue
queries return a per-year breakdown instead of guessing a year), and N for
"top N" (default 5).
