# M3.0 — Pre-Implementation Audit and Stabilization Report

## 1. Existing Architecture Summary

MiniDB is a custom Python 3.10+ database management system using only the Python standard library for the core engine (`cryptography>=42.0` is an optional dependency solely for `FernetCodec`). No external database engine sits underneath it.

Layered architecture (top to bottom):

- **`minidb/database.py` (`Database`)**: Public facade owning table lifecycle, `catalog.json` persistence, checkpointing, index snapshot storage, object-store access, buffer-pool reconfiguration, and statistics.
- **`minidb/indexed_table.py` (`IndexedTable`)**: Transparent CRUD wrapper around `RowTable` / `ColumnTable` that keeps secondary indexes synchronized on `insert`, `insert_many`, `update`, and `delete`.
- **`minidb/indexes.py` (`BPlusTree`, `LSMTree`, `IndexManager`)**: In-memory secondary indexes supporting duplicate keys, equality and range lookups, leaf links (`BPlusTree`), memtable/runs/tombstones/compaction (`LSMTree`), declared-workload `auto` selection (`read`/default → B+ Tree, `write` → LSM), and live-row RID validation.
- **`minidb/object_store.py` (`ObjectStore`, `IdentityCodec`, `FernetCodec`)**: Atomic binary blob storage under `<db>/objects/<sha256>.obj` using temp file + `fsync` + `os.replace`, with optional authenticated Fernet encryption.
- **`minidb/table.py` (`Table`)**, **`minidb/row_table.py` (`RowTable`)**, **`minidb/column_table.py` (`ColumnTable`)**: Uniform table interface implemented by:
  - `RowTable`: Heap chain of slotted pages (`page.py`); RID = `(page_id, slot)`; in-place update when it fits, otherwise delete + insert relocation.
  - `ColumnTable`: One page set per column with per-column `[page_id, first_row, count]` directory and tombstone deletes; RID = integer row ordinal; fixed-width columns update in place, `TEXT` changes relocate via delete + insert.
- **`minidb/schema.py` (`Schema`)**: Supports `INT` (int64), `FLOAT` (float64), and `TEXT` (UTF-8, ≤ 65,535 bytes), with strict validation (`bool` rejected for `INT`) and row binary encoding/decoding.
- **`minidb/buffer_pool.py` (`BufferPool`)** & **`minidb/replacer.py` (`LRUReplacer`, `FIFOReplacer`, `ClockReplacer`, `MRUReplacer`)**: Fixed-size frame pool with pinning, dirty write-back, runtime `reconfigure()`, cold-start `drop_cache()`, hit/miss/eviction counters, and pin-safe page-at-a-time scan materialization.
- **`minidb/disk.py` (`DiskManager`)**: Single `data.db` file with fixed-size pages (128 B – 32 KiB, default 4096 B), page 0 header (`MINIDB01`), singly linked free list, physical page I/O counters, and optional simulated read latency.
- **`minidb/config.py` & `minidb/errors.py`**: Constants (`PAGE_SIZE`, `NO_PAGE`) and exception hierarchy (`MiniDBError`, `StorageError`, `BufferPoolFullError`, `SchemaError`).

### On-Disk Layout

```text
<db_dir>/
├── data.db        # Page 0 header + table pages + IDX2 index snapshot pages
├── catalog.json   # version=2, page_size, tables, indexes, index_storage
└── objects/       # <sha256-of-key>.obj (atomic writes, optional Fernet)
```

---

## 2. Verified M1 and M2 Functionality

- **M1 (Storage Engine Foundation)**:
  - Fixed-size persistent page file (`data.db`) with header validation and free-list reuse.
  - Buffer pool with pin enforcement, dirty write-back, `reconfigure()`, `drop_cache()`, and hit/miss/eviction metrics.
  - Switchable replacement policies: `lru`, `fifo`, `clock`, `mru`.
  - Row (slotted page) and column (dense array / packed text + directory) tables sharing the `Table` API.
  - Strict schema validation (`INT`, `FLOAT`, `TEXT`) and Unicode / empty text support.
  - Restart persistence and differential randomized testing across all 4 policies and both layouts with zero pin leaks.
