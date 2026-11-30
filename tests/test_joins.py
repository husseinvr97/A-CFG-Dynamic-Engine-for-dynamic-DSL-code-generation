"""
JOIN-specific tests for the SQL-like DSL compiler.

This feature was unfinished when this test suite was written (see the
yacc.py commit that added it): the lexer was missing the JOIN/ON/AS
tokens, the SELECT grammar never actually used the join grammar at all,
and several codegen variables were referenced before assignment. These
tests cover everything that was fixed plus the join variants that hadn't
been exercised yet: chained joins, JOIN combined with GROUP BY/ORDER BY,
RIGHT/FULL JOIN, positional (COLNUMBER) columns through a join, and
tolerance-based (fuzzy) numeric joins.

Run with:  pytest tests/test_joins.py
"""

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


# ---------------------------------------------------------------------------
# Basic JOIN variants
# ---------------------------------------------------------------------------

def test_inner_join_no_collision(datasets):
    df = run_query(
        f"SELECT A.name, A.longitude, B.temperature "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"JOIN {{csv:{datasets['weather']}}} AS B ON A.name = B.name;"
    )
    assert list(df.columns) == ["name", "longitude", "temperature"]
    assert len(df) == 3
    assert float(df.loc[df["name"] == "Linz", "temperature"].iloc[0]) == 18.9


def test_select_star_through_join(datasets):
    df = run_query(
        f"SELECT * FROM {{csv:{datasets['areas']}}} AS A "
        f"JOIN {{csv:{datasets['weather']}}} AS B ON A.name = B.name;"
    )
    assert len(df) == 3


def test_left_join_where_on_alias_qualified_column(datasets):
    df = run_query(
        f"SELECT A.name, B.temperature "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"LEFT JOIN {{csv:{datasets['weather']}}} AS B ON A.name = B.name "
        f"WHERE B.temperature > 20;"
    )
    assert sorted(df["name"].tolist()) == ["Ras Ghareb", "Wadi Araba"]


def test_left_join_keeps_unmatched_row_as_nan(datasets):
    df = run_query(
        f"SELECT A.name, B.temperature "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"LEFT JOIN {{csv:{datasets['weather_partial']}}} AS B ON A.name = B.name;"
    )
    assert len(df) == 3
    assert df.loc[df["name"] == "Linz", "temperature"].isna().all()


def test_right_join(datasets):
    # weather_partial only has "Wadi Araba" - a RIGHT JOIN from areas should
    # therefore only keep that one matching row.
    df = run_query(
        f"SELECT A.name, B.temperature "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"RIGHT JOIN {{csv:{datasets['weather_partial']}}} AS B ON A.name = B.name;"
    )
    assert len(df) == 1
    assert df.iloc[0]["name"] == "Wadi Araba"


def test_full_outer_join_keeps_all_rows_from_both_sides(datasets):
    df = run_query(
        f"SELECT A.name, B.temperature "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"FULL JOIN {{csv:{datasets['weather_partial']}}} AS B ON A.name = B.name;"
    )
    # areas.csv has 3 rows, weather_partial.csv has 1 row that matches one of
    # them - a FULL JOIN must keep all 3 (not drop Ras Ghareb/Linz just
    # because weather_partial has no matching row for them).
    assert len(df) == 3
    assert df.loc[df["name"] == "Ras Ghareb", "temperature"].isna().all()


@pytest.mark.xfail(
    reason=(
        "Known caveat, not fixed by this suite: after every join, yacc.py "
        "unconditionally drops any column whose name contains a coordinate "
        "substring ('lat', 'lon', etc.) and ends with a join suffix, to "
        "clean up the auto-tolerance join's duplicate coordinate columns. "
        "That cleanup can't tell a harmless duplicate from a genuine "
        "collision the SELECT list actually asked for (B.longitude here), "
        "so it drops the suffixed column and resolve_col() silently falls "
        "back to table A's value instead of table B's. This test documents "
        "the behaviour; flip the expected value if/when it's fixed."
    ),
    strict=True,
)
def test_join_with_genuine_column_collision_resolves_suffix(datasets):
    # weather_collide.csv deliberately shares "longitude"/"latitude" with
    # areas.csv - B.longitude must resolve to table B's value (which pandas
    # suffixes), not silently fall back to table A's value.
    df = run_query(
        f"SELECT A.name, B.longitude, B.temperature "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"JOIN {{csv:{datasets['weather_collide']}}} AS B ON A.name = B.name;"
    )
    assert len(df) == 3
    wadi = df.loc[df["name"] == "Wadi Araba"].iloc[0]
    # areas.csv's Wadi Araba longitude is 32.446042; weather_collide.csv's is
    # 32.9 - B.longitude must be the latter.
    assert abs(float(wadi["longitude"]) - 32.9) < 1e-6


