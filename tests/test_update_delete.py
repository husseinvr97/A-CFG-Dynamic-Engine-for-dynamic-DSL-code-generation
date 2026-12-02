"""
Regression tests for UPDATE and DELETE actually executing.

p_update and p_delete (app/compiler/yacc.py) used to compile to no Python
code at all - both set p[0] = None unconditionally, so an UPDATE or DELETE
query parsed without a syntax error but ran as a complete no-op: nothing
in the destination ever changed, and because compile_to_python only wraps
its result in Success/Failure when the parsed result is not None, calling
it on a bare UPDATE/DELETE query didn't even return a Failure - it
returned a bare None, which breaks the very first .unwrap()-style call
any caller makes against it.

Real execution (per format, flat files and a SQL database alike): read
the whole table, compute which rows the WHERE clause matches by reusing
apply_filtering - the exact same FILTER mechanism SELECT's WHERE already
uses - set each SET column's new value on just those matching rows (for
UPDATE) or keep only the non-matching rows (for DELETE), and write the
resulting whole table back with mode='overwrite' (never 'append' - the
result here is the complete table, not merely a changed/added subset).

Covers both ends: the generated code end to end for every supported flat
format plus SQLite, and the two bugs found and fixed alongside the main
one:
  - p_assigns built an assigns list with list.extend() (which mutates in
    place and returns None), so "SET a = 1, b = 2" silently produced
    `assigns = None` instead of both assignments.
  - HTMLFlatData.extract() required a "|N" table-number suffix
    unconditionally, which made it impossible for UPDATE/DELETE (unlike
    INSERT, which never reads its destination back) to read an
    HTML destination written the way INSERT writes one, with no suffix
    at all.

Run with:  pytest tests/test_update_delete.py
"""

import sqlite3

import pandas as pd
import pytest

from app.core.result_monad import Success
from app.etl.controllers import compile_to_python, execute_python_code


def run_query(query):
    result = compile_to_python(query)
    assert isinstance(result, Success), f"compile failed: {result.unwrap_error()}"
    code = result.unwrap()
    exec_result = execute_python_code(code)
    assert isinstance(exec_result, Success), (
        f"execution failed: {exec_result.unwrap_error().message}\n"
        f"--- generated code ---\n{code}"
    )
    return exec_result.unwrap()


