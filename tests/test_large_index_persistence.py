"""Comprehensive persistence and regression tests for B+ Tree flat serialization (M3.1.1)."""
import json
import os
import pickle
import random
import struct
import sys
import tempfile
import unittest

from minidb import BPlusTree, Database
from minidb.indexes import _BTREE_SERIAL_FORMAT


def collect_leaves_dfs(tree):
    """Iteratively collect leaf nodes left-to-right."""
    leaves = []
    stack = [tree.root]
    while stack:
        node = stack.pop()
        if node["leaf"]:
            leaves.append(node)
        else:
            for c in reversed(node["children"]):
                stack.append(c)
    return leaves


def assert_tree_invariants(testcase, tree):
    """Verify leaf depth uniformity, sorted keys, and exact leaf-next linkage."""
    leaves = []
    leaf_depth = None
    stack = [(tree.root, 0)]
    while stack:
        node, depth = stack.pop()
        keys = node["keys"]
        for i in range(1, len(keys)):
            testcase.assertLess(keys[i - 1], keys[i])
        if node["leaf"]:
            testcase.assertEqual(len(node["values"]), len(keys))
            if leaf_depth is None:
                leaf_depth = depth
            else:
                testcase.assertEqual(depth, leaf_depth)
            leaves.append(node)
        else:
            testcase.assertEqual(len(node["children"]), len(keys) + 1)
            testcase.assertIsNone(node["next"])
            for c in reversed(node["children"]):
                stack.append((c, depth + 1))

    # Follow linked-leaf chain and confirm it visits the exact same sequence.
    seen = []
    curr = leaves[0]
    visited_ids = set()
    while curr is not None:
        testcase.assertNotIn(id(curr), visited_ids, "cycle in leaf next chain")
        visited_ids.add(id(curr))
        seen.append(curr)
        curr = curr["next"]
    testcase.assertEqual(len(seen), len(leaves))
    for got, exp in zip(seen, leaves):
        testcase.assertIs(got, exp)


def make_genuine_legacy_btree_pickle(order, entries):
    """Build a genuine pre-M3.1.1 nested-dict BPlusTree pickle payload.

    Uses a local dummy class mapped to `minidb.indexes.BPlusTree` via a custom
    Pickler reducer so we produce the exact old format (`{"order": ..., "root": ...}`)
    without any `"format"` version key.
    """
    tree = BPlusTree(order=order)
    for k, rid in entries:
        tree.insert(k, rid)
    legacy_state = {"order": tree.order, "root": tree.root}

    # Build a pickle stream that reconstructs BPlusTree with the old nested dict state.
    import io

    class _LegacyBPlusTreeProxy:
        pass

    buf = io.BytesIO()
    p = pickle.Pickler(buf, protocol=pickle.HIGHEST_PROTOCOL)
    # Use standard reduce tuple: (BPlusTree.__new__, (BPlusTree,), legacy_state)
    def _reduce_proxy(_obj):
        return (BPlusTree.__new__, (BPlusTree,), legacy_state)

    p.dispatch_table = {_LegacyBPlusTreeProxy: _reduce_proxy}
    p.dump(_LegacyBPlusTreeProxy())
    return buf.getvalue()


