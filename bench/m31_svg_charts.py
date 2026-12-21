#!/usr/bin/env python3
"""Pure Python stdlib SVG chart generator for M3.1.1 corrected benchmarks.

Reads `<results_dir>/m31_results.json` and writes 8 publication-quality,
self-contained SVG charts to `<results_dir>/charts/` with zero external
dependencies.
"""
import html
import json
import math
import os
import sys


PALETTE = [
    "#2563eb",  # blue
    "#ea580c",  # orange
    "#059669",  # emerald
    "#7c3aed",  # violet
    "#dc2626",  # red
    "#0891b2",  # cyan
]

FONT = "Segoe UI, Arial, Helvetica, sans-serif"


def _esc(text):
    return html.escape(str(text))


def _nice_max(val):
    if val <= 0:
        return 1.0
    exp = math.floor(math.log10(val))
    base = 10.0 ** exp
    frac = val / base
    for m in (1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
        if frac <= m:
            return m * base
    return 10.0 * base


def _fmt_tick(v):
    if v == 0:
        return "0"
    if v >= 1000:
        return f"{v:,.0f}"
    if v >= 10:
        return f"{v:.0f}"
    if v >= 1:
        return f"{v:.1f}"
    if v >= 0.01:
        return f"{v:.2f}"
    return f"{v:.3f}"


def _svg_open(width, height, title, subtitle=""):
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="6" fill="none" stroke="#e2e8f0" stroke-width="1"/>',
        f'<text x="{width / 2:.1f}" y="28" text-anchor="middle" font-family="{FONT}" font-size="16" font-weight="700" fill="#0f172a">{_esc(title)}</text>',
    ]
    if subtitle:
        parts.append(
            f'<text x="{width / 2:.1f}" y="47" text-anchor="middle" font-family="{FONT}" font-size="11.5" fill="#475569">{_esc(subtitle)}</text>'
        )
    return parts


def _legend(parts, series_names, colors, x_start, y, max_width=760):
    cx = x_start
    row_y = y
    for name, color in zip(series_names, colors):
        label_w = 24 + len(name) * 6.8 + 16
        if cx + label_w > x_start + max_width and cx > x_start:
            cx = x_start
            row_y += 18
        parts.append(f'<rect x="{cx:.1f}" y="{row_y - 9:.1f}" width="12" height="12" rx="2" fill="{color}"/>')
        parts.append(f'<text x="{cx + 17:.1f}" y="{row_y + 1:.1f}" font-family="{FONT}" font-size="11" fill="#334155">{_esc(name)}</text>')
        cx += label_w