# ---------------------------------------------------------------------------
# Chained joins (A JOIN B JOIN C)
# ---------------------------------------------------------------------------

def test_chained_join_three_tables(datasets):
    df = run_query(
        f"SELECT A.name, B.temperature, C.soil_moisture "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"JOIN {{csv:{datasets['weather']}}} AS B ON A.name = B.name "
        f"JOIN {{csv:{datasets['soil']}}} AS C ON A.name = C.name;"
    )
    assert list(df.columns) == ["name", "temperature", "soil_moisture"]
    assert len(df) == 3
    linz = df.loc[df["name"] == "Linz"].iloc[0]
    assert float(linz["temperature"]) == 18.9
    assert abs(float(linz["soil_moisture"]) - 0.31) < 1e-9


def test_chained_left_join_three_tables_with_unmatched_row(datasets):
    df = run_query(
        f"SELECT A.name, B.temperature, C.soil_moisture "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"LEFT JOIN {{csv:{datasets['weather_partial']}}} AS B ON A.name = B.name "
        f"LEFT JOIN {{csv:{datasets['soil']}}} AS C ON A.name = C.name;"
    )
    assert len(df) == 3
    # Ras Ghareb / Linz have no match in weather_partial.csv -> NaN
    # temperature, but soil_moisture should still be populated from the
    # third table.
    ras = df.loc[df["name"] == "Ras Ghareb"].iloc[0]
    assert pd_isna(ras["temperature"])
    assert abs(float(ras["soil_moisture"]) - 0.18) < 1e-9


def pd_isna(value):
    import pandas as pd
    return pd.isna(value)


# ---------------------------------------------------------------------------
# JOIN combined with GROUP BY / ORDER BY
# ---------------------------------------------------------------------------

def test_join_with_group_by(datasets):
    df = run_query(
        f"SELECT A.name, mean(B.temperature) "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"JOIN {{csv:{datasets['weather']}}} AS B ON A.name = B.name "
        f"GROUP BY A.name;"
    )
    assert len(df) == 3


def test_join_with_order_by(datasets):
    df = run_query(
        f"SELECT A.name, B.temperature "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"JOIN {{csv:{datasets['weather']}}} AS B ON A.name = B.name "
        f"ORDER BY B.temperature DESC;"
    )
    assert df.iloc[0]["name"] == "Wadi Araba"  # highest temperature (34.5)
    assert df.iloc[-1]["name"] == "Linz"       # lowest temperature (18.9)


def test_join_with_order_by_and_limit(datasets):
    df = run_query(
        f"SELECT A.name, B.temperature "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"JOIN {{csv:{datasets['weather']}}} AS B ON A.name = B.name "
        f"ORDER BY B.temperature ASC LIMIT 1;"
    )
    assert len(df) == 1
    assert df.iloc[0]["name"] == "Linz"


# ---------------------------------------------------------------------------
# Positional (COLNUMBER) columns through a join
# ---------------------------------------------------------------------------

def test_colnumber_column_through_join(datasets):
    # [0] on the joined (accumulated) frame refers to its first column,
    # which after "FROM areas AS A JOIN weather AS B" is still "name".
    df = run_query(
        f"SELECT [0] "
        f"FROM {{csv:{datasets['areas']}}} AS A "
        f"JOIN {{csv:{datasets['weather']}}} AS B ON A.name = B.name;"
    )
    assert len(df) == 3
    assert df.columns[0] == "name"


# ---------------------------------------------------------------------------
# Multiple ON conditions joined with AND
# ---------------------------------------------------------------------------

def test_join_on_multiple_columns_with_and(datasets):
    # Join on name AND an exact (non-coordinate) secondary key. Re-using
    # "name" twice is contrived, but it exercises the AND-condition codegen
    # path (_to_dnf_clauses producing a single clause with two pairs)
    # rather than the single-condition path.
    df = run_query(
        f"SELECT A.name, B.temperature "
        f"FROM {{csv:{datasets['weather']}}} AS A "
        f"JOIN {{csv:{datasets['weather']}}} AS B "
        f"ON A.name = B.name AND A.humidity = B.humidity;"
    )
    assert len(df) == 3


# ---------------------------------------------------------------------------
# Tolerance-based (fuzzy) numeric joins
# ---------------------------------------------------------------------------

