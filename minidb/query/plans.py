"""Left-deep inner equijoins. Costs are relative work units."""

from dataclasses import dataclass, replace
from collections import defaultdict
from contextlib import closing
from math import log2
from ..errors import QueryValidationError as Invalid
from .batches import RecordBatch
from .validation import validate_limit, validate_batch_size


def access(db, s):
    n = db.table(s.table_name).count()
    scan = max(n, 1)
    candidates = []
    manager = db.index_managers[s.table_name]
    for i, p in enumerate(s.predicates):
        if p.column not in manager.indexes or p.operator not in ("=", "BETWEEN"):
            continue
        kind = manager.definitions[p.column]["kind"]
        hits = max(1, n * (0.01 if p.operator == "=" else 0.2))
        cost = (
            log2(n + 1) + hits * 2
            if kind == "btree"
            else 0.25 * n + hits * 2
            if p.operator == "="
            else n * hits
        )
        candidates.append((cost, (i, p.column, kind)))
    best, key = min(candidates, default=(float("inf"), None))
    use = key is not None and (
        s.execution_mode == "index" or (s.execution_mode == "auto" and best < scan)
    )
    detail = ", ".join(f"{k[2]}({k[1]})={c:.2f}" for c, k in candidates)
    label = f"{key[2]}({key[1]})" if use else "scan"
    return (
        key if use else None,
        f"{s.table_name} -> {label} [scan={scan}, {detail or 'no usable index'}]",
    )


def batches(rows, cols, size):
    vectors = {c: [] for c in cols}
    for row in rows:
        for c, v in zip(cols, row):
            vectors[c].append(v)
        if len(vectors[cols[0]]) == size:
            yield RecordBatch(cols, vectors)
            vectors = {c: [] for c in cols}
    if vectors[cols[0]]:
        yield RecordBatch(cols, vectors)


