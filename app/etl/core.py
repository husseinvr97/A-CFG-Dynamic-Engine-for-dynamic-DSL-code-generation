from typing import Any, Callable, Optional, Tuple
import pandas as pd
from app.compiler.ast_nodes import *
from app.etl.data.data_factories import (
    LoaderDataFactory,
    ExtractorDataFactory,
)
from app.etl.data.base_data_types import IExtractor, ILoader
from app.etl.helpers import (
    apply_filtering,
    apply_groupby,
    apply_groupby_with_order,
    check_if_column_names_is_in_group_by,
    convert_select_column_indices_to_name,
    evaluate_expression,
    generate_aggregation_row,
    get_unique,
    group_by_columns_names,
    apply_order_by_without_groupby,
    is_coordinate_like_column,
    _arith_expr_display_name,
)


def extract(data_source_type: str, data_source_path: str) -> pd.DataFrame:
    data_extractor: IExtractor = ExtractorDataFactory.create(
        data_source_type, data_source_path
    )
    data: pd.DataFrame = data_extractor.extract()
    return data


def transform_select(data: pd.DataFrame, criteria: dict) -> pd.DataFrame:
    # Known-issue fix (#8): a SELECT item may now be a computed-column
    # marker, the 3-tuple ("__expr__", expr_tree, alias) that
    # app.compiler.yacc's new "arith_expr [AS alias]" grammar produces.
    # Materializing each one into a real, named column on `data` right
    # here - before any of the rest of this function (aggregation
    # detection, filtering, grouping, ordering) ever runs - means none of
    # that other code needs to know computed columns exist at all: by the
    # time it sees criteria["COLUMNS"], every entry is a plain column-name
    # string or an ordinary aggregation tuple, exactly as before this fix.
    # (GROUP BY's own existing validation just below - a selected column
    # that isn't in the GROUP BY list raises an error - applies to a
    # computed column's alias exactly the way it already applies to a
    # plain one; nothing new needed there either.)
    if criteria["COLUMNS"] != "__all__" and any(
        isinstance(item, tuple) and len(item) == 3 and item[0] == "__expr__"
        for item in criteria["COLUMNS"]
    ):
        data = data.copy()
        materialized_columns = []
        for item in criteria["COLUMNS"]:
            if isinstance(item, tuple) and len(item) == 3 and item[0] == "__expr__":
                _marker, expr_tree, alias = item
                data[alias] = evaluate_expression(data, expr_tree)
                materialized_columns.append(alias)
            else:
                materialized_columns.append(item)
        criteria = {**criteria, "COLUMNS": materialized_columns}

    are_select_columns_aggregation = False
    if criteria["COLUMNS"] != "__all__":
        are_select_columns_aggregation = all(
            type(item) == tuple for item in criteria["COLUMNS"]
        )
    # filtering
    if criteria["FILTER"]:
        data = apply_filtering(data, criteria["FILTER"])

    if (
        not criteria["GROUP"]
        and criteria["ORDER"]
        and not are_select_columns_aggregation
    ):
        order_by_node: OrderByNode = criteria["ORDER"]
        data = apply_order_by_without_groupby(data, order_by_node)

    if criteria["GROUP"]:
        # Known-issue fix (#8, GROUP BY clause): a GROUP BY item may now be
        # a bare arithmetic-expression tree (dict), from the new
        # "group_columns : arith_expr" grammar alternative in
        # app.compiler.yacc (unlike SELECT's computed columns, GROUP BY
        # has no "AS alias" form, so there's no marker tuple here - just
        # the dict itself sitting alongside the existing plain column-name
        # strings). Materialize each one into a real, synthetically-named
        # column on `data` right here, before group_by_columns_names ever
        # runs, and swap the dict for its plain alias string in the group
        # list - so group_by_columns_names, apply_groupby,
        # apply_groupby_with_order and check_if_column_names_is_in_group_by
        # all keep seeing nothing but ordinary column-name strings, exactly
        # as before this fix.
        group_columns_expressions = criteria["GROUP"]
        if any(isinstance(item, dict) for item in group_columns_expressions):
            data = data.copy()
            materialized_group_columns = []
            for item in group_columns_expressions:
                if isinstance(item, dict):
                    alias = _arith_expr_display_name(item)
                    data[alias] = evaluate_expression(data, item)
                    materialized_group_columns.append(alias)
                else:
                    materialized_group_columns.append(item)
            group_columns_expressions = materialized_group_columns

        groupby_columns = get_unique(
            group_by_columns_names(data, group_columns_expressions)
        )
        select_columns = convert_select_column_indices_to_name(
            data, criteria["COLUMNS"]
        )
        if not check_if_column_names_is_in_group_by(select_columns, groupby_columns):
            raise Exception("there are is a column isn't in groupby columns")
        if criteria["ORDER"]:
            order_by_node: OrderByNode = criteria["ORDER"]
            data = apply_groupby_with_order(
                data, select_columns, groupby_columns, order_by_node
            )
        else:
            data = apply_groupby(data, select_columns, groupby_columns)

    else:
        if criteria["COLUMNS"] != "__all__":
            columns: list[str | Tuple] = criteria["COLUMNS"]
            is_column_number: Callable[[str], bool] = lambda x: x.startswith(
                "["
            ) and x.endswith("]")
            # if all the select columns are aggregation functions

            if are_select_columns_aggregation:
                aggregate_columns = []
                for col in columns:
                    func = col[0]
                    col_ref = col[1]
                    if isinstance(col_ref, str) and is_column_number(col_ref):
                        idx = int(col_ref[1:-1])
                        if idx < 0 or idx >= len(data.columns):
                            raise IndexError(f"Column index {idx} out of range")
                        aggregate_columns.append((func, data.columns[idx]))
                    else:
                        aggregate_columns.append((func, col_ref))
                # list of tuples each tuple is (aggregation,colum name)
                aggregate_columns: list[Tuple[str | Any]] = [
                    (
                        (tuple[0], data.columns[int(tuple[1][1:-1])])
                        if is_column_number(tuple[1])
                        else tuple
                    )
                    for tuple in columns
                ]

                data = generate_aggregation_row(data, aggregate_columns)

            else:
                if any(isinstance(col, tuple) for col in columns):
                    raise Exception("Aggregation functions used without GROUP BY")

                column_names = []
                for col in columns:
                    if isinstance(col, str) and is_column_number(col):
                        idx = int(col[1:-1])
                        if idx < 0 or idx >= len(data.columns):
                            raise IndexError(f"Column index {idx} out of range")
                        column_names.append(data.columns[idx])
                    else:
                        column_names.append(col)
                if any(type(column) == tuple for column in columns):
                    raise Exception(
                        "there are aggregation columns in select you should use group by"
                    )
                # assuming that select columns don't contain any aggregate
                column_names = [
                    (
                        data.columns[int(column[1:-1])]
                        if is_column_number(column)
                        else column
                    )
                    for column in columns
                ]

                # Select columns
                data = data[column_names]

    # distinct
    if criteria["DISTINCT"]:
        data = data.drop_duplicates()

    # limit
    if criteria["LIMIT_OR_TAIL"] != None:
        operator, number = criteria["LIMIT_OR_TAIL"]
        if number == 0:
            # empty data frame
            data = pd.DataFrame(columns=data.columns)
        elif operator == "limit":
            data = data[:number]
        else:
            data = data[-number:]

    return data


