---
description: Audit the code against the specs and report drift
---

Read every file in `specs/` and every module in `app/`.

For each rule id in `specs/02_cleaned_schema.md` (R-*), find the code that
implements it (search for the rule id in comments). Produce a table:

| Rule | Implemented in | Matches spec? | Notes |

Then list:
- rules with no implementation,
- code behaviour with no rule (undocumented logic),
- config values hardcoded in Python instead of `config.yaml`.

Do not change any code. Report only.
