from dataclasses import dataclass
from enum import Enum


class SortingWay(Enum):
    ASC = "asc"
    DESC = "desc"

    def __str__(self):
        return f"{self.__class__.__name__}.{self.name}"

    def __repr__(self):
        return str(self)


@dataclass
class ColumnNameNode:
    name: str


@dataclass
class ColumnIndexNode:
    index: int


@dataclass
class AggregationNode:
    function: str
    column: ColumnNameNode | ColumnIndexNode


@dataclass
class ExpressionNode:
    """Known-issue fix (#8, ORDER BY clause): wraps a bare arithmetic
    expression tree (the same {"type", "left", "right"} dict shape used by
    WHERE/SELECT/GROUP BY) so it can sit inside an OrderByParameter
    alongside ColumnNameNode/ColumnIndexNode/AggregationNode - "ORDER BY
    price * quantity" materializes this expr into a real column at
    runtime (see apply_order_by_without_groupby / apply_groupby_with_order
    in app.etl.helpers) rather than trying to sort by a dict directly."""

    expr: dict | str | int | float


@dataclass
class OrderByParameter:
    parameter: ColumnNameNode | ColumnIndexNode | AggregationNode
    way: SortingWay


@dataclass
class OrderByNode:
    parameters: list[OrderByParameter]
