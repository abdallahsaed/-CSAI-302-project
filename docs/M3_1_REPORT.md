# MiniDB — Milestone 3.1 Report

## Scope and Rubric Alignment

M3.1 implements the reusable retail database schema, a lightweight custom ORM with strict schema-based validation, and a columnar batch/vectorized `SELECT` execution pipeline integrated with M2 secondary indexes.

| Official Rubric Criterion | Marks | Status | Evidence |
|---|---:|---|---|
| Query Interface | 3 | Implemented & verified | `minidb/query/models.py`, `expressions.py`, `validation.py`, `builder.py`; `tests/test_m31_query.py`; `demo_m31.py` |
| Vectorized SELECT | 4 | Implemented & verified | `minidb/query/batches.py`, `executor.py`; `tests/test_m31_query.py`; `bench/run_m31_benchmarks.py`; `results/m31/` |

M3.2 (JOIN algorithms), M3.3 (cost-based optimizer and full `EXPLAIN`), TPC-H queries, M4 (transactions/WAL/ARIES), M5 (distributed/Raft/vector search), and bonus features are **not** implemented yet.

---

## 1. Implementation Summary

- **Retail domain** ([`minidb/retail.py`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/minidb/retail.py)): `customers`, `products`, `orders`, `order_items`, `inventory`; `Model` classes (`Customer`, `Product`, `Order`, `OrderItem`, `Inventory`); `RetailConfig` (`DEMO_CONFIG`: 1,000 / 5,000 / 10,000, seed 302; `SMALL_CONFIG`: 50 / 100 / 200); deterministic generator; ISO-8601 dates; M2 indexes including join keys (`orders.customer_id`, `order_items.order_id`, `order_items.product_id`, `inventory.product_id`); explicit application-level validation (`validate_retail_data`, `validate_retail_db`).
- **ORM & Query Package** ([`minidb/query/`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/minidb/query/__init__.py)):
  - `models.py`: declarative `Model` mapping and schema verification.
  - `expressions.py`: immutable `Predicate`, `QuerySpec`, and `ExecutionStats`.
  - `validation.py`: strict validation of table names, columns, projections, operators (`=`, `!=`, `>`, `>=`, `<`, `<=`, `BETWEEN`, `IN`), operand types (including rejecting `bool` for `INT`/`FLOAT`, `NaN` for `FLOAT`, bare `str`/`bytes`/`dict` for `IN`), limits, batch sizes, and execution modes — zero `eval()`, `exec()`, or dynamic code execution.
  - `batches.py`: columnar `RecordBatch` with selection vectors, specialized per-operator filtering loops, `scan_table_batches()` (projection pushdown on `ColumnTable._batches()`, pin-safe page-at-a-time scanning on `RowTable._page_rows()`), and `rows_to_batches()` adapter for M2 index lookups.
  - `executor.py`: `BatchExecutor` with deterministic M2 index rule (`auto`, `scan`, `index`), residual predicate filtering, projection, early termination (`limit`/`first`), zero-materialization `count()`, and `ExecutionStats`.
  - `builder.py`: lazy, immutable-clone fluent `Query` API exposed through `Database.query(target)`.
- **Backward Compatibility**: `Database.select_where()` and all M1/M2/M3.0 public APIs remain unchanged. Zero external database/query libraries added.

See [`docs/M3_1_DESIGN.md`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/docs/M3_1_DESIGN.md) for the Mermaid architecture and ER diagrams.

---

## 2. Correctness Verification

Command:

```powershell
python -m unittest discover -v
```

Results (Windows-11, Python `3.12.10`):

| Suite | Tests | Result |
|---|---:|---|
| M1 (`tests/test_storage.py`) | 23 | PASS |
| M2 (`tests/test_m2.py`) | 14 | PASS |
| M2 regressions (`tests/test_m2_regressions.py`) | 13 | PASS |
| M3.1 retail (`tests/test_m31_retail.py`) | 6 | PASS |
| M3.1 query & execution (`tests/test_m31_query.py`) | 12 | PASS |
| **Total** | **68** | **PASS (1.814s)** |

Highlights:
- Full operator coverage (`=`, `!=`, `>`, `>=`, `<`, `<=`, `BETWEEN` inclusive/inverted, `IN` empty/non-empty), AND chaining, duplicates, non-projected filters, empty tables/results, `limit(0)`, `first()`, `count()`.
- Batch sizes `1`, `2`, `16`, `128`, `1024` with partial final batches and exact `ExecutionStats`.
- Both `row` and `column` layouts tested including tombstones (`ColumnTable.deleted`) and dead slots (`RowTable`).
- 60 deterministic randomized differential queries per layout (120 total) verified against an independent plain-Python reference evaluator with multiset comparison and `pinned_count() == 0`.
- Negative validation tests and SQL-like / Python-code-like literal payloads confirmed harmless and rejected cleanly via `QueryValidationError`.

