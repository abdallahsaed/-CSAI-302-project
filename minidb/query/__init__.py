"""MiniDB M3.1 query package: ORM models, secure builder, and batch execution."""
from ..errors import QueryError, QueryValidationError
from .batches import RecordBatch, apply_predicates, eval_predicate_batch, scan_table_batches
from .builder import Query
from .executor import BatchExecutor, select_index_predicate
from .expressions import (
    ALLOWED_EXECUTION_MODES,
    ALLOWED_OPERATORS,
    DEFAULT_BATCH_SIZE,
    ExecutionStats,
    Predicate,
    QuerySpec,
)
from .models import Model

__all__ = [
    "Model",
    "Predicate",
    "QuerySpec",
    "ExecutionStats",
    "RecordBatch",
    "Query",
    "BatchExecutor",
    "QueryError",
    "QueryValidationError",
    "DEFAULT_BATCH_SIZE",
    "ALLOWED_OPERATORS",
    "ALLOWED_EXECUTION_MODES",
    "eval_predicate_batch",
    "apply_predicates",
    "scan_table_batches",
    "select_index_predicate",
]
