"""
Regression tests for app.compiler.lex: reserved keywords must only match
as whole tokens, not as a prefix of a longer identifier.

Background: PLY tries function-based token rules (t_SELECT, t_FROM, ...)
in the order they are defined in the module, matching with re.match
(anchored only at the start of the current position, not the end). Every
reserved-word rule in lex.py is defined before t_SIMPLE_COLNAME, so for an
identifier that merely *starts with* a reserved keyword - e.g. a column
named "order_id", "description", or "joint_account" - the keyword rule
used to match just its own literal letters and win, splitting the rest of
the identifier off into a separate, unrelated token. A `\\b` word-boundary
suffix on each keyword pattern fixes this.
"""

import pytest

# Deliberately reuse the app's own singleton lexer (app.compiler.lexer)
# rather than building a fresh one with ply.lex.lex(module=...): PLY tracks
# the most recently built lexer as the implicit default that
# app.compiler.parser.parse() falls back to when called without an
# explicit lexer= argument (see app/etl/controllers.py). Building extra
# lexer instances here would silently hijack that global and break every
# other test in the suite that compiles a query end-to-end.
from app.compiler import lexer
from app.core.result_monad import Success
from app.etl.controllers import compile_to_python, execute_python_code


def _tokenize(text):
    lexer.input(text)
    tokens = []
    while True:
        tok = lexer.token()
        if not tok:
            break
        tokens.append((tok.type, tok.value))
    return tokens


@pytest.mark.parametrize(
    "identifier",
    [
        "selected",
        "fromage",
        "ordering",
        "oncology",
        "ascending",
        "description",
        "limiter",
        "joint",
        "setting",
        "update_time",
        "deleted_at",
        "order_id",
        "joint_account",
        "insertion",
        "valuesets",
        "leftover",
        "rightful",
        "fullname",
        "outerspace",
        "intox",
        "byte",
        "asceticism",
        "distinctive",
        "groupon",
        "wherein",
        "likewise",
        "notification",
        "android",  # starts with "and"
        "ornament",  # starts with "or"
        "tailor",
        "innermost",
    ],
)
def test_identifier_with_keyword_prefix_is_a_single_token(identifier):
    tokens = _tokenize(identifier)
    assert tokens == [("SIMPLE_COLNAME", identifier)], (
        f"{identifier!r} was split into multiple tokens instead of being "
        f"recognized as a single identifier: {tokens}"
    )


@pytest.mark.parametrize(
    "text,expected_type",
    [
        ("select", "SELECT"),
        ("distinct", "DISTINCT"),
        ("from", "FROM"),
        ("into", "INTO"),
        ("group", "GROUP"),
        ("order", "ORDER"),
        ("by", "BY"),
        ("where", "WHERE"),
        ("like", "LIKE"),
        ("not", "NOT"),
        ("and", "AND"),
        ("or", "OR"),
        ("insert", "INSERT"),
        ("values", "VALUES"),
        ("update", "UPDATE"),
        ("set", "SET"),
        ("delete", "DELETE"),
        ("desc", "DESC"),
        ("asc", "ASC"),
        ("limit", "LIMIT"),
        ("tail", "TAIL"),
        ("as", "AS"),
        ("join", "JOIN"),
        ("inner", "INNER"),
        ("left", "LEFT"),
        ("right", "RIGHT"),
        ("full", "FULL"),
        ("outer", "OUTER"),
        ("on", "ON"),
    ],
)
def test_real_keyword_still_recognized_on_its_own(text, expected_type):
    tokens = _tokenize(text)
    assert tokens == [(expected_type, text)]


def test_keyword_followed_by_punctuation_still_recognized():
    # A word boundary also holds between a letter and punctuation/EOF, so
    # this must keep working after the \b fix.
    assert _tokenize("select;") == [("SELECT", "select"), ("SIMICOLON", ";")]
    assert _tokenize("select(") == [("SELECT", "select"), ("LPAREN", "(")]


# ---------------------------------------------------------------------------
# EQUAL token: both spellings must normalize to the same value
#
# Regression test for a bug unrelated to keyword-prefix matching: t_EQUAL's
# pattern accepts both "==" and "=", but used to be a plain string rule, so
# t.value stayed whatever text was actually matched ("==" or "=" verbatim).
# p_logical (yacc.py) passed that raw value straight through as a WHERE
# condition's operator, and apply_filtering (app/etl/helpers.py) only has a
# branch for "==" - a bare "=" matched none of its if/elif checks and fell
# through to returning the data completely unfiltered, silently matching
# every row instead of filtering. Normalizing t.value to "==" regardless of
# which spelling matched fixes this at its single source.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["=", "=="])
def test_equal_token_normalizes_to_double_equals_regardless_of_spelling(text):
    assert _tokenize(text) == [("EQUAL", "==")]


