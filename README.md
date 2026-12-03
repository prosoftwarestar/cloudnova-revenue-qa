# CloudNova Revenue Q&A — Track B (spec-driven pipeline + query agent)

**What it does, in one breath:** cleans CloudNova's messy invoice export into a
small trusted data model, then answers finance questions asked in plain English
by turning them into SQL — and **always shows the SQL and the assumptions**, so
the finance team can check an answer instead of taking it on faith.

```bash
pip install -r requirements.txt
python -m app demo          # builds the model and answers the 6 stakeholder questions
```
No API key needed for the demo (offline mode). With `OPENAI_API_KEY` in `.env`,
free-form questions are translated by an LLM — see [Modes](#modes).

## Answers to the stakeholder questions

| # | Question | Answer | How |
|---|---|---|---|
| 1 | Recognized revenue, **paid** invoices, 2024 | **$29,595,129.39** (890 invoices) | `status='paid'`, USD, dedup applied |
| 1b | Net revenue 2024 after refunds | $27,823,467.37 | paid + negative refunds |
| 2 | Region with highest avg MRR per account | **NA** — $8,864.71 (APAC $7,219.75, LATAM $5,041.00, EMEA $4,050.48) | active accounts, MRR from list price |
| 3 | Refunds given back | **$7,770,663.35** (288 invoices) | refunded + charged_back, all time |
| 4 | Churn rate Enterprise vs Starter | **18.4%** (9/49) vs **19.0%** (19/100); Pro 19.6% | account-level, latest status |
| 5 | Top 5 accounts by revenue, CSAT ≤ 2 flag | Oscorp Industries, Nakatomi Labs, Acme Partners, Prestige Partners, Umbrella Group — **none flagged** (Acme has no CSAT on record) | net recognized revenue |
| 6 | Stuck in pending/failed + exposure | **876 invoices, $26,230,065.99** (488 pending $14.52M, 388 failed $11.71M) | face value in USD |

Every number above is reproduced by an **independent** pandas implementation
(`evals/derive_expected.py`, does not import the app) and checked by `python -m evals`.

### Eval results (latest run)

| Mode | Cases | Result | Latency | Tokens (whole suite) |
|---|---|---|---|---|
| offline (golden queries) | 12 run, 5 LLM-only skipped | **11 PASS, 1 XFAIL** | ~25 ms | 0 |
| llm (`gpt-5-mini`) | 17 | **16 PASS, 1 XFAIL** | p50 ~10 s, max ~20 s | ~23k in / ~10k out |

The LLM suite includes 5 questions that are **not** in the model's few-shot
examples (a paraphrase with no keyword overlap, revenue by industry, EUR-only
revenue, active Enterprise MRR, annual-invoice counts) — they test whether it
learned the rules rather than copied the examples.

## Three things the data told us that the briefing didn't

These change the answers, so they are decisions, written into the spec — and
sent to the client as questions.

1. **Currency conversion runs the other way.** Every one of the 5,125 rows
   satisfies *local amount = USD list price × rate* exactly (e.g. 10 Starter
   seats, annual, EUR = 4,900 × 1.08 = 5,292.00). So USD = local **÷** rate.
   Reading "EUR→USD 1.08" literally (×) would report 2024 paid revenue as
   **$32.69M instead of $29.60M** (+10%). Switchable in `config.yaml`
   (`fx.local_to_usd`).
2. **`account_id` doesn't identify a customer.** 3,815 ids but only 200 account
   names; one name has up to 37 ids, one id spans up to 5 names. We treat
   `account_name` as the customer (switchable: `account_key`).
3. **Dates `NN-NN-YYYY` are day-first.** The first part exceeds 12 in 151 rows and
   the second never does. 81 invoice dates remain genuinely ambiguous (both ≤ 12)
   and are flagged. Also: 92 invoices are dated after today (up to July 2027) —
   flagged and excluded from revenue.

Full evidence: [`specs/01_data_profile.md`](specs/01_data_profile.md).

## The spec (written before the code)

| Spec | Purpose |
|---|---|
| [`specs/01_data_profile.md`](specs/01_data_profile.md) | What the raw data actually looks like — evidence for every rule |
| [`specs/02_cleaned_schema.md`](specs/02_cleaned_schema.md) | Target tables, types, constraints, and rules `R-*` (dedup, dates, FX, MRR, revenue) |
| [`specs/03_query_agent.md`](specs/03_query_agent.md) | CLI/JSON contract, modes, SQL guardrails, golden queries |
| [`specs/04_evals.md`](specs/04_evals.md) | How expected answers are derived, case format, the expected-fail case |

Code cites rule ids (`# R-DUP-2`), and the `/spec-check` command in
`.claude/commands/` audits code against spec.

## How it works

Raw CSV → `pipeline.py` (parse, normalize, dedupe, derive) → DuckDB (`invoices`,
`accounts`) + `dq_report.json` → `agent.py` (route or LLM → guardrails → read-only
query → answer). Diagram: [`docs/architecture.md`](docs/architecture.md).

### Modes
- **offline** (default without a key) — the question is matched to one of 8
  vetted "golden" queries. Unknown questions are refused with the list of
  supported ones. Deterministic, free, used by CI.
- **llm** (`AGENT_MODE=llm` or `auto` with a key) — OpenAI (`OPENAI_MODEL`,
  default `gpt-5-mini`) gets the live schema, the business rules, and the golden
  queries as examples, and returns SQL. If DuckDB rejects it, it gets one retry
  with the error.

In both modes: write-intent questions are refused, SQL must pass guardrails
(single SELECT/WITH, only `invoices`/`accounts`, no file/URL functions, row cap),
the DB is opened read-only with a timeout, and **the LLM never writes the
numbers** — Python formats them from query results.

### Commands
```bash
python -m app build                      # clean → data/processed/cloudnova.duckdb
python -m app ask "How much have we given back in refunds?"
python -m app ask "..." --mode llm --json
python -m app demo
python -m evals [--mode offline|llm]     # pass/fail table + latency/tokens, exit code 1 on regressions
python -m pytest -q                      # 49 unit/integration tests
```
Setup: Python 3.11+, `pip install -r requirements.txt`, optionally
`cp .env.example .env` and add `OPENAI_API_KEY`.

## Key decisions & trade-offs

| Decision | Why | Cost |
|---|---|---|
| Track B over RAG | All six questions are aggregations; retrieval of top-k chunks can't sum 5,000 rows correctly | No fuzzy "find me the invoice where…" search |
| DuckDB + pandas | Zero-infra, single file, real SQL for the LLM to target | Not multi-user |
| Golden queries + LLM | Stakeholder questions get vetted SQL; LLM covers the long tail and learns the rules from the examples | Two paths to maintain |
| Conflicting statuses: `refunded > void > failed > paid > pending` | Don't recognize revenue one system says didn't settle | 7 invoices; "paid wins" would add **$59,712** (in `dq_report.json`) |
| Account attributes from latest invoice | Region/plan/churn vary across an account's invoices | History of plan changes is not modelled |
| Unknown category values fail the build | A new status spelling shouldn't silently become "not revenue" | Build breaks until `config.yaml` is updated (intended) |

## Known limitations & failure modes (honest list)

- **Ambiguous dates move monthly numbers.** January 2024 paid revenue is
  $1,539,279.52 with our day-first rule and $1,420,184.52 if those dates are
  month-first. This is the eval case we **expect to fail** (`xfail_jan_2024_ambiguous_dates`).
  Yearly totals are barely affected (day/month swap keeps the year).
- **Two answers depend on open client questions** (FX direction, account key). If
  the client says otherwise, flip `config.yaml` and re-derive eval values.
- **"Active", "churn" and "MRR per account" are our definitions** (latest
  invoice per account). With no subscription start/end dates, churn timing and
  MRR history can't be computed.
- **Offline mode is narrow by design**: 8 question shapes, keyword routing.
  Paraphrases outside those keywords are refused, not guessed.
- **Ambiguous business terms are the main LLM failure mode, not SQL syntax.**
  Observed: "How much cash did we actually collect in 2024?" returned *net of
  refunds* ($27.82M) instead of paid revenue ($29.60M). Both readings are
  defensible. The returned assumptions said so, which is why every answer shows them.
- **LLM answers are non-deterministic.** The suite passed on two consecutive runs,
  but 17 cases is a small sample. It needs more paraphrases and repeated runs
  before trusting pass rates.
- LLM-generated SQL can be *valid but wrong* (e.g. forgetting the future-date
  filter). Showing the SQL + assumptions is the mitigation; `python -m evals --mode llm`
  is the measurement.
- **Latency ~10 s per LLM answer** (gpt-5-mini reasoning). Fine for an analyst
  tool, too slow for a chat UI; the offline golden path answers in ~25 ms.
- Email repair only fixes `_at_`; other malformed emails become NULL (285 invoices without a usable contact).

## What I'd do with another day
1. Grow the LLM eval set to ~50 paraphrases, run each 3× to measure flakiness, and add a "clarify" response for ambiguous terms like "cash collected".
2. Get answers on FX and account identity; add an account-mapping table if `account_id` is meant to be authoritative.
3. Model subscriptions (start/end per account) to get real MRR over time, churn dates and NRR.
4. Ask the source-system owners which system is authoritative for status, replacing the precedence rule.
5. Move cleaning to dbt models with tests mirroring the `R-*` rules.

## How AI was used
Built with Claude Code, steered by [`CLAUDE.md`](CLAUDE.md) (spec-first rules,
"numbers come from SQL, never from the LLM", config over hardcoding) and two
project commands in [`.claude/commands/`](.claude/commands/), and a
[`.claude/settings.json`](.claude/settings.json) that stops the agent from reading
`.env` or editing the raw data. History:
- [`docs/prompt_log.md`](docs/prompt_log.md): key decisions (who made them and why) and the course corrections during the build.
- [`docs/session_transcript.md`](docs/session_transcript.md): chronological session log, with prompts edited for clarity.

**Production touch (bonus):** GitHub Actions CI runs unit tests + offline evals on every push ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)); plus SQL guardrails and input validation.

## Repo layout
```
app/        pipeline.py parsing.py agent.py golden.py guardrails.py llm.py db.py config.py prompts/
specs/      01_data_profile 02_cleaned_schema 03_query_agent 04_evals
evals/      cases.yaml  derive_expected.py  __main__.py (runner)
tests/      parsing, guardrails/router, pipeline invariants
docs/       architecture.md  prompt_log.md  session_transcript.md  BUSINESS_CONTEXT.md
data/raw/   the provided CSV (processed output is git-ignored)
config.yaml business parameters      .env.example  runtime settings
```
