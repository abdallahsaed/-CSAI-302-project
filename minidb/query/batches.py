"""Columnar RecordBatch representation, selection vectors, and batch scanners."""
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

from ..column_table import ColumnTable
from ..indexed_table import IndexedTable
from .expressions import Predicate


def unwrap_table(table):
    """Return the underlying RowTable or ColumnTable behind IndexedTable."""
    if isinstance(table, IndexedTable):
        return table._table
    return table


class RecordBatch:
    """Column-oriented batch of records with an optional selection vector.

    Using a selection vector avoids copying column vectors when applying
    successive AND predicates inside a batch.
    """

    __slots__ = ("columns", "data", "num_rows", "selection")

    def __init__(
        self,
        columns: Sequence[str],
        data: Dict[str, list],
        num_rows: Optional[int] = None,
        selection: Optional[List[int]] = None,
    ):
        self.columns = tuple(columns)
        self.data = data
        if num_rows is None:
            if self.columns:
                num_rows = len(data[self.columns[0]])
            else:
                num_rows = 0
        self.num_rows = num_rows
        self.selection = selection

    def length(self) -> int:
        """Number of active (selected) rows in this batch."""
        return len(self.selection) if self.selection is not None else self.num_rows

    def column(self, name: str) -> list:
        """Return the underlying column vector."""
        return self.data[name]

    def with_selection(self, selection: List[int]) -> "RecordBatch":
        """Return a shallow view of this batch with a new selection vector."""
        return RecordBatch(self.columns, self.data, self.num_rows, selection)

    def project(self, columns: Sequence[str]) -> "RecordBatch":
        """Return a view containing only the requested columns."""
        proj_cols = tuple(columns)
        if proj_cols == self.columns:
            return self
        return RecordBatch(
            proj_cols,
            {c: self.data[c] for c in proj_cols},
            self.num_rows,
            self.selection,
        )

    def slice(self, limit: int) -> "RecordBatch":
        """Return a view containing at most `limit` active rows."""
        if limit >= self.length():
            return self
        if limit <= 0:
            return RecordBatch(self.columns, self.data, self.num_rows, [])
        if self.selection is not None:
            return RecordBatch(self.columns, self.data, self.num_rows, self.selection[:limit])
        return RecordBatch(self.columns, self.data, self.num_rows, list(range(limit)))

    def materialize(self) -> "RecordBatch":
        """Compact active rows into a contiguous, unmasked RecordBatch."""
        if self.selection is None:
            return self
        sel = self.selection
        return RecordBatch(
            self.columns,
            {c: [self.data[c][i] for i in sel] for c in self.columns},
            len(sel),
            None,
        )

    def iter_rows(self) -> Iterator[tuple]:
        """Yield active rows as tuples aligned with `self.columns`."""
        cols = [self.data[c] for c in self.columns]
        if self.selection is None:
            yield from zip(*cols)
            return
        for i in self.selection:
            yield tuple(col[i] for col in cols)

    def iter_dicts(self) -> Iterator[dict]:
        """Yield active rows as `{column_name: value}` dicts."""
        names = self.columns
        cols = [self.data[c] for c in names]
        if self.selection is None:
            for row in zip(*cols):
                yield dict(zip(names, row))
            return
        for i in self.selection:
            yield {name: col[i] for name, col in zip(names, cols)}


def eval_predicate_batch(batch: RecordBatch, pred: Predicate) -> List[int]:
    """Evaluate a single predicate over a columnar batch and return matching indices."""
    col = batch.data[pred.column]
    op = pred.operator
    val = pred.value
    indices = batch.selection if batch.selection is not None else range(batch.num_rows)

    if op == "=":
        return [i for i in indices if col[i] == val]
    if op == "!=":
        return [i for i in indices if col[i] != val]
    if op == ">":
        return [i for i in indices if col[i] > val]
    if op == ">=":
        return [i for i in indices if col[i] >= val]
    if op == "<":
        return [i for i in indices if col[i] < val]
    if op == "<=":
        return [i for i in indices if col[i] <= val]
    if op == "BETWEEN":
        low, high = val
        return [i for i in indices if low <= col[i] <= high]
    if op == "IN":
        # val is validated to be a frozenset for O(1) membership checks.
        return [i for i in indices if col[i] in val]
    raise ValueError(f"unsupported operator {op!r}")


