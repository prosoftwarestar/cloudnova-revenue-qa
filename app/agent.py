"""Question -> SQL -> rows -> answer (specs/03_query_agent.md)."""
from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal

from . import golden
from .config import Settings
from .db import QueryTimeout, describe_schema, run_query
from .guardrails import UnsafeSQLError, check_sql

# Refuse write intent before any routing, in every mode.
WRITE_INTENT = re.compile(r"\b(delete|drop|remove|update|insert|truncate|alter|modify|overwrite)\b", re.IGNORECASE)


@dataclass
class Answer:
    question: str
    mode: str
    route: str = ""
    sql: str = ""
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    answer: str = ""
    assumptions: list[str] = field(default_factory=list)
    latency_ms: int = 0
    error: str | None = None
    usage: dict | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def resolve_mode(cfg: Settings, requested: str | None) -> str:
    mode = (requested or cfg.agent_mode).lower()
    if mode == "auto":
        return "llm" if cfg.openai_api_key else "offline"
    if mode == "llm" and not cfg.openai_api_key:
        raise RuntimeError("llm mode needs OPENAI_API_KEY (see .env.example)")
    if mode not in ("offline", "llm"):
        raise ValueError(f"unknown mode {mode!r}")
    return mode


def _jsonable(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, date):
        return v.isoformat()
    return v


def _fmt(col: str, v) -> str:
    if v is None:
        return "—"
    if isinstance(v, float) and ("usd" in col or "revenue" in col or "mrr" in col):
        return f"${v:,.2f}"
    if isinstance(v, float) and "rate" in col:
        return f"{v:.1%}"
    return str(v)


def format_answer(cols: list[str], rows: list[list]) -> str:
    """Python (not the LLM) states the result, so every number is traceable to the SQL."""
    if not rows:
        return "No matching records."
    if len(rows) == 1 and len(cols) <= 3:
        return "; ".join(f"{c} = {_fmt(c, v)}" for c, v in zip(cols, rows[0]))
    widths = [max(len(c), *(len(_fmt(c, r[i])) for r in rows)) for i, c in enumerate(cols)]
    line = lambda vals: "  ".join(str(v).ljust(w) for v, w in zip(vals, widths))
    out = [line(cols), line("-" * w for w in widths)]
    out += [line(_fmt(c, v) for c, v in zip(cols, r)) for r in rows]
    return "\n".join(out)


def _supported_questions() -> str:
    return "\n".join(f"  - {g.example_question}" for g in golden.GOLDEN.values())


class Agent:
    def __init__(self, cfg: Settings, mode: str | None = None):
        self.cfg = cfg
        self.mode = resolve_mode(cfg, mode)
        self.db = cfg.path("duckdb")
        self.max_rows = cfg["agent"]["max_rows"]
        self.timeout = cfg["agent"]["sql_timeout_s"]
        self._gen = None
        self._system_prompt = None
        if self.mode == "llm":
            from .llm import SQLGenerator, build_system_prompt

            self._gen = SQLGenerator(cfg.openai_api_key, cfg.openai_model)
            self._system_prompt = build_system_prompt(describe_schema(self.db))

    def ask(self, question: str) -> Answer:
        t0 = time.perf_counter()
        ans = Answer(question=question, mode=self.mode)
        try:
            if not question or not question.strip():
                raise ValueError("empty question")
            if len(question) > 500:
                raise ValueError("question too long (max 500 chars)")
            if WRITE_INTENT.search(question):
                raise PermissionError("This assistant is read-only; it cannot change data.")
            if self.mode == "offline":
                self._ask_offline(question, ans)
            else:
                self._ask_llm(question, ans)
            ans.answer = format_answer(ans.columns, ans.rows)
        except (ValueError, PermissionError, LookupError, UnsafeSQLError, QueryTimeout, RuntimeError) as exc:
            ans.error = str(exc)
        ans.latency_ms = int((time.perf_counter() - t0) * 1000)
        return ans

    def _execute(self, sql: str, ans: Answer) -> None:
        safe = check_sql(sql, self.max_rows)
        cols, rows = run_query(self.db, safe, self.timeout)
        ans.sql = sql.strip()
        ans.columns = cols
        ans.rows = [[_jsonable(v) for v in r] for r in rows]

    def _ask_offline(self, question: str, ans: Answer) -> None:
        hit = golden.route(question)
        if hit is None:
            raise LookupError(
                "I can't answer that in offline mode. Supported questions:\n" + _supported_questions()
            )
        g, params = hit
        ans.route = f"golden:{g.id}"
        ans.assumptions = list(g.assumptions)
        self._execute(g.build_sql(params), ans)

    def _ask_llm(self, question: str, ans: Answer) -> None:
        import duckdb

        ans.route = "llm"
        err, sql = None, None
        for attempt in range(self.cfg["agent"]["llm_retries"] + 1):
            out = self._gen.generate(question, self._system_prompt, err, sql)
            ans.usage = out.pop("_usage", None)
            sql = (out.get("sql") or "").strip()
            ans.assumptions = [str(a) for a in out.get("assumptions") or []]
            if not sql:
                raise LookupError("Can't answer from this data: " + "; ".join(ans.assumptions or ["no reason given"]))
            try:
                self._execute(sql, ans)
                return
            except duckdb.Error as exc:  # guardrail errors are NOT retried — they are refusals
                err = str(exc).splitlines()[0]
                ans.sql = sql
        raise RuntimeError(f"generated SQL failed after retries: {err}")
