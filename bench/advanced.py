"""Reproduce measured evidence from the project root. All databases are temporary."""

import csv, json, math, os, platform, random, statistics, sys, tempfile, time
from collections import defaultdict, Counter
from pathlib import Path
from minidb import Database
from minidb.transactions import Store
from minidb.cluster import Cluster
from tests.test_transactions import crash, cycle, increment
from bench import tpch
from bench.recompute import correct

OUT = Path("results/advanced")
samples = []
plans = {}


def measure(name, fn, check, units=1, plan="", metric=None):
    for i in range(6):
        start = time.perf_counter()
        value = fn()
        ms = (time.perf_counter() - start) * 1000 if metric is None else metric(value)
        if not check(value):
            raise AssertionError((name, i, str(value)[:200]))
        if i:
            samples.append(
                dict(case=name, run=i, ms=ms, operations=units, correct=True)
            )
    if plan:
        plans[name] = plan
    print(name, round(statistics.mean(r["ms"] for r in samples[-5:]), 4), flush=True)


def analytics(root):
    with Database(root / "tpch") as db:
        rows = tpch.load(db)
        for n in [1, 6]:
            q = tpch.query(db, n)
            answer = tpch.reference(rows, n)
            measure(
                "M3 Q" + str(n),
                lambda: tpch.execute(q, n),
                lambda v: v == answer,
                plan=q.explain() + "\n" + str(answer),
            )
    for n, dist, size in [
        (2, "uniform", 128),
        (100, "uniform", 128),
        (500, "uniform", 128),
        (1000, "uniform", 128),
        (100, "skew", 128),
        (100, "sparse", 128),
        (100, "uniform", 16),
        (100, "uniform", 1024),
    ]:
        tag = f"{n}-{dist}-{size}"
        with Database(root / tag) as db:
            rng = random.Random(302)
            left = [(i,) for i in range(n)]
            right = [
                (
                    i,
                    0
                    if dist == "skew" and i % 2
                    else rng.randrange(n * (10 if dist == "sparse" else 1)),
                )
                for i in range(10 * n)
            ]
            db.create_table("customers", [("id", "INT")]).insert_many(left)
            db.create_table(
                "orders", [("id", "INT"), ("cid", "INT")], layout="column"
            ).insert_many(right)
            db.create_index("orders", "id", "btree")
            expected = Counter((k, i) for i, k in right if k < n)
            for alg in ("nested_loop", "hash", "auto"):
                q = (
                    db.query("customers")
                    .join("orders", "id", "cid", alg)
                    .select("customers.id", "orders.id")
                    .batch_size(size)
                )
                measure(
                    "M3 " + tag + " " + alg,
                    q.all,
                    lambda v: Counter(tuple(r.values()) for r in v) == expected,
                    plan=q.explain(),
                )
                plans[tag + alg + " counters"] = q.last_stats
            if n == 1000:
                for mode in ["scan", "index", "auto"]:
                    q = db.query("orders").filter("id", "=", 5).execution_mode(mode)
                    measure(
                        "M3 id " + mode,
                        q.all,
                        lambda v: v == [dict(id=5, cid=right[5][1])],
                        plan=q.explain(),
                    )


def local(root):
    for workers in (1, 4):
        with Store(root / f"tx{workers}") as s:
            target = [0]

            def run():
                target[0] += workers * 8
                increment(s, workers, 8)
                return s.read("counter")

            measure(
                f"M4 updates {workers} clients",
                run,
                lambda v: v == target[0],
                workers * 8,
            )
    with Store(root / "locks") as s:
        measure(
            "M4 deadlock resolution",
            lambda: cycle(s),
            lambda v: v == ["deadlock", "ok"] and s.read("a") == s.read("b"),
        )
    for point in ("before", "after"):

        def restart():
            with tempfile.TemporaryDirectory() as d:
                with Store(d) as db:
                    with db.begin() as t:
                        for i in range(100):
                            t.put(str(i), i)
                    db.checkpoint()
                crash(d, point)
                with Store(d) as s:
                    return (
                        s.recovery_ms,
                        s.read("stock"),
                        s.read("order"),
                        s.read("99"),
                        s.losers,
                    )

        measure(
            "M4 restart " + point,
            restart,
            lambda v: (
                v[1:] == ((None, None, 99, 1) if point == "before" else (4, 1, 99, 0))
            ),
            metric=lambda v: v[0],
        )