def join(
    df1: pd.DataFrame,
    df2: pd.DataFrame,
    left_col: str,
    right_col: str,
    how: str = "inner",
    left_suffix: str = "_left",
    right_suffix: str = "_right",
    tolerance: float = None,
) -> pd.DataFrame:
    """
    Join two DataFrames on specified columns.

    Supports chained multi-satellite joins by accepting custom suffixes per call,
    so that columns from earlier joins don't collide with later ones.

    Args:
        df1:           Left DataFrame (the accumulator in chained joins).
        df2:           Right DataFrame (the new satellite being joined in).
        left_col:      Column name in df1 to join on.
        right_col:     Column name in df2 to join on.
        how:           Join type — 'inner', 'left', 'right', or 'outer'.
        left_suffix:   Suffix appended to overlapping columns from df1.
        right_suffix:  Suffix appended to overlapping columns from df2.
        tolerance:     Tolerance for approximate numeric joins. If None, exact match.
                       For coordinates/floats, use decimal places (e.g., 0.0001 for ~11m precision).
    """
    valid_join_types = ["inner", "left", "right", "outer"]
    if how not in valid_join_types:
        raise ValueError(f"Invalid join type '{how}'. Must be one of {valid_join_types}")

    if df1 is None or df2 is None:
        raise ValueError("Input DataFrames must not be None")

    if df1.empty and df2.empty:
        return pd.DataFrame()

    if df1.empty:
        if how in ["inner", "left"]:
            return pd.DataFrame()
        else:
            return df2.copy()

    if df2.empty:
        if how in ["inner", "right"]:
            return pd.DataFrame()
        else:
            return df1.copy()

    if left_col not in df1.columns:
        raise KeyError(
            f"Column '{left_col}' not found in left DataFrame. "
            f"Available: {list(df1.columns)}"
        )
    if right_col not in df2.columns:
        raise KeyError(
            f"Column '{right_col}' not found in right DataFrame. "
            f"Available: {list(df2.columns)}"
        )

    # Handle approximate/fuzzy join for numeric columns
    if tolerance is not None:
        # Check if columns are numeric
        if pd.api.types.is_numeric_dtype(df1[left_col]) and pd.api.types.is_numeric_dtype(df2[right_col]):
            # Use merge_asof for approximate numeric joins (requires sorted data)
            df1_sorted = df1.sort_values(by=left_col).copy()
            df2_sorted = df2.sort_values(by=right_col).copy()

            # merge_asof always keeps every row of the left side (there is no
            # native how= on it), so for an inner join we need our own
            # "did this row actually match" signal to filter by afterwards.
            # dropna(subset=[right_col]) is NOT reliable for that: when
            # left_col == right_col (very common - e.g. both called
            # "latitude"), merge_asof keeps a single, always-populated
            # left-derived key column, so an unmatched row's key is never
            # NaN and nothing gets dropped even though how='inner' was
            # requested. A dedicated marker column that only exists on the
            # right side survives the merge only for rows that actually
            # matched, regardless of what the key columns are named or
            # whether df2's own data happens to contain nulls.
            match_marker = "__etl_join_matched__"
            while match_marker in df1_sorted.columns or match_marker in df2_sorted.columns:
                match_marker += "_"
            df2_sorted[match_marker] = True

            try:
                result = pd.merge_asof(
                    df1_sorted,
                    df2_sorted,
                    left_on=left_col,
                    right_on=right_col,
                    direction='nearest',
                    tolerance=tolerance,
                    suffixes=(left_suffix, right_suffix),
                )
                # merge_asof preserves order, but may differ from original - not ideal for all joins
                # For inner joins, filter to keep only matched rows
                if how == "inner":
                    result = result[result[match_marker].notna()]
                result = result.drop(columns=[match_marker])
            except Exception as e:
                raise Exception(
                    f"Error during approximate join: {str(e)} "
                    f"(left_col={left_col}, right_col={right_col}, tolerance={tolerance})"
                )
        else:
            # Fallback to exact join if not numeric
            try:
                result = df1.merge(
                    df2,
                    left_on=left_col,
                    right_on=right_col,
                    how=how,
                    suffixes=(left_suffix, right_suffix),
                )
            except Exception as e:
                raise Exception(
                    f"Error during join: {str(e)} "
                    f"(left_col={left_col}, right_col={right_col}, how={how})"
                )
    else:
        # Exact join (original behavior)
        try:
            result = df1.merge(
                df2,
                left_on=left_col,
                right_on=right_col,
                how=how,
                suffixes=(left_suffix, right_suffix),
            )
        except Exception as e:
            raise Exception(
                f"Error during join: {str(e)} "
                f"(left_col={left_col}, right_col={right_col}, how={how})"
            )

    return result



