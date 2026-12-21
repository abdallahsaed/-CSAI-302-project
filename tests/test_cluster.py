import unittest, tempfile
from minidb.cluster import Cluster, Unavailable


class Distributed(unittest.TestCase):
    def test_restart(self):
        with tempfile.TemporaryDirectory() as d:
            with Cluster(d) as c:
                a = "stock"
                b = next(str(i) for i in range(100) if c.shard(str(i)) != c.shard(a))
                c.atomic({a: 5, b: 0})
                with self.assertRaises(Unavailable):
                    c.atomic({a: 4, b: 1}, fail="prepared")
            with Cluster(d) as c:
                self.assertEqual((c.get(a), c.get(b)), (5, 0))
                with self.assertRaises(Unavailable):
                    c.atomic({a: 4, b: 1}, fail="decided")
            with Cluster(d) as c:
                self.assertEqual((c.get(a), c.get(b)), (4, 1))
                g = c.shard(a)
                i = c.leader(g)
                c.stop(i)
                self.assertEqual(c.get(a), 4)
                c.atomic({a: 3, b: 2})
                c.start(i)
                c.recover()
                for node in c.live:
                    self.assertEqual(c.call(node, g, "get", "v:" + a), 3)
                c.stop(0)
                c.stop(1)
                with self.assertRaises(Unavailable):
                    c.atomic({a: 10})

    def test_knn(self):
        with tempfile.TemporaryDirectory() as d:
            with Cluster(d) as c:
                for i in range(6):
                    c.put_vector(str(i), [i, 0, 0])
                with self.assertRaises(ValueError):
                    c.put_vector("bad", [1])
            with Cluster(d) as c:
                self.assertEqual(
                    c.nearest([2, 0, 0], 3), [(0, "2"), (1, "1"), (1, "3")]
                )

    def test_partial_and_conditional(self):
        with tempfile.TemporaryDirectory() as d:
            with Cluster(d) as c:
                a = "stock"
                b = next(str(i) for i in range(100) if c.shard(str(i)) != c.shard(a))
                self.assertTrue(c.compare_and_write({a: None}, {a: 2, b: 0}))
                self.assertFalse(c.compare_and_write({a: 1}, {a: 0, b: 2}))
                with self.assertRaises(Unavailable):
                    c.atomic({a: 1, b: 1}, fail="partial")
                self.assertEqual([c.get(a), c.get(b)], [1, 1])

    def test_raft_vote_and_prefix(self):
        with tempfile.TemporaryDirectory() as d:
            with Cluster(d) as c:
                s = c.call(0, 0, "status")
                self.assertFalse(c.call(0, 0, "vote", s["term"] - 1, 1, (99, 99)))
                self.assertFalse(c.call(0, 0, "vote", s["term"], 1, (99, 99)))
                self.assertFalse(
                    c.call(0, 0, "append", s["term"], 0, len(s["log"]), -1, [], 0)
                )
                self.assertFalse(c.call(0, 0, "vote", s["term"] + 1, 1, (0, 0)))