def distributed(root):
    for nodes, shards in [(1, 1), (3, 1), (3, 2), (3, 3)]:
        label = f"M5 {nodes}n{shards}s "
        with Cluster(root / label.strip(), nodes, shards) as c:
            i = [0]

            def write():
                i[0] += 1
                c.atomic({"order": i[0]})
                return i[0]

            measure(label + "write", write, lambda v: c.get("order") == v)
            measure(label + "read", lambda: c.get("order"), lambda v: v == i[0])
            if shards > 1:
                other = next(
                    str(j) for j in range(100) if c.shard(str(j)) != c.shard("order")
                )

                def transfer():
                    i[0] += 1
                    c.atomic({"order": i[0], other: -i[0]})
                    return i[0]

                measure(
                    label + "2PC",
                    transfer,
                    lambda v: (c.get("order"), c.get(other)) == (v, -v),
                )
            if nodes == 3 and shards == 2:
                rng = random.Random(302)
                data = {
                    str(j): [rng.randint(-20, 20) for _ in range(3)] for j in range(128)
                }
                for j in range(0, 128, 16):
                    c.atomic({"vec/" + k: v for k, v in list(data.items())[j : j + 16]})
                target = [2, 3, 4]
                ref = sorted(
                    (math.sqrt(sum((a - b) ** 2 for a, b in zip(v, target))), k)
                    for k, v in data.items()
                )[:10]
                measure(
                    label + "top10 of 128",
                    lambda: c.nearest(target, 10),
                    lambda v: v == ref,
                )
                g = c.shard("order")

                def fail():
                    old = c.leader(g)
                    c.stop(old)
                    start = time.perf_counter()
                    value = c.get("order")
                    ms = (time.perf_counter() - start) * 1000
                    c.start(old)
                    c.recover()
                    return (
                        ms,
                        value,
                        all(c.call(j, g, "get", "v:order") == value for j in c.live),
                    )

                measure(
                    label + "failover",
                    fail,
                    lambda v: v[1:] == (i[0], True),
                    metric=lambda v: v[0],
                )


def save():
    grouped = defaultdict(list)
    for r in samples:
        grouped[r["case"]].append(r)
    summary = []
    for case, rows in grouped.items():
        vals = [v["ms"] for v in rows]
        summary.append(
            dict(
                case=case,
                mean_ms=statistics.mean(vals),
                sd_ms=statistics.stdev(vals),
                median_ms=statistics.median(vals),
                p95_ms=max(vals),
                ops_s=sum(v["operations"] for v in rows) * 1000 / sum(vals),
            )
        )
    for name, rows in [("runs", samples), ("summary", summary)]:
        with open(OUT / (name + ".csv"), "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    (OUT / "plans.json").write_text(json.dumps(plans, indent=2))
    (OUT / "environment.json").write_text(
        json.dumps(
            dict(
                os=platform.platform(),
                cpu=platform.processor() or platform.machine(),
                logical_cpus=os.cpu_count(),
                cpu_info=next(
                    (
                        r
                        for r in Path("/proc/cpuinfo").read_text().splitlines()
                        if "model name" in r
                    ),
                    "unknown",
                )
                if Path("/proc/cpuinfo").exists()
                else platform.processor(),
                memory=Path("/proc/meminfo").read_text().splitlines()[0]
                if Path("/proc/meminfo").exists()
                else "not detected",
                python=sys.version,
                seed=302,
                warmup=1,
                trials=5,
            ),
            indent=2,
        )
    )
    for group in ["M3", "M4", "M5"]:
        rows = [r for r in summary if r["case"].startswith(group)]
        svg = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="920" height="{110 + len(rows) * 29}"><rect width="100%" height="100%" fill="white"/><g font-family="sans-serif" fill="#123344"><text x="18" y="32" font-size="20">{group}   |   Mean wall time (ms), five trials</text><text x="18" y="57">Width = log10(1 + time in microseconds). Labels show milliseconds.</text>'
        ]
        for i, r in enumerate(rows):
            y = 85 + i * 29
            w = math.log10(1 + 1000 * r["mean_ms"]) * 75
            svg.append(
                f'<text x="18" y="{y}">{r["case"]}</text><rect x="340" y="{y - 13}" width="{w}" height="15" fill="#087a77"/><text x="{347 + w}" y="{y}">{r["mean_ms"]:.4f}</text>'
            )
        (OUT / (group + ".svg")).write_text(
            "".join(svg) + "</g></svg>", encoding="utf8"
        )


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    correct()
    with tempfile.TemporaryDirectory() as d:
        for suite in (analytics, local, distributed):
            suite(Path(d))
    save()