- **M2 (Advanced Indexing & Object Storage)**:
  - `BPlusTree` duplicate keys, equality search, range search across linked leaves, and exact `(key, RID)` deletion.
  - `LSMTree` memtable, immutable sorted runs, flush threshold, tombstones, equality/range lookup, and explicit compaction.
  - Workload-based `auto` index selection (`write` → LSM, otherwise B+ Tree).
  - Automatic index synchronization via `IndexedTable` and stale-RID visibility filtering in `IndexManager`.
  - Page-backed snapshot persistence (`IDX2` header + pickle payload split across `DiskManager` pages via `BufferPool`) and catalog-driven restore.
  - `select_where` helper for `=` and `between`/`range`.
  - `ObjectStore` with `IdentityCodec` and optional `FernetCodec` authenticated encryption at rest.

---

## 3. Baseline Test Results

Environment: Windows, Python `3.12.10` (`cryptography` installed, so `test_fernet_encryption_at_rest` executed and passed).

| Command | Result | Details |
|---|---|---|
| `python -m unittest discover -v` | PASS | **37 tests in 2.434s** (23 M1 + 14 M2) |
| `python demo.py --dir "$env:TEMP\minidb_demo_baseline"` | PASS (exit 0) | `orders_row` 221 pages / 905,216 B, `orders_col` 203 pages / 831,488 B; revenue `9,092,355.73`, `#books=5040`; restart identical; file size `1.66 MiB` |
| `python demo_m2_retail.py` | PASS (exit 0) | B+ Tree lookup, range scan, LSM lookup, object round trip, and index stats succeeded |

---

## 4. Bugs Discovered

1. **Primary bug — `Database.drop_index()` catalog/storage desynchronization (`KeyError` on reopen)**:
   - After `checkpoint()`, calling `drop_index(table, column)` removed the index from `manager.indexes` and `manager.definitions`, then called `self._save_catalog()` directly without updating `self._index_storage`.
   - `catalog.json` therefore omitted the dropped index from `indexes` while still listing it in `index_storage`.
   - Reopening the database before a subsequent `checkpoint()`/`close()` raised `KeyError: '<column>'` in `Database._load_catalog()` at `manager.definitions[col] = definitions[col]`.
   - Pre-fix reproduction with the new regression suite (`python -m unittest tests.test_m2_regressions -v`) failed **7 out of 11** tests with `AssertionError` on stale `index_storage` entries and `KeyError: 'id'`.
2. **Related hazard — `drop_index()` calling `_save_catalog()` without flushing dirty state or updating surviving index snapshots**:
   - Even if `drop_index()` had only popped the dropped column from `self._index_storage`, calling `_save_catalog()` without flushing the buffer pool and refreshing remaining index snapshots would persist new table `meta()` pointing at unflushed pages or stale snapshots of surviving indexes when mutations occurred after the previous checkpoint.
3. **Related bug — `Database._load_catalog()` partial `index_storage` handling**:
   - `_load_catalog()` branched on `if stored: ... else: manager.rebuild(definitions)`. If `definitions` contained an index absent from `stored`, that index was silently skipped instead of rebuilt. If `stored` contained an orphaned entry absent from `definitions`, it raised `KeyError`.
4. **Related hazard — `Database.checkpoint()` duplicate-page-ID free-list safety & O(P²) membership check**:
   - Page reclamation used a nested generator over `new_storage` values for every entry in `old_storage` without deduplicating `old_storage` page IDs. Deduplicating via sets avoids any chance of double-freeing a page into the free list.
5. **Minor robustness issue — `Database.__init__()` file handle leak on failed catalog load**:
   - If `_load_catalog()` raised an exception (e.g., mismatched page size, corrupt `IDX2` page, or malformed catalog), `self.disk._f` remained open until garbage collection, which causes `PermissionError: [WinError 32]` on Windows when callers try to clean up the directory.

*(Note: `drop_table()` already left `self._index_storage` intact until the next `checkpoint()`, which reclaims the dropped table's index pages safely after the new catalog is durable. Because `drop_index()` now calls `checkpoint()`, any previously dropped table's index pages are also cleanly removed rather than orphaned in `catalog.json`.)*

---

## 5. Root Cause Analysis

`Database` tracks persisted index state across two separate catalog sections:

- `indexes`: logical index definitions (`manager.definitions`).
- `index_storage`: physical snapshot page references (`self._index_storage`).

`Database.checkpoint()` updated both sections together in a strict order (write new index pages → flush pool → `fsync` → atomic `os.replace` of `catalog.json` → free unreferenced old pages → `fsync`). However, `Database.drop_index()` bypassed `checkpoint()` and called `self._save_catalog()` after mutating only the logical maps (`manager.indexes`, `manager.definitions`). That broke the invariant that `index_storage` and `indexes` stay synchronized, skipped reclaiming the dropped index's pages, and risked persisting unflushed table metadata alongside stale surviving index snapshots.

