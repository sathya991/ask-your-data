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
Database: the sales system of a digital music store (SQLite, ERP-style names). Tables:

SO_HDR(DOC_NO, DOC_TYP, REF_DOC_NO, CUST_ID, DOC_DT, BILL_CNTRY_CD, NET_AMT)  - sales document headers
  - DOC_TYP: 'INV' = invoice, 'CRN' = credit note (a refund of invoice REF_DOC_NO).
  - NET_AMT is ALWAYS POSITIVE, including on credit notes.
SO_LN(DOC_NO, LN_NO, MAT_ID, QTY, UNIT_PRC)  - document lines; QTY is always positive too.
CUST_MST(CUST_ID, FST_NM, LST_NM, CO_NM, CITY, CNTRY_CD, REP_EMP_ID)  - customers
  - REP_EMP_ID -> EMP_MST.EMP_ID (the sales support agent who looks after the customer)
EMP_MST(EMP_ID, FST_NM, LST_NM, ROLE_CD, MGR_EMP_ID, HIRE_DT, CNTRY_CD)  - employees
  - MGR_EMP_ID -> EMP_MST.EMP_ID (their manager)
ROLE_MST(ROLE_CD, ROLE_DESC)  - GM General Manager, SM Sales Manager, SSA Sales Support Agent,
                                ITM IT Manager, ITS IT Staff
CNTRY_MST(CNTRY_CD, CNTRY_NM)  - ISO country codes -> names (e.g. 'US' -> 'USA', 'DE' -> 'Germany')
MAT_MST(MAT_ID, MAT_DESC, ALB_ID, GNR_CD, DUR_MS, LIST_PRC)  - materials = tracks
ALB_MST(ALB_ID, ALB_TTL, ART_ID)   ART_MST(ART_ID, ART_NM)   GNR_MST(GNR_CD, GNR_DESC)

Business rules:
  - Revenue / sales / spend = invoices MINUS credit notes:
      SUM(CASE WHEN DOC_TYP = 'CRN' THEN -NET_AMT ELSE NET_AMT END)
    Line-level revenue = SUM((CASE WHEN DOC_TYP = 'CRN' THEN -QTY ELSE QTY END) * UNIT_PRC); units sold likewise.
  - "Invoices" means DOC_TYP = 'INV' only. "Refunds" / "credit notes" means DOC_TYP = 'CRN'.
  - The fiscal year starts on 1 April: fiscal year 2012 = 20120401 to 20130331.
    Fiscal year of a date: CASE WHEN (DOC_DT / 100) % 100 >= 4 THEN DOC_DT / 10000 ELSE DOC_DT / 10000 - 1 END.
  - Show people as FST_NM || ' ' || LST_NM, countries by CNTRY_NM (join CNTRY_MST), genres by GNR_DESC.
  - Revenue by country uses BILL_CNTRY_CD; where customers are based uses CUST_MST.CNTRY_CD.

SQLite rules:
  - Dates (DOC_DT, HIRE_DT) are INTEGERS YYYYMMDD. Filter ranges with BETWEEN, e.g. 2012 = BETWEEN 20120101 AND 20121231.
    Month label: substr(DOC_DT, 1, 4) || '-' || substr(DOC_DT, 5, 2).
  - Round money to 2 decimals. "Top N" questions need ORDER BY ... DESC LIMIT N.
"""

EXAMPLES = """\
Q: What was revenue per month in calendar year 2010?
SQL: SELECT substr(h.DOC_DT, 1, 4) || '-' || substr(h.DOC_DT, 5, 2) AS month,
            ROUND(SUM(CASE WHEN h.DOC_TYP = 'CRN' THEN -h.NET_AMT ELSE h.NET_AMT END), 2) AS revenue
     FROM SO_HDR h WHERE h.DOC_DT BETWEEN 20100101 AND 20101231 GROUP BY month ORDER BY month

Q: Which customers in Canada have spent more than $35?
SQL: SELECT c.FST_NM || ' ' || c.LST_NM AS customer,
            ROUND(SUM(CASE WHEN h.DOC_TYP = 'CRN' THEN -h.NET_AMT ELSE h.NET_AMT END), 2) AS spend
     FROM CUST_MST c JOIN SO_HDR h ON h.CUST_ID = c.CUST_ID JOIN CNTRY_MST k ON k.CNTRY_CD = c.CNTRY_CD
     WHERE k.CNTRY_NM = 'Canada' GROUP BY c.CUST_ID HAVING spend > 35

Q: How many credit notes were issued in fiscal year 2010?
SQL: SELECT COUNT(*) FROM SO_HDR WHERE DOC_TYP = 'CRN' AND DOC_DT BETWEEN 20100401 AND 20110331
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
    if isinstance(v, float):
        return round(v, 2)
    s = str(v).strip()
    m = re.fullmatch(r"(?i)fy\s*-?\s*(\d{4})", s)          # "FY2012" -> 2012
    if m:
        return float(m.group(1))
    m = re.fullmatch(r"(\d{4})(\d{2})", s)                  # "201311" -> "2013-11"
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{m.group(1)}-{m.group(2)}"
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
    # a gold "first, last" pair may come back as one "first last" column
    if len(g_cols) == 2 and all(isinstance(x, str) for x in g_cols[0] + g_cols[1]):
        joined = [[f"{a} {b}" for a, b in zip(g_cols[0], g_cols[1])]]
        if results_match([tuple(r) for r in zip(*joined)], pred_rows):
            return True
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
            model=model, max_tokens=600,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")

    return call
