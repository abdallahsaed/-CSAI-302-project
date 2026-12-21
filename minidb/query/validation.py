"""Strict, code-execution-free validation for MiniDB queries."""
import math
from typing import Any, Optional, Tuple

from ..errors import QueryValidationError
from ..schema import FLOAT, INT, TEXT
from .expressions import (
    ALLOWED_EXECUTION_MODES,
    ALLOWED_OPERATORS,
    Predicate,
    QuerySpec,
)

_I64_MIN, _I64_MAX = -(1 << 63), (1 << 63) - 1


def validate_table(db, table_name: str):
    if not isinstance(table_name, str) or not table_name:
        raise QueryValidationError("table name must be a non-empty string")
    if table_name not in db.tables:
        raise QueryValidationError(f"unknown table {table_name!r}")
    return db.tables[table_name]


def validate_column(schema, column: Any) -> str:
    if not isinstance(column, str) or not column:
        raise QueryValidationError(f"column name must be a non-empty string, got {column!r}")
    if column not in schema.index:
        raise QueryValidationError(
            f"unknown column {column!r}; available columns: {schema.names}"
        )
    return column


def validate_projection(schema, columns) -> Optional[Tuple[str, ...]]:
    if columns is None:
        return None
    if isinstance(columns, (str, bytes)) or not isinstance(columns, (tuple, list)):
        raise QueryValidationError("projection columns must be a tuple or list of column names")
    if len(columns) == 0:
        raise QueryValidationError("projection must specify at least one column")
    return tuple(validate_column(schema, col) for col in columns)


def validate_operator(operator: Any) -> str:
    if not isinstance(operator, str):
        raise QueryValidationError(f"operator must be a string, got {operator!r}")
    op = operator.strip().upper()
    if op not in ALLOWED_OPERATORS:
        raise QueryValidationError(
            f"unsupported operator {operator!r}; allowed operators: {ALLOWED_OPERATORS}"
        )
    return op


def validate_scalar_value(column: str, col_type: str, value: Any):
    """Validate a single operand value against a MiniDB column type."""
    if col_type == INT:
        if type(value) is not int or not (_I64_MIN <= value <= _I64_MAX):
            raise QueryValidationError(
                f"column {column!r} (INT) expects a 64-bit int operand, got {value!r}"
            )
        return value
    if col_type == FLOAT:
        if type(value) is int:
            return float(value)
        if type(value) is not float or math.isnan(value):
            raise QueryValidationError(
                f"column {column!r} (FLOAT) expects a numeric operand, got {value!r}"
            )
        return value
    if col_type == TEXT:
        if type(value) is not str:
            raise QueryValidationError(
                f"column {column!r} (TEXT) expects a str operand, got {value!r}"
            )
        return value
    raise QueryValidationError(f"unsupported column type {col_type!r} for {column!r}")


def validate_predicate(schema, column: Any, operator: Any, value: Any) -> Predicate:
    """Validate and normalize a single filter predicate."""
    col = validate_column(schema, column)
    op = validate_operator(operator)
    col_type = schema.types[schema.index[col]]

    if op == "BETWEEN":
        if not isinstance(value, (tuple, list)) or len(value) != 2:
            raise QueryValidationError(
                f"BETWEEN on {col!r} requires a (low, high) pair, got {value!r}"
            )
        low = validate_scalar_value(col, col_type, value[0])
        high = validate_scalar_value(col, col_type, value[1])
        return Predicate(col, op, (low, high))

    if op == "IN":
        if isinstance(value, (str, bytes, dict)) or not isinstance(
            value, (tuple, list, set, frozenset)
        ):
            raise QueryValidationError(
                f"IN on {col!r} requires a tuple, list, set, or frozenset, got {value!r}"
            )
        validated = frozenset(validate_scalar_value(col, col_type, item) for item in value)
        return Predicate(col, op, validated)

    normalized_value = validate_scalar_value(col, col_type, value)
    return Predicate(col, op, normalized_value)


def validate_limit(limit: Any) -> Optional[int]:
    if limit is None:
        return None
    if type(limit) is not int or limit < 0:
        raise QueryValidationError(f"limit must be a non-negative int or None, got {limit!r}")
    return limit


def validate_batch_size(batch_size: Any) -> int:
    if type(batch_size) is not int or batch_size < 1:
        raise QueryValidationError(f"batch_size must be a positive int, got {batch_size!r}")
    return batch_size


def validate_execution_mode(mode: Any) -> str:
    if not isinstance(mode, str):
        raise QueryValidationError(f"execution_mode must be a string, got {mode!r}")
    normalized = mode.strip().lower()
    if normalized not in ALLOWED_EXECUTION_MODES:
        raise QueryValidationError(
            f"unsupported execution_mode {mode!r}; allowed: {ALLOWED_EXECUTION_MODES}"
        )
    return normalized


def validate_query_spec(db, spec: QuerySpec) -> QuerySpec:
    """Re-validate an entire QuerySpec against current database metadata."""
    raw_table = validate_table(db, spec.table_name)
    schema = raw_table.schema
    cols = validate_projection(schema, spec.columns)
    preds = tuple(
        validate_predicate(schema, p.column, p.operator, p.value) for p in spec.predicates
    )
    limit = validate_limit(spec.limit)
    batch_size = validate_batch_size(spec.batch_size)
    mode = validate_execution_mode(spec.execution_mode)
    return QuerySpec(
        table_name=spec.table_name,
        columns=cols,
        predicates=preds,
        limit=limit,
        batch_size=batch_size,
        execution_mode=mode,
    )
