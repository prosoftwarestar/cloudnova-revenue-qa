# How the AI was configured for this repo

| File | Purpose |
|---|---|
| [`../CLAUDE.md`](../CLAUDE.md) | Project instructions loaded into every Claude Code session: specs are the source of truth, cite rule ids, config over hardcoding, numbers only from SQL, offline mode must keep working, keep scope small. |
| [`settings.json`](settings.json) | Guardrails on the agent itself: it may not read `.env` (secrets) or modify `data/raw/` (source data is immutable). |
| [`commands/spec-check.md`](commands/spec-check.md) | `/spec-check`: audits code against `specs/02_cleaned_schema.md` rule by rule and reports drift. Read-only. |
| [`commands/add-eval.md`](commands/add-eval.md) | `/add-eval <question>`: adds an eval case whose expected value is derived independently of `app/`. |

Session history: [`docs/prompt_log.md`](../docs/prompt_log.md) (decisions and
course corrections) and [`docs/session_transcript.md`](../docs/session_transcript.md)
(chronological session log).
