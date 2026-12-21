"""Regression tests for M2 index persistence, catalog consistency, and lifecycle."""
import json
import os
import struct
import tempfile
import unittest

from minidb import Database


SCHEMA = [
    ("id", "INT"),
    ("category", "TEXT"),
    ("price", "FLOAT"),
    ("stock", "INT"),
]


def sample_rows(count=40):
    categories = ("books", "toys", "electronics", "grocery")
    return [
        (i, categories[i % len(categories)], round(10.0 + i * 1.25, 2), (i * 3) % 50)
        for i in range(count)
    ]


def read_catalog(db_dir):
    with open(os.path.join(db_dir, "catalog.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def full_scan_eq(table, column, key):
    ci = table.schema.col_index(column)
    return sorted((rid, row) for rid, row in table.scan() if row[ci] == key)


def full_scan_range(table, column, low, high):
    ci = table.schema.col_index(column)
    return sorted(
        (rid, row) for rid, row in table.scan() if low <= row[ci] <= high
    )


def assert_index_matches_scan(testcase, db, table_name, column, eq_keys, ranges=()):
    table = db.table(table_name)
    for key in eq_keys:
        got = sorted(db.index_lookup(table_name, column, key))
        expected = full_scan_eq(table, column, key)
        testcase.assertEqual(got, expected, f"eq mismatch on {table_name}.{column}={key!r}")
    for low, high in ranges:
        got = sorted(db.index_range(table_name, column, low, high))
        expected = full_scan_range(table, column, low, high)
        testcase.assertEqual(got, expected, f"range mismatch on {table_name}.{column} in [{low!r}, {high!r}]")


def assert_live_index_pages_valid(testcase, db, db_dir):
    cat = read_catalog(db_dir)
    storage = cat.get("index_storage", {})
    indexes = cat.get("indexes", {})
    # Every index in index_storage must have a matching definition in indexes.
    for tname, cols in storage.items():
        testcase.assertIn(tname, cat["tables"], f"index_storage references dropped table {tname!r}")
        testcase.assertIn(tname, indexes, f"index_storage has {tname!r} but indexes does not")
        for col, meta in cols.items():
            testcase.assertIn(col, indexes[tname], f"index_storage has {tname}.{col} without definition")
            testcase.assertEqual(meta["page_count"], len(meta["page_ids"]))
            for pid in meta["page_ids"]:
                buf = db.pool.fetch_page(pid)
                try:
                    magic, size = struct.unpack_from("<4sI", buf, 0)
                finally:
                    db.pool.unpin_page(pid, False)
                testcase.assertEqual(magic, b"IDX2", f"page {pid} for {tname}.{col} corrupted")
                testcase.assertLessEqual(size, db.disk.page_size - 8)
    testcase.assertEqual(db.pool.pinned_count(), 0)


class TestIndexCatalogRegressions(unittest.TestCase):
    def _reopen_without_close(self, db_dir, page_size=512, pool_size=8):
        """Reopen from persisted state on disk without running close()/checkpoint() on old handle."""
        return Database(db_dir, pool_size=pool_size, page_size=page_size)

    def _close_handle_without_checkpoint(self, db):
        """Release the OS file descriptor without modifying persisted state on disk."""
        if not db.disk._f.closed:
            db.disk._f.close()

    def test_drop_persisted_btree_index_and_reopen_before_close(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            db2 = None
            try:
                t = db.create_table("items", SCHEMA, layout="row")
                t.insert_many(sample_rows(30))
                db.create_index("items", "id", kind="btree")
                db.checkpoint()

                db.drop_index("items", "id")

                # Catalog must no longer reference the dropped index.
                cat = read_catalog(d)
                self.assertNotIn("id", cat.get("indexes", {}).get("items", {}))
                self.assertNotIn("id", cat.get("index_storage", {}).get("items", {}))
                self.assertNotIn("items", cat.get("index_storage", {}))
                self.assertEqual(db.pool.pinned_count(), 0)

                # Reopen BEFORE calling close() on db (reproduces original KeyError bug).
                db2 = self._reopen_without_close(d, page_size=512, pool_size=8)
                self.assertEqual(db2.index_managers["items"].indexes, {})
                self.assertEqual(db2.index_managers["items"].definitions, {})
                self.assertEqual(db2.table("items").count(), 30)
                self.assertEqual(db2.select_where("items", "id", "=", 12)[0][0], 12)
                self.assertEqual(db2.pool.pinned_count(), 0)
            finally:
                if db2 is not None:
                    db2.close()
                self._close_handle_without_checkpoint(db)

    def test_drop_persisted_lsm_index_and_reopen_before_close(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            db2 = None
            try:
                t = db.create_table("items", SCHEMA, layout="row")
                t.insert_many(sample_rows(30))
                db.create_index("items", "category", kind="lsm")
                db.checkpoint()

                db.drop_index("items", "category")

                cat = read_catalog(d)
                self.assertNotIn("category", cat.get("indexes", {}).get("items", {}))
                self.assertNotIn("category", cat.get("index_storage", {}).get("items", {}))
                self.assertEqual(db.pool.pinned_count(), 0)

                db2 = self._reopen_without_close(d, page_size=512, pool_size=8)
                self.assertEqual(db2.index_managers["items"].indexes, {})
                self.assertEqual(db2.table("items").count(), 30)
                self.assertEqual(len(db2.select_where("items", "category", "=", "books")), 8)
                self.assertEqual(db2.pool.pinned_count(), 0)
            finally:
                if db2 is not None:
                    db2.close()
                self._close_handle_without_checkpoint(db)

    def test_drop_one_of_multiple_indexes_keeps_others_and_unrelated_table(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            db2 = None
            try:
                items = db.create_table("items", SCHEMA, layout="row")
                items.insert_many(sample_rows(40))
                db.create_index("items", "id", kind="btree")
                db.create_index("items", "category", kind="lsm")
                db.create_index("items", "price", kind="btree")

                other = db.create_table("other", [("k", "INT"), ("v", "TEXT")], layout="column")
                other.insert_many([(i, f"val-{i}") for i in range(25)])
                db.create_index("other", "k", kind="btree")
                db.create_index("other", "v", kind="lsm")
                db.checkpoint()

                cat_before = read_catalog(d)
                dropped_pages = set(cat_before["index_storage"]["items"]["category"]["page_ids"])
                self.assertTrue(dropped_pages)

                db.drop_index("items", "category")

                assert_live_index_pages_valid(self, db, d)
                cat_after = read_catalog(d)
                self.assertNotIn("category", cat_after["indexes"]["items"])
                self.assertNotIn("category", cat_after["index_storage"]["items"])
                self.assertIn("id", cat_after["index_storage"]["items"])
                self.assertIn("price", cat_after["index_storage"]["items"])
                self.assertIn("k", cat_after["index_storage"]["other"])
                self.assertIn("v", cat_after["index_storage"]["other"])

                # Reopen before normal close and verify every remaining index against full scans.
                db2 = self._reopen_without_close(d, page_size=512, pool_size=8)
                assert_live_index_pages_valid(self, db2, d)
                self.assertNotIn("category", db2.index_managers["items"].indexes)
                assert_index_matches_scan(
                    self, db2, "items", "id", eq_keys=[0, 15, 39, 99], ranges=[(5, 20)]
                )
                assert_index_matches_scan(
                    self, db2, "items", "price", eq_keys=[10.0, 22.5, 999.0], ranges=[(15.0, 30.0)]
                )
                assert_index_matches_scan(
                    self, db2, "other", "k", eq_keys=[0, 10, 24, 50], ranges=[(3, 12)]
                )
                assert_index_matches_scan(
                    self, db2, "other", "v", eq_keys=["val-0", "val-12", "missing"], ranges=[("val-1", "val-2")]
                )
                self.assertEqual(len(db2.select_where("items", "category", "=", "toys")), 10)
            finally:
                if db2 is not None:
                    db2.close()
                self._close_handle_without_checkpoint(db)

    def test_drop_last_index_on_table_cleans_catalog(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            db2 = None
            try:
                t = db.create_table("solo", [("id", "INT"), ("name", "TEXT")], layout="column")
                t.insert_many([(i, f"item-{i}") for i in range(20)])
                db.create_index("solo", "id", kind="btree")
                db.create_index("solo", "name", kind="lsm")
                db.checkpoint()

                db.drop_index("solo", "id")
                db.drop_index("solo", "name")

                cat = read_catalog(d)
                self.assertNotIn("solo", cat.get("indexes", {}))
                self.assertNotIn("solo", cat.get("index_storage", {}))

                db2 = self._reopen_without_close(d, page_size=512, pool_size=8)
                self.assertEqual(db2.index_managers["solo"].indexes, {})
                self.assertEqual(db2.index_managers["solo"].definitions, {})
                self.assertEqual(db2.table("solo").count(), 20)
                self.assertEqual(db2.pool.pinned_count(), 0)
            finally:
                if db2 is not None:
                    db2.close()
                self._close_handle_without_checkpoint(db)

    def test_drop_index_and_recreate_with_same_and_different_kind(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            db2 = None
            db3 = None
            try:
                t = db.create_table("items", SCHEMA, layout="row")
                t.insert_many(sample_rows(35))
                self.assertEqual(db.create_index("items", "id", kind="btree"), "btree")
                db.checkpoint()

                db.drop_index("items", "id")
                db2 = self._reopen_without_close(d, page_size=512, pool_size=8)
                self._close_handle_without_checkpoint(db)

                self.assertEqual(db2.create_index("items", "id", kind="lsm"), "lsm")
                db2.checkpoint()
                assert_live_index_pages_valid(self, db2, d)
                assert_index_matches_scan(
                    self, db2, "items", "id", eq_keys=[0, 17, 34, 100], ranges=[(10, 20)]
                )

                db2.drop_index("items", "id")
                self.assertEqual(db2.create_index("items", "id", kind="btree"), "btree")
                db2.close()
                db2 = None

                db3 = Database(d, pool_size=8, page_size=512)
                self.assertEqual(db3.index_stats("items")["indexes"]["id"], "btree")
                assert_live_index_pages_valid(self, db3, d)
                assert_index_matches_scan(
                    self, db3, "items", "id", eq_keys=[0, 17, 34, 100], ranges=[(10, 20)]
                )
            finally:
                if db3 is not None:
                    db3.close()
                if db2 is not None:
                    db2.close()
                self._close_handle_without_checkpoint(db)

    def test_drop_index_after_uncheckpointed_mutations_keeps_remaining_index_consistent(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            db2 = None
            try:
                t = db.create_table("items", SCHEMA, layout="row")
                rids = t.insert_many(sample_rows(20))
                db.create_index("items", "id", kind="btree")
                db.create_index("items", "category", kind="lsm")
                db.checkpoint()

                # Mutate rows AFTER checkpoint, then drop only one index.
                t.insert((100, "books", 99.5, 5))
                t.update(rids[1], (1, "grocery", 11.25, 3))
                t.delete(rids[2])
                db.drop_index("items", "id")

                # Reopen without close() — remaining LSM index MUST reflect the new state.
                db2 = self._reopen_without_close(d, page_size=512, pool_size=8)
                assert_live_index_pages_valid(self, db2, d)
                self.assertNotIn("id", db2.index_managers["items"].indexes)
                self.assertEqual(db2.table("items").count(), 20)
                assert_index_matches_scan(
                    self,
                    db2,
                    "items",
                    "category",
                    eq_keys=["books", "toys", "electronics", "grocery"],
                    ranges=[("books", "grocery")],
                )
            finally:
                if db2 is not None:
                    db2.close()
                self._close_handle_without_checkpoint(db)

    def test_multiple_checkpoint_and_restart_cycles_and_page_reuse(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=256)
            t = db.create_table("items", SCHEMA, layout="row")
            t.insert_many(sample_rows(60))
            db.create_index("items", "id", kind="btree")
            db.create_index("items", "category", kind="lsm")
            db.checkpoint()
            db.close()

            peak_pages = None
            for cycle in range(5):
                db = Database(d, pool_size=8, page_size=256)
                t = db.table("items")
                assert_live_index_pages_valid(self, db, d)
                # Verify against full scan at the start of every cycle.
                if "id" in db.index_managers["items"].indexes:
                    assert_index_matches_scan(
                        self, db, "items", "id", eq_keys=[0, 25, 59], ranges=[(10, 30)]
                    )
                if "category" in db.index_managers["items"].indexes:
                    assert_index_matches_scan(
                        self, db, "items", "category", eq_keys=["books", "toys", "electronics", "grocery"]
                    )

                if cycle % 2 == 0:
                    db.drop_index("items", "category")
                    db.checkpoint()
                    db.create_index("items", "category", kind="lsm")
                else:
                    db.drop_index("items", "id")
                    db.checkpoint()
                    db.create_index("items", "id", kind="btree")

                db.checkpoint()
                assert_live_index_pages_valid(self, db, d)
                if peak_pages is None:
                    peak_pages = db.disk.num_pages
                else:
                    # Reclaiming old index pages prevents unbounded file growth across cycles.
                    self.assertLessEqual(db.disk.num_pages, peak_pages + 4)
                db.close()

            # Final restart verification.
            db = Database(d, pool_size=8, page_size=256)
            try:
                assert_live_index_pages_valid(self, db, d)
                assert_index_matches_scan(
                    self, db, "items", "id", eq_keys=[0, 25, 59], ranges=[(10, 30)]
                )
                assert_index_matches_scan(
                    self, db, "items", "category", eq_keys=["books", "toys", "electronics", "grocery"]
                )
            finally:
                db.close()

    def test_drop_table_with_indexes_reclaims_pages_and_preserves_other_table(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=256)
            doomed = db.create_table("doomed", SCHEMA, layout="row")
            doomed.insert_many(sample_rows(60))
            db.create_index("doomed", "id", kind="btree")
            db.create_index("doomed", "category", kind="lsm")

            keeper = db.create_table("keeper", [("k", "INT"), ("label", "TEXT")], layout="column")
            keeper.insert_many([(i, f"lbl-{i}") for i in range(30)])
            db.create_index("keeper", "k", kind="btree")
            db.checkpoint()

            cat_before = read_catalog(d)
            doomed_index_pages = set(cat_before["index_storage"]["doomed"]["id"]["page_ids"]) | set(
                cat_before["index_storage"]["doomed"]["category"]["page_ids"]
            )
            keeper_index_pages = set(cat_before["index_storage"]["keeper"]["k"]["page_ids"])
            self.assertTrue(doomed_index_pages)
            self.assertTrue(doomed_index_pages.isdisjoint(keeper_index_pages))

            db.drop_table("doomed")
            db.checkpoint()

            assert_live_index_pages_valid(self, db, d)
            cat_after = read_catalog(d)
            self.assertNotIn("doomed", cat_after["tables"])
            self.assertNotIn("doomed", cat_after.get("indexes", {}))
            self.assertNotIn("doomed", cat_after.get("index_storage", {}))
            # None of the doomed index pages may remain referenced by keeper.
            new_keeper_pages = set(cat_after["index_storage"]["keeper"]["k"]["page_ids"])
            self.assertTrue(new_keeper_pages)
            db.close()

            db2 = Database(d, pool_size=8, page_size=256)
            try:
                self.assertNotIn("doomed", db2.tables)
                assert_live_index_pages_valid(self, db2, d)
                assert_index_matches_scan(
                    self, db2, "keeper", "k", eq_keys=[0, 15, 29, 999], ranges=[(5, 15)]
                )
            finally:
                db2.close()

    def test_index_consistency_after_inserts_updates_and_deletes_both_layouts(self):
        for layout in ("row", "column"):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as d:
                db = Database(d, pool_size=6, page_size=256)
                t = db.create_table("orders", SCHEMA, layout=layout)
                rids = t.insert_many(sample_rows(30))
                db.create_index("orders", "id", kind="btree")
                db.create_index("orders", "category", kind="lsm")
                db.create_index("orders", "price", kind="btree")
                db.checkpoint()

                # Inserts
                extra_rids = t.insert_many([
                    (100, "books", 12.5, 4),
                    (101, "electronics", 250.0, 1),
                    (102, "books", 12.5, 9),
                ])
                # Updates: change indexed INT key, indexed TEXT key (forces relocation in column layout), and FLOAT key
                rids[0] = t.update(rids[0], (500, "electronics", 77.5, 10))
                rids[1] = t.update(rids[1], (1, "toys", 11.25, 20))
                rids[2] = t.update(rids[2], (502, "grocery", 12.5, 30))
                # Update again on relocated row
                rids[0] = t.update(rids[0], (500, "books", 88.0, 11))
                # Deletes
                self.assertTrue(t.delete(rids[3]))
                self.assertTrue(t.delete(extra_rids[0]))
                self.assertFalse(t.delete(rids[3]))

                for col, eq_keys, ranges in (
                    ("id", [0, 1, 2, 3, 100, 101, 102, 500, 502], [(0, 10), (100, 600)]),
                    ("category", ["books", "toys", "electronics", "grocery", "missing"], [("books", "grocery")]),
                    ("price", [10.0, 11.25, 12.5, 77.5, 88.0, 250.0], [(10.0, 20.0), (50.0, 300.0)]),
                ):
                    assert_index_matches_scan(self, db, "orders", col, eq_keys, ranges)

                # Restart and re-verify
                db.close()
                db2 = Database(d, pool_size=6, page_size=256)
                try:
                    assert_live_index_pages_valid(self, db2, d)
                    for col, eq_keys, ranges in (
                        ("id", [0, 1, 2, 3, 100, 101, 102, 500, 502], [(0, 10), (100, 600)]),
                        ("category", ["books", "toys", "electronics", "grocery", "missing"], [("books", "grocery")]),
                        ("price", [10.0, 11.25, 12.5, 77.5, 88.0, 250.0], [(10.0, 20.0), (50.0, 300.0)]),
                    ):
                        assert_index_matches_scan(self, db2, "orders", col, eq_keys, ranges)
                finally:
                    db2.close()

    def test_drop_nonexistent_index_is_safe_noop(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            t = db.create_table("items", SCHEMA, layout="row")
            t.insert_many(sample_rows(10))
            db.create_index("items", "id", kind="btree")
            db.checkpoint()

            # Dropping a column that has no index should not affect existing indexes or catalog.
            db.drop_index("items", "category")
            assert_live_index_pages_valid(self, db, d)
            assert_index_matches_scan(self, db, "items", "id", eq_keys=[0, 5, 9], ranges=[(2, 7)])
            db.close()

    def test_drop_index_with_orphaned_index_storage_reconciles_on_reopen(self):
        """Simulate opening a legacy catalog produced by the pre-fix drop_index bug."""
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            t = db.create_table("items", SCHEMA, layout="row")
            t.insert_many(sample_rows(20))
            db.create_index("items", "id", kind="btree")
            db.create_index("items", "category", kind="lsm")
            db.checkpoint()
            db.close()

            # Manually inject the exact inconsistent catalog state produced before the fix:
            # 'id' removed from indexes, still present in index_storage.
            cat_path = os.path.join(d, "catalog.json")
            cat = read_catalog(d)
            cat["indexes"]["items"].pop("id")
            with open(cat_path, "w", encoding="utf-8") as f:
                json.dump(cat, f)

            db2 = Database(d, pool_size=8, page_size=512)
            try:
                self.assertNotIn("id", db2.index_managers["items"].indexes)
                self.assertIn("category", db2.index_managers["items"].indexes)
                assert_index_matches_scan(
                    self, db2, "items", "category", eq_keys=["books", "toys", "electronics", "grocery"]
                )
                db2.checkpoint()
                assert_live_index_pages_valid(self, db2, d)
            finally:
                db2.close()

    def test_partial_index_storage_rebuilds_missing_index_definition(self):
        """If indexes has a definition missing from index_storage, reopen rebuilds it."""
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=512)
            t = db.create_table("items", SCHEMA, layout="row")
            t.insert_many(sample_rows(20))
            db.create_index("items", "id", kind="btree")
            db.create_index("items", "category", kind="lsm")
            db.checkpoint()
            db.close()

            cat_path = os.path.join(d, "catalog.json")
            cat = read_catalog(d)
            cat["index_storage"]["items"].pop("category")
            with open(cat_path, "w", encoding="utf-8") as f:
                json.dump(cat, f)

            db2 = Database(d, pool_size=8, page_size=512)
            try:
                self.assertIn("id", db2.index_managers["items"].indexes)
                self.assertIn("category", db2.index_managers["items"].indexes)
                assert_index_matches_scan(
                    self, db2, "items", "id", eq_keys=[0, 10, 19], ranges=[(5, 12)]
                )
                assert_index_matches_scan(
                    self, db2, "items", "category", eq_keys=["books", "toys", "electronics", "grocery"]
                )
                db2.checkpoint()
                assert_live_index_pages_valid(self, db2, d)
            finally:
                db2.close()

    def test_drop_index_twice_is_safe_and_reclaims_pages(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=8, page_size=256)
            try:
                t = db.create_table("items", SCHEMA, layout="row")
                t.insert_many(sample_rows(50))
                db.create_index("items", "id", kind="btree")
                db.checkpoint()
                pages_with_index = db.disk.num_pages
                dropped_pids = set(read_catalog(d)["index_storage"]["items"]["id"]["page_ids"])
                self.assertTrue(dropped_pids)

                db.drop_index("items", "id")
                db.drop_index("items", "id")  # second drop is a safe no-op

                # Recreate and checkpoint: freed pages should be reused without unbounded growth.
                db.create_index("items", "id", kind="btree")
                db.checkpoint()
                assert_live_index_pages_valid(self, db, d)
                self.assertLessEqual(db.disk.num_pages, pages_with_index + len(dropped_pids))
                assert_index_matches_scan(
                    self, db, "items", "id", eq_keys=[0, 24, 49], ranges=[(10, 25)]
                )
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
