# MiniDB — Milestone 3.1 Design Notes

## Scope

M3.1 implements three building blocks layered directly on top of M1 storage, M2 indexing, and the M3.0 stabilization fixes:

1. **Reusable Retail Database Schema** (`minidb/retail.py`): `customers`, `products`, `orders`, `order_items`, and `inventory`, deterministic generator (default seed `302`), M2 indexes suited for lookups and future M3.2 joins, and explicit application-level validation.
2. **Lightweight Custom ORM & Secure Query Interface** (`minidb/query/models.py`, `expressions.py`, `validation.py`, `builder.py`): declarative Python `Model` mapping, lazy immutable-clone fluent `Query` builder, strict schema-driven validation with zero `eval`/`exec`/dynamic code execution.
3. **Batch / Vectorized SELECT Execution** (`minidb/query/batches.py`, `executor.py`): columnar `RecordBatch` pipeline (default batch size `1024`), selection vectors for multi-predicate filtering, column projection, early termination (`limit`/`first`), zero-pin-leak page scanning, deterministic M2 index integration (`auto`/`scan`/`index`), and runtime `ExecutionStats`.

Out of scope for M3.1 (deferred to later milestones): JOIN algorithms (M3.2), cost-based query optimization and full `EXPLAIN` visualization (M3.3), TPC-H queries, transactions/WAL/ARIES (M4), distributed storage/Raft/vector search (M5), and bonus features.

---

## Architecture Diagram

```mermaid
flowchart TD
    App["Application / Demo / Tests"] --> Facade["Database.query(target)"]
    Facade --> Builder["Query (lazy immutable builder)"]
    Models["Model subclasses (e.g. retail.Product)"] --> Builder
    Builder --> Validator["validation.py (schema, types, ops, limits)"]
    Builder --> Executor["BatchExecutor"]
    Executor --> Rule["Deterministic index rule (auto / scan / index)"]
    Rule -->|"index_eq / index_range"| Idx["M2 IndexManager (B+ Tree | LSM Tree)"]
    Rule -->|"table_scan"| Scanner["scan_table_batches()"]
    Idx --> R2B["rows_to_batches()"]
    Scanner -->|"ColumnTable._batches()"| ColStore["ColumnTable"]
    Scanner -->|"RowTable._page_rows()"| RowStore["RowTable"]
    R2B --> Batch["RecordBatch (columnar vectors + selection vector)"]
    Scanner --> Batch
    Batch --> Filter["eval_predicate_batch() / apply_predicates()"]
    Filter --> Project["batch.project(out_cols) + slice(limit)"]
    Project --> Output["Model instances / dicts / RecordBatch stream / count"]
    ColStore --> Pool["BufferPool (LRU | FIFO | CLOCK | MRU)"]
    RowStore --> Pool
    Idx --> Pool
    Pool --> Disk["DiskManager (data.db)"]
```

---

## Retail Schema and Relationships (`minidb/retail.py`)

```mermaid
erDiagram
    customers ||--o{ orders : places
    orders ||--|{ order_items : contains
    products ||--o{ order_items : referenced_by
    products ||--|{ inventory : stocked_in

    customers {
        INT customer_id
        TEXT name
        TEXT email
        TEXT region
    }
    products {
        INT product_id
        TEXT name
        TEXT category
        FLOAT price
    }
    orders {
        INT order_id
        INT customer_id
        TEXT order_date
        TEXT status
        FLOAT total
    }
    order_items {
        INT item_id
        INT order_id
        INT product_id
        INT quantity
        FLOAT unit_price
    }
    inventory {
        INT inventory_id
        INT product_id
        INT warehouse_id
        INT stock
    }
```

