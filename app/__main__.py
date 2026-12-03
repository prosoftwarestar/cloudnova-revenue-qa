"""CLI: python -m app {build|ask|demo}"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import load_settings

DEMO_QUESTIONS = [
    "What was our total recognized revenue in USD for paid invoices in 2024?",
    "Which region has the highest average MRR per account?",
    "How much have we given back in refunds?",
    "What's the churn rate among Enterprise accounts vs Starter?",
    "List the top 5 accounts by revenue, and flag any with CSAT <= 2.",
    "How many invoices are stuck in pending/failed and what's the exposed $?",
]


def _print_answer(ans, as_json: bool) -> None:
    if as_json:
        print(json.dumps(ans.to_dict(), indent=2, default=str))
        return
    print(f"\nQ: {ans.question}")
    print(f"   [mode={ans.mode} route={ans.route or '-'} {ans.latency_ms} ms]")
    if ans.error:
        print(f"   ERROR: {ans.error}")
        if ans.sql:
            print("   SQL tried:\n" + "\n".join("     " + l for l in ans.sql.splitlines()))
        return
    print("   SQL:\n" + "\n".join("     " + l for l in ans.sql.splitlines()))
    print("   Answer:\n" + "\n".join("     " + l for l in ans.answer.splitlines()))
    if ans.assumptions:
        print("   Assumptions:\n" + "\n".join(f"     - {a}" for a in ans.assumptions))


def _build(cfg) -> None:
    from .pipeline import build

    dq = build(cfg)
    print(f"Built {cfg.path('duckdb')}: {dq['rows_out']} invoices, {dq['accounts_out']} accounts "
          f"(from {dq['rows_in']} raw rows; {dq['exact_duplicates_dropped']} exact dupes, "
          f"{dq['near_duplicate_groups']} near-dupe groups). DQ report: {cfg.path('dq_report')}")


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m app", description="CloudNova revenue Q&A")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="clean raw CSV into DuckDB")
    a = sub.add_parser("ask", help="answer one question")
    a.add_argument("question")
    a.add_argument("--mode", choices=["offline", "llm", "auto"])
    a.add_argument("--json", action="store_true")
    d = sub.add_parser("demo", help="build + answer the stakeholder questions")
    d.add_argument("--mode", choices=["offline", "llm", "auto"])
    args = p.parse_args(argv)

    cfg = load_settings()
    try:
        if args.cmd == "build":
            _build(cfg)
            return 0

        from .agent import Agent

        if args.cmd == "demo" or not cfg.path("duckdb").exists():
            _build(cfg)
        agent = Agent(cfg, args.mode)
        if args.cmd == "ask":
            ans = agent.ask(args.question)
            _print_answer(ans, args.json)
            return 1 if ans.error else 0
        failures = 0
        for q in DEMO_QUESTIONS:
            ans = agent.ask(q)
            _print_answer(ans, False)
            failures += bool(ans.error)
        return 1 if failures else 0
    except Exception as exc:  # top-level: clean message, non-zero exit
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
