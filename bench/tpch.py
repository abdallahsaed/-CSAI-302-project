"""TPC-H Q1/Q6 using integer money and percentage points, no external engine."""

import gzip
from pathlib import Path
from decimal import Decimal as D
from collections import defaultdict


def load(db):
    table = db.create_table(
        "lineitem",
        [(k, "INT") for k in ("qty", "price", "discount", "tax")]
        + [(k, "TEXT") for k in ("flag", "status", "ship")],
        layout="column",
    )
    with gzip.open(
        Path(__file__).resolve().parents[1] / "fixtures/lineitem.tbl.gz", "rt"
    ) as f:
        rows = [line.split("|") for line in f]
    table.insert_many(
        (int(D(r[4])), *(int(100 * D(v)) for v in r[5:8]), *r[8:11]) for r in rows
    )
    return rows


def query(db, num):
    q = db.query("lineitem")
    if num == 1:
        return q.filter("ship", "<=", "1998-09-02")
    if num != 6:
        raise ValueError(num)
    return (
        q.filter("ship", ">=", "1994-01-01")
        .filter("ship", "<", "1995-01-01")
        .filter("discount", "BETWEEN", (5, 7))
        .filter("qty", "<", 24)
        .select("price", "discount")
    )


def execute(q, num):
    if num == 6:
        return D(sum(r["price"] * r["discount"] for r in q)) / 10000
    groups = defaultdict(lambda: [0] * 6)
    for b in q.iter_batches():
        for qty, p, d, t, f, s, _ in b.iter_rows():
            g = groups[f, s]
            g[0] += qty
            g[1] += p
            g[2] += p * (100 - d)
            g[3] += p * (100 - d) * (100 + t)
            g[4] += d
            g[5] += 1
    return [
        (
            f,
            s,
            a,
            D(p) / 100,
            D(net) / 10000,
            D(gross) / 1000000,
            D(a) / n,
            D(p) / 100 / n,
            D(d) / 100 / n,
            n,
        )
        for (f, s), (a, p, net, gross, d, n) in sorted(groups.items())
    ]


def reference(rows, num):
    if num == 6:
        return sum(
            D(r[5]) * D(r[6])
            for r in rows
            if r[10][:4] == "1994" and D(".05") <= D(r[6]) <= D(".07") and D(r[4]) < 24
        )
    out = []
    for f, s in sorted(set(tuple(r[8:10]) for r in rows)):
        items = [
            list(map(D, r[4:8]))
            for r in rows
            if r[8:10] == [f, s] and r[10] <= "1998-09-02"
        ]
        n = len(items)
        a, p, d, t = map(sum, zip(*items))
        out.append(
            (
                f,
                s,
                a,
                p,
                sum(y * (1 - z) for x, y, z, w in items),
                sum(y * (1 - z) * (1 + w) for x, y, z, w in items),
                a / n,
                p / n,
                d / n,
                n,
            )
        )
    return out
