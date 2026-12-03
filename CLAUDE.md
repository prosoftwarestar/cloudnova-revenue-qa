# CLAUDE.md — how to work in this repo

This repo is a spec-driven build. **The specs in `/specs` are the source of truth;
code is generated from them.** If code and spec disagree, the code is wrong —
or the spec must be changed *first*, in its own edit, with a reason.

## Project in one line
Clean CloudNova's dirty invoice export into a trusted DuckDB model, then answer
plain-English finance questions by translating them to SQL and showing the SQL.

## Read before changing anything
1. `docs/BUSINESS_CONTEXT.md` — the customer's rules (revenue, MRR, statuses).
2. `specs/01_data_profile.md` — what the raw data *actually* looks like (evidence).
3. `specs/02_cleaned_schema.md` — target schema + every cleaning/dedup rule.
4. `specs/03_query_agent.md` — NL→SQL contract, guardrails, CLI.
5. `specs/04_evals.md` — eval cases and pass criteria.

## Hard rules
- Business parameters (list prices, FX, status/plan maps, as-of date) live in
  `config.yaml`. Never hardcode them in Python.
- Every cleaning rule in code must cite its spec rule id in a comment (e.g. `# R-DATE-2`).
- Numbers shown to the user must come from DuckDB query results, **never** from
  LLM-generated text. The LLM writes SQL; Python formats the result.
- Generated SQL must pass `app/guardrails.py` (single read-only SELECT, known
  tables only, row limit) before it touches the database.
- No secrets in the repo. Keys come from `.env` (see `.env.example`).
- Offline mode (no API key) must keep working — evals and CI rely on it.
- Keep the scope small: this is a ~1 hour take-home. Prefer a short "Next steps"
  note over building a feature.

## Commands
```bash
python -m app build            # raw CSV -> data/processed/cloudnova.duckdb + dq_report.json
python -m app ask "question"   # answer one question (shows SQL)
python -m app demo             # build + answer the 6 stakeholder questions
python -m evals                # eval harness, pass/fail table
python -m pytest -q            # unit tests for parsers/cleaning rules
```

## Style
- Python 3.11+, pandas for cleaning, DuckDB for storage/querying.
- Small pure functions for parsing (easy to unit-test), one module per stage.
- Fail loudly on unknown categories (unmapped plan/status) rather than guessing.
