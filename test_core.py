"""Offline tests: no API key needed. Run: python -m pytest -q"""
import sqlite3

import pytest

import core
from eval_bank import BANK

DB = "chinook.db"


@pytest.fixture(scope="module")
def conn():
    return core.connect(DB)


@pytest.mark.parametrize("item", BANK, ids=lambda i: str(i["id"]))
def test_gold_sql_runs_and_returns_rows(conn, item):
    cols, rows = core.run_sql(conn, item["sql"])
    assert rows, f"gold query {item['id']} returned nothing"


@pytest.mark.parametrize("item", BANK, ids=lambda i: str(i["id"]))
def test_gold_matches_itself(conn, item):
    _, rows = core.run_sql(conn, item["sql"])
    assert core.results_match(rows, rows)


def test_perfect_model_scores_100(conn):
    by_q = {i["q"]: i["sql"] for i in BANK}
    llm = lambda p: "```sql\n" + by_q[p.split("Question: ")[1].split("\n")[0]] + "\n```"
    for item in BANK:
        a = core.answer(item["q"], conn, llm, "hardened")
        _, gold = core.run_sql(conn, item["sql"])
        assert a.error is None and core.results_match(gold, a.rows)


@pytest.mark.parametrize("sql", [
    "DELETE FROM Customer", "DROP TABLE Customer", "UPDATE Track SET Name='x'",
    "SELECT 1; DROP TABLE Album", "PRAGMA table_info(Customer)", "ATTACH 'x.db' AS x",
    "INSERT INTO Genre VALUES (99,'x')",
])
def test_writes_are_blocked(conn, sql):
    with pytest.raises((core.UnsafeSQL, sqlite3.Error)):
        core.run_sql(conn, sql)


def test_connection_is_read_only_even_if_check_bypassed(conn):
    with pytest.raises(sqlite3.Error):
        conn.execute("DELETE FROM Genre")


def test_retry_feeds_error_back(conn):
    calls = []

    def llm(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return "```sql\nSELECT COUNT(*) FROM Customers\n```"  # wrong table name
        assert "no such table" in prompt
        return "```sql\nSELECT COUNT(*) FROM Customer\n```"

    a = core.answer("How many customers?", conn, llm, "hardened")
    assert a.error is None and a.rows == [(59,)] and a.attempts == 2


def test_baseline_does_not_retry(conn):
    a = core.answer("How many customers?", conn, lambda p: "SELECT COUNT(*) FROM Customers", "baseline")
    assert a.error and a.attempts == 1


def test_match_tolerates_extra_columns_order_and_split_names():
    gold = [("Helena Holý",), ("Richard Cunningham",)]
    pred = [("Richard", "Cunningham", 47.62), ("Helena", "Holý", 49.62)]
    assert core.results_match(gold, pred)
    assert not core.results_match(gold, [("Helena", "Holý", 1)])
    assert core.results_match([(523.06,)], [("523.0600000001",)])
