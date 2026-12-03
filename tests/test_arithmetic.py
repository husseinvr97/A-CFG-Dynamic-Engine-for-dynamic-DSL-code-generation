"""
Regression tests for known issue #8: QueryFlow accepted no arithmetic
(+ - * / %) anywhere, even though the lexer already emitted the operator
tokens internally. Per the user's explicit scope decision, arithmetic is
now supported in all four clauses it can appear in: WHERE, SELECT,
GROUP BY and ORDER BY.

Exercised the same way the GUI does: compile a query string to Python,
execute that Python, and check the resulting DataFrame - see
test_compiler.py's run_query, duplicated here so this file stays
self-contained and can be run on its own.

Run with:  pytest tests/test_arithmetic.py
"""

import pandas as pd
import pytest

from app.core.result_monad import Success
from app.etl.controllers import compile_to_python, execute_python_code
from app.etl.helpers import evaluate_expression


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
# WHERE
# ---------------------------------------------------------------------------


def test_where_multiplication(sales_dataset):
    # price * quantity: A(10*1=10) A(20*2=40) B(10*3=30) B(5*4=20) C(100*1=100)
    df = run_query(
        f"SELECT category, price, quantity FROM {{csv:{sales_dataset}}} "
        f"WHERE price * quantity > 25;"
    )
    assert sorted(df["category"].tolist()) == ["A", "B", "C"]
    assert len(df) == 3


def test_where_mixed_precedence_matches_python_semantics(sales_dataset):
    # price - quantity * 3: A(10-3=7) A(20-6=14) B(10-9=1) B(5-12=-7) C(100-3=97)
    # Python/standard precedence: * binds tighter than -, confirmed here by
    # hand-computing the same expression directly with pandas/python below
    # rather than hardcoding a possibly-wrong expected row set.
    data = pd.DataFrame(
        {
            "category": ["A", "A", "B", "B", "C"],
            "price": [10, 20, 10, 5, 100],
            "quantity": [1, 2, 3, 4, 1],
        }
    )
    expected_mask = (data["price"] - data["quantity"] * 3) > 5
    expected_categories = sorted(data.loc[expected_mask, "category"].tolist())

    df = run_query(
        f"SELECT category, price, quantity FROM {{csv:{sales_dataset}}} "
        f"WHERE price - quantity * 3 > 5;"
    )
    assert sorted(df["category"].tolist()) == expected_categories


def test_where_division_and_modulo(sales_dataset):
    df = run_query(
        f"SELECT category FROM {{csv:{sales_dataset}}} WHERE price / quantity >= 10;"
    )
    # A(10/1=10) A(20/2=10) B(10/3=3.33) B(5/4=1.25) C(100/1=100)
    assert sorted(df["category"].tolist()) == ["A", "A", "C"]

    df = run_query(
        f"SELECT category FROM {{csv:{sales_dataset}}} WHERE price % quantity == 0;"
    )
    # A(10%1=0) A(20%2=0) B(10%3=1) B(5%4=1) C(100%1=0)
    assert sorted(df["category"].tolist()) == ["A", "A", "C"]


# ---------------------------------------------------------------------------
# SELECT
# ---------------------------------------------------------------------------


def test_select_computed_column_auto_named(sales_dataset):
    df = run_query(
        f"SELECT price * 2 FROM {{csv:{sales_dataset}}} LIMIT 1;"
    )
    assert list(df.columns) == ["price_times_2"]
    assert df["price_times_2"].iloc[0] == 20


def test_select_computed_column_with_alias(sales_dataset):
    df = run_query(
        f"SELECT category, price - quantity AS diff FROM {{csv:{sales_dataset}}};"
    )
    assert "diff" in df.columns
    assert df.loc[df["category"] == "A", "diff"].tolist() == [9, 18]


def test_select_computed_column_two_columns(sales_dataset):
    df = run_query(
        f"SELECT price * quantity AS total FROM {{csv:{sales_dataset}}};"
    )
    assert df["total"].tolist() == [10, 40, 30, 20, 100]


# ---------------------------------------------------------------------------
# GROUP BY
# ---------------------------------------------------------------------------