def _write_people_csv(path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        f.write("name,age\nAlice,30\nBob,25\nCara,40\n")


# ---------------------------------------------------------------------------
# UPDATE
# ---------------------------------------------------------------------------

def test_update_with_where_changes_only_matching_rows(tmp_path):
    path = tmp_path / "people.csv"
    _write_people_csv(path)

    run_query(f'UPDATE {{csv:{path}}} SET age = 99 WHERE name = "Bob";')

    df = pd.read_csv(path).set_index("name")
    assert df.loc["Bob", "age"] == 99
    assert df.loc["Alice", "age"] == 30
    assert df.loc["Cara", "age"] == 40


def test_update_with_multiple_assigns(tmp_path):
    # Regression test for the p_assigns list.extend() bug: a SET with more
    # than one assignment used to silently discard every assign after the
    # first (assigns came back None instead of a list of both pairs).
    path = tmp_path / "people.csv"
    _write_people_csv(path)

    run_query(f'UPDATE {{csv:{path}}} SET age = 1, name = "Zed" WHERE name = "Cara";')

    df = pd.read_csv(path)
    assert "Cara" not in df["name"].tolist()
    zed_row = df[df["name"] == "Zed"].iloc[0]
    assert zed_row["age"] == 1


def test_update_without_where_updates_every_row(tmp_path):
    path = tmp_path / "people.csv"
    _write_people_csv(path)

    run_query(f"UPDATE {{csv:{path}}} SET age = 0;")

    df = pd.read_csv(path)
    assert (df["age"] == 0).all()
    assert len(df) == 3


# ---------------------------------------------------------------------------
# DELETE
#
# The grammar for `delete` used to have no trailing SIMICOLON rule at all
# (unlike select/insert/update, which all require one) - fixed as part of
# known issue #9, alongside a separate lexer bug where a bare zero-valued
# decimal at the very end of a query (e.g. "WHERE age = 0.0" with nothing
# after it) mis-tokenized into two tokens and failed to parse (see
# test_lexer.py's test_zero_decimal_at_end_of_query_is_a_single_float_token
# and the end-to-end test right after it). The trailing ';' is optional
# rather than required, so every pre-existing query that omits it keeps
# working exactly as before - the tests below cover both forms.
# ---------------------------------------------------------------------------

def test_delete_with_where_removes_only_matching_rows(tmp_path):
    path = tmp_path / "people.csv"
    _write_people_csv(path)

    run_query(f'DELETE FROM {{csv:{path}}} WHERE name = "Bob"')

    df = pd.read_csv(path)
    assert sorted(df["name"].tolist()) == ["Alice", "Cara"]


def test_delete_with_where_and_trailing_semicolon_removes_only_matching_rows(
    tmp_path,
):
    path = tmp_path / "people.csv"
    _write_people_csv(path)

    run_query(f'DELETE FROM {{csv:{path}}} WHERE name = "Bob";')

    df = pd.read_csv(path)
    assert sorted(df["name"].tolist()) == ["Alice", "Cara"]


def test_delete_without_where_removes_every_row_but_keeps_columns(tmp_path):
    path = tmp_path / "people.csv"
    _write_people_csv(path)

    run_query(f"DELETE FROM {{csv:{path}}}")

    df = pd.read_csv(path)
    assert len(df) == 0
    assert list(df.columns) == ["name", "age"]


def test_delete_without_where_with_trailing_semicolon_removes_every_row(tmp_path):
    path = tmp_path / "people.csv"
    _write_people_csv(path)

    run_query(f"DELETE FROM {{csv:{path}}};")

    df = pd.read_csv(path)
    assert len(df) == 0
    assert list(df.columns) == ["name", "age"]


# ---------------------------------------------------------------------------
# UPDATE/DELETE round trip across every supported flat-file format
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "file_type,ext,reader,writer",
    [
        ("csv", "csv", lambda p: pd.read_csv(p), lambda df, p: df.to_csv(p, index=False)),
        ("excel", "xlsx", lambda p: pd.read_excel(p), lambda df, p: df.to_excel(p, index=False)),
        ("json", "json", lambda p: pd.read_json(p), lambda df, p: df.to_json(p)),
        ("xml", "xml", lambda p: pd.read_xml(p), lambda df, p: df.to_xml(p, index=False)),
        # No "|N" table-number suffix here - matches the convention
        # INSERT's DATASOURCE already uses for HTML (see HTMLFlatData.load),
        # which HTMLFlatData.extract() now also accepts (defaulting to the
        # first table) instead of requiring a suffix unconditionally.
        ("html", "html", lambda p: pd.read_html(p)[0], lambda df, p: df.to_html(p, index=False)),
    ],
)
def test_update_then_delete_round_trip_per_format(tmp_path, file_type, ext, reader, writer):
    path = str(tmp_path / f"people.{ext}")
    writer(
        pd.DataFrame([["Alice", 30], ["Bob", 25], ["Cara", 40]], columns=["name", "age"]),
        path,
    )

    run_query(f'UPDATE {{{file_type}:{path}}} SET age = 99 WHERE name = "Bob";')
    df = reader(path)
    assert list(df.columns) == ["name", "age"], (
        f"expected no stray index-derived columns after UPDATE, got {list(df.columns)}"
    )
    assert df.set_index("name").loc["Bob", "age"] == 99
    assert df.set_index("name").loc["Alice", "age"] == 30

    run_query(f'DELETE FROM {{{file_type}:{path}}} WHERE name = "Alice"')
    df = reader(path)
    assert list(df.columns) == ["name", "age"], (
        f"expected no stray index-derived columns after DELETE, got {list(df.columns)}"
    )
    assert sorted(df["name"].tolist()) == ["Bob", "Cara"]


# ---------------------------------------------------------------------------
# UPDATE/DELETE against a SQL database destination
# ---------------------------------------------------------------------------

def test_update_then_delete_round_trip_sqlite(tmp_path):
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE people (name TEXT, age INTEGER)")
    conn.execute("INSERT INTO people VALUES ('Alice', 30), ('Bob', 25), ('Cara', 40)")
    conn.commit()
    conn.close()

    run_query(f'UPDATE {{sqlite:{db_path}|people}} SET age = 99 WHERE name = "Bob";')

    conn = sqlite3.connect(str(db_path))
    df = pd.read_sql("select * from people", conn)
    conn.close()
    assert df.set_index("name").loc["Bob", "age"] == 99
    assert df.set_index("name").loc["Alice", "age"] == 30

    run_query(f'DELETE FROM {{sqlite:{db_path}|people}} WHERE name = "Alice"')

    conn = sqlite3.connect(str(db_path))
    df = pd.read_sql("select * from people", conn)
    conn.close()
    assert sorted(df["name"].tolist()) == ["Bob", "Cara"]
