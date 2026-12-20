"""Ask Your Data: a text-to-SQL demo with a built-in evaluation harness."""
import os
import time
from collections import defaultdict
from datetime import date

import pandas as pd
import streamlit as st

import core
from eval_bank import BANK

DB_PATH = os.path.join(os.path.dirname(__file__), "chinook.db")
SESSION_QUESTION_LIMIT = 25
DAILY_QUESTION_LIMIT = 400

st.set_page_config(page_title="Ask Your Data · text-to-SQL demo", page_icon="🔎", layout="wide")


def secret(name, default=None):
    try:
        return st.secrets.get(name, os.environ.get(name, default))
    except Exception:
        return os.environ.get(name, default)


API_KEY = (secret("ANTHROPIC_API_KEY") or "").strip()
MODEL = (secret("ANTHROPIC_MODEL") or "claude-haiku-5-5").strip()


@st.cache_resource
def get_conn():
    return core.connect(DB_PATH)


@st.cache_resource
def shared_state():
    # Shared across all visitors of this deployment: a daily cap that protects
    # the API key, and the last evaluation run so every visitor can see it.
    return {"day": date.today(), "count": 0, "eval": {}, "v": 2}


@st.cache_data(show_spinner=False, max_entries=500)
def cached_answer(question: str, mode: str, model: str):
    a = core.answer(question, get_conn(), core.claude_llm(API_KEY, model), mode)
    return a.sql, a.cols, a.rows, a.error, a.attempts, a.seconds


def spend_quota(n=1) -> bool:
    s = shared_state()
    if s["day"] != date.today():
        s["day"], s["count"] = date.today(), 0
    if s["count"] + n > DAILY_QUESTION_LIMIT:
        return False
    s["count"] += n
    return True


def auto_chart(df: pd.DataFrame):
    if df.shape[1] < 2 or len(df) < 2 or len(df) > 60:
        return
    num = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    txt = [c for c in df.columns if c not in num]
    if not num or not txt:
        return
    x, y = txt[0], num[0]
    # plain names: chart libraries choke on columns like "ROUND(SUM(Total), 2)"
    clean = lambda c: "".join(ch if ch.isalnum() else " " for ch in str(c)).strip() or "value"
    data = pd.DataFrame({"label": df[x].astype(str), clean(y): pd.to_numeric(df[y])}).set_index("label")
    looks_like_time = df[x].astype(str).str.match(r"^\d{4}(-\d{2})?$").all()
    (st.line_chart if looks_like_time else st.bar_chart)(data)


# ---------------------------------------------------------------------------

st.title("🔎 Ask Your Data")
st.caption(
    "Ask a question in plain English about a sample music-store business (customers, invoices, "
    "tracks, staff). Claude writes the SQL, it runs read-only, and you get the table and a chart. "
    "Built by Sathya Srivatsav Gadiyaram as a portfolio demo."
)

if not API_KEY:
    st.error("No ANTHROPIC_API_KEY is configured for this deployment.")
    st.stop()

tab_ask, tab_eval, tab_how = st.tabs(["Ask a question", "Accuracy evaluation", "How it works"])

with tab_ask:
    examples = [
        "Who are our top 5 customers by total spend?",
        "Show total revenue by year.",
        "Which sales support agent generated the most revenue?",
        "How many tracks have never been sold?",
    ]
    st.write("Try one:")
    cols = st.columns(len(examples))
    for c, ex in zip(cols, examples):
        if c.button(ex, width="stretch"):
            st.session_state["q"] = ex
    q = st.text_input("Your question", key="q", placeholder="e.g. Which genre sold the most units in 2012?")
    st.session_state.setdefault("asked", 0)
    if q:
        if st.session_state["asked"] >= SESSION_QUESTION_LIMIT:
            st.warning("You've reached this demo's question limit for one session.")
        elif not spend_quota():
            st.warning("This demo has reached its daily question limit. Please try again tomorrow.")
        else:
            st.session_state["asked"] += 1
            try:
                with st.spinner("Writing and running SQL…"):
                    sql, cols_, rows, err, attempts, secs = cached_answer(q.strip(), "hardened", MODEL)
            except Exception as e:
                st.error(f"The model call failed ({type(e).__name__}): {e}")
                st.stop()
            st.code(sql or "(no SQL)", language="sql")
            meta = f"{secs:.1f}s"
            if attempts > 1:
                meta += f" · fixed itself after {attempts - 1} failed attempt(s)"
            st.caption(meta)
            if err:
                st.error(f"Couldn't answer that one: {err}")
            else:
                df = pd.DataFrame(rows, columns=cols_)
                if df.empty:
                    st.info("The query ran but returned no rows.")
                else:
                    st.dataframe(df, width="stretch", hide_index=True)
                    auto_chart(df)