---

## 3. Demonstration Verification

- `python demo.py --dir "$env:TEMP\minidb_m31_verify_m1"` — **PASS** (exit 0; identical results, `revenue=9,092,355.73`, `#books=5040`, `1.66 MiB`).
- `python demo_m2_retail.py` — **PASS** (exit 0).
- `python demo_m31.py` — **PASS** (exit 0):
  - Generated and validated `100` customers, `250` products, `400` orders, `1,203` order items, `440` inventory rows (`250/250` products covered).
  - Demonstrated model-based query (`Product`), projected dict query, multi-condition `BETWEEN`, `IN`, indexed-vs-scan multiset equivalence (`True`), rejection of 5 invalid queries + harmless SQL-like literal (`0` matches, table intact), and restart persistence (`250 == 250`, `pinned_count() == 0`).

---

## 4. Benchmark Methodology & Actual Results

Command:

```powershell
python bench/run_m31_benchmarks.py --sizes 1000 10000 50000 --runs 5 --warmup 1 --seed 302 --out results/m31
```

Environment: `Windows-11-10.0.26300-SP0`, Python `3.12.10`, `AMD64 Family 25 Model 117 Stepping 2, AuthenticAMD` (16 cores), `time.perf_counter()`, `1` warm-up + `5` measured runs, `128`-frame LRU buffer pool (cold cache before each run), `4096 B` pages. Raw artifacts saved under [`results/m31/`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/results/m31/summary.md) (`m31_raw_runs.csv`, `m31_summary.csv`, `m31_results.json`, `summary.md`). Plotting was skipped cleanly because `matplotlib` is not installed in this Python environment.

### Key Results at 50,000 Rows (mean ± stdev, 5 runs)

**Scalar vs Batch SELECT (query: `SELECT product_id, price FROM products WHERE price BETWEEN ...`)**

| Selectivity | Layout | Method | Batch | Matches | Mean ms | Stdev ms | Median ms | P95 ms | Rows/s | Page Reads |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| High (0.1%) | row | `scalar_scan` | 1 | 47 | 61.980 | 0.849 | 62.472 | 62.732 | 806,718 | 531 |
| High (0.1%) | row | `batch_scan` | 1024 | 47 | 64.302 | 1.065 | 64.544 | 65.316 | 777,577 | 531 |
| High (0.1%) | column | `scalar_scan` | 1 | 47 | 39.010 | 0.546 | 39.185 | 39.498 | 1,281,732 | 482 |
| High (0.1%) | column | `batch_scan` | 1024 | 47 | **4.471** | 0.089 | 4.428 | 4.600 | **11,183,781** | **196** |
| High (0.1%) | column | `batch_scan` | 4096 | 47 | **4.382** | 0.079 | 4.366 | 4.464 | **11,409,430** | **196** |
| Med (10%) | row | `scalar_scan` | 1 | 4,970 | 65.066 | 1.323 | 65.115 | 66.884 | 768,454 | 531 |
| Med (10%) | row | `batch_scan` | 1024 | 4,970 | 68.655 | 2.290 | 68.460 | 70.960 | 728,278 | 531 |
| Med (10%) | column | `scalar_scan` | 1 | 4,970 | 41.287 | 1.346 | 41.196 | 43.013 | 1,211,023 | 482 |
| Med (10%) | column | `batch_scan` | 1024 | 4,970 | **7.170** | 1.419 | 6.267 | 9.280 | **6,973,812** | **196** |
| Low (50%) | row | `scalar_scan` | 1 | 24,928 | 68.644 | 1.431 | 68.366 | 70.591 | 728,401 | 531 |
| Low (50%) | row | `batch_scan` | 1024 | 24,928 | 77.817 | 4.619 | 78.289 | 82.329 | 642,533 | 531 |
| Low (50%) | column | `scalar_scan` | 1 | 24,928 | 44.928 | 2.025 | 44.862 | 47.047 | 1,112,883 | 482 |
| Low (50%) | column | `batch_scan` | 1024 | 24,928 | **12.728** | 0.627 | 12.759 | 13.616 | **3,928,267** | **196** |

**Full Scan vs B+ Tree vs LSM Tree (50,000 rows, row layout)**