---

## 6. Fixes Implemented

All fixes are localized to [`minidb/database.py`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/minidb/database.py) and preserve all public APIs and backward compatibility:

1. **`Database.drop_index(table_name, column)`**:
   - Returns early (safe no-op) if the column is absent from `manager.indexes`, `manager.definitions`, and `self._index_storage`.
   - Removes the column from `manager.indexes` and `manager.definitions`.
   - Calls `self.checkpoint()` so that:
     - `indexes` and `index_storage` are updated atomically together in `catalog.json`.
     - Dirty table pages and surviving index snapshots remain mutually consistent even if mutations happened since the prior checkpoint.
     - Dropped index pages are reclaimed only *after* the new catalog is durable and synced.
2. **`Database.checkpoint()`**:
   - Computes `live_pids` and `old_pids` sets before freeing `old_pids - live_pids`, guaranteeing no live index page is reclaimed and no page ID can be double-deallocated.
3. **`Database._load_catalog()`**:
   - Iterates over `definitions.items()` (the authoritative index definitions): loads each column from `stored[col]` when present, otherwise rebuilds just that missing column via `manager.create(...)`.
   - Orphans in `index_storage` without a matching definition no longer crash reopening and are reclaimed on the next `checkpoint()`.
4. **`Database.__init__()`**:
   - Closes `self.disk._f` (without checkpointing) if `_load_catalog()` raises, preventing Windows file-handle leaks on failed open.

---

## 7. Files Modified and Reasons

| File | Action | Reason |
|---|---|---|
| [`minidb/database.py`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/minidb/database.py) | Modified | Fix `drop_index()` catalog/storage consistency, set-based safe reclamation in `checkpoint()`, per-definition reconciliation in `_load_catalog()`, and close file handle on failed catalog load |
| [`tests/test_m2_regressions.py`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/tests/test_m2_regressions.py) | Created | Add 13 targeted regression tests for index persistence, dropping, recreation, multi-checkpoint restarts, table dropping, mutations, and catalog reconciliation |
| [`docs/M3_PREPARATION_REPORT.md`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/docs/M3_PREPARATION_REPORT.md) | Created | This M3.0 audit and readiness report |

No existing tests, benchmarks, result files, or M1/M2 docs were deleted, weakened, or overwritten.

---

## 8. New Regression Tests

Added in [`tests/test_m2_regressions.py`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/tests/test_m2_regressions.py) (**13 tests** in `TestIndexCatalogRegressions`):

1. `test_drop_persisted_btree_index_and_reopen_before_close`
2. `test_drop_persisted_lsm_index_and_reopen_before_close`
3. `test_drop_one_of_multiple_indexes_keeps_others_and_unrelated_table`
4. `test_drop_last_index_on_table_cleans_catalog`
5. `test_drop_index_and_recreate_with_same_and_different_kind`
6. `test_drop_index_after_uncheckpointed_mutations_keeps_remaining_index_consistent`
7. `test_multiple_checkpoint_and_restart_cycles_and_page_reuse`
8. `test_drop_table_with_indexes_reclaims_pages_and_preserves_other_table`
9. `test_index_consistency_after_inserts_updates_and_deletes_both_layouts` (covers both `row` and `column` layouts, including key changes and `TEXT` relocation)
10. `test_drop_nonexistent_index_is_safe_noop`
11. `test_drop_index_with_orphaned_index_storage_reconciles_on_reopen`
12. `test_partial_index_storage_rebuilds_missing_index_definition`
13. `test_drop_index_twice_is_safe_and_reclaims_pages`

Helper assertions verify:
- Every `index_storage` entry maps to a live table and a live definition in `indexes`.
- Every live index page retains valid `IDX2` magic and payload length ≤ `page_size - 8`.
- Zero pinned buffer-pool frames (`pinned_count() == 0`).
- Every remaining index's equality and range results match a full table scan.

---

## 9. Final Test Results

| Command | Result | Details |
|---|---|---|
| `python -m unittest discover -v` | PASS | **50 tests in 3.057s** (23 M1 + 14 M2 + 13 new M2 regression tests) |
| `python demo.py --dir "$env:TEMP\minidb_demo_final"` | PASS (exit 0) | Identical output to baseline (`revenue=9,092,355.73`, `#books=5040`, restart identical, `1.66 MiB`) |
| `python demo_m2_retail.py` | PASS (exit 0) | Identical output to baseline |