def test_group_by_computed_expression_auto_named(sales_dataset):
    df = run_query(
        f"SELECT price * quantity, SUM(price) FROM {{csv:{sales_dataset}}} "
        f"GROUP BY price * quantity;"
    )
    assert "price_times_quantity" in df.columns
    assert "sum_price" in df.columns
    # every row has a distinct price*quantity, so no collapsing happens -
    # each group's sum_price is just that row's own price
    result = dict(zip(df["price_times_quantity"], df["sum_price"]))
    assert result == {10: 10, 40: 20, 30: 10, 20: 5, 100: 100}


def test_group_by_plain_column_plus_computed_expression(sales_dataset):
    df = run_query(
        f"SELECT category, price - quantity, SUM(price) FROM {{csv:{sales_dataset}}} "
        f"GROUP BY category, price - quantity;"
    )
    assert set(df.columns) == {"category", "price_minus_quantity", "sum_price"}
    assert len(df) == 5  # no two rows share both category and price-quantity


def test_group_by_computed_expression_select_mismatch_raises(sales_dataset):
    # Selecting a plain column that is neither in GROUP BY nor aggregated
    # is already an error for ordinary columns; the same rule must still
    # apply once GROUP BY's list can also contain arithmetic expressions.
    with pytest.raises(AssertionError):
        run_query(
            f"SELECT quantity, SUM(price) FROM {{csv:{sales_dataset}}} "
            f"GROUP BY price * quantity;"
        )


# ---------------------------------------------------------------------------
# ORDER BY
# ---------------------------------------------------------------------------


def test_order_by_computed_expression_without_group_by(sales_dataset):
    df = run_query(
        f"SELECT category, price, quantity FROM {{csv:{sales_dataset}}} "
        f"ORDER BY price * quantity DESC;"
    )
    # price*quantity descending: C(100) A(40) B(30) B(20) A(10)
    assert df["category"].tolist() == ["C", "A", "B", "B", "A"]


def test_order_by_computed_expression_with_group_by(sales_dataset):
    df = run_query(
        f"SELECT price * quantity, SUM(price) FROM {{csv:{sales_dataset}}} "
        f"GROUP BY price * quantity ORDER BY price * quantity DESC;"
    )
    assert df["price_times_quantity"].tolist() == [100, 40, 30, 20, 10]


def test_order_by_computed_expression_not_in_group_by_raises(sales_dataset):
    with pytest.raises(AssertionError):
        run_query(
            f"SELECT category, SUM(price) FROM {{csv:{sales_dataset}}} "
            f"GROUP BY category ORDER BY price * quantity DESC;"
        )


# ---------------------------------------------------------------------------
# All four clauses together
# ---------------------------------------------------------------------------


def test_all_four_clauses_combined(sales_dataset):
    df = run_query(
        f"SELECT category, price - quantity, SUM(price) FROM {{csv:{sales_dataset}}} "
        f"WHERE price * quantity > 10 "
        f"GROUP BY category, price - quantity "
        f"ORDER BY price - quantity DESC;"
    )
    assert set(df.columns) == {"category", "price_minus_quantity", "sum_price"}
    # price*quantity>10 filters out A(10,1)=10; remaining rows' price-quantity
    # values, descending: C(99) A(18) B(7) B(1)
    assert df["price_minus_quantity"].tolist() == [99, 18, 7, 1]


# ---------------------------------------------------------------------------
# evaluate_expression (shared runtime evaluator) - direct unit tests
# ---------------------------------------------------------------------------


def test_evaluate_expression_leaf_resolution_matches_pre_fix_rules():
    data = pd.DataFrame({"price": [10, 20], "quantity": [1, 2]})

    # bare column name
    assert evaluate_expression(data, "price").tolist() == [10, 20]
    # quoted string literal
    assert evaluate_expression(data, '"hello"') == "hello"
    # "[N]" positional column index
    assert evaluate_expression(data, "[1]").tolist() == [1, 2]
    # plain literal (already a real int/float at parse time)
    assert evaluate_expression(data, 5) == 5


def test_evaluate_expression_arithmetic_tree():
    data = pd.DataFrame({"price": [10, 20], "quantity": [1, 2]})
    tree = {"type": "*", "left": "price", "right": "quantity"}
    assert evaluate_expression(data, tree).tolist() == [10, 40]

    nested_tree = {
        "type": "+",
        "left": {"type": "*", "left": "price", "right": "quantity"},
        "right": 1,
    }
    assert evaluate_expression(data, nested_tree).tolist() == [11, 41]
