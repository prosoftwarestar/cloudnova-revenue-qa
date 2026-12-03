# How AI was used: decisions and course corrections

Built with **Claude Code**, steered by [`CLAUDE.md`](../CLAUDE.md) and the
specs in [`/specs`](../specs). The chronological session log is in
[`session_transcript.md`](session_transcript.md). This page records the
decisions that shaped the build, who made them, and where the AI's first answer
was not the final one.

## Working approach

1. **Evidence before rules.** The AI profiled the raw data before any design.
   Every cleaning rule in spec 02 points back to a finding in spec 01.
2. **Spec, then config, then code.** The specs were written first. `config.yaml`
   holds every business parameter they name. Code cites rule ids (`# R-DUP-2`).
3. **Numbers never come from the LLM.** The model writes SQL; Python formats the
   query result. This rule is in `CLAUDE.md` and enforced in `app/agent.py`.
4. **Evals are independent of the app.** Expected values come from a separate
   pandas implementation, so the app is never graded against itself.

## Key decisions

| Decision | Made by | Basis |
|---|---|---|
| Track B (pipeline + NL-to-SQL) over RAG | Proposed by Claude, approved | All six stakeholder questions are aggregations |
| Ask the client about FX direction and account identity, proceed on stated defaults | Proposed by Claude, approved and sent | Both change headline numbers; neither should block the build |
| OpenAI as the LLM provider | Developer | — |
| Offline golden-query mode alongside the LLM | Proposed by Claude, approved | Evals and CI must run without a key |
| FX: divide by the rate | Claude, from evidence | All 5,125 amounts equal `USD list × rate` (spec 01 F1) |
| Customer = `account_name` | Claude, from evidence | 3,815 ids vs 200 names (spec 01 F2) |
| Near-duplicate status precedence `refunded > void > failed > paid > pending` | Claude | Conservative revenue recognition; the $59,712 "paid wins" alternative is reported in the DQ report, not hidden |
| Independent reference implementation for eval expectations | Claude | Avoids the app grading itself |
| Generalization cases for LLM mode | Claude, after reviewing the first LLM run | Seed questions double as few-shot examples, so passing them proves little |

## Course corrections during the build

| What happened | Resolution |
|---|---|
| First pipeline run crashed: pandas 3 represents missing strings as `NaN`, not `None` | Normalized once at load (R-GEN-1) instead of in every parser |
| Spec 01 stated 63 future-dated invoices; after dedup and against the as-of date it is 92 | Spec corrected to state both figures |
| R-DATE-3 flagged `05-05-2024` as ambiguous although both readings agree | Rule tightened ("and differ"), test added |
| Rollup query ordered by an alias that shadowed a column | Rewritten with `GROUPING()` |
| **Eval caught a routing bug**: "net revenue after refunds" went to the refunds query | Route order fixed; covered by eval `q1b` and a router unit test |
| Month parser read the verb "may" as May | "May" only counts as a month when followed by a year; test added |
| First LLM eval run was 100% green | Not taken as proof. Added 5 out-of-example cases |
| LLM read "how much cash did we actually collect" as net of refunds | Ambiguous wording, not a model bug. Case reworded; behaviour recorded as a failure mode in the README |
| Agent write access to `.claude/settings.json` was restricted by the tool's safety mode | Shipped a deny-only settings file (no reading `.env`, no editing `data/raw/`) |

## Deliberately out of scope

UI, Docker, a vector store, subscription/MRR history and dbt. These are listed
under "What I'd do with another day" in the README.

## Commit history

The commits are grouped by build stage: scaffold, specs, pipeline, query layer,
evals, CI, docs. They were organized after the work was complete, so they are
not real-time checkpoints.
