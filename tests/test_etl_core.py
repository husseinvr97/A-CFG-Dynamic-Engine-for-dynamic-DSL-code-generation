"""
Unit tests for app/etl/core.py: extract/load (via the CSV data source),
join (all how= variants, tolerance=, and the error/edge cases: invalid
`how`, missing columns, empty DataFrames), and join_multi/join_with_or
(the multi-column-per-clause and OR-combined join helpers the compiler's
JOIN...ON codegen calls into).

These are one layer below the compiler: no query string is parsed here,
just the ETL functions called directly with small DataFrames.

Run with:  pytest tests/test_etl_core.py
"""

import csv

import pandas as pd
import pytest

from app.etl.core import extract, join, join_multi, join_with_or, load


def _write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# extract / load
# ---------------------------------------------------------------------------

def test_extract_csv_returns_dataframe_with_expected_shape(tmp_path):
    path = str(tmp_path / "source.csv")
    _write_csv(path, ["name", "age"], [["Alice", 30], ["Bob", 25]])
    df = extract("csv", path)
    assert list(df.columns) == ["name", "age"]
    assert len(df) == 2


def test_load_csv_writes_data_without_index_column(tmp_path):
    path = str(tmp_path / "target.csv")
    df = pd.DataFrame({"name": ["Alice"], "age": [30]})
    load(df, "csv", path)
    written = pd.read_csv(path)
    assert list(written.columns) == ["name", "age"]  # no "Unnamed: 0" index column
    assert written.iloc[0]["name"] == "Alice"


def test_load_invalid_source_type_raises():
    df = pd.DataFrame({"a": [1]})
    with pytest.raises(Exception):
        load(df, "not_a_real_type", "/tmp/whatever.nope")


# ---------------------------------------------------------------------------
# join: basic how= variants (exact, no tolerance)
# ---------------------------------------------------------------------------

def _left_df():
    return pd.DataFrame({"name": ["Alice", "Bob", "Cara"], "age": [30, 25, 40]})


def _right_df():
    return pd.DataFrame({"name": ["Alice", "Bob", "Dan"], "score": [90, 80, 70]})


def test_join_inner_keeps_only_matching_rows():
    result = join(_left_df(), _right_df(), "name", "name", how="inner")
    assert sorted(result["name"].tolist()) == ["Alice", "Bob"]


def test_join_left_keeps_all_left_rows():
    result = join(_left_df(), _right_df(), "name", "name", how="left")
    assert sorted(result["name"].tolist()) == ["Alice", "Bob", "Cara"]
    assert result.loc[result["name"] == "Cara", "score"].isna().all()


def test_join_right_keeps_all_right_rows():
    result = join(_left_df(), _right_df(), "name", "name", how="right")
    assert sorted(result["name"].tolist()) == ["Alice", "Bob", "Dan"]
    assert result.loc[result["name"] == "Dan", "age"].isna().all()


def test_join_outer_keeps_all_rows_from_both_sides():
    result = join(_left_df(), _right_df(), "name", "name", how="outer")
    assert sorted(result["name"].tolist()) == ["Alice", "Bob", "Cara", "Dan"]


def test_join_applies_custom_suffixes_on_column_collision():
    left = pd.DataFrame({"key": [1, 2], "value": ["a", "b"]})
    right = pd.DataFrame({"key": [1, 2], "value": ["x", "y"]})
    result = join(left, right, "key", "key", how="inner", left_suffix="_L", right_suffix="_R")
    assert "value_L" in result.columns
    assert "value_R" in result.columns


# ---------------------------------------------------------------------------
# join: error / edge cases
# ---------------------------------------------------------------------------

def test_join_invalid_how_raises_value_error():
    with pytest.raises(ValueError, match="Invalid join type"):
        join(_left_df(), _right_df(), "name", "name", how="sideways")


def test_join_missing_left_column_raises_key_error():
    with pytest.raises(KeyError):
        join(_left_df(), _right_df(), "not_a_column", "name", how="inner")


def test_join_missing_right_column_raises_key_error():
    with pytest.raises(KeyError):
        join(_left_df(), _right_df(), "name", "not_a_column", how="inner")


def test_join_none_dataframe_raises_value_error():
    with pytest.raises(ValueError):
        join(None, _right_df(), "name", "name", how="inner")


def test_join_both_empty_returns_empty_dataframe():
    result = join(pd.DataFrame(), pd.DataFrame(), "name", "name", how="inner")
    assert result.empty


@pytest.mark.parametrize("how", ["inner", "left"])
def test_join_empty_left_with_inner_or_left_returns_empty(how):
    empty_left = pd.DataFrame({"name": [], "age": []})
    result = join(empty_left, _right_df(), "name", "name", how=how)
    assert result.empty


