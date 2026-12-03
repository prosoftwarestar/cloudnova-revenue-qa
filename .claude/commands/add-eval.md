---
description: Add an eval case for a stakeholder question
argument-hint: "<question in plain English>"
---

Add an eval case for: $ARGUMENTS

1. Work out the expected answer **independently of the app**: write the
   computation in `evals/derive_expected.py` using pandas on the raw CSV and the
   rules in `specs/02_cleaned_schema.md`. Do not import from `app/`.
2. Run it and copy the value into `evals/cases.yaml` with a tolerance and a
   one-line `why` explaining which business rules the case exercises.
3. If you expect the app to get it wrong, set `expect: fail` and write the reason.
4. Run `python -m evals` and show the result table.