- Dates use ISO-8601 format (`YYYY-MM-DD`).
- Default demo preset (`DEMO_CONFIG`): `1,000` customers, `5,000` products, `10,000` orders, `1–5` order items per order, at least `1` inventory record per product across `3` warehouses, seed `302`.
- Test preset (`SMALL_CONFIG`): `50` customers, `100` products, `200` orders, seed `302`.
- Monetary values use `FLOAT` (the only floating-point type supported by MiniDB). Order totals are computed via `round(math.fsum(quantity * unit_price), 2)` to minimize binary floating-point drift; exact decimal arithmetic would require a `DECIMAL` type or integer cents.
- `validate_retail_data()` / `validate_retail_db()` perform explicit **application-level** checks for unique IDs, referential consistency, ISO dates, positive prices/quantities, non-negative stock, full inventory coverage, and order totals. MiniDB does **not** enforce foreign key constraints at the database level.
- Indexes created by `create_retail_indexes()` (applied *after* bulk loading so `ColumnTable` uses batched `insert_many()`):
  - `customers.customer_id` (`btree`)
  - `products.product_id` (`btree`), `products.category` (`lsm`), `products.price` (`btree`)
  - `orders.order_id` (`btree`), `orders.customer_id` (`btree`), `orders.status` (`lsm`)
  - `order_items.order_id` (`btree`), `order_items.product_id` (`btree`)
  - `inventory.product_id` (`btree`)

---

## ORM and Query Builder (`minidb/query/models.py`, `builder.py`)

- `Model` subclasses declare `__tablename__` and `__columns__`.
- `db.query(Product)` resolves the target table, validates the model's columns/types against the live table schema, and returns a lazy `Query`.
- `db.query("products")` accepts a table name string directly.
- Every builder method (`select`, `filter`, `limit`, `batch_size`, `execution_mode`) validates metadata immediately and returns a cloned `Query` with an immutable `QuerySpec` (no shared mutable state across derived queries).
- Execution is strictly lazy — no table pages are read until a terminal method is called:
  - `all()` → `list[Model]` for full model queries, `list[dict]` for projected or table-name queries.
  - `first()` → first matching item (internally runs with `limit=1` and closes the generator in `finally:` for immediate pin/timer finalization) or `None`.
  - `count()` → integer count using batch selection lengths without materializing row/dict/model objects.
  - `iter_batches()` → streaming iterator of projected `RecordBatch` objects (reusable by M3.2 JOIN operators).
  - `__iter__()` → streaming row-by-row iteration without materializing the full result set.
- The legacy `Database.select_where()` API is preserved unchanged.

---

## Validation and Security (`minidb/query/validation.py`)

All validation uses `db.tables` and `table.schema` as the single source of truth and raises `QueryValidationError` (subclass of `QueryError` → `MiniDBError`).

- Table names must exist in `db.tables`.
- Projection and filter column names must exist in `schema.index`; empty projections are rejected.
- Operators are normalized (strip + uppercase) and restricted to `=`, `!=`, `>`, `>=`, `<`, `<=`, `BETWEEN`, `IN`.
- Operand types are strictly checked (`bool` rejected for `INT`/`FLOAT`, 64-bit signed bounds for `INT`, `NaN` rejected for `FLOAT`, `str` required for `TEXT`).
- `BETWEEN` requires a length-2 `(low, high)` tuple/list of valid typed values (inclusive bounds; `low > high` returns empty results cleanly).
- `IN` accepts `tuple`, `list`, `set`, or `frozenset` (rejects bare `str`/`bytes`/`dict` to avoid accidental character splitting); converted to `frozenset` for O(1) vectorized lookup.
- `limit` must be `None` or non-negative `int`; `batch_size` must be `int >= 1`; `execution_mode` must be `"auto"`, `"scan"`, or `"index"`.
- No `eval()`, `exec()`, `compile()`, or dynamic SQL string parsing exists anywhere in the query layer. SQL-like strings (e.g., `"' OR '1'='1; DROP TABLE products;--"`) are handled strictly as literal data values.

---

## Batch / Vectorized Execution Pipeline (`minidb/query/batches.py`, `executor.py`)

- `RecordBatch` stores aligned column vectors (`dict[str, list]`) plus an optional `selection: list[int]`.
- Chained AND predicates refine `selection` without copying column vectors.
- `required_columns` computes the deduplicated union of projection and filter columns.
  - On `ColumnTable`: `scan_table_batches()` calls `raw._batches(cis)` directly, reading **only** the required columns from disk and filtering `raw.deleted` tombstones.
  - On `RowTable`: `scan_table_batches()` calls `raw._page_rows(pid)` one slotted page at a time and populates only the required column vectors.