def test_tolerance_join_matches_close_coordinates(tolerance_datasets):
    # "latitude" is a coordinate-like column name, so the compiler's
    # auto-tolerance heuristic (see yacc.py's p_select join codegen) applies
    # a 0.0001-degree tolerance automatically - close-but-not-equal values
    # should still match.
    df = run_query(
        f"SELECT A.station, B.value "
        f"FROM {{csv:{tolerance_datasets['stations']}}} AS A "
        f"JOIN {{csv:{tolerance_datasets['readings']}}} AS B "
        f"ON A.latitude = B.latitude;"
    )
    matched_stations = set(df["station"].tolist())
    assert "A" in matched_stations
    assert "B" in matched_stations
    # Station C's latitude (48.30639) has no close match in readings.csv
    # (closest is 10.0), so it must not appear in an inner join's result.
    assert "C" not in matched_stations


def test_numeric_column_with_y_in_its_name_is_not_silently_fuzzy_matched(tmp_path):
    # Regression test: the auto-tolerance heuristic in yacc.py used to match
    # column names by bare substring ('lat', 'lon', 'x', 'y'), so a NUMERIC
    # join key such as "quantity" (which contains "y") silently got a
    # 0.0001 fuzzy-match tolerance instead of an exact join - this used to
    # be documented here as a known-bad xfail; it is now fixed by matching
    # whole underscore/hyphen-delimited tokens instead of bare substrings
    # (see _is_coordinate_like_column in yacc.py).
    import csv as csv_module

    left_path = str(tmp_path / "left_qty.csv")
    with open(left_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["name", "quantity"])
        w.writerow(["a", 10])
        w.writerow(["b", 20])

    right_path = str(tmp_path / "right_qty.csv")
    with open(right_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["name", "quantity"])
        # Close to 10 but not equal - an exact join must NOT match this.
        w.writerow(["x", 10.00005])

    df = run_query(
        f"SELECT A.name "
        f"FROM {{csv:{left_path}}} AS A "
        f"JOIN {{csv:{right_path}}} AS B ON A.quantity = B.quantity;"
    )
    assert len(df) == 0


def test_numeric_column_containing_x_or_y_substring_is_not_fuzzy_matched(tmp_path):
    # Broader regression coverage for the same fix, using column names that
    # are common in real data and contain "x"/"y" as a substring without
    # being whole-word matches: "salary" (contains "y") and "tax_rate"
    # (contains "x"). Neither should trigger the coordinate tolerance.
    import csv as csv_module

    left_path = str(tmp_path / "left_salary.csv")
    with open(left_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "salary"])
        w.writerow([1, 50000.00001])
        w.writerow([2, 60000.0])

    right_path = str(tmp_path / "right_salary.csv")
    with open(right_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id2", "salary"])
        # Close to the first row's 50000.00001 but not equal.
        w.writerow([100, 50000.00000])
        w.writerow([200, 61000.0])

    df = run_query(
        f"SELECT A.id, B.id2 "
        f"FROM {{csv:{left_path}}} AS A "
        f"JOIN {{csv:{right_path}}} AS B ON A.salary = B.salary;"
    )
    assert len(df) == 0


def test_coordinate_column_as_whole_token_still_gets_tolerance(tmp_path):
    # A real coordinate column spelled as a whole token within an
    # underscore-delimited name ("pos_x") must still be detected and get
    # the fuzzy tolerance - the fix for the false-positive above must not
    # turn into a false negative for legitimately-named coordinate columns.
    import csv as csv_module

    left_path = str(tmp_path / "left_pos.csv")
    with open(left_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["name", "pos_x"])
        w.writerow(["a", 10.0])

    right_path = str(tmp_path / "right_pos.csv")
    with open(right_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["name2", "pos_x"])
        # Within the 0.0001 coordinate tolerance, but not exactly equal.
        w.writerow(["b", 10.00005])

    df = run_query(
        f"SELECT A.name, B.name2 "
        f"FROM {{csv:{left_path}}} AS A "
        f"JOIN {{csv:{right_path}}} AS B ON A.pos_x = B.pos_x;"
    )
    assert len(df) == 1


# ---------------------------------------------------------------------------
# JOIN ON with OR
#
# ON clauses used to only support AND-combined conditions; writing OR
# anywhere in one crashed with a raw internal traceback, because the old
# condition-flattening helper treated an OR node (a dict that, like a
# simple leaf condition, also happens to have 'left'/'right' keys) as if
# it were itself a leaf condition. Real OR-join support replaces that:
# the ON clause is converted to disjunctive normal form - a list of
# AND-clauses or'd together (_to_dnf_clauses in yacc.py) - each clause is
# run as its own join, and the results are unioned and deduped by original
# row identity (etl.join_with_or in core.py), with correct LEFT/RIGHT/FULL
# unmatched-row handling across all clauses at once.
# ---------------------------------------------------------------------------


def test_join_on_simple_or_inner_unions_and_dedupes(tmp_path):
    import csv as csv_module

    a_path = str(tmp_path / "or_a.csv")
    with open(a_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "code", "name"])
        w.writerow([1, "C1", "Alice"])  # matches only via id
        w.writerow([2, "C2", "Bob"])  # matches only via code
        w.writerow([3, "C3", "Cara"])  # matches via BOTH id and code - must not be duplicated

    b_path = str(tmp_path / "or_b.csv")
    with open(b_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "code", "info"])
        w.writerow([1, "ZZ", "info1"])
        w.writerow([99, "C2", "info2"])
        w.writerow([3, "C3", "info3"])

    df = run_query(
        f"SELECT A.name, B.info "
        f"FROM {{csv:{a_path}}} AS A "
        f"JOIN {{csv:{b_path}}} AS B ON A.id == B.id OR A.code == B.code;"
    )
    assert len(df) == 3
    assert set(df["name"]) == {"Alice", "Bob", "Cara"}