def _resolve_join_column(df: pd.DataFrame, bare_name: str, suffix: str) -> str:
    """
    Pick whichever of a join column's two possible post-merge names
    actually holds the *right*-side data on `df`. pandas' merge() only
    appends `suffix` to a column that genuinely collides by name with
    something on the other side of the merge - a column whose name
    happens not to collide keeps its bare name instead. Assuming the
    suffixed form always applies (as the join codegen used to, for the
    second-and-later column of a multi-column AND-joined ON clause)
    raises a KeyError whenever that assumption is wrong.

    Checking the *suffixed* name first (falling back to bare only if it
    isn't present), rather than the other way around, matters when
    left_suffix='' (the convention every caller here uses for the main
    table): if this column's name also happens to exist on the left side
    - which is exactly what a genuine collision looks like - the left
    side's own copy keeps the bare name regardless of whether the right
    side's copy collided too, so "is the bare name present" is true
    either way and can't tell the two cases apart. "Is the suffixed name
    present" can: pandas only ever produces that name as the product of
    an actual collision-driven rename, so finding it is reliable proof
    this is the right side's (renamed) copy; not finding it means there
    was no collision for this column; checking bare first silently read
    the LEFT side's value instead of the right's whenever both existed.
    """
    suffixed_name = f"{bare_name}{suffix}"
    return suffixed_name if suffixed_name in df.columns else bare_name