- Every buffer-pool page pin is released before a `RecordBatch` is yielded, so early termination (`limit()`, `first()`, abandoned iterators) leaves `pinned_count() == 0`.
- `limit == 0` short-circuits immediately (`batches_processed = 0`, `input_records = 0`, `output_records = 0`).
- `count()` sums `batch.length()` across batches without allocating row tuples, dicts, or `Model` instances.

---

## M2 Index Integration

`select_index_predicate()` implements a simple deterministic rule (not a cost-based optimizer):

- `execution_mode("scan")`: always runs `table_scan` via `scan_table_batches()`.
- `execution_mode("index")`: picks an indexed `=` or `BETWEEN` predicate (prefers `=` over `BETWEEN`, and `btree` over `lsm` on ties); raises `QueryValidationError` if none is available.
- `execution_mode("auto")` (default): uses an indexable predicate if one exists, otherwise `table_scan`.
- Candidate rows retrieved from `db.index_lookup()` / `db.index_range()` are wrapped into `RecordBatch` chunks of `batch_size`, filtered with any residual predicates via vectorized selection vectors, projected, and limited.
- **Inherited limitation**: existing `IndexManager.lookup()` and `IndexManager.range_lookup()` materialize full `(rid, row)` tuples when checking live-row visibility, so M3.1 extracts only `required_columns` afterward when constructing candidate batches.

---

## Execution Statistics (`ExecutionStats`)

Every terminal query populates `query.last_stats`:

- `access_method`: `"table_scan"`, `"index_eq"`, or `"index_range"`
- `index_type`: `"btree"`, `"lsm"`, or `None`
- `index_column`: indexed column name or `None`
- `batch_size`: configured batch size
- `batches_processed`: number of batches examined
- `input_records`: records entering the filter pipeline
- `output_records`: matching records emitted (after residual filters and `limit`)
- `execution_time_ms`: wall-clock duration measured via `time.perf_counter()`

---

## Rubric Mapping (M3.1 Portion)

| Official Rubric Criterion | Marks | How M3.1 Satisfies It |
|---|---:|---|
| Query Interface | 3 | Declarative `Model` mapping, lazy immutable `Query` builder (`select`, `filter`, `limit`, `all`, `first`, `count`), schema-driven validation, zero `eval`/`exec`, SQL-injection-safe literal handling |
| Vectorized SELECT | 4 | Columnar `RecordBatch` with selection vectors, batch scanning over both `RowTable` and `ColumnTable`, column projection pushdown on `ColumnTable`, configurable batch size (default `1024`), streaming early termination, M2 index integration, and empirical benchmarks |

---

## Known Limitations & Design Trade-offs

- **No cost-based optimizer or `EXPLAIN` yet** (planned for M3.3). Auto mode uses a deterministic rule (`=` before `BETWEEN`, `btree` before `lsm`).
- **No JOINs or aggregates yet** (planned for M3.2). `iter_batches()` exposes the batch boundary ready for JOIN operators.
- **Row-table batch transposition overhead**: `RowTable` stores full slotted rows, so building columnar `RecordBatch` lists adds Python allocation overhead compared to a tight scalar row loop. On `ColumnTable`, batch scanning wins decisively because it reads aligned column arrays directly and skips unreferenced columns.
- **M2 index materialization & LSM range cost**: `IndexManager.lookup/range_lookup` still fetch full rows for visibility checks, and `LSMTree.range_search()` is O(K × N).
- **Application-level validation only**: `validate_retail_data/db` does not provide engine-enforced foreign keys.
- **Floating-point money**: `FLOAT` is used for prices and totals with 2-decimal rounding.
- **Optional plots**: Corrected M3.1.1 benchmarks generate 8 standalone SVG charts via Python stdlib (`bench/m31_svg_charts.py`) with zero external dependencies under `results/m31_corrected/charts/`.
- **B+ Tree persistence (resolved in M3.1.1)**: `BPlusTree` now uses iterative flat-node serialization (`btree-flat-v2`) with legacy snapshot compatibility; see `docs/M3_1_1_STABILIZATION_REPORT.md`.
