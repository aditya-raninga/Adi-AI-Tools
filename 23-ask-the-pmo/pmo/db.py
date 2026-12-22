"""The local SQLite database and the read-only query gate.

Data goes in through build() (demo CSVs, your imported CSVs, the Jira reader) using a separate writable connection.
Every question is answered through run_query(), which:
1. checks the SQL text: one statement, starting with SELECT or WITH, none of the write or admin keywords;
2. opens the database file read-only (SQLite URI mode=ro) with PRAGMA query_only on;
3. installs an authorizer that allows only reads of allow-listed tables and a fixed list of functions, and denies
   everything else (ATTACH, PRAGMA, writes, temp tables, unknown functions), so even a cleverly written query cannot
   reach anything outside the schema;
4. stops a query after a step budget and returns at most max_rows rows.
"""
from __future__ import annotations

import csv
import io
import re
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SCHEMA: Dict[str, List[Tuple[str, str, str]]] = {
    "clients": [("client_id", "TEXT", "e.g. C01"), ("name", "TEXT", "client name"), ("industry", "TEXT", ""),
                ("account_manager", "TEXT", ""), ("monthly_retainer", "REAL", "USD per month"),
                ("contract_start", "TEXT", "YYYY-MM-DD"), ("contract_end", "TEXT", "YYYY-MM-DD")],
    "projects": [("project_id", "TEXT", "e.g. P101"), ("client_id", "TEXT", "-> clients"), ("name", "TEXT", ""),
                 ("status", "TEXT", "Active, On hold, Completed"), ("start_date", "TEXT", "YYYY-MM-DD"), ("due_date", "TEXT", "YYYY-MM-DD"),
                 ("budget", "REAL", "USD"), ("pm", "TEXT", "project manager")],
    "issues": [("issue_key", "TEXT", "Jira key"), ("project_id", "TEXT", "-> projects"), ("type", "TEXT", "Story, Bug, Task"),
               ("status", "TEXT", "To Do, In Progress, In Review, Done"), ("priority", "TEXT", "High, Medium, Low"),
               ("assignee", "TEXT", "-> people.person"), ("story_points", "REAL", ""), ("created", "TEXT", "YYYY-MM-DD"),
               ("resolved", "TEXT", "YYYY-MM-DD or empty"), ("sprint", "TEXT", "")],
    "time_entries": [("entry_id", "TEXT", ""), ("project_id", "TEXT", "-> projects"), ("person", "TEXT", "-> people.person"),
                     ("date", "TEXT", "YYYY-MM-DD"), ("hours", "REAL", ""), ("billable", "INTEGER", "1 or 0")],
    "invoices": [("invoice_id", "TEXT", ""), ("client_id", "TEXT", "-> clients"), ("project_id", "TEXT", "-> projects"),
                 ("issued", "TEXT", "YYYY-MM-DD"), ("due", "TEXT", "YYYY-MM-DD"), ("amount", "REAL", "USD"),
                 ("paid_date", "TEXT", "YYYY-MM-DD or empty"), ("status", "TEXT", "Paid, Open, Overdue")],
    "deals": [("deal_id", "TEXT", ""), ("company", "TEXT", "prospect or client"), ("stage", "TEXT", "Lead, Qualified, Proposal, Negotiation, Won, Lost"),
              ("amount", "REAL", "USD"), ("probability", "REAL", "0-100"), ("owner", "TEXT", ""), ("created", "TEXT", "YYYY-MM-DD"),
              ("expected_close", "TEXT", "YYYY-MM-DD"), ("last_activity", "TEXT", "YYYY-MM-DD"), ("next_step", "TEXT", "free text from the CRM")],
    "people": [("person", "TEXT", "name"), ("role", "TEXT", ""), ("team", "TEXT", ""), ("cost_rate", "REAL", "USD per hour"),
               ("bill_rate", "REAL", "USD per hour"), ("capacity_hours_week", "REAL", "")],
}
TABLES = set(SCHEMA)
FUNCTIONS = {"count", "sum", "avg", "min", "max", "total", "round", "abs", "coalesce", "ifnull", "nullif", "iif", "lower", "upper",
             "length", "substr", "substring", "trim", "ltrim", "rtrim", "replace", "instr", "date", "datetime", "julianday", "strftime",
             "printf", "format", "group_concat", "cast", "like", "glob", "typeof"}
FORBIDDEN = re.compile(r"\b(attach|detach|pragma|insert|update|delete|drop|create|alter|replace\s+into|vacuum|reindex|analyze|"
                       r"load_extension|readfile|writefile|edit|fts\d|savepoint|release|begin|commit|rollback|trigger)\b", re.I)
MAX_STEPS = 5_000_000


class QueryError(ValueError):
    pass


def schema_text() -> str:
    lines = []
    for t, cols in SCHEMA.items():
        lines.append(f"TABLE {t} (" + ", ".join(f"{c} {ty}" + (f" -- {note}" if note else "") for c, ty, note in cols) + ")")
    return "\n".join(lines)


