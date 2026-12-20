# Ask Your Data: text-to-SQL with an evaluation harness

Ask a business question in plain English. Claude writes the SQL, it runs on a read-only
connection, and you get the table and a chart. A built-in evaluation page scores the
pipeline on a fixed bank of 30 questions, comparing a naive baseline with a hardened version.

Built by Sathya Srivatsav Gadiyaram as a portfolio demo. Sample data: the open
[Chinook](https://github.com/lerocha/chinook-database) database (a fictional music store).

## What it shows

- **Text-to-SQL with Claude.** Schema notes with business definitions ("revenue", "units sold"),
  worked examples, and SQLite date rules.
- **Hardening.** Single-statement `SELECT`/`WITH` only, an `EXPLAIN` pre-flight check, and up to
  2 retries that feed the exact database error back to the model.
- **Safety.** Read-only SQLite connection, an authorizer that denies anything but reads, a
  5-second query time limit, a 500-row cap, and per-session and daily question limits to protect the API key.
- **Evaluation.** Execution accuracy on 30 questions in 8 categories (lookups, aggregation, joins,
  dates, ranking, multi-join, thresholds, tricky cases), baseline vs hardened, with per-question SQL and errors.

## Run locally

```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # add your key
streamlit run app.py
```

Offline tests (no API key needed): `pip install pytest && python -m pytest -q`

## Files

- `app.py` - the Streamlit app (Ask, Accuracy evaluation, How it works)
- `core.py` - prompts, safe execution, retry loop, result matching
- `eval_bank.py` - the 30 questions with reference SQL
- `test_core.py` - offline tests: reference queries, write-blocking, retry, matching