def test_where_with_bare_equals_filters_correctly(tmp_path):
    import csv

    csv_path = tmp_path / "people.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["name", "age"])
        writer.writerow(["Alice", 30])
        writer.writerow(["Bob", 25])
        writer.writerow(["Cara", 40])

    # A bare "=" used to parse without error but return every row, as if
    # there were no WHERE clause at all.
    query = f"SELECT name FROM {{csv:{csv_path}}} WHERE age = 30;"
    compile_result = compile_to_python(query)
    assert isinstance(compile_result, Success), (
        f"compile failed: {compile_result.unwrap_error()}"
    )
    exec_result = execute_python_code(compile_result.unwrap())
    assert isinstance(exec_result, Success), exec_result.unwrap_error().message
    df = exec_result.unwrap()
    assert df["name"].tolist() == ["Alice"]


def test_query_with_keyword_prefixed_column_name_compiles_and_runs(tmp_path):
    # End-to-end regression: before the fix, selecting a column literally
    # named "order_id" would mis-tokenize into ORDER + SIMPLE_COLNAME("_id")
    # and fail to parse at all.
    import csv

    csv_path = tmp_path / "orders.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["order_id", "description", "update_time"])
        writer.writerow([1, "widget", "2026-01-01"])
        writer.writerow([2, "gadget", "2026-01-02"])

    query = f"SELECT order_id, description FROM {{csv:{csv_path}}};"
    compile_result = compile_to_python(query)
    assert isinstance(compile_result, Success), (
        f"compile failed: {compile_result.unwrap_error()}"
    )
    exec_result = execute_python_code(compile_result.unwrap())
    assert isinstance(exec_result, Success), (
        f"execution failed: {exec_result.unwrap_error().message}"
    )
    df = exec_result.unwrap()
    assert list(df.columns) == ["order_id", "description"]
    assert len(df) == 2


# ---------------------------------------------------------------------------
# FLOATNUMBER: a zero-valued decimal at the very end of a query
#
# Known issue #9. t_FLOATNUMBER's pattern used to carry a negative lookahead,
# (?!0(\.0+)?$), meant to keep it from ever matching an all-zero decimal
# value. PLY matches its one master regex against the *whole* remaining
# lexer buffer at the current position, so the "$" in that lookahead
# anchored to the end of the entire query text, not to the end of whatever
# this token would consume - it only ever fired when the zero-valued
# decimal sat at the literal end of input (or just before a trailing
# newline). There it blocked FLOATNUMBER's full match but didn't stop the
# lexer from then matching a bare "0" as POSITIVE_INTNUMBER and re-trying
# FLOATNUMBER on the leftover fractional part, so e.g. "0.0" at the very
# end of a query mis-tokenized into POSITIVE_INTNUMBER(0) followed by a
# stray FLOATNUMBER(0.0) instead of one FLOATNUMBER(0.0) token - which then
# failed to parse. DELETE was the statement most exposed to this, since
# (separately) its grammar accepted no trailing SIMICOLON, so a WHERE
# clause ending in a bare zero-valued decimal had nothing after it to dodge
# the bug with.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "text",
    ["0.0", "0.00", "+0.0", "0.", ".0", "0.0\n"],
)
def test_zero_decimal_at_end_of_query_is_a_single_float_token(text):
    tokens = _tokenize(text)
    assert tokens == [("FLOATNUMBER", 0.0)], (
        f"{text!r} mis-tokenized at end of input: {tokens}"
    )


@pytest.mark.parametrize("suffix", [";", " ", "\n AND x = 1"])
def test_zero_decimal_not_at_end_of_query_is_unaffected(suffix):
    # These already worked before the fix; kept as a control so a future
    # change to the float regex can't silently break the common case while
    # "fixing" the end-of-query one.
    tokens = _tokenize("0.0" + suffix)
    assert tokens[0] == ("FLOATNUMBER", 0.0)


def test_delete_where_ending_in_zero_decimal_with_no_semicolon_compiles_and_runs(
    tmp_path,
):
    # End-to-end regression: before the fix, this exact shape - DELETE's
    # WHERE ending in a bare zero-valued decimal, with no trailing ';' -
    # mis-tokenized and failed to parse at all.
    csv_path = tmp_path / "people.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        f.write("name,age\nAlice,30.0\nBob,0.0\nCara,25.0\n")

    query = f'DELETE FROM {{csv:{csv_path}}} WHERE age = 0.0'
    compile_result = compile_to_python(query)
    assert isinstance(compile_result, Success), (
        f"compile failed: {compile_result.unwrap_error()}"
    )
    exec_result = execute_python_code(compile_result.unwrap())
    assert isinstance(exec_result, Success), (
        f"execution failed: {exec_result.unwrap_error().message}"
    )

    import pandas as pd

    df = pd.read_csv(csv_path)
    assert sorted(df["name"].tolist()) == ["Alice", "Cara"]
