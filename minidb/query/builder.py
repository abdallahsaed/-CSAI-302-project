"""Lazy, immutable-clone fluent query builder for MiniDB."""
from typing import Iterator, Optional

from .executor import BatchExecutor
from .expressions import DEFAULT_BATCH_SIZE, ExecutionStats, QuerySpec
from .models import Model, resolve_target, validate_model_against_schema
from .validation import (
    validate_batch_size,
    validate_execution_mode,
    validate_limit,
    validate_predicate,
    validate_projection,
    validate_table,
)


class Query:
    """Lazy query builder over a MiniDB table or Model class.

    Each builder method returns a new `Query` instance so base queries can be
    reused safely without accidental shared mutable state.
    """

    def __init__(
        self,
        db,
        target,
        _spec: Optional[QuerySpec] = None,
        _model_cls: Optional[type] = None,
        _executor: Optional[BatchExecutor] = None,
    ):
        self._db = db
        self._executor = _executor or BatchExecutor()
        if _spec is not None:
            self._spec = _spec
            self._model_cls = _model_cls
            self.table_name = _spec.table_name
        else:
            table_name, model_cls = resolve_target(target)
            raw_table = validate_table(db, table_name)
            if model_cls is not None:
                validate_model_against_schema(model_cls, raw_table.schema)
            self.table_name = table_name
            self._model_cls = model_cls
            self._spec = QuerySpec(table_name=table_name, batch_size=DEFAULT_BATCH_SIZE)
        self._last_stats: Optional[ExecutionStats] = None

    @property
    def spec(self) -> QuerySpec:
        return self._spec

    @property
    def last_stats(self) -> Optional[ExecutionStats]:
        return self._last_stats

    def _clone(self, **updates) -> "Query":
        new_spec = QuerySpec(
            table_name=self._spec.table_name,
            columns=updates.get("columns", self._spec.columns),
            predicates=updates.get("predicates", self._spec.predicates),
            limit=updates.get("limit", self._spec.limit),
            batch_size=updates.get("batch_size", self._spec.batch_size),
            execution_mode=updates.get("execution_mode", self._spec.execution_mode),
        )
        return Query(
            self._db,
            self.table_name,
            _spec=new_spec,
            _model_cls=self._model_cls,
            _executor=self._executor,
        )

    # ------------------------------------------------------------------ builder
    def select(self, *columns) -> "Query":
        raw_table = validate_table(self._db, self.table_name)
        cols = validate_projection(raw_table.schema, list(columns))
        return self._clone(columns=cols)

    def filter(self, column, operator, value) -> "Query":
        raw_table = validate_table(self._db, self.table_name)
        pred = validate_predicate(raw_table.schema, column, operator, value)
        return self._clone(predicates=self._spec.predicates + (pred,))

    def limit(self, n) -> "Query":
        return self._clone(limit=validate_limit(n))

    def batch_size(self, n) -> "Query":
        return self._clone(batch_size=validate_batch_size(n))

    def execution_mode(self, mode) -> "Query":
        return self._clone(execution_mode=validate_execution_mode(mode))

    # ------------------------------------------------------------------ execution
    def _returns_models(self) -> bool:
        return self._model_cls is not None and self._spec.columns is None

    def iter_batches(self) -> Iterator:
        """Execute lazily and yield projected columnar RecordBatch objects."""
        batches, stats = self._executor.execute_batches(self._db, self._spec)
        self._last_stats = stats
        return batches

    def __iter__(self) -> Iterator:
        """Stream query results record-by-record without materializing the full set."""
        batches = self.iter_batches()
        if self._returns_models():
            model_cls = self._model_cls
            for batch in batches:
                cols = batch.columns
                for row in batch.iter_rows():
                    yield model_cls.from_row(cols, row)
        else:
            for batch in batches:
                yield from batch.iter_dicts()

    def all(self) -> list:
        """Execute and return all matching records as a list."""
        return list(self)

    def first(self):
        """Execute with limit=1 and return the first match, or None."""
        limited_spec = QuerySpec(
            table_name=self._spec.table_name,
            columns=self._spec.columns,
            predicates=self._spec.predicates,
            limit=0 if self._spec.limit == 0 else 1,
            batch_size=self._spec.batch_size,
            execution_mode=self._spec.execution_mode,
        )
        batches, stats = self._executor.execute_batches(self._db, limited_spec)
        self._last_stats = stats
        try:
            for batch in batches:
                if self._returns_models():
                    for row in batch.iter_rows():
                        return self._model_cls.from_row(batch.columns, row)
                else:
                    for item in batch.iter_dicts():
                        return item
            return None
        finally:
            batches.close()

    def count(self) -> int:
        """Execute and return the number of matching records."""
        total, stats = self._executor.execute_count(self._db, self._spec)
        self._last_stats = stats
        return total

    def __repr__(self) -> str:
        target = self._model_cls.__name__ if self._model_cls else repr(self.table_name)
        return (
            f"Query({target}, columns={self._spec.columns!r}, "
            f"predicates={self._spec.predicates!r}, limit={self._spec.limit!r}, "
            f"batch_size={self._spec.batch_size}, mode={self._spec.execution_mode!r})"
        )

    def join(self, target, left_on, right_on, algorithm="auto", build="auto"):
        from .plans import Joined
        return Joined.start(self).join(target, left_on, right_on, algorithm, build)

    def explain(self):
        from .plans import access
        return access(self._db, self.spec)[1]
