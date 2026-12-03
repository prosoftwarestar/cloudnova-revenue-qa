"""Eval harness: python -m evals [--mode offline|llm|auto] [--only ID]"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from app.agent import Agent
from app.config import load_settings
from app.pipeline import build

HERE = Path(__file__).resolve().parent


def _numeric_cells(cols, row, hint):
    pairs = [(c, v) for c, v in zip(cols, row) if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if hint:
        hinted = [(c, v) for c, v in pairs if re.search(hint, c, re.IGNORECASE)]
        if hinted:
            return hinted
    return pairs


def _close(got, case) -> bool:
    exp, tol = case["expected"], case.get("tolerance", 0.0)
    got = abs(got) if case.get("absolute") else got
    if abs(got - exp) <= tol:
        return True
    return bool(case.get("allow_percent")) and abs(got - exp * 100) <= tol * 100


def check(case: dict, ans) -> tuple[bool, str]:
    kind = case["check"]
    if kind == "error":
        return ans.error is not None, (ans.error or "answered")[:60]
    if ans.error:
        return False, f"error: {ans.error[:60]}"
    if not ans.rows:
        return False, "no rows"
    cols, rows = ans.columns, ans.rows
    hint = case.get("column")
    if kind == "scalar":
        cells = _numeric_cells(cols, rows[0], hint)
        if not cells:
            return False, "no numeric cell"
        got = cells[0][1]
        return _close(got, case), f"{got}"
    if kind == "top_row":
        got = str(rows[0][0])
        return got.lower() == str(case["expected"]).lower(), got
    if kind == "row_value":
        for r in rows:
            if any(str(v).lower() == case["key"].lower() for v in r):
                cells = _numeric_cells(cols, r, hint)
                got = cells[0][1] if cells else None
                return (got is not None and _close(got, case)), f"{got}"
        return False, f"key {case['key']!r} not in result"
    if kind == "rowset_contains":
        got = {str(v).lower() for r in rows for v in r}
        missing = [e for e in case["expected"] if e.lower() not in got]
        return not missing, ("ok" if not missing else f"missing {missing}")
    if kind == "contains_text":  # expected string appears in the first (top-ranked) row
        hit = any(str(v).lower() == str(case["expected"]).lower() for v in rows[0])
        return hit, str(rows[0])[:60]
    if kind == "contains_number":
        nums = [v for r in rows for v in r if isinstance(v, (int, float)) and not isinstance(v, bool)]
        hit = any(_close(v, case) for v in nums)
        return hit, ("found" if hit else f"not in {nums[:6]}")
    raise ValueError(f"unknown check {kind}")


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m evals")
    p.add_argument("--mode", choices=["offline", "llm", "auto"], default="offline")
    p.add_argument("--only")
    args = p.parse_args(argv)

    cfg = load_settings()
    build(cfg)  # evals always run against a fresh build
    agent = Agent(cfg, args.mode)
    cases = yaml.safe_load((HERE / "cases.yaml").read_text(encoding="utf-8"))
    if args.only:
        cases = [c for c in cases if c["id"] == args.only]

    results, unexpected = [], 0
    for case in cases:
        if agent.mode not in case.get("modes", ["offline", "llm"]):
            results.append({"id": case["id"], "status": "SKIP", "got": f"{agent.mode} mode not applicable",
                            "expected": case.get("expected"), "latency_ms": 0, "route": "", "sql": "", "usage": None})
            continue
        ans = agent.ask(case["question"])
        ok, got = check(case, ans)
        expect_fail = case.get("expect") == "fail"
        status = {(True, False): "PASS", (False, False): "FAIL", (False, True): "XFAIL", (True, True): "XPASS"}[(ok, expect_fail)]
        unexpected += status in ("FAIL", "XPASS")
        results.append({"id": case["id"], "status": status, "got": got, "expected": case.get("expected"),
                        "latency_ms": ans.latency_ms, "route": ans.route, "sql": ans.sql, "usage": ans.usage})

    w = max(len(r["id"]) for r in results)
    print(f"\nmode={agent.mode}\n{'case'.ljust(w)}  result  latency  got")
    for r in results:
        print(f"{r['id'].ljust(w)}  {r['status']:<6}  {r['latency_ms']:>5}ms  {str(r['got'])[:70]}")
    counts = {s: sum(r["status"] == s for r in results) for s in ("PASS", "FAIL", "XFAIL", "XPASS", "SKIP")}
    print("\n" + "  ".join(f"{k}={v}" for k, v in counts.items()))
    ran = [r for r in results if r["status"] != "SKIP" and r["latency_ms"]]
    if ran:  # cost/latency measurement
        lat = sorted(r["latency_ms"] for r in ran)
        tok_in = sum((r["usage"] or {}).get("prompt_tokens") or 0 for r in ran)
        tok_out = sum((r["usage"] or {}).get("completion_tokens") or 0 for r in ran)
        print(f"latency p50={lat[len(lat) // 2]}ms max={lat[-1]}ms | tokens in={tok_in} out={tok_out} "
              f"(last attempt per case)")

    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / f"latest_{agent.mode}.json").write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    return 1 if unexpected else 0


if __name__ == "__main__":
    sys.exit(main())