@pytest.mark.parametrize("how", ["right", "outer"])
def test_join_empty_left_with_right_or_outer_returns_right_unchanged(how):
    empty_left = pd.DataFrame({"name": [], "age": []})
    result = join(empty_left, _right_df(), "name", "name", how=how)
    assert sorted(result["name"].tolist()) == sorted(_right_df()["name"].tolist())


@pytest.mark.parametrize("how", ["inner", "right"])
def test_join_empty_right_with_inner_or_right_returns_empty(how):
    empty_right = pd.DataFrame({"name": [], "score": []})
    result = join(_left_df(), empty_right, "name", "name", how=how)
    assert result.empty


@pytest.mark.parametrize("how", ["left", "outer"])
def test_join_empty_right_with_left_or_outer_returns_left_unchanged(how):
    empty_right = pd.DataFrame({"name": [], "score": []})
    result = join(_left_df(), empty_right, "name", "name", how=how)
    assert sorted(result["name"].tolist()) == sorted(_left_df()["name"].tolist())


# ---------------------------------------------------------------------------
# join: tolerance-based (fuzzy) numeric joins
# ---------------------------------------------------------------------------

def test_join_tolerance_inner_keeps_only_close_matches():
    left = pd.DataFrame({"station": ["A", "B", "C"], "lat": [10.0, 20.0, 30.0]})
    right = pd.DataFrame({"lat": [10.00005, 20.5, 99.0], "reading": [1, 2, 3]})
    result = join(left, right, "lat", "lat", how="inner", tolerance=0.001)
    # A matches (diff 0.00005), B and C have no close match.
    assert result["station"].tolist() == ["A"]


def test_join_tolerance_left_keeps_all_left_rows_even_unmatched():
    left = pd.DataFrame({"station": ["A", "B"], "lat": [10.0, 20.0]})
    right = pd.DataFrame({"lat": [10.00005], "reading": [1]})
    result = join(left, right, "lat", "lat", how="left", tolerance=0.001)
    assert sorted(result["station"].tolist()) == ["A", "B"]
    assert result.loc[result["station"] == "B", "reading"].isna().all()


def test_join_tolerance_non_numeric_falls_back_to_exact_join():
    # tolerance is given, but the join columns are strings - core.join must
    # fall back to an ordinary exact merge rather than erroring out trying
    # to run merge_asof on non-numeric data.
    left = pd.DataFrame({"name": ["Alice", "Bob"], "age": [30, 25]})
    right = pd.DataFrame({"name": ["Alice", "Bob"], "score": [90, 80]})
    result = join(left, right, "name", "name", how="inner", tolerance=0.001)
    assert sorted(result["name"].tolist()) == ["Alice", "Bob"]


def test_join_tolerance_respects_tight_bound():
    left = pd.DataFrame({"station": ["A"], "lat": [10.0]})
    right = pd.DataFrame({"lat": [10.0005], "reading": [1]})
    # Well within a loose tolerance...
    loose = join(left, right, "lat", "lat", how="inner", tolerance=0.001)
    assert loose["station"].tolist() == ["A"]
    # ...but outside a tight one.
    tight = join(left, right, "lat", "lat", how="inner", tolerance=0.00001)
    assert tight.empty


# ---------------------------------------------------------------------------
# join_multi: several AND-combined column pairs in one join
# ---------------------------------------------------------------------------

def test_join_multi_single_pair_matches_plain_join():
    left = pd.DataFrame({"key": [1, 2, 3], "value": ["a", "b", "c"]})
    right = pd.DataFrame({"key": [1, 2, 4], "score": [10, 20, 40]})
    result = join_multi(left, right, [("key", "key")], how="inner")
    assert sorted(result["value"].tolist()) == ["a", "b"]


def test_join_multi_second_pair_filters_down_to_rows_matching_both():
    left = pd.DataFrame({"id": [1, 1, 2], "lkey": ["x", "y", "z"], "value": ["a", "b", "c"]})
    right = pd.DataFrame({"id": [1, 1, 2], "rkey": ["x", "nope", "z"], "score": [10, 20, 30]})
    result = join_multi(left, right, [("id", "id"), ("lkey", "rkey")], how="inner", right_suffix="_r")
    # Only id=1/lkey="x" (vs rkey="x") and id=2/lkey="z" (vs rkey="z") satisfy both pairs.
    assert sorted(result["value"].tolist()) == ["a", "c"]


def test_join_multi_second_pair_non_colliding_name_does_not_raise_keyerror():
    # Regression test for the bug this fix addresses: "rkey" never
    # collides with any column on the left side, so pandas keeps it
    # unsuffixed after the first merge - join_multi must resolve that
    # correctly instead of assuming it was renamed to "rkey_r".
    left = pd.DataFrame({"id": [1, 2], "lkey": ["x", "y"], "value": ["a", "b"]})
    right = pd.DataFrame({"id": [1, 2], "rkey": ["x", "nope"], "score": [10, 20]})
    result = join_multi(left, right, [("id", "id"), ("lkey", "rkey")], how="inner", right_suffix="_r")
    assert result["value"].tolist() == ["a"]


