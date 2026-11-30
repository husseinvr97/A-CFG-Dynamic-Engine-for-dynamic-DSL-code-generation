"""
Regression tests for app.etl.data.local.flat_data: INSERT INTO a flat-file
destination (CSV/Excel/JSON/XML/HTML) must append the new row(s) to
whatever is already there, not replace the whole file with just the new
row(s).

INSERT's generated code only ever builds a DataFrame of the newly inserted
row(s) and passes that to etl.load() (see p_insert in app/compiler/yacc.py) -
there is no step anywhere that reads the destination first - so the
loader itself is entirely responsible for not discarding existing content,
and for not leaking a stray index column into the file on every round trip
(to_excel/to_xml/to_html all write the DataFrame's index as real column/
field data by default, which a second insert's read-back would then treat
as ordinary data, compounding further on every subsequent insert).

Covers both ends: the loader classes directly (unit level) and INSERT
compiled and executed through the full compiler/ETL pipeline (end to end).

Run with:  pytest tests/test_flat_data_append.py
"""

import pandas as pd
import pytest

from app.core.result_monad import Success
from app.etl.controllers import compile_to_python, execute_python_code
from app.etl.data.local.flat_data import (
    CSVFlatData,
    EXCELFlatData,
    HTMLFlatData,
    JSONFlatData,
    XMLFlatData,
)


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


# ---------------------------------------------------------------------------
# Loader classes directly (unit level)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "loader_cls,ext,reader",
    [
        (CSVFlatData, "csv", lambda p: pd.read_csv(p)),
        (EXCELFlatData, "xlsx", lambda p: pd.read_excel(p)),
        (JSONFlatData, "json", lambda p: pd.read_json(p)),
        (XMLFlatData, "xml", lambda p: pd.read_xml(p)),
        # HTMLFlatData.extract() always expects a "path|table_number" form
        # (only SELECT needs to pick a table out of a page with several;
        # INSERT's DATASOURCE never includes that suffix - see load() above),
        # so a plain path isn't a valid argument to its own extract() and
        # this test reads the file back with pd.read_html directly instead,
        # same as the end-to-end test below does.
        (HTMLFlatData, "html", lambda p: pd.read_html(p)[0]),
    ],
)
def test_load_appends_across_three_calls_with_no_extra_columns(tmp_path, loader_cls, ext, reader):
    path = str(tmp_path / f"out.{ext}")
    loader = loader_cls(path)

    loader.load(pd.DataFrame([["Alice", 30]], columns=["name", "age"]))
    loader.load(pd.DataFrame([["Bob", 25]], columns=["name", "age"]))
    loader.load(pd.DataFrame([["Cara", 40]], columns=["name", "age"]))

    result = reader(path)
    assert sorted(result["name"].tolist()) == ["Alice", "Bob", "Cara"]
    assert list(result.columns) == ["name", "age"]


def test_csv_load_onto_preexisting_file_not_written_by_this_loader(tmp_path):
    # Confirms the fix works for a file INSERT didn't create itself, not
    # only for a file this engine has already appended to once.
    path = str(tmp_path / "preexisting.csv")
    pd.DataFrame([["Zed", 99]], columns=["name", "age"]).to_csv(path, index=False)

    CSVFlatData(path).load(pd.DataFrame([["Alice", 30]], columns=["name", "age"]))

    result = pd.read_csv(path)
    assert sorted(result["name"].tolist()) == ["Alice", "Zed"]


def test_csv_load_onto_existing_but_empty_file_writes_a_header(tmp_path):
    path = str(tmp_path / "empty.csv")
    open(path, "w").close()  # exists, but zero bytes - no header written yet

    CSVFlatData(path).load(pd.DataFrame([["Alice", 30]], columns=["name", "age"]))

    result = pd.read_csv(path)
    assert result["name"].tolist() == ["Alice"]
    assert list(result.columns) == ["name", "age"]


# ---------------------------------------------------------------------------
# End to end: INSERT compiled and executed through the full pipeline
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "file_type,ext,reader",
    [
        ("csv", "csv", lambda p: pd.read_csv(p)),
        ("excel", "xlsx", lambda p: pd.read_excel(p)),
        ("json", "json", lambda p: pd.read_json(p)),
        ("xml", "xml", lambda p: pd.read_xml(p)),
        ("html", "html", lambda p: pd.read_html(p)[0]),
    ],
)
def test_insert_into_flat_file_appends_instead_of_overwriting(tmp_path, file_type, ext, reader):
    path = str(tmp_path / f"out.{ext}")

    run_query(f'INSERT INTO {{{file_type}:{path}}} (name, age) VALUES ("Alice", 30);')
    run_query(f'INSERT INTO {{{file_type}:{path}}} (name, age) VALUES ("Bob", 25);')
    run_query(f'INSERT INTO {{{file_type}:{path}}} (name, age) VALUES ("Cara", 40);')

    df = reader(path)
    assert sorted(df["name"].tolist()) == ["Alice", "Bob", "Cara"], (
        f"expected all three previously-inserted rows to still be present, got {df}"
    )
    assert list(df.columns) == ["name", "age"], (
        f"expected no stray index-derived columns, got columns {list(df.columns)}"
    )