| Query | Access Method | Matches | Mean ms | Stdev ms | Median ms | P95 ms | Rows/s | Page Reads |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `eq_id` | `batch_scan` | 1 | 68.572 | 0.940 | 68.911 | 69.485 | 729,164 | 531 |
| `eq_id` | `index_btree` | 1 | **0.023** | 0.005 | 0.021 | 0.030 | 2,216,311,764 | **1** |
| `eq_id` | `index_lsm` | 1 | 5.820 | 0.334 | 5.945 | 6.167 | 8,590,652 | **1** |
| `range_1pct_id` | `batch_scan` | 500 | 69.014 | 0.556 | 68.848 | 69.846 | 724,490 | 531 |
| `range_1pct_id` | `index_btree` | 500 | **1.359** | 0.032 | 1.349 | 1.411 | 36,803,675 | **7** |
| `range_1pct_id` | `index_lsm` | 500 | 1,347.478 | 226.114 | 1,188.239 | 1,612.754 | 37,106 | **7** |

### Performance Interpretation

1. **Columnar batch execution dominates on `ColumnTable` (3.5×–8.9× faster)**: Only `product_id` and `price` are read (**196 vs 482 page reads**, 2.5× less I/O), and dense unpacked column vectors avoid per-row tuple decoding. Speedup is highest at high selectivity (0.1%) and narrows at low selectivity (50%) as output Python dict allocation dominates.
2. **Batch transposition has slight overhead on `RowTable` (~4%–13% slower)**: Both scalar and batch read all 531 slotted pages and decode complete rows; repacking row tuples into columnar lists adds Python overhead with no I/O benefit. This is an honest trade-off of columnar batching over a row-oriented heap store.
3. **B+ Tree wins decisively on equality (~2,980× vs scan) and 1% range (~51× vs scan)**.
4. **LSM range scans are severely slower than full scans at 50,000 rows (1,347 ms vs 69 ms, ~19.5× slower)** because M2's `LSMTree.range_search()` gathers all unique keys and calls `search(key)` linearly per key — O(K × N). This provides strong empirical justification for M3.3's cost-based optimizer!
5. **Batch size sweet spot**: On `ColumnTable`, batch sizes `1024` and `4096` consistently outperform `16` and `128` by amortizing per-batch Python overhead; `1024` is a balanced default.

Full tables for `1,000`, `10,000`, and `50,000` rows are in [`results/m31/summary.md`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/results/m31/summary.md).

---

## 5. Additional Finding During Benchmarking (Resolved in M3.1.1)

While building the original 50,000-row B+ Tree index benchmark, calling `db.checkpoint()` raised:

```text
RecursionError: maximum recursion depth exceeded while pickling an object
  at minidb/database.py:122 (pickle.dumps(index, protocol=pickle.HIGHEST_PROTOCOL))
```

Cause: M2's `BPlusTree` (`order=32`) chains leaf nodes via `leaf["next"] = right`, causing recursive `pickle.dumps()` to overflow Python's default recursion limit (1,000). The original M3.1 results under `results/m31/` are preserved for comparison. **This root cause was resolved in M3.1.1** via iterative flat-node serialization (`btree-flat-v2`) with full legacy compatibility, normal `checkpoint()`/`close()`/restart lifecycle in `bench/run_m31_benchmarks.py`, projection-matched scalar baselines, and 8 standalone SVG charts under `results/m31_corrected/`. See [`docs/M3_1_1_STABILIZATION_REPORT.md`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/docs/M3_1_1_STABILIZATION_REPORT.md).

---

## 6. Remaining Limitations & Readiness for M3.2

- **Remaining limitations**:
  - No JOINs or aggregations yet (M3.2).
  - No cost-based query optimizer or `EXPLAIN` tree visualization yet (M3.3); M3.1 uses a deterministic index selection rule.
  - `IndexManager.lookup/range_lookup` still materialize full rows internally for visibility checks.
  - `LSMTree.range_search()` is O(K × N).
  - Large linked-leaf `BPlusTree` snapshots (> ~16k sequential keys) can hit Python's pickle recursion limit on `checkpoint()`.
  - `FLOAT` is used for money (2-decimal rounding); no `DECIMAL` type.
  - Validation of retail foreign keys is application-level only.
  - No `matplotlib` in the current Windows Python environment (plots skipped gracefully).
- **Readiness for M3.2**: **Ready.** `iter_batches()` yields uniform columnar `RecordBatch` streams with accurate `ExecutionStats`, and the retail tables include indexes on `orders.customer_id`, `order_items.order_id`, `order_items.product_id`, and `inventory.product_id` ready for Nested Loop Join and Hash Join.

---

## 7. Reproduction Commands (Windows PowerShell)

```powershell
python -m unittest discover -v
python demo.py --dir "$env:TEMP\minidb_m31_verify_m1"
python demo_m2_retail.py
python demo_m31.py
python bench/run_m31_benchmarks.py --sizes 1000 10000 50000 --runs 5 --warmup 1 --seed 302 --out results/m31
```