def test_join_on_or_left_join_keeps_unmatched_row_as_nan(tmp_path):
    import csv as csv_module

    a_path = str(tmp_path / "or_left_a.csv")
    with open(a_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "code", "name"])
        w.writerow([1, "C1", "Alice"])
        w.writerow([4, "NOPE", "Nobody"])  # matches neither id nor code on B

    b_path = str(tmp_path / "or_left_b.csv")
    with open(b_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "code", "info"])
        w.writerow([1, "ZZ", "info1"])
        w.writerow([99, "QQ", "info2"])

    df = run_query(
        f"SELECT A.name, B.info "
        f"FROM {{csv:{a_path}}} AS A "
        f"LEFT JOIN {{csv:{b_path}}} AS B ON A.id == B.id OR A.code == B.code;"
    )
    assert len(df) == 2
    assert df.loc[df["name"] == "Nobody", "info"].isna().all()
    assert df.loc[df["name"] == "Alice", "info"].iloc[0] == "info1"


def test_join_on_or_right_join_keeps_unmatched_row_as_nan(tmp_path):
    import csv as csv_module

    a_path = str(tmp_path / "or_right_a.csv")
    with open(a_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "code", "name"])
        w.writerow([1, "C1", "Alice"])

    b_path = str(tmp_path / "or_right_b.csv")
    with open(b_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "code", "info"])
        w.writerow([1, "ZZ", "info1"])
        w.writerow([777, "NOPE", "orphan_info"])  # matches neither id nor code on A

    df = run_query(
        f"SELECT A.name, B.info "
        f"FROM {{csv:{a_path}}} AS A "
        f"RIGHT JOIN {{csv:{b_path}}} AS B ON A.id == B.id OR A.code == B.code;"
    )
    assert len(df) == 2
    assert df.loc[df["info"] == "orphan_info", "name"].isna().all()


def test_join_on_or_full_join_keeps_unmatched_rows_from_both_sides(tmp_path):
    import csv as csv_module

    a_path = str(tmp_path / "or_full_a.csv")
    with open(a_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "code", "name"])
        w.writerow([1, "C1", "Alice"])
        w.writerow([55, "NADA", "Orphan"])

    b_path = str(tmp_path / "or_full_b.csv")
    with open(b_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "code", "info"])
        w.writerow([1, "ZZ", "info1"])
        w.writerow([777, "NOPE", "orphan_info"])

    df = run_query(
        f"SELECT A.name, B.info "
        f"FROM {{csv:{a_path}}} AS A "
        f"FULL JOIN {{csv:{b_path}}} AS B ON A.id == B.id OR A.code == B.code;"
    )
    assert len(df) == 3
    assert "Orphan" in set(df["name"].dropna())
    assert "orphan_info" in set(df["info"].dropna())
    assert df.loc[df["name"] == "Orphan", "info"].isna().all()
    assert df.loc[df["info"] == "orphan_info", "name"].isna().all()