@dataclass(frozen=True)
class Joined:
    sources: tuple
    edges: tuple = ()
    projection: tuple = ()
    cap: object = None
    size: int = 1024

    @classmethod
    def start(cls, q):
        if q.spec.limit is not None or q.spec.columns is not None:
            raise Invalid("Project and limit after joining")
        return cls((q,), size=q.spec.batch_size)

    def schema(self):
        return {
            q.table_name + "." + c: (i, c, t)
            for i, q in enumerate(self.sources)
            for c, t in q._db.table(q.table_name).schema.columns
        }

    def resolve(self, col):
        matches = [k for k in self.schema() if k == col or k.split(".", 1)[1] == col]
        if len(matches) != 1:
            raise Invalid(f"Unknown or ambiguous column {col!r}")
        return matches[0]

    def join(self, target, left_on, right_on, algorithm="auto", build="auto"):
        if algorithm not in ("auto", "hash", "nested_loop") or build not in (
            "auto",
            "left",
            "right",
        ):
            raise Invalid("Invalid join option")
        right = self.sources[0]._db.query(target)
        if any(q.table_name == right.table_name for q in self.sources):
            raise Invalid("Self joins require aliases and are unsupported")
        l = self.resolve(left_on)
        obj = replace(self, sources=self.sources + (right,))
        r = obj.resolve(
            right_on
            if isinstance(right_on, str) and "." in right_on
            else f"{right.table_name}.{right_on}"
        )
        if (
            obj.schema()[r][0] != len(self.sources)
            or obj.schema()[r][2] != self.schema()[l][2]
        ):
            raise Invalid("Incompatible join keys")
        return replace(obj, edges=self.edges + ((l, r, algorithm, build),))

    def select(self, *cols):
        out = tuple(self.resolve(c) for c in cols)
        if not out or len(set(out)) != len(out):
            raise Invalid("Invalid projection")
        return replace(self, projection=out)

    def filter(self, col, op, val):
        i, name, _ = self.schema()[self.resolve(col)]
        src = list(self.sources)
        src[i] = src[i].filter(name, op, val)
        return replace(self, sources=tuple(src))

    def limit(self, n):
        return replace(self, cap=validate_limit(n))

    def batch_size(self, n):
        return replace(self, size=validate_batch_size(n))

    def plan(self):
        estimates = [
            max(
                1,
                int(q._db.table(q.table_name).count() * 0.3 ** len(q.spec.predicates)),
            )
            for q in self.sources
        ]
        n = estimates[0]
        for (l, r, alg, side), m in zip(self.edges, estimates[1:]):
            loop = n * m
            h = 8 + 2 * (n + m)
            if alg == "auto":
                alg = "hash" if h < loop else "nested_loop"
            if side == "auto":
                side = "left" if n <= m else "right"
            yield dict(
                left=l, right=r, algorithm=alg, build=side, loop_cost=loop, hash_cost=h
            )
            n = max(n, m)

    def explain(self):
        lines = [self.sources[0].explain()]
        for op, q in zip(self.plan(), self.sources[1:]):
            lines.extend(
                [
                    "  + " + q.explain(),
                    "  -> {algorithm} {left} = {right} (build={build}, nested={loop_cost}, hash={hash_cost})".format(
                        **op
                    ),
                ]
            )
        return "\n".join(lines)

    def iter_batches(self):
        ops = list(self.plan())
        object.__setattr__(self, "last_stats", ops)
        out = self.projection or tuple(self.schema())
        need = set(out) | {k for l, r, *_ in self.edges for k in (l, r)}
        cols = [
            tuple(k for k, (j, _, _) in self.schema().items() if j == i and k in need)
            for i in range(len(self.sources))
        ]
        for op in ops:
            op.update(comparisons=0, probes=0, build_rows=0, output=0)
        if self.cap == 0:
            return

        def source(i):
            q = (
                self.sources[i]
                .select(*(k.split(".", 1)[1] for k in cols[i]))
                .batch_size(self.size)
            )
            with closing(q.iter_batches()) as stream:
                for b in stream:
                    yield list(b.iter_rows())

        def stage(i):
            if i == 0:
                yield from source(0)
                return
            op = ops[i - 1]
            li = sum(cols[:i], ()).index(op["left"])
            ri = cols[i].index(op["right"])

            def pairs():
                if op["algorithm"] == "nested_loop":
                    for block in stage(i - 1):
                        for inner in source(i):
                            for a in block:
                                op["comparisons"] += len(inner)
                                for b in inner:
                                    if a[li] == b[ri]:
                                        yield a + b
                else:
                    left = op["build"] == "left"
                    table = defaultdict(list)
                    for block in stage(i - 1) if left else source(i):
                        for a in block:
                            table[a[li if left else ri]].append(a)
                            op["build_rows"] += 1
                    op["keys"] = len(table)
                    if not table:
                        return
                    for block in source(i) if left else stage(i - 1):
                        for b in block:
                            op["probes"] += 1
                            for a in table.get(b[ri if left else li], ()):
                                yield a + b if left else b + a

            buf = []
            for row in pairs():
                buf.append(row)
                op["output"] += 1
                if len(buf) == self.size:
                    yield buf
                    buf = []
            if buf:
                yield buf

        indices = [sum(cols, ()).index(k) for k in out]

        def project():
            remaining = self.cap
            with closing(stage(len(ops))) as stream:
                for block in stream:
                    for row in block:
                        yield tuple(row[j] for j in indices)
                        if remaining is not None:
                            remaining -= 1
                            if not remaining:
                                return

        yield from batches(project(), out, self.size)

    def __iter__(self):
        for b in self.iter_batches():
            yield from b.iter_dicts()

    def count(self):
        return sum(b.length() for b in self.iter_batches())

    def all(self):
        return list(self)

    def first(self):
        return next(iter(self.limit(0 if self.cap == 0 else 1)), None)