def build(db_path: Path, csv_dir: Path) -> Dict[str, int]:
    """(Re)creates the database file from one CSV per table (missing files leave the table empty)."""
    tmp = db_path.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(str(tmp))
    counts = {}
    try:
        for t, cols in SCHEMA.items():
            con.execute(f"CREATE TABLE {t} (" + ", ".join(f"{c} {ty}" for c, ty, _ in cols) + ")")
            f = csv_dir / f"{t}.csv"
            rows = load_csv(t, f.read_text(encoding="utf-8")) if f.is_file() else []
            con.executemany(f"INSERT INTO {t} VALUES (" + ",".join("?" * len(cols)) + ")", rows)
            counts[t] = len(rows)
        con.commit()
    finally:
        con.close()
    tmp.replace(db_path)
    return counts


def load_csv(table: str, text: str) -> List[tuple]:
    """CSV rows for one table, in schema column order. Missing columns become NULL; numbers are converted."""
    cols = SCHEMA[table]
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    heads = {(h or "").strip().lower(): h for h in (reader.fieldnames or [])}
    if cols[0][0] not in heads:
        raise ValueError(f"{table}.csv needs at least the column {cols[0][0]}. Download the template to see the format.")
    out = []
    for r in reader:
        row = []
        for c, ty, _ in cols:
            v = (r.get(heads.get(c, ""), "") or "").strip() if c in heads else ""
            if v == "":
                row.append(None)
            elif ty in ("REAL", "INTEGER"):
                try:
                    row.append(float(v.replace(",", "").replace("$", "")) if ty == "REAL" else int(float(v)))
                except ValueError:
                    row.append(None)
            else:
                row.append(v[:300])
        out.append(tuple(row))
    return out


def check_sql(sql: str) -> str:
    """The text-level checks. Returns the cleaned single statement or raises QueryError."""
    s = (sql or "").strip()
    s = re.sub(r"--[^\n]*", " ", s)
    s = re.sub(r"/\*.*?\*/", " ", s, flags=re.S).strip()
    while s.endswith(";"):
        s = s[:-1].rstrip()
    if not s:
        raise QueryError("The query is empty.")
    if len(s) > 8000:
        raise QueryError("The query is too long.")
    if ";" in re.sub(r"'(?:[^']|'')*'", "''", s):
        raise QueryError("Only one statement is allowed.")
    if not re.match(r"(?is)^\s*(select|with)\b", s):
        raise QueryError("Only SELECT queries are allowed (a query must start with SELECT or WITH).")
    m = FORBIDDEN.search(re.sub(r"'(?:[^']|'')*'", "''", s))
    if m:
        raise QueryError(f"'{m.group(0).upper()}' is not allowed: queries are read-only.")
    return s


def _authorizer(action, arg1, arg2, dbname, source):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        return sqlite3.SQLITE_OK if (arg1 or "").lower() in TABLES else sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_OK if (arg2 or "").lower() in FUNCTIONS else sqlite3.SQLITE_DENY
    if action == getattr(sqlite3, "SQLITE_RECURSIVE", 33):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def readonly(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True, check_same_thread=False)
    con.execute("PRAGMA query_only = ON")
    con.set_authorizer(_authorizer)
    return con


def tables_in(sql: str) -> List[str]:
    found = []
    for m in re.finditer(r"\b(from|join)\s+([A-Za-z_][A-Za-z0-9_]*)", sql, re.I):
        t = m.group(2).lower()
        if t in TABLES and t not in found:
            found.append(t)
    return found


def run_query(db_path: Path, sql: str, max_rows: int = 500) -> dict:
    s = check_sql(sql)
    con = readonly(db_path)
    steps = {"n": 0}

    def progress():
        steps["n"] += 1
        return 1 if steps["n"] * 1000 > MAX_STEPS else 0

    con.set_progress_handler(progress, 1000)
    try:
        cur = con.execute(s)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(max_rows + 1)
    except sqlite3.Error as exc:
        msg = str(exc)
        if "not authorized" in msg or "prohibited" in msg:
            msg = "The query touches something outside the allowed tables and functions (not authorized)."
        elif "interrupted" in msg:
            msg = "The query took too long and was stopped."
        raise QueryError(msg)
    finally:
        con.close()
    truncated = len(rows) > max_rows
    rows = [list(r) for r in rows[:max_rows]]
    for r in rows:
        for i, v in enumerate(r):
            if isinstance(v, float):
                r[i] = round(v, 2)
    return {"sql": s, "columns": cols, "rows": rows, "truncated": truncated, "tables": tables_in(s)}


def insert_rows(db_path: Path, table: str, rows: List[tuple], replace: bool = True) -> None:
    """Writes imported data (separate, writable connection; never used for questions)."""
    if table not in TABLES:
        raise ValueError("unknown table")
    con = sqlite3.connect(str(db_path))
    try:
        if replace:
            con.execute(f"DELETE FROM {table}")
        con.executemany(f"INSERT INTO {table} VALUES (" + ",".join("?" * len(SCHEMA[table])) + ")", rows)
        con.commit()
    finally:
        con.close()


def counts(db_path: Path) -> Dict[str, int]:
    out = {}
    for t in SCHEMA:
        out[t] = run_query(db_path, f"SELECT COUNT(*) FROM {t}")["rows"][0][0]
    return out
