# M3.1.1 — Large Index Persistence Stabilization and Benchmark Completion

## 1. Objective & Scope

M3.1.1 resolves the confirmed `BPlusTree` serialization `RecursionError` discovered during M3.1 benchmarking, removes the benchmark lifecycle workaround, adds projection-matched scalar baselines, and generates 8 standalone SVG performance charts from actual measured results.

No JOIN algorithms (M3.2), cost-based optimizer/`EXPLAIN` (M3.3), WAL/ARIES (M4), distributed features (M5), or bonus features were implemented.

---

## 2. Original Failure & Root Cause

### Reproduction (Before Fix, Python 3.12.10, default recursion limit `1000`)

1. Direct `pickle.dumps(BPlusTree(order=32))` with `100,000` sequential keys:
   ```text
   RecursionError: maximum recursion depth exceeded while pickling an object
   ```
2. `Database.checkpoint()` on a `100,000`-row table with a `btree` index:
   ```text
   File "minidb/database.py", line 122, in checkpoint
     blob = pickle.dumps(index, protocol=pickle.HIGHEST_PROTOCOL)
   RecursionError: maximum recursion depth exceeded while pickling an object
   ```

### Root Cause

`BPlusTree` stores leaves as a singly linked list via `leaf["next"] = right`. With `order=32` and sequential inserts splitting at `mid=16`, `50,000` keys produce ~`3,125` chained leaves and `100,000` keys produce ~`6,250` chained leaves. Default `pickle.dumps()` traversed those nested dictionary `next` references recursively, exceeding Python's default stack limit (`1000`).

---

## 3. Serialization Fix & Backward Compatibility

Implemented in [`minidb/indexes.py`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/minidb/indexes.py) (`BPlusTree.__getstate__`, `BPlusTree.__setstate__`, `BPlusTree._validate_structure`):

- **Format version:** `_BTREE_SERIAL_FORMAT = "btree-flat-v2"`.
- **Flat node table:** `__getstate__()` performs an iterative DFS using an explicit Python list stack (zero recursion, zero mutation of the live tree). Every node receives a stable integer ID (`0..N-1`). Internal `children` and leaf `next` pointers are serialized as integer IDs rather than nested dict references.
- **Constant nesting depth:** Regardless of key count or leaf-chain length, the pickled object graph has O(1) nesting depth. `sys.setrecursionlimit()` is never modified.
- **Iterative restoration & validation:** `__setstate__()` resolves IDs iteratively in two passes and validates:
  - Format version, integer `order >= 4`, valid `root_id`, unique integer node IDs, and matching `keys`/`values`/`children` counts.
  - Strictly sorted keys within each node.
  - Acyclic tree hierarchy (no shared nodes or cycles) and uniform leaf depth.
  - No unreachable/orphan nodes.
  - Acyclic leaf `next` chain covering all leaves in exact left-to-right DFS order with strictly ascending leaf boundaries.
  - Non-leaf `next` links rejected.
- **Legacy compatibility:** Snapshots lacking `"format"` but containing `"order"` and `"root"` (the original nested-dict format) are still accepted, validated by the same `_validate_structure()` checks, and automatically upgraded to `btree-flat-v2` on the next `checkpoint()`.
- **Pre-serialization atomicity in `Database.checkpoint()`** ([`minidb/database.py`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/minidb/database.py)): All live indexes are pickled into a local list *before* any snapshot pages are allocated or written to `BufferPool`, so a serialization failure leaves zero orphan pages, zero pinned frames, and an untouched `catalog.json`.

---

## 4. Test & Stress-Test Results

New suite: [`tests/test_large_index_persistence.py`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/tests/test_large_index_persistence.py) (**8 tests** covering all 25 requested scenarios: empty/single-leaf/multi-level, random insertion + duplicates, 10k/50k/100k sequential keys, equality/range/full-range after restart, multiple checkpoint & restart cycles, post-restart inserts/updates/deletes, multiple indexes & LSM coexistence, row & column layouts, genuine legacy nested-dict snapshot fixture and upgrade, 11 invalid serialized state rejection cases, and zero-leak failure handling).

```powershell
python -m unittest discover -v
```

| Suite | Tests | Result |
|---|---:|---|
| Existing M1 + M2 + M2 regressions + M3.1 | 68 | PASS |
| New M3.1.1 large-index persistence | 8 | PASS |
| **Total** | **76** | **PASS (4.640s)** |

### 100,000-Key B+ Tree Checkpoint & Restart (Default Recursion Limit `1000`)

Measured with `order=32`, `100,000` sequential `INT` keys, `4096 B` pages, `64`-frame pool:

| Metric | Value |
|---|---:|
| Index build time | `156.02 ms` |
| `Database.checkpoint()` time | `156.99 ms` |
| `Database` restart time | `155.33 ms` |
| Serialized snapshot size | `1,567,488 bytes` (~1.49 MiB) |
| Allocated pages / bytes | `384 pages` / `1,572,864 bytes` |
| Post-restart equality & 200-key range check | PASS |

---

## 5. Benchmark Lifecycle Fix & Corrected Results

Updated [`bench/run_m31_benchmarks.py`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/bench/run_m31_benchmarks.py):

