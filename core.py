"""Text-to-SQL core: prompts, safe execution, retry loop and result matching.

Two pipelines are compared on the same question bank:
  baseline  - raw CREATE TABLE schema, one shot, no examples, no retry
  hardened  - annotated schema with business definitions, worked examples,
              pre-flight validation (EXPLAIN) and a retry that feeds the
              database error back to the model
"""
from __future__ import annotations

import re
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Optional

MAX_ROWS = 500
QUERY_TIMEOUT_S = 5.0
MAX_RETRIES = 2

# --------------------------------------------------------------------------
# Database access: read-only, SELECT-only, row- and time-limited
# --------------------------------------------------------------------------

_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
}
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|reindex)\b", re.I)


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)

    def authorizer(action, *_):
        return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY

    conn.set_authorizer(authorizer)
    return conn


def raw_schema(conn: sqlite3.Connection) -> str:
    rows = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL").fetchall()
    return "\n\n".join(r[0] for r in rows)


class UnsafeSQL(Exception):
    pass


def check_sql(sql: str) -> str:
    s = sql.strip().rstrip(";").strip()
    if not s:
        raise UnsafeSQL("Empty query")
    if ";" in s:
        raise UnsafeSQL("Only one statement is allowed")
    if not re.match(r"^(select|with)\b", s, re.I):
        raise UnsafeSQL("Only SELECT queries are allowed")
    if _FORBIDDEN.search(s):
        raise UnsafeSQL("Query contains a forbidden keyword")
    return s


def run_sql(conn: sqlite3.Connection, sql: str, max_rows: int = MAX_ROWS):
    s = check_sql(sql)
    deadline = time.monotonic() + QUERY_TIMEOUT_S
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    try:
        cur = conn.execute(s)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(max_rows)
    finally:
        conn.set_progress_handler(None, 0)
    return cols, rows


def explain(conn: sqlite3.Connection, sql: str) -> None:
    """Pre-flight: compile the query without running it. Raises on bad SQL."""
    s = check_sql(sql)
    conn.execute("EXPLAIN " + s).fetchall()


# --------------------------------------------------------------------------
# Prompts
# --------------------------------------------------------------------------

SCHEMA_NOTES = """\
Database: a digital music store (SQLite). Tables and what they mean:

Customer(CustomerId, FirstName, LastName, Company, City, State, Country, Email, SupportRepId)
  - SupportRepId -> Employee.EmployeeId (the sales support agent who looks after the customer)
Employee(EmployeeId, FirstName, LastName, Title, ReportsTo, HireDate, City, Country)
  - ReportsTo -> Employee.EmployeeId (manager). Titles include 'General Manager',
    'Sales Manager', 'Sales Support Agent', 'IT Manager', 'IT Staff'.
Invoice(InvoiceId, CustomerId, InvoiceDate, BillingCity, BillingCountry, Total)
  - One row per order. Total is the order value in USD.
InvoiceLine(InvoiceLineId, InvoiceId, TrackId, UnitPrice, Quantity)
  - One row per track sold on an invoice. Line value = UnitPrice * Quantity.
Track(TrackId, Name, AlbumId, MediaTypeId, GenreId, Composer, Milliseconds, Bytes, UnitPrice)
Album(AlbumId, Title, ArtistId)    Artist(ArtistId, Name)
Genre(GenreId, Name)               MediaType(MediaTypeId, Name)
Playlist(PlaylistId, Name)         PlaylistTrack(PlaylistId, TrackId)

Business definitions:
  - "revenue" / "sales" / "spend" for customers, countries or time periods = SUM(Invoice.Total).
  - Revenue for tracks, albums, artists or genres = SUM(InvoiceLine.UnitPrice * InvoiceLine.Quantity).
  - "units sold" = SUM(InvoiceLine.Quantity).
  - Use BillingCountry for revenue by country; Customer.Country for where customers live.
  - A customer's or employee's "name" = FirstName || ' ' || LastName.

SQLite rules:
  - InvoiceDate is text 'YYYY-MM-DD HH:MM:SS'. Filter years with strftime('%Y', InvoiceDate) = '2012'
    and months with strftime('%Y-%m', InvoiceDate) = '2011-03'.
  - Track length is in milliseconds; minutes = Milliseconds / 60000.0.
  - Round money to 2 decimals. "Top N" questions need ORDER BY ... DESC LIMIT N.
  - "Never sold" means no matching InvoiceLine row (use NOT IN / NOT EXISTS / LEFT JOIN ... IS NULL).
"""

