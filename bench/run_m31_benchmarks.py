#!/usr/bin/env python3
"""Corrected M3.1.1 benchmark suite for MiniDB.

Uses ONLY the normal supported Database lifecycle (no direct disk.close() or
bypassed checkpoint() workaround):
  create -> populate -> create indexes -> checkpoint() -> close() ->
  reopen -> verify persistence -> run queries -> close()

Key additions vs original bench/run_m31_benchmarks.py:
  - Normal checkpoint(), close(), and restart for ALL dataset sizes incl. 50k.
  - Separate lifecycle measurements: index build, checkpoint, restart, and
    serialized/allocated index snapshot sizes.
  - Projection-matched scalar baseline (`scalar_projected_scan`) alongside the
    full-row `scalar_scan` baseline so batching benefits are separated from
    column projection pushdown I/O savings.
  - Automatic pure-stdlib SVG chart generation under `<out>/charts/`.

Example:
    python bench/run_m31_benchmarks.py --sizes 1000 10000 50000 --runs 5 --warmup 1 --seed 302 --out results/m31_corrected
"""
import argparse
import csv
import json
import os
import platform
import random
import shutil
import statistics
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bench.m31_svg_charts import generate_all_charts  # noqa: E402
from minidb import Database  # noqa: E402
from minidb.retail import CATEGORIES  # noqa: E402

SCHEMA = [
    ("product_id", "INT"),
    ("name", "TEXT"),
    ("category", "TEXT"),
    ("price", "FLOAT"),
]


def make_products(n, seed):
    rng = random.Random(seed)
    return [
        (
            i,
            f"Product-{i}",
            CATEGORIES[i % len(CATEGORIES)],
            round(rng.uniform(1.0, 1000.0), 2),
        )
        for i in range(1, n + 1)
    ]


def pct(vals, q):
    s = sorted(vals)
    if not s:
        return 0.0
    pos = int(q * (len(s) - 1) + 0.5)
    return s[min(len(s) - 1, pos)]


def summarize(vals):
    mean = statistics.fmean(vals)
    sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
    return mean, sd, pct(vals, 0.50), pct(vals, 0.95)


def env_info():
    return {
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "machine": platform.machine(),
        "processor": platform.processor() or platform.machine(),
        "cpu_count": os.cpu_count(),
        "recursion_limit": sys.getrecursionlimit(),
        "timer": "time.perf_counter",
        "index_residency": "Indexes are in-memory after Database reopen; page_reads count MiniDB DiskManager reads (cold buffer pool per query run).",
    }


def scalar_full_scan(table, cols, preds):
    """Scalar baseline reading ALL columns via table.scan()."""
    schema = table.schema
    col_idxs = {c: schema.col_index(c) for c in schema.names}
    out_idxs = [(c, col_idxs[c]) for c in cols]
    out = []
    for _, row in table.scan():
        ok = True
        for col, op, val in preds:
            cell = row[col_idxs[col]]
            if op == "BETWEEN":
                ok = val[0] <= cell <= val[1]
            elif op == "=":
                ok = cell == val
            else:
                raise ValueError(op)
            if not ok:
                break
        if ok:
            out.append({name: row[i] for name, i in out_idxs})
    return out


def scalar_projected_scan(table, proj_cols, preds):
    """Projection-matched scalar baseline reading only required columns via table.rows(req)."""
    req = list(proj_cols)
    for col, _, _ in preds:
        if col not in req:
            req.append(col)
    pos = {c: i for i, c in enumerate(req)}
    out_pos = [(c, pos[c]) for c in proj_cols]
    out = []
    for row in table.rows(req):
        ok = True
        for col, op, val in preds:
            cell = row[pos[col]]
            if op == "BETWEEN":
                ok = val[0] <= cell <= val[1]
            elif op == "=":
                ok = cell == val
            else:
                raise ValueError(op)
            if not ok:
                break
        if ok:
            out.append({name: row[i] for name, i in out_pos})
    return out