---

## 10. Remaining Known Limitations

These are intentional scope boundaries or known M1/M2 performance limitations (not fixed in M3.0):

1. **No crash recovery / WAL / ARIES** (planned for M4). Checkpoints are ordered (`flush_all` → `sync` → atomic `os.replace` → free old pages → `sync`), which is not transactional crash atomicity.
2. **Snapshot-based index persistence using `pickle`**: Not node-per-page B+ Tree or run-per-page LSM storage. Pickle must only load trusted local database files.
3. **O(n) `BPlusTree.delete(key, rid)`**: Rebuilds the tree from all leaf entries on each delete. Makes key-updating workloads slow (67.3 ms for 10 updates in `results/m2_benchmark.csv`).
4. **Linear `LSMTree` search and expensive `LSMTree.range_search()`**: `search()` scans runs linearly (no binary search within sorted runs, no Bloom filters). `range_search()` collects all distinct keys across memtable and runs, sorts them, then calls `search(key)` per key — O(K × N). Compaction is manual and synchronous.
5. **`IndexedTable.insert_many()` defeats `ColumnTable` batching**: `IndexedTable.insert_many()` loops `self.insert(row)` one row at a time, bypassing `ColumnTable.insert_many()`'s vectorized per-column page appends.
6. **`Database.select_where()` limitations**: Only supports `=` and `between`/`range`; unindexed fallback calls `table.scan()` with all columns (losing column-store projection savings).
7. **Limited table statistics for cost-based optimization**: `table_info(name)` reports `layout`, `rows`, `pages`, and `bytes`, but no per-column distinct counts (NDV), min/max bounds, histograms, or index height/run counts.
8. **`IndexManager` minor redundancy**: `on_delete()` and `on_update()` contain identical `if isinstance(idx, LSMTree): ... else: ...` branches (harmless).
9. **`drop_index()` checkpoints all indexes**: Because `drop_index()` delegates to `checkpoint()`, dropping one index re-serializes any other live indexes on the database. Acceptable for current dataset sizes, and safe against stale surviving snapshots; can be refined later if incremental index persistence is introduced.
10. **`drop_table()` is uncheckpointed until `checkpoint()`/`close()`**: Dropping a table frees its table pages immediately while leaving `catalog.json` unchanged until the next `checkpoint()` or `close()`. (Reopening without checkpointing after `drop_table()` + new writes reusing those pages is outside M3.0 scope and part of M4 durability.)
11. **Single-threaded / no locking protocol**, no NULL values, no rows larger than one page, and object-only optional Fernet encryption (external key management).

---

## 11. Existing APIs Available for M3