def apply_predicates(batch: RecordBatch, predicates: Sequence[Predicate]) -> RecordBatch:
    """Apply AND-connected predicates sequentially using selection vectors."""
    current = batch
    for pred in predicates:
        if current.length() == 0:
            break
        sel = eval_predicate_batch(current, pred)
        current = current.with_selection(sel)
    return current


def scan_table_batches(
    table,
    required_columns: Sequence[str],
    batch_size: int,
) -> Iterator[RecordBatch]:
    """Stream columnar RecordBatches from a RowTable or ColumnTable.

    Reads only `required_columns` and releases every page pin before yielding,
    so callers can terminate iteration early without leaking buffer-pool pins.
    """
    raw = unwrap_table(table)
    req_cols = tuple(required_columns)
    cis = [raw.schema.col_index(c) for c in req_cols]

    if isinstance(raw, ColumnTable):
        dead = raw.deleted
        bufs: List[list] = [[] for _ in req_cols]
        buffered = 0
        for pos, col_chunks in raw._batches(cis):
            chunk_len = len(col_chunks[0]) if col_chunks else 0
            if chunk_len == 0:
                continue
            if not dead:
                live_indices = None
            else:
                live_indices = [k for k in range(chunk_len) if (pos + k) not in dead]
                if not live_indices:
                    continue

            offset = 0
            total = chunk_len if live_indices is None else len(live_indices)
            while offset < total:
                space = batch_size - buffered
                take = min(space, total - offset)
                if live_indices is None:
                    for b, src in zip(bufs, col_chunks):
                        b.extend(src[offset:offset + take])
                else:
                    idxs = live_indices[offset:offset + take]
                    for b, src in zip(bufs, col_chunks):
                        b.extend(src[k] for k in idxs)
                buffered += take
                offset += take
                if buffered == batch_size:
                    yield RecordBatch(
                        req_cols,
                        dict(zip(req_cols, bufs)),
                        batch_size,
                    )
                    bufs = [[] for _ in req_cols]
                    buffered = 0

        if buffered:
            yield RecordBatch(req_cols, dict(zip(req_cols, bufs)), buffered)
        return

    # RowTable path: read one slotted page at a time (pin released inside _page_rows).
    bufs = [[] for _ in req_cols]
    buffered = 0
    pid = raw.first_page
    while pid:
        page_rows, next_pid = raw._page_rows(pid)
        for _, row in page_rows:
            for b, ci in zip(bufs, cis):
                b.append(row[ci])
            buffered += 1
            if buffered == batch_size:
                yield RecordBatch(req_cols, dict(zip(req_cols, bufs)), batch_size)
                bufs = [[] for _ in req_cols]
                buffered = 0
        pid = next_pid

    if buffered:
        yield RecordBatch(req_cols, dict(zip(req_cols, bufs)), buffered)


def rows_to_batches(
    rows: Sequence[tuple],
    schema,
    required_columns: Sequence[str],
    batch_size: int,
) -> Iterator[RecordBatch]:
    """Pack full table row tuples (e.g., from M2 index lookups) into RecordBatches."""
    req_cols = tuple(required_columns)
    cis = [schema.col_index(c) for c in req_cols]
    total = len(rows)
    for start in range(0, total, batch_size):
        chunk = rows[start:start + batch_size]
        cols_data = {
            name: [row[ci] for row in chunk]
            for name, ci in zip(req_cols, cis)
        }
        yield RecordBatch(req_cols, cols_data, len(chunk))