EXAMPLES = """\
Q: How many albums does each artist have? Show the top 3.
SQL: SELECT ar.Name, COUNT(*) AS albums FROM Album al JOIN Artist ar ON ar.ArtistId = al.ArtistId
     GROUP BY ar.ArtistId ORDER BY albums DESC LIMIT 3

Q: What was revenue per month in 2010?
SQL: SELECT strftime('%Y-%m', InvoiceDate) AS month, ROUND(SUM(Total), 2) AS revenue
     FROM Invoice WHERE strftime('%Y', InvoiceDate) = '2010' GROUP BY month ORDER BY month

Q: Which customers in Brazil have spent more than $35?
SQL: SELECT c.FirstName || ' ' || c.LastName AS customer, ROUND(SUM(i.Total), 2) AS spend
     FROM Customer c JOIN Invoice i ON i.CustomerId = c.CustomerId WHERE c.Country = 'Brazil'
     GROUP BY c.CustomerId HAVING SUM(i.Total) > 35
"""

INSTRUCTIONS = (
    "Write ONE read-only SQLite SELECT query that answers the question. "
    "Return only the SQL inside a ```sql code block, with no explanation."
)


def baseline_prompt(schema_sql: str, question: str) -> str:
    return f"{schema_sql}\n\nQuestion: {question}\n\n{INSTRUCTIONS}"


def hardened_prompt(question: str) -> str:
    return f"{SCHEMA_NOTES}\nWorked examples:\n{EXAMPLES}\nQuestion: {question}\n\n{INSTRUCTIONS}"


def retry_prompt(base: str, bad_sql: str, error: str) -> str:
    return (f"{base}\n\nYour previous query:\n```sql\n{bad_sql}\n```\nfailed with this error:\n{error}\n\n"
            "Fix it. " + INSTRUCTIONS)


def extract_sql(text: str) -> str:
    m = re.search(r"```(?:sql)?\s*(.*?)```", text, re.S | re.I)
    return (m.group(1) if m else text).strip().rstrip(";").strip()


# --------------------------------------------------------------------------
# Pipeline
# --------------------------------------------------------------------------

LLM = Callable[[str], str]  # prompt -> model text


@dataclass
class Answer:
    sql: str = ""
    cols: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    error: Optional[str] = None
    attempts: int = 0
    seconds: float = 0.0


def answer(question: str, conn: sqlite3.Connection, llm: LLM, mode: str = "hardened") -> Answer:
    t0 = time.monotonic()
    out = Answer()
    if mode == "baseline":
        prompt = baseline_prompt(raw_schema(conn), question)
        retries = 0
    else:
        prompt = hardened_prompt(question)
        retries = MAX_RETRIES
    base = prompt
    for attempt in range(retries + 1):
        out.attempts = attempt + 1
        out.sql = extract_sql(llm(prompt))
        try:
            if mode != "baseline":
                explain(conn, out.sql)
            out.cols, out.rows = run_sql(conn, out.sql)
            out.error = None
            break
        except (sqlite3.Error, UnsafeSQL) as e:
            out.error = f"{type(e).__name__}: {e}"
            prompt = retry_prompt(base, out.sql, out.error)
    out.seconds = time.monotonic() - t0
    return out


# --------------------------------------------------------------------------
# Result matching (execution accuracy)
# --------------------------------------------------------------------------

def _norm(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return round(float(v), 2)
    s = str(v).strip()
    try:
        return round(float(s), 2)
    except ValueError:
        return s.lower()


def _columns(rows, n):
    return [[_norm(r[i]) for r in rows] for i in range(n)]


def results_match(gold_rows, pred_rows) -> bool:
    """True when the prediction returns the same answer as the gold query.

    Row order is ignored. Extra columns in the prediction are allowed (e.g. it
    also shows the total next to the name). A gold "First Last" column also
    matches two predicted columns holding first and last name separately.
    """
    if len(gold_rows) != len(pred_rows):
        return False
    if not gold_rows:
        return True
    g_cols = _columns(gold_rows, len(gold_rows[0]))
    p_cols = _columns(pred_rows, len(pred_rows[0]))
    # candidate predicted columns, including "a b" concatenations of text pairs
    cands = list(p_cols)
    for i in range(len(p_cols)):
        for j in range(len(p_cols)):
            if i != j and all(isinstance(x, str) for x in p_cols[i] + p_cols[j]):
                cands.append([f"{a} {b}" for a, b in zip(p_cols[i], p_cols[j])])
    # each gold column must appear in the prediction; check row-wise alignment too
    chosen = []
    for g in g_cols:
        hit = next((c for c in cands if Counter(map(repr, c)) == Counter(map(repr, g))), None)
        if hit is None:
            return False
        chosen.append(hit)
    gold_tuples = Counter(tuple(map(repr, t)) for t in zip(*g_cols))
    pred_tuples = Counter(tuple(map(repr, t)) for t in zip(*chosen))
    return gold_tuples == pred_tuples


# --------------------------------------------------------------------------
# Claude client
# --------------------------------------------------------------------------

def claude_llm(api_key: str, model: str) -> LLM:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)

    def call(prompt: str) -> str:
        msg = client.messages.create(
            model=model, max_tokens=600, temperature=0,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")

    return call