with tab_eval:
    st.write(
        f"A fixed bank of **{len(BANK)} questions**, each with a reference SQL query. A generated query "
        "counts as correct only if it returns the **same answer** as the reference (row order, extra "
        "columns and split first/last names are tolerated). Two pipelines are scored on the same "
        "questions and the same model:"
    )
    st.markdown(
        "- **Baseline**: raw table definitions only, one attempt.\n"
        "- **Hardened**: schema notes with business definitions, worked examples, a pre-flight check "
        "(EXPLAIN), and up to 2 retries that feed the database error back to the model."
    )
    state = shared_state()
    key = MODEL
    if key not in state["eval"]:
        st.info("No evaluation has been run on this deployment yet.")
        if st.button(f"Run evaluation ({len(BANK) * 2} questions)"):
            if not spend_quota(len(BANK) * 2):
                st.warning("Daily limit reached; try tomorrow.")
            else:
                results = []
                bar = st.progress(0.0)
                conn = get_conn()
                llm = core.claude_llm(API_KEY, MODEL)
                total = len(BANK) * 2
                for n, (mode, item) in enumerate((m, i) for m in ("baseline", "hardened") for i in BANK):
                    _, gold = core.run_sql(conn, item["sql"])
                    try:
                        a = core.answer(item["q"], conn, llm, mode)
                        ok = a.error is None and core.results_match(gold, a.rows)
                        results.append(dict(mode=mode, id=item["id"], cat=item["cat"], q=item["q"],
                                            ok=ok, sql=a.sql, error=a.error, attempts=a.attempts,
                                            seconds=round(a.seconds, 2)))
                    except Exception as e:  # API error etc.
                        results.append(dict(mode=mode, id=item["id"], cat=item["cat"], q=item["q"],
                                            ok=False, sql="", error=f"{type(e).__name__}: {e}",
                                            attempts=0, seconds=0))
                    bar.progress((n + 1) / total)
                api_failures = sum(1 for r in results if r["attempts"] == 0)
                if api_failures > len(results) // 2:
                    st.error(f"{api_failures} of {len(results)} model calls failed, so this run wasn't saved. "
                             f"First error: {next(r['error'] for r in results if r['attempts'] == 0)}")
                else:
                    state["eval"][key] = {"when": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
                                          "results": results}
                    st.rerun()
    else:
        run = state["eval"][key]
        df = pd.DataFrame(run["results"])
        st.caption(f"Model: `{MODEL}` · run at {run['when']}")
        acc = df.groupby("mode")["ok"].mean().mul(100).round(0)
        lat = df.groupby("mode")["seconds"].median().round(2)
        c1, c2, c3 = st.columns(3)
        c1.metric("Baseline accuracy", f"{acc.get('baseline', 0):.0f}%")
        c2.metric("Hardened accuracy", f"{acc.get('hardened', 0):.0f}%",
                  delta=f"{acc.get('hardened', 0) - acc.get('baseline', 0):+.0f} pts")
        c3.metric("Median time (hardened)", f"{lat.get('hardened', 0)}s")
        by_cat = (df.pivot_table(index="cat", columns="mode", values="ok", aggfunc="mean")
                  .mul(100).round(0).reindex(columns=["baseline", "hardened"]))
        st.subheader("Accuracy by category (%)")
        st.bar_chart(by_cat, stack=False)
        st.subheader("Every question")
        wide = df.pivot_table(index=["id", "cat", "q"], columns="mode", values="ok", aggfunc="first")
        wide = wide.reindex(columns=["baseline", "hardened"]).replace({True: "✅", False: "❌"}).reset_index()
        st.dataframe(wide, width="stretch", hide_index=True)
        if st.button("Re-run evaluation"):
            del state["eval"][key]
            st.rerun()
        with st.expander("Generated SQL and errors"):
            st.dataframe(df[["mode", "id", "q", "ok", "attempts", "seconds", "sql", "error"]],
                         width="stretch", hide_index=True)

with tab_how:
    st.markdown(
        """
**Pipeline (hardened mode)**
1. The question goes to Claude with schema notes: what each table means, how tables join, and
   business definitions (what "revenue", "units sold" and a person's "name" mean here).
2. A few worked examples show the house style (dates via `strftime`, rounding, top-N with `LIMIT`).
3. The SQL is checked before it runs: one statement, `SELECT`/`WITH` only, and `EXPLAIN` must compile it.
4. If it fails, the exact database error goes back to the model for up to 2 retries.
5. It runs on a **read-only** connection with an authorizer that denies anything but reads,
   a 5-second time limit and a 500-row cap.

**Why an evaluation harness first?** Without a fixed question bank you can't tell whether a prompt
change helped or just moved the errors around. Every change gets scored on the same questions,
split by category, so the next fix targets the biggest failure group.

**What would change for a real product:** retrieving only the relevant tables for large schemas,
per-customer data isolation, logging every question with its SQL and result for review, and growing
the question bank from real user questions.
"""
    )
    st.caption("Sample data: the open Chinook database (fictional music store).")
