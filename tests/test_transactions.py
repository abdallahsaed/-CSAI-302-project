import unittest, tempfile, threading, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from minidb.transactions import Store, Conflict, Deadlock


def crash(path, point):
    code = """import os,sys
from minidb.transactions import Store
s=Store(sys.argv[1])
t=s.begin()
t.put('stock',4)
t.put('order',1)
if sys.argv[2]=='before':os._exit(71)
t.commit(lambda:os._exit(72))
"""
    rc = subprocess.run([sys.executable, "-c", code, path, point]).returncode
    if rc != (71 if point == "before" else 72):
        raise AssertionError(rc)


def increment(s, workers, n):
    def run(_):
        retries = 0
        for i in range(n):
            while True:
                try:
                    with s.begin() as t:
                        t.put("counter", (t.get("counter") or 0) + 1)
                    break
                except Conflict:
                    retries += 1
        return retries

    with ThreadPoolExecutor(workers) as ex:
        return sum(ex.map(run, range(workers)))


def cycle(s):
    barrier = threading.Barrier(2)

    def worker(pair):
        try:
            with s.begin() as t:
                t.put(pair[0], pair)
                barrier.wait(3)
                t.put(pair[1], pair)
            return "ok"
        except Deadlock:
            return "deadlock"

    with ThreadPoolExecutor(2) as ex:
        return sorted(ex.map(worker, ["ab", "ba"]))


class TxTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = tmp.name

    def test_levels(self):
        with Store(self.path) as s:
            a, b = s.begin(), s.begin("read_committed")
            with s.begin() as t:
                t.put("a", 1)
                self.assertIsNone(b.get("a"))
            self.assertIsNone(a.get("a"))
            self.assertEqual(b.get("a"), 1)
            with self.assertRaises(Conflict):
                a.put("a", 2)
            b.abort()
            with self.assertRaises(ValueError):
                with s.begin() as t:
                    t.put("a", 99)
                    t.put("a", 98)
                    raise ValueError()
            self.assertEqual(s.read("a"), 1)

    def test_parallel(self):
        with Store(self.path) as s:
            increment(s, 4, 10)
            self.assertEqual(s.read("counter"), 40)

    def test_cycle(self):
        with Store(self.path) as s:
            self.assertEqual(cycle(s), ["deadlock", "ok"])
            self.assertEqual(s.read("a"), s.read("b"))

    def test_crashes(self):
        for point, expected in [("before", (None, None)), ("after", (4, 1))]:
            crash(self.path, point)
            for _ in range(2):
                with Store(self.path) as s:
                    self.assertEqual((s.read("stock"), s.read("order")), expected)

    def test_relational_snapshot(self):
        from minidb.relations import put, snapshot
        from minidb.retail import Product

        with Store(self.path) as s:
            with s.begin() as t:
                put(t, Product, (1, "A", "B", 12.0))
            with s.begin() as old:
                with s.begin() as t:
                    put(t, Product, (1, "C", "B", 13.0))
                with snapshot(old, Product) as db:
                    self.assertEqual(db.query(Product).first().name, "A")

    def test_torn_tail(self):
        from pathlib import Path

        with Store(self.path) as s:
            with s.begin() as t:
                t.put("x", 42)
        with open(Path(self.path) / "versions.wal", "ab") as f:
            f.write(b"123 {")
        for _ in range(2):
            with Store(self.path) as s:
                self.assertEqual(s.read("x"), 42)

    def test_interrupted_undo(self):
        with Store(self.path) as s:
            t = s.begin()
            t.put("x", 6)
            prev = t.last
            t.put("x", 7)
            s.log.append(t.id, "clr", key="x", value=6, undo_next=prev)
        with Store(self.path) as s:
            self.assertEqual(s.losers, 1)
            self.assertIsNone(s.read("x"))
            self.assertEqual(sum(r["kind"] == "clr" for r in s.log.records), 2)

    def test_timeout(self):
        with Store(self.path) as s:
            with s.begin() as a:
                a.put("stock", 2)
                b = s.begin()
                with self.assertRaises(Conflict):
                    b.put("stock", 1, timeout=0)
                self.assertFalse(b.active)

    def test_checkpoint_and_tail(self):
        with Store(self.path) as s:
            with self.assertRaises(RuntimeError):
                Store(self.path)
            with s.begin() as t:
                t.put("a", 1)
                with self.assertRaises(Conflict):
                    s.checkpoint()
            s.checkpoint()
            with s.begin() as t:
                t.put("a", 2)
        with Store(self.path) as s:
            self.assertGreater(s.base, 0)
            self.assertEqual(s.read("a"), 2)
            s.checkpoint()
        with Store(self.path) as s:
            self.assertEqual(s.read("a"), 2)