def test_join_on_mixed_or_and_without_parens_follows_and_or_precedence(tmp_path):
    # The ON grammar has no parenthesis production, so plain AND/OR
    # precedence (AND binds tighter, same precedence table WHERE uses -
    # see yacc.py) decides how a mixed clause without parens groups:
    # "A OR B AND C" means "A OR (B AND C)", not "(A OR B) AND C".
    import csv as csv_module

    a_path = str(tmp_path / "mix_a.csv")
    with open(a_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["a", "b", "c", "tag"])
        w.writerow([1, 10, 100, "row1"])  # matches via a alone
        w.writerow([999, 20, 200, "row2"])  # matches via b AND c together
        w.writerow([999, 20, 999, "nomatch"])  # b matches but c doesn't, and a doesn't either

    b_path = str(tmp_path / "mix_b.csv")
    with open(b_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["a", "b", "c"])
        w.writerow([1, 9999, 9999])
        w.writerow([9999, 20, 200])

    df = run_query(
        f"SELECT A.tag "
        f"FROM {{csv:{a_path}}} AS A "
        f"JOIN {{csv:{b_path}}} AS B ON A.a == B.a OR A.b == B.b AND A.c == B.c;"
    )
    assert set(df["tag"]) == {"row1", "row2"}
    assert len(df) == 2


def test_join_on_or_with_no_match_returns_empty_frame_with_correct_columns(tmp_path):
    import csv as csv_module

    a_path = str(tmp_path / "noor_a.csv")
    with open(a_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "code", "name"])
        w.writerow([1, "X", "Alice"])

    b_path = str(tmp_path / "noor_b.csv")
    with open(b_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "code", "info"])
        w.writerow([100, "ZZZ", "i1"])

    df = run_query(
        f"SELECT A.name, B.info "
        f"FROM {{csv:{a_path}}} AS A "
        f"JOIN {{csv:{b_path}}} AS B ON A.id == B.id OR A.code == B.code;"
    )
    assert len(df) == 0
    assert list(df.columns) == ["name", "info"]


# ---------------------------------------------------------------------------
# Multi-column AND join: suffix-resolution fix
#
# Regression tests for a bug found while implementing the OR-join support
# above: the codegen for a second-or-later ANDed join column used to
# assume it always ended up suffixed after the first column's merge
# (right_col_suffixed = f"{right_col}{right_suffix}"), but pandas only
# suffixes a column that genuinely collides by name with something on the
# other side of the merge - a secondary join key whose name is unique to
# its own table crashed with a raw KeyError instead of comparing the real
# (unsuffixed) column.
# ---------------------------------------------------------------------------


def test_join_on_multiple_columns_with_and_non_colliding_secondary_key(tmp_path):
    import csv as csv_module

    left_path = str(tmp_path / "and_left.csv")
    with open(left_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "lkey", "val_left"])
        w.writerow([1, "x", 100])
        w.writerow([2, "y", 200])  # id matches but lkey/rkey don't - AND fails
        w.writerow([3, "z", 300])

    right_path = str(tmp_path / "and_right.csv")
    with open(right_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["id", "rkey", "val_right"])
        w.writerow([1, "x", 1000])
        w.writerow([2, "nope", 2000])
        w.writerow([3, "z", 3000])

    df = run_query(
        f"SELECT A.id, A.val_left, B.val_right "
        f"FROM {{csv:{left_path}}} AS A "
        f"JOIN {{csv:{right_path}}} AS B ON A.id == B.id AND A.lkey == B.rkey;"
    )
    assert len(df) == 2
    assert set(df["id"]) == {1, 3}


def test_selecting_secondary_and_join_column_resolves_correctly(tmp_path):
    # The secondary join column itself (B.rkey here) must still be
    # selectable: normalize_column's "this is a certain, unsuffixed join
    # key" exemption now only applies to each ON clause's *primary* pair
    # (the actual pandas merge key) - a secondary ANDed column falls
    # through to the ordinary runtime __RESOLVE_COL__ check like any other
    # column, rather than being wrongly assumed unsuffixed too.
    import csv as csv_module

    left_path = str(tmp_path / "sel_left.csv")
    with open(left_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["station", "lkey"])
        w.writerow(["S1", "k1"])
        w.writerow(["S2", "k2"])

    right_path = str(tmp_path / "sel_right.csv")
    with open(right_path, "w", newline="", encoding="utf-8") as f:
        w = csv_module.writer(f)
        w.writerow(["station", "rkey"])
        w.writerow(["S1", "k1"])
        w.writerow(["S2", "k2"])

    df = run_query(
        f"SELECT A.station, B.rkey "
        f"FROM {{csv:{left_path}}} AS A "
        f"JOIN {{csv:{right_path}}} AS B ON A.station == B.station AND A.lkey == B.rkey;"
    )
    assert len(df) == 2
    assert set(df["rkey"]) == {"k1", "k2"}
