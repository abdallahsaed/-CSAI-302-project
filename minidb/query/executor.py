"""Batch/vectorized SELECT executor integrated with M2 indexes."""
import time
from typing import Iterator, Optional, Tuple

from ..errors import QueryValidationError
from .batches import (
    RecordBatch,
    apply_predicates,
    rows_to_batches,
    scan_table_batches,
)
from .expressions import ExecutionStats, QuerySpec
from .validation import validate_query_spec


def select_index_predicate(
    db,
    table_name: str,
    predicates: tuple,
) -> Optional[Tuple[int, str, str]]:
    """Choose a single indexable predicate using a simple deterministic rule.

    Preference: equality ('=') before range ('BETWEEN'), and B+ Tree before LSM
    when multiple candidates share the same operator class. Returns
    `(predicate_index, column_name, index_kind)` or `None`.
    """
    manager = db.index_managers[table_name]
    if not manager.indexes:
        return None

    best = None
    best_rank = None
    for i, pred in enumerate(predicates):
        if pred.operator not in ("=", "BETWEEN"):
            continue
        if pred.column not in manager.indexes:
            continue
        kind = manager.definitions[pred.column]["kind"]
        op_rank = 0 if pred.operator == "=" else 1
        kind_rank = 0 if kind == "btree" else 1
        rank = (op_rank, kind_rank, i)
        if best_rank is None or rank < best_rank:
            best_rank = rank
            best = (i, pred.column, kind)
    return best


class BatchExecutor:
    """Executes validated QuerySpec objects using columnar RecordBatches."""

    def execute_batches(
        self,
        db,
        spec: QuerySpec,
    ) -> Tuple[Iterator[RecordBatch], ExecutionStats]:
        """Return `(batch_iterator, stats)` for streaming execution."""
        spec = validate_query_spec(db, spec)
        raw_table = db.tables[spec.table_name]
        schema = raw_table.schema
        out_cols = tuple(schema.names) if spec.columns is None else spec.columns
        req_cols = spec.required_columns(tuple(schema.names))

        chosen = None
        if spec.execution_mode in ("auto", "index"):
            from .plans import access
            chosen, _ = access(db, spec)
            if spec.execution_mode == "index" and chosen is None:
                indexed = sorted(db.index_managers[spec.table_name].indexes.keys())
                raise QueryValidationError(
                    f"execution_mode='index' requested on {spec.table_name!r}, but no "
                    f"'=' or 'BETWEEN' predicate targets an indexed column "
                    f"(indexed columns: {indexed})"
                )

        if chosen is None:
            access_method = "table_scan"
            index_type = None
            index_column = None
        else:
            _, index_column, index_type = chosen
            pred_op = spec.predicates[chosen[0]].operator
            access_method = "index_eq" if pred_op == "=" else "index_range"

        stats = ExecutionStats(
            access_method=access_method,
            index_type=index_type,
            index_column=index_column,
            batch_size=spec.batch_size,
        )

        def _stream() -> Iterator[RecordBatch]:
            start = time.perf_counter()
            remaining = spec.limit
            try:
                if remaining == 0:
                    return

                if chosen is None:
                    batch_iter = scan_table_batches(raw_table, req_cols, spec.batch_size)
                    residual = spec.predicates
                else:
                    idx_pos, col_name, _ = chosen
                    idx_pred = spec.predicates[idx_pos]
                    if idx_pred.operator == "=":
                        pairs = db.index_lookup(spec.table_name, col_name, idx_pred.value)
                    else:
                        low, high = idx_pred.value
                        pairs = db.index_range(spec.table_name, col_name, low, high)
                    # Note: existing IndexManager APIs return full (rid, row) pairs.
                    candidate_rows = [row for _, row in pairs]
                    batch_iter = rows_to_batches(
                        candidate_rows, schema, req_cols, spec.batch_size
                    )
                    residual = (
                        spec.predicates[:idx_pos] + spec.predicates[idx_pos + 1:]
                    )

                for batch in batch_iter:
                    stats.batches_processed += 1
                    stats.input_records += batch.length()
                    if residual:
                        batch = apply_predicates(batch, residual)
                    matched = batch.length()
                    if matched == 0:
                        continue
                    if remaining is not None and matched > remaining:
                        batch = batch.slice(remaining)
                        matched = remaining
                    stats.output_records += matched
                    yield batch.project(out_cols)
                    if remaining is not None:
                        remaining -= matched
                        if remaining == 0:
                            break
            finally:
                stats.execution_time_ms = (time.perf_counter() - start) * 1000.0

        return _stream(), stats

    def execute_count(self, db, spec: QuerySpec) -> Tuple[int, ExecutionStats]:
        """Count matching rows without materializing output row/model objects."""
        batches, stats = self.execute_batches(db, spec)
        total = 0
        for batch in batches:
            total += batch.length()
        return total, stats