def join_multi(
    df1: pd.DataFrame,
    df2: pd.DataFrame,
    column_pairs: list,
    how: str = "inner",
    left_suffix: str = "",
    right_suffix: str = "_right",
) -> pd.DataFrame:
    """
    Join df1/df2 on several column pairs combined with AND (column_pairs is
    a list of (left_col, right_col) tuples, all of which must hold for a
    row to match).

    The first pair is joined via join() above (so it gets that function's
    coordinate-tolerance auto-matching and its empty-input handling); each
    further pair is applied as an equality filter on top of that result -
    or, for a coordinate-like left column, a +/-0.0001 tolerance filter -
    resolving which post-merge name actually holds that column via
    _resolve_join_column() instead of assuming it was suffixed.
    """
    if not column_pairs:
        raise ValueError(
            "column_pairs must contain at least one (left_col, right_col) pair"
        )

    left_col0, right_col0 = column_pairs[0]
    tolerance = 0.0001 if is_coordinate_like_column(left_col0) else None
    result = join(
        df1,
        df2,
        left_col0,
        right_col0,
        how=how,
        left_suffix=left_suffix,
        right_suffix=right_suffix,
        tolerance=tolerance,
    )

    for left_col, right_col in column_pairs[1:]:
        if result.empty and len(result.columns) == 0:
            # join() above returned its degenerate "both sides empty"
            # pd.DataFrame() - there is no column to filter on, and no rows
            # to filter anyway, so there is nothing further to apply.
            break
        if left_col not in result.columns:
            raise KeyError(
                f"Column '{left_col}' not found after join. "
                f"Available: {list(result.columns)}"
            )
        right_col_actual = _resolve_join_column(result, right_col, right_suffix)
        if right_col_actual not in result.columns:
            raise KeyError(
                f"Column '{right_col}' not found after join. "
                f"Available: {list(result.columns)}"
            )
        if is_coordinate_like_column(left_col):
            mask = (result[left_col] - result[right_col_actual]).abs() <= 0.0001
        else:
            mask = result[left_col] == result[right_col_actual]
        mask = mask | (result[left_col].isna() & result[right_col_actual].isna())
        result = result[mask]

    return result


