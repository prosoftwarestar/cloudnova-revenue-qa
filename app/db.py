"""Read-only query execution against the cleaned DuckDB file (guardrail G6)."""
from __future__ import annotations

import threading
from pathlib import Path

import duckdb


class QueryTimeout(RuntimeError):
    pass


def run_query(db_path: Path, sql: str, timeout_s: float) -> tuple[list[str], list[tuple]]:
    if not db_path.exists():
        raise FileNotFoundError(f"{db_path} not found — run `python -m app build` first")
    con = duckdb.connect(str(db_path), read_only=True)
    timer = threading.Timer(timeout_s, con.interrupt)
    timer.start()
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        return cols, rows
    except duckdb.InterruptException as exc:
        raise QueryTimeout(f"query exceeded {timeout_s}s") from exc
    finally:
        timer.cancel()
        con.close()


def describe_schema(db_path: Path) -> str:
    """Compact `table(col TYPE, ...)` listing used in the LLM prompt."""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        lines = []
        for (table,) in con.execute("SELECT table_name FROM information_schema.tables ORDER BY 1").fetchall():
            cols = con.execute(
                "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position",
                [table],
            ).fetchall()
            lines.append(f"{table}(" + ", ".join(f"{c} {t}" for c, t in cols) + ")")
        return "\n".join(lines)
    finally:
        con.close()