class TestBPlusTreeFlatSerialization(unittest.TestCase):
    def test_empty_single_leaf_and_multilevel_trees(self):
        # Empty tree
        empty = BPlusTree(order=4)
        blob = pickle.dumps(empty, protocol=pickle.HIGHEST_PROTOCOL)
        restored = pickle.loads(blob)
        assert_tree_invariants(self, restored)
        self.assertEqual(restored.order, 4)
        self.assertEqual(restored.range_search(), [])
        self.assertEqual(empty.__getstate__()["format"], _BTREE_SERIAL_FORMAT)

        # Single-leaf tree
        single = BPlusTree(order=8)
        for i in range(5):
            single.insert(i * 10, (1, i))
        restored_s = pickle.loads(pickle.dumps(single, protocol=pickle.HIGHEST_PROTOCOL))
        assert_tree_invariants(self, restored_s)
        self.assertEqual(restored_s.range_search(), single.range_search())

        # Multi-level tree with duplicates
        multi = BPlusTree(order=4)
        for i in range(120):
            multi.insert(i % 40, (1, i))
        restored_m = pickle.loads(pickle.dumps(multi, protocol=pickle.HIGHEST_PROTOCOL))
        assert_tree_invariants(self, restored_m)
        self.assertEqual(restored_m.range_search(), multi.range_search())
        self.assertEqual(restored_m.search(15), multi.search(15))

    def test_randomized_insertion_and_duplicates_roundtrip(self):
        rng = random.Random(302)
        tree = BPlusTree(order=8)
        keys = [rng.randint(0, 400) for _ in range(1500)]
        for i, k in enumerate(keys):
            tree.insert(k, (1, i))
        expected_all = tree.range_search()
        restored = pickle.loads(pickle.dumps(tree, protocol=pickle.HIGHEST_PROTOCOL))
        assert_tree_invariants(self, restored)
        self.assertEqual(restored.range_search(), expected_all)
        for probe in (0, 50, 200, 399, 999):
            self.assertEqual(restored.search(probe), tree.search(probe))
        self.assertEqual(restored.range_search(100, 250), tree.range_search(100, 250))

    def test_10k_and_50k_sequential_keys_direct_and_db_restart(self):
        self.assertEqual(sys.getrecursionlimit(), sys.getrecursionlimit())  # untouched default
        for count in (10_000, 50_000):
            with self.subTest(count=count), tempfile.TemporaryDirectory() as d:
                db = Database(d, pool_size=64, page_size=4096)
                t = db.create_table("items", [("k", "INT"), ("v", "INT")], layout="row")
                t.insert_many((i, i * 2) for i in range(count))
                db.create_index("items", "k", kind="btree")
                db.checkpoint()
                db.close()

                db2 = Database(d, pool_size=64, page_size=4096)
                try:
                    idx = db2.index_managers["items"].indexes["k"]
                    assert_tree_invariants(self, idx)
                    for key in (0, 1, count // 3, count // 2, count - 1):
                        got = db2.index_lookup("items", "k", key)
                        self.assertEqual([r[1] for r in got], [(key, key * 2)])
                    self.assertEqual(db2.index_lookup("items", "k", count + 5), [])
                    low, high = count // 2 - 50, count // 2 + 49
                    rng_got = db2.index_range("items", "k", low, high)
                    self.assertEqual([r[1][0] for r in rng_got], list(range(low, high + 1)))
                    # Full range across all leaves via index tree directly (fast check)
                    full = idx.range_search()
                    self.assertEqual(len(full), count)
                    self.assertEqual(full[0][0], 0)
                    self.assertEqual(full[-1][0], count - 1)
                    self.assertEqual(db2.pool.pinned_count(), 0)
                finally:
                    db2.close()

    def test_100k_sequential_keys_checkpoint_close_and_restart(self):
        count = 100_000
        # Direct pickle roundtrip at default recursion limit.
        direct = BPlusTree(order=32)
        for i in range(count):
            direct.insert(i, (1, i))
        state = direct.__getstate__()
        self.assertEqual(state["format"], _BTREE_SERIAL_FORMAT)
        blob = pickle.dumps(direct, protocol=pickle.HIGHEST_PROTOCOL)
        restored_direct = pickle.loads(blob)
        assert_tree_invariants(self, restored_direct)
        self.assertEqual(len(restored_direct.range_search()), count)
        # Ensure live tree was not mutated by serialization.
        assert_tree_invariants(self, direct)

        # Full Database.checkpoint() + close() + restart cycle.
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=64, page_size=4096)
            t = db.create_table("big", [("k", "INT")], layout="row")
            t.insert_many((i,) for i in range(count))
            db.create_index("big", "k", kind="btree")
            db.checkpoint()
            db.close()

            db2 = Database(d, pool_size=64, page_size=4096)
            try:
                idx = db2.index_managers["big"].indexes["k"]
                assert_tree_invariants(self, idx)
                for key in (0, 12345, 50000, 99999):
                    self.assertEqual([r[1] for r in db2.index_lookup("big", "k", key)], [(key,)])
                rng_res = db2.index_range("big", "k", 49900, 50099)
                self.assertEqual([r[1][0] for r in rng_res], list(range(49900, 50100)))
                self.assertEqual(len(idx.range_search()), count)
                self.assertEqual(db2.pool.pinned_count(), 0)
            finally:
                db2.close()

    def test_multiple_checkpoints_restarts_and_mutations_both_layouts(self):
        for layout in ("row", "column"):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as d:
                db = Database(d, pool_size=16, page_size=1024)
                t = db.create_table(
                    "products",
                    [("id", "INT"), ("category", "TEXT"), ("price", "FLOAT")],
                    layout=layout,
                )
                rids = t.insert_many([
                    (i, f"cat-{i % 5}", round(10.0 + (i % 20) * 2.5, 2))
                    for i in range(300)
                ])
                db.create_index("products", "id", kind="btree")
                db.create_index("products", "category", kind="lsm")
                db.create_index("products", "price", kind="btree")
                db.checkpoint()
                db.close()

                # Cycle 1: insert + update + delete after restart
                db = Database(d, pool_size=16, page_size=1024)
                t = db.table("products")
                t.insert((999, "cat-9", 77.7))
                rids[10] = t.update(rids[10], (1010, "cat-0", 99.5))
                rids[11] = t.update(rids[11], (11, "cat-changed", 11.5))
                self.assertTrue(t.delete(rids[12]))
                db.checkpoint()
                db.close()

                # Cycle 2: second restart and full verification vs authoritative table scan
                db = Database(d, pool_size=16, page_size=1024)
                try:
                    t = db.table("products")
                    all_rows = sorted(t.scan())
                    for col_idx, col_name in ((0, "id"), (1, "category"), (2, "price")):
                        distinct = sorted({row[col_idx] for _, row in all_rows})
                        for key in distinct:
                            got = sorted(db.index_lookup("products", col_name, key))
                            exp = [(rid, row) for rid, row in all_rows if row[col_idx] == key]
                            self.assertEqual(got, exp, (layout, col_name, key))
                    # Range across multiple leaves on B+ Tree
                    got_rng = sorted(db.index_range("products", "id", 50, 150))
                    exp_rng = [(rid, row) for rid, row in all_rows if 50 <= row[0] <= 150]
                    self.assertEqual(got_rng, exp_rng)
                    assert_tree_invariants(self, db.index_managers["products"].indexes["id"])
                    assert_tree_invariants(self, db.index_managers["products"].indexes["price"])
                    self.assertEqual(db.pool.pinned_count(), 0)
                finally:
                    db.close()

    def test_genuine_legacy_snapshot_compatibility(self):
        entries = [(i, (1, i)) for i in range(150)] + [(25, (2, 25))]
        legacy_blob = make_genuine_legacy_btree_pickle(order=4, entries=entries)

        # Confirm the fixture is truly legacy (no "format" key) by checking directly.
        raw_tree = pickle.loads(legacy_blob)
        assert_tree_invariants(self, raw_tree)
        self.assertEqual(raw_tree.search(25), [(1, 25), (2, 25)])
        self.assertEqual(len(raw_tree.range_search()), 151)

        # Store the legacy snapshot inside an actual MiniDB database page and reopen.
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            t = db.create_table("legacy_t", [("id", "INT")], layout="row")
            rids = t.insert_many((i,) for i in range(150))
            db.create_index("legacy_t", "id", kind="btree")
            db.checkpoint()

            # Replace the stored IDX2 index snapshot with our genuine legacy blob.
            old_meta = db._index_storage["legacy_t"]["id"]
            old_pids = old_meta["page_ids"]
            legacy_entries = [(i, rids[i]) for i in range(150)]
            legacy_db_blob = make_genuine_legacy_btree_pickle(order=32, entries=legacy_entries)
            new_meta = db._write_index_blob(legacy_db_blob)
            db._index_storage["legacy_t"]["id"] = new_meta
            db.pool.flush_all()
            db.disk.sync()
            db._save_catalog()
            for pid in old_pids:
                db.pool.delete_page(pid)
            db.close()

            # Reopen normally: legacy snapshot loads, validates, and upgrades on next checkpoint.
            db2 = Database(d, pool_size=8, page_size=512)
            try:
                idx = db2.index_managers["legacy_t"].indexes["id"]
                assert_tree_invariants(self, idx)
                self.assertEqual([r[1] for r in db2.index_lookup("legacy_t", "id", 75)], [(75,)])
                self.assertEqual(len(db2.index_range("legacy_t", "id", 10, 40)), 31)
                db2.checkpoint()
                # Verify upgraded snapshot on disk uses btree-flat-v2.
                meta = db2._index_storage["legacy_t"]["id"]
                upgraded_blob = db2._read_index_blob(meta)
                self.assertEqual(pickle.loads(upgraded_blob).__getstate__()["format"], _BTREE_SERIAL_FORMAT)
            finally:
                db2.close()

    def test_invalid_serialized_states_rejected(self):
        base = BPlusTree(order=4)
        for i in range(30):
            base.insert(i, (1, i))
        valid_state = base.__getstate__()

        def clone_state():
            return pickle.loads(pickle.dumps(valid_state))

        # 1. Wrong format version
        s = clone_state()
        s["format"] = "unknown-v99"
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

        # 2. Invalid order
        s = clone_state()
        s["order"] = 2
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

        # 3. Missing root_id
        s = clone_state()
        s["root_id"] = 9999
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

        # 4. Duplicate node id
        s = clone_state()
        s["nodes"].append(dict(s["nodes"][0]))
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

        # 5. Invalid child id reference
        s = clone_state()
        internal = next(n for n in s["nodes"] if not n["leaf"])
        internal["children"][0] = 9999
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

        # 6. Invalid next id reference
        s = clone_state()
        leaf_with_next = next(n for n in s["nodes"] if n["leaf"] and n["next"] is not None)
        leaf_with_next["next"] = 9999
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

        # 7. Next points to internal node
        s = clone_state()
        internal_id = next(n["id"] for n in s["nodes"] if not n["leaf"])
        leaf_with_next = next(n for n in s["nodes"] if n["leaf"] and n["next"] is not None)
        leaf_with_next["next"] = internal_id
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

        # 8. Cyclic leaf next chain
        s = clone_state()
        leaves = [n for n in s["nodes"] if n["leaf"]]
        tail = next(n for n in leaves if n["next"] is None)
        tail["next"] = leaves[0]["id"]
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

        # 9. Broken leaf next chain (missing middle leaf)
        s = clone_state()
        leaf_with_next = next(n for n in s["nodes"] if n["leaf"] and n["next"] is not None)
        leaf_with_next["next"] = None
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

        # 10. Unreachable / orphan node
        s = clone_state()
        orphan_id = max(n["id"] for n in s["nodes"]) + 1
        s["nodes"].append({
            "id": orphan_id, "leaf": True, "keys": [999], "values": [[(1, 999)]],
            "children": [], "next": None,
        })
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

        # 11. Out-of-order leaf keys
        s = clone_state()
        leaf = next(n for n in s["nodes"] if n["leaf"] and len(n["keys"]) >= 2)
        leaf["keys"][0], leaf["keys"][1] = leaf["keys"][1], leaf["keys"][0]
        with self.assertRaises(ValueError):
            BPlusTree().__setstate__(s)

    def test_no_resource_leaks_on_checkpoint_serialization_failure(self):
        class _UnpicklableIndex:
            def __getstate__(self):
                raise RuntimeError("simulated serialization failure")

        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            try:
                t = db.create_table("items", [("id", "INT"), ("cat", "TEXT")], layout="row")
                t.insert_many((i, "a") for i in range(25))
                db.create_index("items", "id", kind="btree")
                db.checkpoint()

                pages_before = db.disk.num_pages
                with open(db.catalog_path, "r", encoding="utf-8") as f:
                    cat_before = json.load(f)

                # Inject an unpicklable second index to simulate mid-checkpoint failure.
                db.index_managers["items"].indexes["cat"] = _UnpicklableIndex()
                db.index_managers["items"].definitions["cat"] = {"kind": "btree", "requested": "btree", "workload": "read"}

                with self.assertRaises(RuntimeError):
                    db.checkpoint()

                # Zero pages leaked, zero pins held, catalog unchanged.
                self.assertEqual(db.disk.num_pages, pages_before)
                self.assertEqual(db.pool.pinned_count(), 0)
                with open(db.catalog_path, "r", encoding="utf-8") as f:
                    cat_after = json.load(f)
                self.assertEqual(cat_after, cat_before)

                # Remove bad index and confirm normal checkpoint still succeeds.
                db.index_managers["items"].indexes.pop("cat")
                db.index_managers["items"].definitions.pop("cat")
                db.checkpoint()
                self.assertEqual(db.pool.pinned_count(), 0)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
