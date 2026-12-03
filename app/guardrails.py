"""SQL guardrails G1-G5 (specs/03_query_agent.md). G6 = read-only connection in db.py."""
from __future__ import annotations

import re

ALLOWED_TABLES = {"invoices", "accounts"}
FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|ATTACH|DETACH|COPY|PRAGMA|INSTALL|LOAD|EXPORT|IMPORT|CALL|SET|TRUNCATE|REPLACE\s+INTO)\b",
    re.IGNORECASE,
)
FILE_FUNCS = re.compile(r"\b(read_\w+|glob|sniff_csv|parquet_scan|csv_scan)\s*\(|'(https?|s3|gcs|file)://", re.IGNORECASE)
TABLE_REF = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][\w.]*)", re.IGNORECASE)
CTE_NAME = re.compile(r"(?:\bWITH\s+(?:RECURSIVE\s+)?|,\s*)([A-Za-z_]\w*)\s+AS\s*\(", re.IGNORECASE)


class UnsafeSQLError(ValueError):
    pass


def _strip_comments_and_strings(sql: str) -> str:
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def check_sql(sql: str, max_rows: int) -> str:
    """Validate and return a wrapped, row-limited SQL string. Raises UnsafeSQLError."""
    if not sql or not sql.strip():
        raise UnsafeSQLError("empty SQL")
    body = sql.strip().rstrip(";").strip()
    bare = _strip_comments_and_strings(body)

    if ";" in bare:  # G1
        raise UnsafeSQLError("only a single statement is allowed")
    if not re.match(r"^\s*(SELECT|WITH)\b", bare, re.IGNORECASE):
        raise UnsafeSQLError("query must start with SELECT or WITH")
    m = FORBIDDEN.search(bare)  # G2
    if m:
        raise UnsafeSQLError(f"forbidden keyword: {m.group(1).upper()}")
    if FILE_FUNCS.search(body):  # G3 (check raw body: URLs live inside strings)
        raise UnsafeSQLError("file / URL access is not allowed")

    ctes = {c.lower() for c in CTE_NAME.findall(bare)}
    for ref in TABLE_REF.findall(bare):  # G4
        name = ref.lower()
        if name in ctes or name.startswith("("):
            continue
        if name not in ALLOWED_TABLES:
            raise UnsafeSQLError(f"unknown table {ref!r}; allowed: {sorted(ALLOWED_TABLES)}")

    return f"SELECT * FROM (\n{body}\n) AS q LIMIT {int(max_rows)}"  # G5
