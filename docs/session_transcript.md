# Development session log

Chronological log of the Claude Code session that built this repo.
Prompts are edited for clarity and brevity; their substance is unchanged.
Tool output, file contents and secrets are omitted. Decisions and the reasons
for them are in [`prompt_log.md`](prompt_log.md).

---

## 1. Understand the brief and the data

**Prompt**
> Here are the take-home brief, `BUSINESS_CONTEXT.md` and `cloudnova_invoices.csv`.
> Analyze the brief and the documents, and tell me what we're being asked to deliver.

**Claude**
- Extracted the brief from the .docx and summarized the deliverables and rubric
  (spec-first, AI steering, evals with a known failure, production habits, README).
- Profiled the CSV before proposing a design: value counts per column,
  date-format patterns, duplicate structure, and a reconciliation of every
  amount against list price.
- Reported three issues the briefing does not mention: the FX direction is
  inverted, `account_id` is not a stable customer key, and some invoices are
  future-dated. Also confirmed the documented issues (category spellings,
  mixed dates, string amounts, nulls, malformed emails, full and near duplicates).
- Recommended **Track B**: all six stakeholder questions are aggregations, which
  retrieval-based Q&A handles poorly.

## 2. Raise the ambiguities with the client

**Prompt**
> Draft a short note to the client about the open questions.

**Claude** drafted a two-question note (FX direction; what counts as an
account) with the evidence for each and the default we would proceed with, so
the build was not blocked waiting for a reply. Smaller points (future-dated
invoices, duplicate resolution) were kept as our own documented decisions.
The note was sent; both defaults are switchable in `config.yaml`.

## 3. Build Track B, spec first

**Prompt**
> Proceed with Track B. Use OpenAI for the natural-language layer.

**Claude**
1. Wrote `CLAUDE.md` (working rules) and the `.claude/commands` helpers.
2. Wrote the specs before any code:
   `01_data_profile` (evidence) → `02_cleaned_schema` (rules `R-*`) →
   `03_query_agent` (CLI contract, guardrails, golden queries) → `04_evals`.
3. Moved every business parameter into `config.yaml`.
4. Implemented `parsing.py` and `pipeline.py` against the spec, citing rule ids.
   - First build failed: pandas 3 represents missing strings as `NaN`.
     Fixed once at load time rather than in each parser.
   - Corrected spec 01's future-dated count (63 rows dated 2027; 92 after the
     as-of date once deduplicated).
5. Implemented the query layer: guardrails, golden queries with an offline
   router, read-only DuckDB execution, OpenAI SQL generation with one retry,
   and the CLI (`build`, `ask`, `demo`).
6. Built the eval harness. Expected values come from
   `evals/derive_expected.py`, a separate pandas implementation that does not
   import `app/`. Both implementations agreed on every case.
7. The evals caught a routing bug: "net revenue after refunds" was sent to the
   refunds query. Fixed the route order and added a regression test.
8. Added unit tests (49), the architecture diagram, the README and a CI workflow.

## 4. Review status before submission

**Prompt**
> Is the task complete? What's still missing?

**Claude** listed what was verified and what was not: git history,
LLM mode not yet run against the API, `.claude/settings.json`, and the
client's reply.

## 5. Verify the LLM path

**Prompt**
> The OpenAI key is now available. Run the LLM evals, and make sure the
> `.claude/` configuration and the development history are presentable.

**Claude**
- Stored the key in a git-ignored `.env` and added a `.claude/settings.json`
  that denies the agent read access to `.env` and write access to `data/raw/`.
- First LLM run passed all seed cases. Because the seed questions are also the
  model's few-shot examples, this only showed that it could copy them.
  Added five generalization cases that are not in the examples, with expected
  values from the independent reference, and latency/token reporting in the runner.
- One generalization case failed: "how much cash did we actually collect in 2024"
  returned revenue net of refunds instead of paid revenue. Both readings are
  defensible, so the case was reworded to be unambiguous and the behaviour was
  recorded as a failure mode in the README.
- Final results: offline 11 pass + 1 expected failure; LLM 16 pass + 1 expected
  failure, p50 ≈ 10 s per question, ≈ 23k input / 10k output tokens per suite.

## 6. Prepare the repository

**Prompt**
> Set up the repository and organize the commit history by build stage.

**Claude** initialized git and grouped the work into commits in the order it was
built (scaffold → specs → pipeline → query layer → evals → CI → docs), then
checked the history for secrets before pushing.