| M3 Requirement | Reusable Existing APIs | Notes / Gaps for M3 |
|---|---|---|
| **Secure ORM & query APIs** | `Database.table()`, `Schema.col_index()`, `Schema.types`, `Schema.names`, `Schema.validate()`, `Database.create_table()`, `IndexedTable.insert/update/delete` | Parameterized Python API avoids string interpolation; M3 should add safe expression/predicate objects and identifier validation without SQL string concatenation. |
| **Batch-based `SELECT` execution** | `Table.scan(columns)`, `Table.rows(columns)`, `ColumnTable._batches(cis)`, `RowTable._page_rows(pid)`, `Table.get(rid, columns)` | `ColumnTable._batches(cis)` already yields aligned columnar batches `(first_row_id, [col_seqs])`! `RowTable` lacks a public batch iterator (easy to add an adapter/operator over `_page_rows` or `scan` in M3 without changing `RowTable`). |
| **Vectorized filtering & projection** | `ColumnTable._batches(cis)`, `ColumnTable.column_values(name)`, `Schema.col_index()`, `Schema.types`, `Table._proj(columns)` | Columnar batch format fits vectorized evaluation directly. Note `ColumnTable._batches` currently includes tombstoned rows (caller filters `deleted` set, so M3 should honor `table.deleted` or skip via a validity mask). |
| **Nested Loop Join** | `Table.scan(columns)`, `Table.rows(columns)`, `Table.schema`, `Table.get(rid, columns)` | Can operate cleanly over batch iterators produced from any `Table` or child operator. |
| **Hash Join** | `Table.scan(columns)`, `Table.rows(columns)`, `ColumnTable._batches(cis)`, `Table.schema` | Build side hashes selected join key into Python dict of row tuples (or batches); probe side streams batches. |
| **Cost-based query optimization** | `Database.table_info(name)`, `Database.index_managers[name].definitions`, `Database.index_stats(name)`, `BufferPool.stats()`, `DiskManager.page_size` | Basic row/page/byte counts exist, plus which columns have `btree` vs `lsm` indexes. M3 will need a lightweight statistics collector (NDV, min/max, selectivity estimates, run/height counts) and a page-I/O cost model. |
| **Index scan vs full table scan selection** | `Database.index_lookup(t, col, key)`, `Database.index_range(t, col, low, high)`, `IndexManager.indexes`, `IndexManager.definitions`, `Table.scan(columns)` | `IndexManager` already filters stale RIDs and supports both equality and range. **Gap**: `lookup`/`range_lookup` always fetch full rows (`self.table.get(rid)`) rather than supporting projected columns or batched RID fetches; M3's planner should account for random page I/O amplification (especially on `ColumnTable`). |
| **Query plan visualization** | Plan node tree (new in M3) + `Database.table_info()` + `Database.index_stats()` | Existing code has no AST or physical operator tree; M3 will render `EXPLAIN` output from its new logical/physical plan nodes. |
| **TPC-H benchmark execution** | `Database`, `create_table(..., layout="row"\|"column")`, `insert_many()`, `create_index()`, `stats()`, `reset_stats()`, `drop_cache()`, `configure_buffer_pool()`, `DiskManager.reads/writes` | Existing benchmark harness (`bench/run_benchmarks.py`, `bench/run_m2_benchmarks.py`) establishes the paired cold-cache + hit-ratio + page-I/O measurement pattern. Note: if loading indexed `ColumnTable`s, create indexes *after* bulk `insert_many()` to avoid `IndexedTable.insert_many()`'s row-by-row slow path. |

### Architectural Blockers Check

**No hard architectural blockers prevent starting M3.1.** One minor interface gap to keep in mind (not a blocker):
- `ColumnTable._batches()` is private and does not filter `self.deleted` tombstones; M3's scan operator should either pass a validity bitmap or use public `scan()`/`rows()` with a batching wrapper until a clean public batch-scan interface is added in M3.
- `IndexManager.lookup()` and `IndexManager.range_lookup()` materialize full rows without optional projection. Adding an optional `columns=None` parameter later in M3 will remain fully backward-compatible.
- `LSMTree.range_search()` is O(K × N), so M3's cost model should penalize LSM range scans relative to B+ Tree range scans (and relative to sequential scans when selectivity is low).

---

## 12. Recommended Modular Architecture for M3

Keep M3 strictly layered on top of `Database`, `Table`, `IndexManager`, and `BufferPool` without rewriting M1/M2:

```text
minidb/
└── query/                  # New M3 package (proposed for M3.1+)
    ├── __init__.py
    ├── expr.py             # Safe column refs, literals, predicates (=, !=, <, <=, >, >=, BETWEEN, AND/OR)
    ├── orm.py              # Parameterized query builder / secure fluent API over Database
    ├── operators.py        # Batch-oriented Volcano/vectorized iterators:
    │                       #   TableScanBatch, IndexScanBatch, Filter, Project,
    │                       #   NestedLoopJoin, HashJoin, Aggregate (optional)
    ├── stats.py            # Lightweight table/column stats (NDV, min/max, selectivity)
    ├── planner.py          # Logical -> physical plan & cost model (index vs full scan,
    │                       #   NLJ vs HashJoin, row vs column I/O weights)
    ├── explain.py          # Text/tree query plan visualizer (EXPLAIN / EXPLAIN ANALYZE)
    └── engine.py           # Entry point wired via thin Database helper methods
```

Design notes:
- Represent each batch uniformly as `(columns, cols_data)` (columnar dict/list of equal-length Python lists/tuples) so filtering, projection, and joins compose cleanly and reuse `ColumnTable`'s native batch layout.
- Keep `Database.select_where()` unchanged for backward compatibility (or optionally route it through the new engine once validated).
- Keep all M3 core algorithms pure Python stdlib (no DuckDB, SQLite, pandas, NumPy, etc.).

---

## 13. Exact Commands to Reproduce Verification

```powershell
python --version
python -m unittest discover -v
python demo.py --dir "$env:TEMP\minidb_demo_verify"
python demo_m2_retail.py
```

To run only the new M2 regression suite:

```powershell
python -m unittest tests.test_m2_regressions -v
```
