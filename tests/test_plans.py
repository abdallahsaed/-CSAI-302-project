import unittest, random, tempfile
from collections import Counter
from minidb import Database, QueryValidationError
from bench import tpch


class Plans(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Database(tmp.name)
        self.addCleanup(self.db.close)

    def test_tpch(self):
        rows = tpch.load(self.db)
        for i in (1, 6):
            self.assertEqual(
                tpch.execute(tpch.query(self.db, i), i), tpch.reference(rows, i)
            )

    def test_random(self):
        rng = random.Random(302)
        for j, (la, lb) in enumerate(
            [("row", "row"), ("row", "column"), ("column", "row"), ("column", "column")]
        ):
            a, b = "a" + str(j), "b" + str(j)
            x, y = [[(rng.randrange(7), i) for i in range(n)] for n in (39, 61)]
            for t, L, rows in [(a, la, x), (b, lb, y)]:
                self.db.create_table(
                    t, [("k", "INT"), ("id", "INT")], layout=L
                ).insert_many(rows)
            expected = Counter((i, h) for k, i in x for z, h in y if k == z and h >= 6)
            for alg in ("nested_loop", "hash", "auto"):
                for side in ("left", "right"):
                    for size in (1, 17, 1024):
                        q = (
                            self.db.query(a)
                            .join(b, "k", "k", alg, side)
                            .filter(b + ".id", ">=", 6)
                            .select(a + ".id", b + ".id")
                            .batch_size(size)
                        )
                        self.assertEqual(
                            Counter(tuple(r.values()) for r in q), expected
                        )
                        self.assertEqual(q.limit(3).count(), 3)
                        self.assertIsNone(q.limit(0).first())
            with self.assertRaises(QueryValidationError):
                q.select("id")
            with self.assertRaises(QueryValidationError):
                q.join("missing", "k", "k")

    def test_chain(self):
        for t in "abcd":
            self.db.create_table(t, [("k", "TEXT")]).insert_many(
                [("a",), ("a",), ("b",)]
            )
        q = self.db.query("a")
        for l, r in zip("abc", "bcd"):
            q = q.join(r, l + ".k", "k", "nested_loop" if l == "b" else "hash")
        self.assertEqual(q.count(), 17)
        self.assertEqual(q.filter("c.k", "=", "x").count(), 0)
        self.assertEqual(q.filter("a.k", "=", "b").select("d.k").first(), {"d.k": "b"})

    def test_optimizer(self):
        self.db.create_table("p", [("k", "INT")]).insert_many((i,) for i in range(250))
        self.db.create_index("p", "k", "btree")
        q = self.db.query("p").filter("k", "=", 12)
        self.assertIn("-> btree", q.explain())
        self.assertEqual(q.all(), [{"k": 12}])
        self.assertEqual(q.last_stats.index_type, "btree")
        self.db.create_table("z", [("k", "INT")]).insert_many((i,) for i in range(250))
        self.assertIn("-> hash", self.db.query("p").join("z", "k", "k").explain())

    def test_empty_and_invalid(self):
        for name in ["a", "b"]:
            self.db.create_table(name, [("id", "INT")])
        for alg in ["hash", "nested_loop"]:
            q = self.db.query("a").join("b", "id", "id", alg)
            self.assertEqual(q.all(), [])
            self.assertEqual(q.count(), 0)
        self.db.create_table("t", [("id", "TEXT")])
        for tab, alg in [("t", "auto"), ("b", "unknown")]:
            with self.assertRaises(QueryValidationError):
                self.db.query("a").join(tab, "id", "id", alg)

    def test_duplicate_and_first(self):
        for name, ids in [("a", [1, 1, 2]), ("b", [1, 1, 1, 3])]:
            self.db.create_table(name, [("k", "INT")]).insert_many((i,) for i in ids)
            self.db.create_index(name, "k", "btree")
        for alg in ["hash", "nested_loop", "auto"]:
            q = (
                self.db.query("a")
                .filter("k", "=", 1)
                .join("b", "k", "k", alg)
                .batch_size(2)
            )
            self.assertEqual(q.first(), {"a.k": 1, "b.k": 1})
            self.assertEqual(q.count(), 6)
            self.assertEqual(q.limit(3).count(), 3)
            self.assertEqual(q.count(), 6)