def grouped_bar_svg(path, title, subtitle, categories, series, y_label, log_scale=False, width=860, height=460):
    """Render a grouped bar chart with optional error bars and log scale."""
    ml, mr, mt, mb = 82, 28, 92, 78
    pw, ph = width - ml - mr, height - mt - mb
    parts = _svg_open(width, height, title, subtitle)
    series_names = [s["name"] for s in series]
    colors = [s.get("color", PALETTE[i % len(PALETTE)]) for i, s in enumerate(series)]
    _legend(parts, series_names, colors, ml, 69, max_width=pw)

    all_vals = [v for s in series for v in s["values"] if v is not None and v > 0]
    if not all_vals:
        all_vals = [1.0]

    if log_scale:
        log_min = math.floor(math.log10(min(all_vals)))
        log_max = math.ceil(math.log10(max(all_vals)))
        if log_max <= log_min:
            log_max = log_min + 1
        y_ticks = [10.0 ** e for e in range(log_min, log_max + 1)]

        def y_pos(v):
            if v <= 0:
                return mt + ph
            lv = max(log_min, min(log_max, math.log10(v)))
            return mt + ph - ((lv - log_min) / (log_max - log_min)) * ph
    else:
        raw_max = max(
            v + (s.get("errors", [0] * len(s["values"]))[i] if s.get("errors") else 0)
            for s in series
            for i, v in enumerate(s["values"])
        )
        y_max = _nice_max(raw_max * 1.1)
        step = y_max / 5.0
        y_ticks = [step * i for i in range(6)]

        def y_pos(v):
            return mt + ph - (max(0.0, v) / y_max) * ph

    # Grid & Y axis ticks
    for tv in y_ticks:
        yp = y_pos(tv)
        parts.append(f'<line x1="{ml}" y1="{yp:.1f}" x2="{ml + pw}" y2="{yp:.1f}" stroke="#e2e8f0" stroke-width="1"/>')
        parts.append(f'<text x="{ml - 8}" y="{yp + 4:.1f}" text-anchor="end" font-family="{FONT}" font-size="10.5" fill="#475569">{_esc(_fmt_tick(tv))}</text>')

    # Axes
    parts.append(f'<line x1="{ml}" y1="{mt}" x2="{ml}" y2="{mt + ph}" stroke="#334155" stroke-width="1.2"/>')
    parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" stroke="#334155" stroke-width="1.2"/>')
    parts.append(
        f'<text x="20" y="{mt + ph / 2:.1f}" text-anchor="middle" transform="rotate(-90 20 {mt + ph / 2:.1f})" font-family="{FONT}" font-size="11.5" font-weight="600" fill="#1e293b">{_esc(y_label)}</text>'
    )

    n_cat = len(categories)
    n_ser = len(series)
    group_w = pw / max(1, n_cat)
    bar_area = group_w * 0.74
    bar_w = bar_area / max(1, n_ser)

    for ci, cat in enumerate(categories):
        gx = ml + ci * group_w + (group_w - bar_area) / 2.0
        for si, s in enumerate(series):
            val = s["values"][ci]
            err = s.get("errors", [0] * n_cat)[ci] if s.get("errors") else 0.0
            bx = gx + si * bar_w + 1
            bw = max(4, bar_w - 2)
            by = y_pos(val)
            bh = max(0, (mt + ph) - by)
            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="1.5" fill="{colors[si]}"/>')
            if err and err > 0 and not log_scale:
                ey_top = y_pos(val + err)
                ey_bot = y_pos(max(0.0, val - err))
                mid = bx + bw / 2.0
                parts.append(f'<line x1="{mid:.1f}" y1="{ey_top:.1f}" x2="{mid:.1f}" y2="{ey_bot:.1f}" stroke="#0f172a" stroke-width="1"/>')
                parts.append(f'<line x1="{mid - 3:.1f}" y1="{ey_top:.1f}" x2="{mid + 3:.1f}" y2="{ey_top:.1f}" stroke="#0f172a" stroke-width="1"/>')
                parts.append(f'<line x1="{mid - 3:.1f}" y1="{ey_bot:.1f}" x2="{mid + 3:.1f}" y2="{ey_bot:.1f}" stroke="#0f172a" stroke-width="1"/>')
            # Compact value label above bar
            lbl_y = max(mt + 10, by - 4)
            parts.append(f'<text x="{bx + bw / 2.0:.1f}" y="{lbl_y:.1f}" text-anchor="middle" font-family="{FONT}" font-size="8.8" fill="#334155">{_esc(_fmt_tick(val))}</text>')

        lx = ml + (ci + 0.5) * group_w
        parts.append(f'<text x="{lx:.1f}" y="{mt + ph + 20}" text-anchor="middle" font-family="{FONT}" font-size="11" fill="#1e293b">{_esc(cat)}</text>')

    parts.append("</svg>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))


def line_chart_svg(path, title, subtitle, x_labels, series, x_label, y_label, log_scale=False, width=860, height=460):
    """Render a multi-series line chart with markers."""
    ml, mr, mt, mb = 82, 28, 92, 68
    pw, ph = width - ml - mr, height - mt - mb
    parts = _svg_open(width, height, title, subtitle)
    series_names = [s["name"] for s in series]
    colors = [s.get("color", PALETTE[i % len(PALETTE)]) for i, s in enumerate(series)]
    _legend(parts, series_names, colors, ml, 69, max_width=pw)

    all_vals = [v for s in series for v in s["values"] if v is not None and v > 0]
    if not all_vals:
        all_vals = [1.0]

    if log_scale:
        log_min = math.floor(math.log10(min(all_vals)))
        log_max = math.ceil(math.log10(max(all_vals)))
        if log_max <= log_min:
            log_max = log_min + 1
        y_ticks = [10.0 ** e for e in range(log_min, log_max + 1)]

        def y_pos(v):
            lv = max(log_min, min(log_max, math.log10(max(v, 1e-12))))
            return mt + ph - ((lv - log_min) / (log_max - log_min)) * ph
    else:
        y_max = _nice_max(max(all_vals) * 1.15)
        step = y_max / 5.0
        y_ticks = [step * i for i in range(6)]

        def y_pos(v):
            return mt + ph - (max(0.0, v) / y_max) * ph

    for tv in y_ticks:
        yp = y_pos(tv)
        parts.append(f'<line x1="{ml}" y1="{yp:.1f}" x2="{ml + pw}" y2="{yp:.1f}" stroke="#e2e8f0" stroke-width="1"/>')
        parts.append(f'<text x="{ml - 8}" y="{yp + 4:.1f}" text-anchor="end" font-family="{FONT}" font-size="10.5" fill="#475569">{_esc(_fmt_tick(tv))}</text>')

    n_x = len(x_labels)

    def x_pos(i):
        if n_x <= 1:
            return ml + pw / 2.0
        return ml + (i / (n_x - 1)) * pw

    for i, xl in enumerate(x_labels):
        xp = x_pos(i)
        parts.append(f'<line x1="{xp:.1f}" y1="{mt}" x2="{xp:.1f}" y2="{mt + ph}" stroke="#f1f5f9" stroke-width="1"/>')
        parts.append(f'<text x="{xp:.1f}" y="{mt + ph + 18}" text-anchor="middle" font-family="{FONT}" font-size="11" fill="#1e293b">{_esc(xl)}</text>')

    parts.append(f'<line x1="{ml}" y1="{mt}" x2="{ml}" y2="{mt + ph}" stroke="#334155" stroke-width="1.2"/>')
    parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" stroke="#334155" stroke-width="1.2"/>')
    parts.append(f'<text x="{ml + pw / 2:.1f}" y="{height - 16}" text-anchor="middle" font-family="{FONT}" font-size="11.5" font-weight="600" fill="#1e293b">{_esc(x_label)}</text>')
    parts.append(
        f'<text x="20" y="{mt + ph / 2:.1f}" text-anchor="middle" transform="rotate(-90 20 {mt + ph / 2:.1f})" font-family="{FONT}" font-size="11.5" font-weight="600" fill="#1e293b">{_esc(y_label)}</text>'
    )

    for si, s in enumerate(series):
        pts = [(x_pos(i), y_pos(v)) for i, v in enumerate(s["values"])]
        d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        parts.append(f'<polyline fill="none" stroke="{colors[si]}" stroke-width="2.2" points="{d}"/>')
        for x, y in pts:
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{colors[si]}" stroke="#ffffff" stroke-width="1.2"/>')

    parts.append("</svg>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))


def generate_all_charts(results_json_path):
    with open(results_json_path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    rows = payload["summary"]
    lifecycle = payload["lifecycle"]
    out_dir = os.path.join(os.path.dirname(os.path.abspath(results_json_path)), "charts")
    os.makedirs(out_dir, exist_ok=True)

    sizes = sorted({r["dataset_size"] for r in rows})
    max_size = max(sizes)
    sels = ["high_0.1pct", "med_10pct", "low_50pct"]
    sel_labels = ["High (0.1%)", "Medium (10%)", "Low (50%)"]

    def find(exp, size, **kw):
        for r in rows:
            if r["experiment"] == exp and r["dataset_size"] == size and all(r.get(k) == v for k, v in kw.items()):
                return r
        return None

    created = []

    # 1. Scalar vs Batch execution (50k column layout, showing full-row vs projection-matched scalar vs batch=1024)
    c1_series = [
        {
            "name": "scalar_scan (full row)",
            "values": [find("scan_method", max_size, layout="column", selectivity=s, access_method="scalar_scan")["mean_ms"] for s in sels],
            "errors": [find("scan_method", max_size, layout="column", selectivity=s, access_method="scalar_scan")["stdev_ms"] for s in sels],
            "color": PALETTE[4],
        },
        {
            "name": "scalar_projected_scan",
            "values": [find("scan_method", max_size, layout="column", selectivity=s, access_method="scalar_projected_scan")["mean_ms"] for s in sels],
            "errors": [find("scan_method", max_size, layout="column", selectivity=s, access_method="scalar_projected_scan")["stdev_ms"] for s in sels],
            "color": PALETTE[1],
        },
        {
            "name": "batch_scan (b=1024)",
            "values": [find("scan_method", max_size, layout="column", selectivity=s, access_method="batch_scan", batch_size=1024)["mean_ms"] for s in sels],
            "errors": [find("scan_method", max_size, layout="column", selectivity=s, access_method="batch_scan", batch_size=1024)["stdev_ms"] for s in sels],
            "color": PALETTE[2],
        },
    ]
    p1 = os.path.join(out_dir, "01_scalar_vs_batch.svg")
    grouped_bar_svg(
        p1,
        f"Scalar vs Batch SELECT on Column Layout ({max_size:,} rows)",
        "Mean ± stdev over 5 cold-cache runs (projecting product_id, price)",
        sel_labels,
        c1_series,
        "Execution time (ms)",
    )
    created.append(os.path.basename(p1))

    # 2. Row vs Column execution (50k, medium 10% selectivity)
    c2_cats = ["scalar_scan", "scalar_projected", "batch (b=128)", "batch (b=1024)"]
    c2_series = [
        {
            "name": "Row layout",
            "values": [
                find("scan_method", max_size, layout="row", selectivity="med_10pct", access_method="scalar_scan")["mean_ms"],
                find("scan_method", max_size, layout="row", selectivity="med_10pct", access_method="scalar_projected_scan")["mean_ms"],
                find("scan_method", max_size, layout="row", selectivity="med_10pct", access_method="batch_scan", batch_size=128)["mean_ms"],
                find("scan_method", max_size, layout="row", selectivity="med_10pct", access_method="batch_scan", batch_size=1024)["mean_ms"],
            ],
            "color": PALETTE[0],
        },
        {
            "name": "Column layout",
            "values": [
                find("scan_method", max_size, layout="column", selectivity="med_10pct", access_method="scalar_scan")["mean_ms"],
                find("scan_method", max_size, layout="column", selectivity="med_10pct", access_method="scalar_projected_scan")["mean_ms"],
                find("scan_method", max_size, layout="column", selectivity="med_10pct", access_method="batch_scan", batch_size=128)["mean_ms"],
                find("scan_method", max_size, layout="column", selectivity="med_10pct", access_method="batch_scan", batch_size=1024)["mean_ms"],
            ],
            "color": PALETTE[1],
        },
    ]
    p2 = os.path.join(out_dir, "02_row_vs_column.svg")
    grouped_bar_svg(
        p2,
        f"Row vs Column Storage Layout ({max_size:,} rows, ~10% selectivity)",
        "Mean execution time (ms); cold buffer pool per run",
        c2_cats,
        c2_series,
        "Execution time (ms)",
    )
    created.append(os.path.basename(p2))

    # 3. Equality lookup comparison (log scale)
    c3_series = [
        {"name": "Full batch scan", "values": [find("index_vs_scan", n, query="eq_id", access_method="batch_scan")["mean_ms"] for n in sizes], "color": PALETTE[4]},
        {"name": "LSM Tree index", "values": [find("index_vs_scan", n, query="eq_id", access_method="index_lsm")["mean_ms"] for n in sizes], "color": PALETTE[1]},
        {"name": "B+ Tree index", "values": [find("index_vs_scan", n, query="eq_id", access_method="index_btree")["mean_ms"] for n in sizes], "color": PALETTE[2]},
    ]
    p3 = os.path.join(out_dir, "03_equality_lookup.svg")
    grouped_bar_svg(
        p3,
        "Equality Lookup: Full Scan vs B+ Tree vs LSM Tree",
        "Log scale (ms); row layout after normal checkpoint & restart (indexes resident in memory)",
        [f"{n:,} rows" for n in sizes],
        c3_series,
        "Execution time (ms, log scale)",
        log_scale=True,
    )
    created.append(os.path.basename(p3))

    # 4. Range lookup comparison (log scale)
    c4_series = [
        {"name": "Full batch scan", "values": [find("index_vs_scan", n, query="range_1pct_id", access_method="batch_scan")["mean_ms"] for n in sizes], "color": PALETTE[4]},
        {"name": "LSM Tree index", "values": [find("index_vs_scan", n, query="range_1pct_id", access_method="index_lsm")["mean_ms"] for n in sizes], "color": PALETTE[1]},
        {"name": "B+ Tree index", "values": [find("index_vs_scan", n, query="range_1pct_id", access_method="index_btree")["mean_ms"] for n in sizes], "color": PALETTE[2]},
    ]
    p4 = os.path.join(out_dir, "04_range_lookup.svg")
    grouped_bar_svg(
        p4,
        "1% Range Lookup: Full Scan vs B+ Tree vs LSM Tree",
        "Log scale (ms); highlights M2 LSM O(K*N) range scan vs B+ Tree leaf traversal",
        [f"{n:,} rows" for n in sizes],
        c4_series,
        "Execution time (ms, log scale)",
        log_scale=True,
    )
    created.append(os.path.basename(p4))

    # 5. Execution time vs dataset size (med_10pct)
    c5_series = [
        {"name": "Row batch (b=1024)", "values": [find("scan_method", n, layout="row", selectivity="med_10pct", access_method="batch_scan", batch_size=1024)["mean_ms"] for n in sizes], "color": PALETTE[0]},
        {"name": "Row scalar_projected", "values": [find("scan_method", n, layout="row", selectivity="med_10pct", access_method="scalar_projected_scan")["mean_ms"] for n in sizes], "color": PALETTE[3]},
        {"name": "Col scalar_projected", "values": [find("scan_method", n, layout="column", selectivity="med_10pct", access_method="scalar_projected_scan")["mean_ms"] for n in sizes], "color": PALETTE[1]},
        {"name": "Col batch (b=1024)", "values": [find("scan_method", n, layout="column", selectivity="med_10pct", access_method="batch_scan", batch_size=1024)["mean_ms"] for n in sizes], "color": PALETTE[2]},
    ]
    p5 = os.path.join(out_dir, "05_time_vs_dataset_size.svg")
    line_chart_svg(
        p5,
        "Execution Time vs Dataset Size (~10% selectivity)",
        "Mean time (ms) across 1,000, 10,000, and 50,000 rows",
        [f"{n:,}" for n in sizes],
        c5_series,
        "Dataset size (rows)",
        "Execution time (ms)",
    )
    created.append(os.path.basename(p5))

    # 6. Batch size vs execution time (50k, med_10pct)
    bsizes = sorted({r["batch_size"] for r in rows if r["experiment"] == "scan_method" and r["access_method"] == "batch_scan"})
    c6_series = [
        {"name": "Row layout (~10% sel)", "values": [find("scan_method", max_size, layout="row", selectivity="med_10pct", access_method="batch_scan", batch_size=b)["mean_ms"] for b in bsizes], "color": PALETTE[0]},
        {"name": "Column layout (~10% sel)", "values": [find("scan_method", max_size, layout="column", selectivity="med_10pct", access_method="batch_scan", batch_size=b)["mean_ms"] for b in bsizes], "color": PALETTE[2]},
        {"name": "Column layout (0.1% sel)", "values": [find("scan_method", max_size, layout="column", selectivity="high_0.1pct", access_method="batch_scan", batch_size=b)["mean_ms"] for b in bsizes], "color": PALETTE[1]},
    ]
    p6 = os.path.join(out_dir, "06_batch_size_vs_time.svg")
    line_chart_svg(
        p6,
        f"Batch Size vs Execution Time ({max_size:,} rows)",
        "Effect of columnar batch size on SELECT latency",
        [str(b) for b in bsizes],
        c6_series,
        "Batch size (records)",
        "Execution time (ms)",
    )
    created.append(os.path.basename(p6))

    # 7. Page I/O comparison (50k buffer-pool page reads)
    io_cats = ["Row scan", "Col full", "Col proj", "Col batch", "B+Tree eq", "B+Tree 1%"]
    io_vals = [
        find("scan_method", max_size, layout="row", selectivity="med_10pct", access_method="batch_scan", batch_size=1024)["mean_page_reads"],
        find("scan_method", max_size, layout="column", selectivity="med_10pct", access_method="scalar_scan")["mean_page_reads"],
        find("scan_method", max_size, layout="column", selectivity="med_10pct", access_method="scalar_projected_scan")["mean_page_reads"],
        find("scan_method", max_size, layout="column", selectivity="med_10pct", access_method="batch_scan", batch_size=1024)["mean_page_reads"],
        find("index_vs_scan", max_size, query="eq_id", access_method="index_btree")["mean_page_reads"],
        find("index_vs_scan", max_size, query="range_1pct_id", access_method="index_btree")["mean_page_reads"],
    ]
    p7 = os.path.join(out_dir, "07_page_io_comparison.svg")
    grouped_bar_svg(
        p7,
        f"MiniDB Buffer-Pool Page Reads ({max_size:,} rows, 4 KiB pages)",
        "Cold-cache physical page reads (excludes in-memory index node traversal)",
        io_cats,
        [{"name": "Physical page reads", "values": io_vals, "color": PALETTE[5]}],
        "Page reads (count)",
    )
    created.append(os.path.basename(p7))

    # 8. Checkpoint and restart scaling (B+ Tree & LSM Tree)
    def find_lc(size, idx_kind):
        for lc in lifecycle:
            if lc["dataset_size"] == size and lc["index_kind"] == idx_kind:
                return lc
        return None

    c8_series = [
        {"name": "B+ Tree checkpoint (ms)", "values": [find_lc(n, "btree")["checkpoint_ms"] for n in sizes], "color": PALETTE[0]},
        {"name": "B+ Tree restart (ms)", "values": [find_lc(n, "btree")["restart_ms"] for n in sizes], "color": PALETTE[2]},
        {"name": "LSM checkpoint (ms)", "values": [find_lc(n, "lsm")["checkpoint_ms"] for n in sizes], "color": PALETTE[1]},
        {"name": "LSM restart (ms)", "values": [find_lc(n, "lsm")["restart_ms"] for n in sizes], "color": PALETTE[3]},
    ]
    p8 = os.path.join(out_dir, "08_checkpoint_and_restart_scaling.svg")
    grouped_bar_svg(
        p8,
        "Index Checkpoint and Restart Scaling (Normal Database Lifecycle)",
        "Measured with btree-flat-v2 serialization (default Python recursion limit)",
        [f"{n:,} rows" for n in sizes],
        c8_series,
        "Duration (ms)",
    )
    created.append(os.path.basename(p8))

    return out_dir, created


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python bench/m31_svg_charts.py <path-to-m31_results.json>")
        sys.exit(2)
    out, files = generate_all_charts(sys.argv[1])
    print(f"Generated {len(files)} SVG charts in {out}:")
    for name in files:
        print(" ", name)