def join_with_or(
    df1: pd.DataFrame,
    df2: pd.DataFrame,
    dnf_clauses: list,
    how: str = "inner",
    left_suffix: str = "",
    right_suffix: str = "_right",
) -> pd.DataFrame:
    """
    Join df1/df2 on an ON-condition that combines column-equality tests
    with OR, given in disjunctive normal form: dnf_clauses is a list of
    "AND-clauses", each itself a list of (left_col, right_col) pairs. The
    overall match condition is the OR, across clauses, of the AND, within
    each clause, of that clause's equality (or coordinate-tolerance) test -
    i.e. a row matches if it satisfies *every* pair in *any one* clause.

    A single clause is equivalent to join_multi() for how='inner'; this
    function's own job is handling how='left'/'right'/'outer' correctly
    when there is more than one clause: a row is only "unmatched" (and so
    only gets a NaN-filled row added) if it fails to match under every
    clause, not just the first one tried, and a row that matches under
    several clauses is never duplicated in the result.

    This mirrors how join()/join_multi() are called elsewhere in the
    generated code: left_suffix is expected to be '' (the main table in a
    query is never itself suffixed), and this function's own
    outer-completion step only reconstructs the correct post-merge column
    names under that convention.
    """
    valid_join_types = ["inner", "left", "right", "outer"]
    if how not in valid_join_types:
        raise ValueError(f"Invalid join type '{how}'. Must be one of {valid_join_types}")
    if df1 is None or df2 is None:
        raise ValueError("Input DataFrames must not be None")
    if not dnf_clauses or not all(dnf_clauses):
        raise ValueError("dnf_clauses must contain at least one non-empty AND-clause")

    # Tag each row with its own identity before any merging happens, so
    # that rows can be matched back up (to dedupe matches found via more
    # than one clause, and to find rows no clause matched) regardless of
    # what the actual join columns contain - including duplicate data
    # values, which would make matching by column value instead of row
    # identity unreliable.
    left_id_col = "__join_or_left_row_id__"
    while left_id_col in df1.columns or left_id_col in df2.columns:
        left_id_col += "_"
    right_id_col = "__join_or_right_row_id__"
    while right_id_col in df1.columns or right_id_col in df2.columns:
        right_id_col += "_"

    df1_tagged = df1.copy()
    df1_tagged[left_id_col] = range(len(df1_tagged))
    df2_tagged = df2.copy()
    df2_tagged[right_id_col] = range(len(df2_tagged))

    matched_parts = []
    for clause in dnf_clauses:
        part = join_multi(
            df1_tagged,
            df2_tagged,
            clause,
            how="inner",
            left_suffix=left_suffix,
            right_suffix=right_suffix,
        )
        if not part.empty:
            matched_parts.append(part)

    if matched_parts:
        matched = pd.concat(matched_parts, ignore_index=True)
        matched = matched.drop_duplicates(
            subset=[left_id_col, right_id_col]
        ).reset_index(drop=True)
    else:
        # No clause matched any row. Get the correctly-shaped (suffixed)
        # empty frame by running a real join_multi on the actual data and
        # keeping only its column shape, not whichever rows happen to
        # match under plain how='inner' - this stays correct even when
        # df1/df2 are themselves empty, since join()'s own empty-input
        # handling decides the shape in that case, same as everywhere else.
        shaped = join_multi(
            df1_tagged,
            df2_tagged,
            dnf_clauses[0],
            how="inner",
            left_suffix=left_suffix,
            right_suffix=right_suffix,
        )
        matched = shaped.iloc[0:0].copy()

    extra_parts = [matched]

    if how in ("left", "outer"):
        matched_left_ids = set(matched[left_id_col]) if left_id_col in matched.columns else set()
        unmatched_left = df1_tagged[~df1_tagged[left_id_col].isin(matched_left_ids)]
        if not unmatched_left.empty:
            # Rename any column that genuinely collided during the real
            # joins (and so was suffixed in `matched`) to match - a column
            # that didn't collide keeps its bare name, which already
            # matches `matched`'s, so pandas' own concat alignment fills
            # every right-side column with NaN for these rows correctly.
            # Checking the suffixed name first (not bare-first) matters
            # for the same reason _resolve_join_column does: with
            # left_suffix='' a colliding column keeps a bare copy on the
            # left side regardless of what happened to the right side's
            # copy, so "is the bare name present in matched" can't tell a
            # genuine collision (where this column's real counterpart is
            # the *suffixed* one) from no collision at all.
            rename_map = {}
            for col in df1_tagged.columns:
                if col == left_id_col:
                    continue
                suffixed = f"{col}{left_suffix}"
                if suffixed in matched.columns:
                    rename_map[col] = suffixed
                # else: bare name already matches (or this column
                # vanished, an acceptable degenerate fallback) - no rename.
            if rename_map:
                unmatched_left = unmatched_left.rename(columns=rename_map)
            extra_parts.append(unmatched_left)

    if how in ("right", "outer"):
        matched_right_ids = set(matched[right_id_col]) if right_id_col in matched.columns else set()
        unmatched_right = df2_tagged[~df2_tagged[right_id_col].isin(matched_right_ids)]
        if not unmatched_right.empty:
            # Suffixed-first for the same reason as the left-side block
            # above (and _resolve_join_column): a column that collided
            # keeps a bare copy on the LEFT side in `matched` regardless
            # of the right side's own fate, so checking "is the bare name
            # already in matched" first can't distinguish "this right
            # column collided and is now named with the suffix" from "it
            # didn't collide at all" - it would silently line this
            # right-side column up against the left side's unrelated
            # same-named column instead of its own (suffixed) one.
            rename_map = {}
            for col in df2_tagged.columns:
                if col == right_id_col:
                    continue
                suffixed = f"{col}{right_suffix}"
                if suffixed in matched.columns:
                    rename_map[col] = suffixed
                # else: bare name already matches (or this column
                # vanished, an acceptable degenerate fallback) - no rename.
            if rename_map:
                unmatched_right = unmatched_right.rename(columns=rename_map)
            extra_parts.append(unmatched_right)

    result = (
        pd.concat(extra_parts, ignore_index=True) if len(extra_parts) > 1 else matched
    )
    result = result.drop(columns=[left_id_col, right_id_col], errors="ignore")
    return result


