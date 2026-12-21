"""Structured query expressions, specifications, and execution statistics."""
from dataclasses import dataclass, field
from typing import Any, Optional, Tuple

DEFAULT_BATCH_SIZE = 1024
ALLOWED_OPERATORS = ("=", "!=", ">", ">=", "<", "<=", "BETWEEN", "IN")
ALLOWED_EXECUTION_MODES = ("auto", "scan", "index")


@dataclass(frozen=True)
class Predicate:
    """Immutable, structured filter condition (no executable code)."""

    column: str
    operator: str
    value: Any

    def __repr__(self) -> str:
        return f"Predicate({self.column!r}, {self.operator!r}, {self.value!r})"


@dataclass(frozen=True)
class QuerySpec:
    """Immutable representation of a validated SELECT query."""

    table_name: str
    columns: Optional[Tuple[str, ...]] = None
    predicates: Tuple[Predicate, ...] = ()
    limit: Optional[int] = None
    batch_size: int = DEFAULT_BATCH_SIZE
    execution_mode: str = "auto"

    def required_columns(self, all_schema_columns: Tuple[str, ...]) -> Tuple[str, ...]:
        """Return deduplicated columns needed for both filtering and projection."""
        base = list(all_schema_columns if self.columns is None else self.columns)
        seen = set(base)
        for pred in self.predicates:
            if pred.column not in seen:
                base.append(pred.column)
                seen.add(pred.column)
        return tuple(base)


@dataclass
class ExecutionStats:
    """Runtime statistics captured during query execution."""

    access_method: str = "table_scan"
    index_type: Optional[str] = None
    index_column: Optional[str] = None
    batch_size: int = DEFAULT_BATCH_SIZE
    batches_processed: int = 0
    input_records: int = 0
    output_records: int = 0
    execution_time_ms: float = 0.0
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        data = {
            "access_method": self.access_method,
            "index_type": self.index_type,
            "index_column": self.index_column,
            "batch_size": self.batch_size,
            "batches_processed": self.batches_processed,
            "input_records": self.input_records,
            "output_records": self.output_records,
            "execution_time_ms": self.execution_time_ms,
        }
        if self.extra:
            data.update(self.extra)
        return data