def test_join_multi_coordinate_like_secondary_pair_uses_tolerance():
    left = pd.DataFrame({"id": [1, 2], "lat": [10.0, 20.0], "value": ["a", "b"]})
    right = pd.DataFrame({"id": [1, 2], "lat": [10.00005, 25.0], "score": [10, 20]})
    result = join_multi(left, right, [("id", "id"), ("lat", "lat")], how="inner", right_suffix="_r")
    # id=1's lat values are within the 0.0001 coordinate tolerance; id=2's are not.
    assert result["value"].tolist() == ["a"]


def test_join_multi_empty_column_pairs_raises_value_error():
    left = pd.DataFrame({"key": [1]})
    right = pd.DataFrame({"key": [1]})
    with pytest.raises(ValueError):
        join_multi(left, right, [], how="inner")


# ---------------------------------------------------------------------------
# join_with_or: OR-combined ON clauses, given as DNF clause lists
# ---------------------------------------------------------------------------

def test_join_with_or_single_clause_matches_plain_join():
    left = pd.DataFrame({"key": [1, 2, 3], "value": ["a", "b", "c"]})
    right = pd.DataFrame({"key": [1, 2, 4], "score": [10, 20, 40]})
    result = join_with_or(left, right, [[("key", "key")]], how="inner", right_suffix="_r")
    assert sorted(result["value"].tolist()) == ["a", "b"]


def test_join_with_or_unions_and_dedupes_rows_matching_several_clauses():
    left = pd.DataFrame({"id": [1, 2, 3], "code": ["C1", "C2", "C3"], "value": ["a", "b", "c"]})
    right = pd.DataFrame({"id": [1, 99, 3], "code": ["ZZ", "C2", "C3"], "score": [10, 20, 30]})
    # a matches only via id, b matches only via code, c matches via BOTH -
    # c must appear exactly once in the result, not twice.
    result = join_with_or(
        left, right, [[("id", "id")], [("code", "code")]], how="inner", right_suffix="_r"
    )
    assert sorted(result["value"].tolist()) == ["a", "b", "c"]
    assert len(result) == 3


def test_join_with_or_left_keeps_unmatched_left_row_as_nan():
    left = pd.DataFrame({"id": [1, 4], "code": ["C1", "NOPE"], "value": ["a", "nobody"]})
    right = pd.DataFrame({"id": [1, 99], "code": ["ZZ", "QQ"], "score": [10, 20]})
    result = join_with_or(
        left, right, [[("id", "id")], [("code", "code")]], how="left", right_suffix="_r"
    )
    assert len(result) == 2
    assert result.loc[result["value"] == "nobody", "score"].isna().all()
    assert result.loc[result["value"] == "a", "score"].iloc[0] == 10


def test_join_with_or_right_keeps_unmatched_right_row_as_nan():
    left = pd.DataFrame({"id": [1], "code": ["C1"], "value": ["a"]})
    right = pd.DataFrame({"id": [1, 777], "code": ["ZZ", "NOPE"], "score": [10, 99]})
    result = join_with_or(
        left, right, [[("id", "id")], [("code", "code")]], how="right", right_suffix="_r"
    )
    assert len(result) == 2
    assert result.loc[result["score"] == 99, "value"].isna().all()


def test_join_with_or_outer_keeps_unmatched_rows_from_both_sides():
    left = pd.DataFrame({"id": [1, 55], "code": ["C1", "NADA"], "value": ["a", "orphan"]})
    right = pd.DataFrame({"id": [1, 777], "code": ["ZZ", "NOPE"], "score": [10, 99]})
    result = join_with_or(
        left, right, [[("id", "id")], [("code", "code")]], how="outer", right_suffix="_r"
    )
    assert len(result) == 3
    assert result.loc[result["value"] == "orphan", "score"].isna().all()
    assert result.loc[result["score"] == 99, "value"].isna().all()


def test_join_with_or_no_match_returns_empty_with_correct_columns():
    left = pd.DataFrame({"id": [1], "code": ["C1"], "value": ["a"]})
    right = pd.DataFrame({"id": [100], "code": ["ZZZ"], "score": [1]})
    result = join_with_or(
        left, right, [[("id", "id")], [("code", "code")]], how="inner", right_suffix="_r"
    )
    assert result.empty
    assert "value" in result.columns
    assert "score" in result.columns


def test_join_with_or_invalid_how_raises_value_error():
    left = pd.DataFrame({"id": [1]})
    right = pd.DataFrame({"id": [1]})
    with pytest.raises(ValueError, match="Invalid join type"):
        join_with_or(left, right, [[("id", "id")]], how="sideways")


def test_join_with_or_empty_dnf_clauses_raises_value_error():
    left = pd.DataFrame({"id": [1]})
    right = pd.DataFrame({"id": [1]})
    with pytest.raises(ValueError):
        join_with_or(left, right, [], how="inner")