def load(
    data: pd.DataFrame,
    source_type: str,
    data_destination: str,
    mode: Optional[str] = None,
) -> None:
    # `mode` is left unset by default and only forwarded when a caller
    # explicitly asks for one, rather than picking a single default here
    # and forcing every destination kind onto it. That matters because
    # flat-file loaders and the database loader each already had their
    # own, different, pre-existing meaning for "no mode specified" before
    # `mode` existed at all: a flat file was overwritten outright (used by
    # SELECT ... INTO), while a database table was always appended to
    # (also used by SELECT ... INTO, just for that destination kind).
    # Forcing a single default here would silently change one of those
    # two long-standing, real behaviors for every caller that doesn't
    # pass `mode` - INSERT and UPDATE/DELETE do pass it explicitly
    # ("append" and "overwrite" respectively), so this only affects
    # SELECT ... INTO, which doesn't.
    try:
        data_loader: ILoader = LoaderDataFactory.create(source_type, data_destination)
        if mode is None:
            data_loader.load(data)
        else:
            data_loader.load(data, mode=mode)
    except Exception as e:
        raise Exception(f"Error loading data to '{source_type}:{data_destination}': {str(e)}")


# Utilities
def preview_data(data: pd.DataFrame, rows: int = 5) -> pd.DataFrame:
    return data.head(rows)

def get_data_info(data: pd.DataFrame) -> dict:
    return {
        "shape": data.shape,
        "columns": list(data.columns),
        "dtypes": {col: str(dtype) for col, dtype in data.dtypes.items()},
        "memory_usage": data.memory_usage(deep=True).sum(),
        "null_counts": data.isnull().sum().to_dict(),
    }