- Removed the `pool.flush_all()` / `disk.sync()` / `disk.close()` workaround completely.
- Uses the full supported `Database` lifecycle: create → populate → `create_index()` → `checkpoint()` → `close()` → reopen → verify persistence (outside timed region) → run queries → `close()`.
- Separates lifecycle metrics (`index_build_ms`, `checkpoint_ms`, `restart_ms`, `snapshot_bytes`, `allocated_bytes`) into `results/m31_corrected/m31_lifecycle.csv`.
- Adds **`scalar_projected_scan`** (`table.rows(required_cols)`) alongside full-row **`scalar_scan`** (`table.scan()`) so batching benefits are separated from column projection pushdown I/O savings.
- Preserves original M3.1 results untouched under `results/m31/`; writes corrected outputs under [`results/m31_corrected/`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/results/m31_corrected/summary.md).

### Index Lifecycle Scaling (`results/m31_corrected/m31_lifecycle.csv`)

| Rows | Index | Build ms | Checkpoint ms | Restart ms | Snapshot B | Allocated B | Pages |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 | `btree` | 2.142 | 3.761 | 15.862 | 14,228 | 16,384 | 4 |
| 1,000 | `lsm` | 1.691 | 4.342 | 15.129 | 13,249 | 16,384 | 4 |
| 10,000 | `btree` | 17.141 | 13.380 | 16.828 | 144,782 | 147,456 | 36 |
| 10,000 | `lsm` | 17.266 | 7.099 | 15.936 | 130,278 | 131,072 | 32 |
| 50,000 | `btree` | 106.305 | 55.949 | 54.189 | 753,469 | 757,760 | 185 |
| 50,000 | `lsm` | 95.009 | 23.443 | 24.858 | 677,628 | 679,936 | 166 |

### Separating Projection I/O vs Batching Benefits (50,000 rows, Column Layout, 5 runs)

| Selectivity | `scalar_scan` (482 reads) | `scalar_projected_scan` (196 reads) | `batch_scan` b=1024 (196 reads) | Projection Speedup | Pure Batching Speedup | Combined Speedup |
|---|---:|---:|---:|---:|---:|---:|
| High (0.1%, 47 rows) | 37.184 ms | 8.475 ms | **4.755 ms** | 4.4× | **1.8×** | **7.8×** |
| Med (10%, 4,970 rows) | 40.355 ms | 9.826 ms | **6.463 ms** | 4.1× | **1.5×** | **6.2×** |
| Low (50%, 24,928 rows) | 47.028 ms | 13.073 ms | 13.289 ms | 3.6× | ~1.0× | 3.5× |

*Note on index residency:* Indexes are loaded into memory when `Database` reopens; `page_reads` in the benchmark tables measure MiniDB `DiskManager` cold-cache reads for data pages, not in-memory index node traversal.

### Index vs Full Scan (50,000 rows, Row Layout, 5 runs)

| Query | Access Method | Matches | Mean ms | Page Reads |
|---|---|---:|---:|---:|
| `eq_id` | `batch_scan` | 1 | 68.333 | 531 |
| `eq_id` | `index_btree` | 1 | **0.022** | **1** |
| `eq_id` | `index_lsm` | 1 | 1.570 | **1** |
| `range_1pct_id` | `batch_scan` | 500 | 69.663 | 531 |
| `range_1pct_id` | `index_btree` | 500 | **1.388** | **7** |
| `range_1pct_id` | `index_lsm` | 500 | 992.662 | **7** |

---

## 6. Generated Standalone SVG Charts

Generated via pure Python stdlib ([`bench/m31_svg_charts.py`](file:///C:/Users/pc/Downloads/-CSAI-302-project-main/-CSAI-302-project-main/bench/m31_svg_charts.py)) directly from `results/m31_corrected/m31_results.json` (zero external visualization dependencies required):

Under `results/m31_corrected/charts/`:
1. `01_scalar_vs_batch.svg` (7,758 B)
2. `02_row_vs_column.svg` (5,108 B)
3. `03_equality_lookup.svg` (5,220 B, log scale)
4. `04_range_lookup.svg` (5,423 B, log scale)
5. `05_time_vs_dataset_size.svg` (5,489 B)
6. `06_batch_size_vs_time.svg` (5,429 B)
7. `07_page_io_comparison.svg` (4,760 B)
8. `08_checkpoint_and_restart_scaling.svg` (6,291 B)

---

## 7. Known Remaining Limitations

- **Snapshot-based index persistence (not WAL/ARIES crash recovery):** Checkpoints remain ordered page flush → sync → atomic catalog replace → old-page reclamation; M4 will provide transactional crash recovery.
- **Pickle trust boundary:** Only load database files from trusted sources.
- **M2 `LSMTree.range_search()` is O(K × N):** ~14× slower than full scan at 50k rows (1% range), motivating M3.3 cost-based optimization.
- **M2 `BPlusTree.delete()` is O(n):** Rebuilds the tree on deletion.
- **No JOINs (M3.2) or cost-based optimizer/`EXPLAIN` (M3.3) yet.**

---

## 8. Reproduction Commands (Windows PowerShell)

```powershell
python -m unittest discover -v
python -m unittest tests.test_large_index_persistence -v
python demo.py --dir "$env:TEMP\minidb_m311_m1"
python demo_m2_retail.py
python demo_m31.py
python bench/run_m31_benchmarks.py --sizes 1000 10000 50000 --runs 5 --warmup 1 --seed 302 --out results/m31_corrected
python bench/m31_svg_charts.py results/m31_corrected/m31_results.json
```