def run_timed(db, fn, cold=True):
    if cold:
        db.drop_cache()
    db.reset_stats()
    t0 = time.perf_counter()
    result = fn()
    dt_ms = (time.perf_counter() - t0) * 1000.0
    st = db.stats()
    return dt_ms, result, st["page_reads"], st["hit_ratio"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="+", default=[1000, 10000, 50000])
    ap.add_argument("--batch-sizes", type=int, nargs="+", default=[16, 128, 1024, 4096])
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--seed", type=int, default=302)
    ap.add_argument("--pool-size", type=int, default=128)
    ap.add_argument("--out", default=os.path.join(ROOT, "results", "m31_corrected"))
    args = ap.parse_args()

    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    raw_runs = []
    summary_rows = []
    lifecycle_rows = []
    total_iters = args.warmup + args.runs
    work = tempfile.mkdtemp(prefix="minidb_m311_bench_")

    def record_group(experiment, dataset_size, query_label, selectivity, layout, access_method, batch_size, samples):
        times = [s["time_ms"] for s in samples]
        mean_ms, sd_ms, p50_ms, p95_ms = summarize(times)
        result_count = samples[0]["result_count"]
        page_reads = statistics.fmean(s["page_reads"] for s in samples)
        throughput = (1 / (mean_ms / 1000.0)) if mean_ms > 0 else 0.0
        summary_rows.append({
            "experiment": experiment,
            "dataset_size": dataset_size,
            "query": query_label,
            "selectivity": selectivity,
            "layout": layout,
            "access_method": access_method,
            "batch_size": batch_size,
            "result_count": result_count,
            "mean_ms": round(mean_ms, 4),
            "stdev_ms": round(sd_ms, 4),
            "median_ms": round(p50_ms, 4),
            "p95_ms": round(p95_ms, 4),
            "queries_s": round(throughput, 3), "output_rows_s": round(result_count * throughput, 3),
            "mean_page_reads": round(page_reads, 1),
        })

    try:
        for size in args.sizes:
            print(f"[m3.1.1 bench] dataset size = {size:,}", flush=True)
            rows = make_products(size, args.seed)
            target_id = size // 2
            selectivity_specs = [
                ("high_0.1pct", [("price", "BETWEEN", (500.0, 501.0))], ("product_id", "price")),
                ("med_10pct", [("price", "BETWEEN", (450.0, 550.0))], ("product_id", "price")),
                ("low_50pct", [("price", "BETWEEN", (250.0, 750.0))], ("product_id", "price")),
            ]

            # 1) Table scans: full-row scalar, projection-matched scalar, and batch scan
            dbs = {}
            for layout in ("row", "column"):
                db_dir = os.path.join(work, f"db_{size}_{layout}")
                db = Database(db_dir, pool_size=args.pool_size, policy="lru", page_size=4096)
                t = db.create_table("products", SCHEMA, layout=layout)
                t.insert_many(rows)
                db.checkpoint()
                db.close()
                dbs[layout] = Database(db_dir, pool_size=args.pool_size, policy="lru", page_size=4096)

            for sel_label, preds, proj in selectivity_specs:
                expected_count = sum(1 for r in rows if preds[0][2][0] <= r[3] <= preds[0][2][1])
                for layout in ("row", "column"):
                    db = dbs[layout]
                    table = db.table("products")

                    # Full-row scalar baseline & projection-matched scalar baseline
                    for method_name, fn in (
                        ("scalar_scan", lambda: scalar_full_scan(table, proj, preds)),
                        ("scalar_projected_scan", lambda: scalar_projected_scan(table, proj, preds)),
                    ):
                        samples = []
                        for r in range(total_iters):
                            dt, res, reads, hr = run_timed(db, fn, cold=True)
                            assert len(res) == expected_count
                            if r >= args.warmup:
                                item = {
                                    "experiment": "scan_method",
                                    "dataset_size": size,
                                    "query": f"price_{sel_label}",
                                    "selectivity": sel_label,
                                    "layout": layout,
                                    "access_method": method_name,
                                    "batch_size": 1,
                                    "run": r - args.warmup + 1,
                                    "time_ms": dt,
                                    "result_count": len(res),
                                    "page_reads": reads,
                                    "hit_ratio": hr,
                                }
                                raw_runs.append(item)
                                samples.append(item)
                        record_group("scan_method", size, f"price_{sel_label}", sel_label, layout, method_name, 1, samples)

                    # Columnar batch scan across batch sizes
                    for bsize in args.batch_sizes:
                        q = db.query("products").select(*proj).batch_size(bsize).execution_mode("scan")
                        for col, op, val in preds:
                            q = q.filter(col, op, val)
                        samples = []
                        for r in range(total_iters):
                            dt, res, reads, hr = run_timed(db, q.all, cold=True)
                            assert len(res) == expected_count
                            if r >= args.warmup:
                                item = {
                                    "experiment": "scan_method",
                                    "dataset_size": size,
                                    "query": f"price_{sel_label}",
                                    "selectivity": sel_label,
                                    "layout": layout,
                                    "access_method": "batch_scan",
                                    "batch_size": bsize,
                                    "run": r - args.warmup + 1,
                                    "time_ms": dt,
                                    "result_count": len(res),
                                    "page_reads": reads,
                                    "hit_ratio": hr,
                                }
                                raw_runs.append(item)
                                samples.append(item)
                        record_group("scan_method", size, f"price_{sel_label}", sel_label, layout, "batch_scan", bsize, samples)

            for db in dbs.values():
                db.close()

            # 2) Normal full Database lifecycle for B+ Tree and LSM Tree indexes
            eq_expected = 1
            rng_span = max(10, size // 100)
            rng_high = target_id + rng_span - 1
            rng_expected = sum(1 for r in rows if target_id <= r[0] <= rng_high)

            for idx_kind in ("btree", "lsm"):
                idx_dir = os.path.join(work, f"db_{size}_idx_{idx_kind}")
                db_idx = Database(idx_dir, pool_size=args.pool_size, policy="lru", page_size=4096)
                t_idx = db_idx.create_table("products", SCHEMA, layout="row")
                t_idx.insert_many(rows)

                t0 = time.perf_counter()
                db_idx.create_index("products", "product_id", kind=idx_kind)
                build_ms = (time.perf_counter() - t0) * 1000.0

                t0 = time.perf_counter()
                db_idx.checkpoint()
                checkpoint_ms = (time.perf_counter() - t0) * 1000.0

                meta = db_idx._index_storage["products"]["product_id"]
                snap_bytes = meta["size"]
                alloc_bytes = meta["page_count"] * db_idx.disk.page_size
                db_idx.close()

                t0 = time.perf_counter()
                db_idx = Database(idx_dir, pool_size=args.pool_size, policy="lru", page_size=4096)
                restart_ms = (time.perf_counter() - t0) * 1000.0

                # Verify persistence outside timed query measurements.
                assert db_idx.index_stats("products")["indexes"]["product_id"] == idx_kind
                verify_eq = db_idx.query("products").filter("product_id", "=", target_id).execution_mode("index").all()
                assert len(verify_eq) == 1 and verify_eq[0]["product_id"] == target_id
                verify_rng = db_idx.query("products").filter("product_id", "BETWEEN", (target_id, rng_high)).execution_mode("index").all()
                assert len(verify_rng) == rng_expected

                lifecycle_rows.append({
                    "dataset_size": size,
                    "index_kind": idx_kind,
                    "index_build_ms": round(build_ms, 3),
                    "checkpoint_ms": round(checkpoint_ms, 3),
                    "restart_ms": round(restart_ms, 3),
                    "snapshot_bytes": snap_bytes,
                    "allocated_bytes": alloc_bytes,
                    "page_count": meta["page_count"],
                })

                # Full-scan baselines recorded once per dataset size
                if idx_kind == "btree":
                    for label, q_obj, exp_cnt, sel_lbl in (
                        ("eq_id", db_idx.query("products").filter("product_id", "=", target_id).execution_mode("scan"), eq_expected, "single"),
                        ("range_1pct_id", db_idx.query("products").filter("product_id", "BETWEEN", (target_id, rng_high)).execution_mode("scan"), rng_expected, "1pct"),
                    ):
                        samples = []
                        for r in range(total_iters):
                            dt, res, reads, hr = run_timed(db_idx, q_obj.all, cold=True)
                            assert len(res) == exp_cnt
                            if r >= args.warmup:
                                item = {
                                    "experiment": "index_vs_scan",
                                    "dataset_size": size,
                                    "query": label,
                                    "selectivity": sel_lbl,
                                    "layout": "row",
                                    "access_method": "batch_scan",
                                    "batch_size": 1024,
                                    "run": r - args.warmup + 1,
                                    "time_ms": dt,
                                    "result_count": len(res),
                                    "page_reads": reads,
                                    "hit_ratio": hr,
                                }
                                raw_runs.append(item)
                                samples.append(item)
                        record_group("index_vs_scan", size, label, sel_lbl, "row", "batch_scan", 1024, samples)

                # Indexed equality and range lookups after restart
                for label, q_obj, exp_cnt, sel_lbl in (
                    ("eq_id", db_idx.query("products").filter("product_id", "=", target_id).execution_mode("index"), eq_expected, "single"),
                    ("range_1pct_id", db_idx.query("products").filter("product_id", "BETWEEN", (target_id, rng_high)).execution_mode("index"), rng_expected, "1pct"),
                ):
                    samples = []
                    for r in range(total_iters):
                        dt, res, reads, hr = run_timed(db_idx, q_obj.all, cold=True)
                        assert len(res) == exp_cnt
                        if r >= args.warmup:
                            item = {
                                "experiment": "index_vs_scan",
                                "dataset_size": size,
                                "query": label,
                                "selectivity": sel_lbl,
                                "layout": "row",
                                "access_method": f"index_{idx_kind}",
                                "batch_size": 1024,
                                "run": r - args.warmup + 1,
                                "time_ms": dt,
                                "result_count": len(res),
                                "page_reads": reads,
                                "hit_ratio": hr,
                            }
                            raw_runs.append(item)
                            samples.append(item)
                    record_group("index_vs_scan", size, label, sel_lbl, "row", f"index_{idx_kind}", 1024, samples)

                # Normal Database shutdown (runs checkpoint normally).
                db_idx.close()

    finally:
        shutil.rmtree(work, ignore_errors=True)

    # Save raw CSVs, lifecycle CSV, JSON, summary markdown, and SVG charts
    with open(os.path.join(out_dir, "m31_raw_runs.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(raw_runs[0].keys()))
        w.writeheader()
        w.writerows(raw_runs)

    with open(os.path.join(out_dir, "m31_summary.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
        w.writeheader()
        w.writerows(summary_rows)

    with open(os.path.join(out_dir, "m31_lifecycle.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(lifecycle_rows[0].keys()))
        w.writeheader()
        w.writerows(lifecycle_rows)

    json_path = os.path.join(out_dir, "m31_results.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "environment": env_info(),
                "config": vars(args),
                "lifecycle": lifecycle_rows,
                "summary": summary_rows,
                "runs": raw_runs,
            },
            f,
            indent=2,
        )

    chart_dir, chart_files = generate_all_charts(json_path)

    env = env_info()
    md = [
        "# M3.1.1 Corrected Benchmark Summary",
        "",
        "## Environment & Methodology",
        "",
        f"- OS: `{env['os']}`",
        f"- Python: `{env['python']}` (default recursion limit: `{env['recursion_limit']}`)",
        f"- CPU: `{env['processor']}` (count={env['cpu_count']})",
        f"- Timer: `{env['timer']}`",
        f"- Seed: `{args.seed}`, Warm-up runs: `{args.warmup}`, Measured runs: `{args.runs}`, Buffer pool: `{args.pool_size}` frames (cold per query run)",
        "- Lifecycle: Normal `Database` create → populate → `create_index()` → `checkpoint()` → `close()` → reopen → verify → benchmark → `close()` (no workarounds).",
        f"- Index residency note: {env['index_residency']}",
        f"- Generated SVG charts ({len(chart_files)}): `{chart_dir}`",
        "",
        "## Index Lifecycle Scaling",
        "",
        "| Rows | Index | Build ms | Checkpoint ms | Restart ms | Snapshot B | Allocated B | Pages |",
        "|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for lc in lifecycle_rows:
        md.append(
            f"| {lc['dataset_size']:,} | {lc['index_kind']} | {lc['index_build_ms']:.3f} | "
            f"{lc['checkpoint_ms']:.3f} | {lc['restart_ms']:.3f} | {lc['snapshot_bytes']:,} | "
            f"{lc['allocated_bytes']:,} | {lc['page_count']} |"
        )
    md += [
        "",
        "## Query Results",
        "",
        "| Experiment | Rows | Query | Layout | Access Method | Batch | Matches | Mean ms | Stdev ms | Median ms | P95 ms | Queries/s | Page Reads |",
        "|---|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in summary_rows:
        md.append(
            f"| {r['experiment']} | {r['dataset_size']:,} | {r['query']} | {r['layout']} | "
            f"{r['access_method']} | {r['batch_size']} | {r['result_count']:,} | "
            f"{r['mean_ms']:.3f} | {r['stdev_ms']:.3f} | {r['median_ms']:.3f} | {r['p95_ms']:.3f} | "
            f"{r['queries_s']:,.0f} | {r['mean_page_reads']:.1f} |"
        )
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")

    print(f"[m3.1.1 bench] done -> {out_dir} ({len(chart_files)} SVG charts generated)", flush=True)


if __name__ == "__main__":
    main()
