"""Tests for M3.1 ORM, query validation/safety, batch execution, and index integration."""
from collections import Counter
import random
import tempfile
import unittest

from minidb import (
    Database,
    Model,
    QueryValidationError,
    RecordBatch,
)
from minidb.retail import Product, RetailConfig, populate_retail_db


class ProductModel(Model):
    __tablename__ = "products"
    __columns__ = (
        ("product_id", "INT"),
        ("name", "TEXT"),
        ("category", "TEXT"),
        ("price", "FLOAT"),
    )


class WrongSchemaModel(Model):
    __tablename__ = "products"
    __columns__ = (
        ("product_id", "INT"),
        ("title", "TEXT"),
    )


def ref_filter(rows, col_names, preds, proj=None, limit=None):
    """Independent plain-Python reference evaluator for differential testing."""
    idx = {name: i for i, name in enumerate(col_names)}
    out = []
    for row in rows:
        ok = True
        for col, op, val in preds:
            cell = row[idx[col]]
            if op == "=":
                ok = cell == val
            elif op == "!=":
                ok = cell != val
            elif op == ">":
                ok = cell > val
            elif op == ">=":
                ok = cell >= val
            elif op == "<":
                ok = cell < val
            elif op == "<=":
                ok = cell <= val
            elif op == "BETWEEN":
                ok = val[0] <= cell <= val[1]
            elif op == "IN":
                ok = cell in val
            else:
                raise AssertionError(op)
            if not ok:
                break
        if ok:
            if proj is None:
                out.append(dict(zip(col_names, row)))
            else:
                out.append({c: row[idx[c]] for c in proj})
            if limit is not None and len(out) >= limit:
                break
    return out


def dict_multiset(items):
    return Counter(tuple(sorted(d.items())) for d in items)


class TestM31QueryAndExecution(unittest.TestCase):
    def _make_products_db(self, d, layout="row", pool_size=8, page_size=512, rows=None, with_indexes=True):
        db = Database(d, pool_size=pool_size, page_size=page_size)
        t = db.create_table("products", list(ProductModel.__columns__), layout=layout)
        if rows is None:
            rows = [
                (1, "Keyboard", "Electronics", 50.0),
                (2, "Mouse", "Electronics", 25.0),
                (3, "Monitor", "Electronics", 550.0),
                (4, "Desk Lamp", "Home", 100.0),
                (5, "Book A", "Books", 25.0),
                (6, "Book B", "Books", 100.0),
                (7, "Laptop", "Electronics", 1500.0),
                (8, "Cable", "Electronics", 50.0),
                (9, "Chair", "Home", 500.0),
                (10, "Tent", "Sports", 250.0),
            ]
        if rows:
            t.insert_many(rows)
        if with_indexes:
            db.create_index("products", "product_id", kind="btree")
            db.create_index("products", "category", kind="lsm")
            db.create_index("products", "price", kind="btree")
        return db, rows

    def test_model_mapping_and_table_name_queries(self):
        for layout in ("row", "column"):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as d:
                db, rows = self._make_products_db(d, layout=layout)
                try:
                    models = db.query(ProductModel).all()
                    self.assertEqual(len(models), len(rows))
                    self.assertTrue(all(isinstance(m, ProductModel) for m in models))
                    self.assertEqual(models[0].to_tuple(), rows[0])
                    self.assertEqual(models[0].to_dict()["name"], "Keyboard")

                    dicts = db.query("products").all()
                    self.assertEqual(len(dicts), len(rows))
                    self.assertTrue(all(isinstance(x, dict) for x in dicts))
                    self.assertEqual([m.to_dict() for m in models], dicts)

                    # Projected query on a model returns dicts with only projected fields.
                    proj = db.query(ProductModel).select("name", "price").all()
                    self.assertTrue(all(set(x.keys()) == {"name", "price"} for x in proj))
                finally:
                    db.close()

    def test_all_comparison_operators_between_in_and_duplicates(self):
        cols = [c for c, _ in ProductModel.__columns__]
        for layout in ("row", "column"):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as d:
                db, rows = self._make_products_db(d, layout=layout)
                try:
                    cases = [
                        ("=", "price", 50.0),
                        ("!=", "category", "Electronics"),
                        (">", "price", 500.0),
                        (">=", "price", 500.0),
                        ("<", "price", 100.0),
                        ("<=", "price", 100.0),
                        ("BETWEEN", "price", (100.0, 500.0)),  # inclusive bounds
                        ("between", "price", (500.0, 100.0)),  # inverted -> empty
                        ("IN", "category", ["Books", "Sports"]),
                        ("in", "product_id", (1, 3, 999)),
                        ("IN", "category", []),
                    ]
                    for op, col, val in cases:
                        got = db.query("products").filter(col, op, val).execution_mode("scan").all()
                        exp = ref_filter(rows, cols, [(col, op.upper(), val)])
                        self.assertEqual(dict_multiset(got), dict_multiset(exp), (layout, op, col, val))
                finally:
                    db.close()

    def test_multiple_and_conditions_and_non_projected_filters(self):
        cols = [c for c, _ in ProductModel.__columns__]
        for layout in ("row", "column"):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as d:
                db, rows = self._make_products_db(d, layout=layout)
                try:
                    q = (
                        db.query("products")
                        .select("name")
                        .filter("category", "=", "Electronics")
                        .filter("price", ">=", 50.0)
                        .filter("price", "<=", 600.0)
                    )
                    got = q.execution_mode("scan").all()
                    exp = ref_filter(
                        rows,
                        cols,
                        [("category", "=", "Electronics"), ("price", ">=", 50.0), ("price", "<=", 600.0)],
                        proj=("name",),
                    )
                    self.assertEqual(dict_multiset(got), dict_multiset(exp))
                    self.assertTrue(all(list(r.keys()) == ["name"] for r in got))

                    # Same query using index path must match exactly.
                    got_idx = q.execution_mode("index").all()
                    self.assertEqual(dict_multiset(got_idx), dict_multiset(exp))
                finally:
                    db.close()

    def test_limit_zero_limit_first_count_and_empty_table(self):
        with tempfile.TemporaryDirectory() as d:
            db, _ = self._make_products_db(d, layout="column")
            try:
                self.assertEqual(db.query("products").limit(3).all().__len__(), 3)
                self.assertEqual(db.query("products").limit(0).all(), [])
                self.assertEqual(db.query("products").limit(0).count(), 0)
                self.assertIsNone(db.query("products").limit(0).first())

                q_zero = db.query("products").limit(0)
                self.assertEqual(q_zero.all(), [])
                self.assertEqual(q_zero.last_stats.batches_processed, 0)
                self.assertEqual(q_zero.last_stats.input_records, 0)
                self.assertEqual(q_zero.last_stats.output_records, 0)

                q_first = db.query(ProductModel).filter("category", "=", "Books")
                first_item = q_first.first()
                self.assertIsInstance(first_item, ProductModel)
                self.assertEqual(first_item.category, "Books")
                self.assertEqual(q_first.last_stats.output_records, 1)
                self.assertGreaterEqual(q_first.last_stats.execution_time_ms, 0.0)

                q_cnt = db.query("products").filter("price", ">", 100.0)
                self.assertEqual(q_cnt.count(), 4)
                self.assertEqual(q_cnt.last_stats.output_records, 4)

                # Empty result
                self.assertEqual(db.query("products").filter("price", ">", 99999.0).all(), [])
                self.assertIsNone(db.query("products").filter("price", ">", 99999.0).first())
                self.assertEqual(db.query("products").filter("price", ">", 99999.0).count(), 0)
            finally:
                db.close()

        # Empty tables for both layouts
        for layout in ("row", "column"):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as d:
                db, _ = self._make_products_db(d, layout=layout, rows=[])
                try:
                    self.assertEqual(db.query("products").all(), [])
                    self.assertEqual(db.query("products").count(), 0)
                    self.assertIsNone(db.query("products").first())
                    self.assertEqual(
                        db.query("products").filter("product_id", "=", 1).execution_mode("index").all(),
                        [],
                    )
                finally:
                    db.close()

    def test_batch_sizes_and_partial_final_batch(self):
        with tempfile.TemporaryDirectory() as d:
            rows = [(i, f"Item-{i}", "Cat" + str(i % 4), float(i * 1.5)) for i in range(135)]
            for layout in ("row", "column"):
                sub_dir = f"{d}_{layout}"
                db, _ = self._make_products_db(sub_dir, layout=layout, rows=rows, with_indexes=False)
                try:
                    for bsize in (1, 2, 16, 128, 1024):
                        q = db.query("products").batch_size(bsize).execution_mode("scan")
                        batches = list(q.iter_batches())
                        self.assertTrue(all(isinstance(b, RecordBatch) for b in batches))
                        expected_batches = (len(rows) + bsize - 1) // bsize
                        self.assertEqual(len(batches), expected_batches)
                        self.assertEqual(batches[-1].length(), len(rows) - (expected_batches - 1) * bsize)
                        total_rows = sum(b.length() for b in batches)
                        self.assertEqual(total_rows, len(rows))
                        self.assertEqual(q.last_stats.batch_size, bsize)
                        self.assertEqual(q.last_stats.batches_processed, expected_batches)
                        self.assertEqual(q.last_stats.input_records, len(rows))
                        self.assertEqual(q.last_stats.output_records, len(rows))
                        self.assertEqual(db.pool.pinned_count(), 0)
                finally:
                    db.close()
                    import shutil
                    shutil.rmtree(sub_dir, ignore_errors=True)

    def test_validation_errors_and_sql_injection_safety(self):
        with tempfile.TemporaryDirectory() as d:
            db, rows = self._make_products_db(d, layout="row")
            try:
                # Invalid table names
                for bad_tbl in ("", "no_such_table", "products; DROP TABLE products", 123):
                    with self.assertRaises(QueryValidationError):
                        db.query(bad_tbl)

                # Invalid model schema
                with self.assertRaises(QueryValidationError):
                    db.query(WrongSchemaModel)

                # Invalid columns
                with self.assertRaises(QueryValidationError):
                    db.query("products").select()
                with self.assertRaises(QueryValidationError):
                    db.query("products").select("no_col")
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("no_col", "=", 1)

                # Invalid operators
                for bad_op in ("LIKE", "DROP", "==", "", 42):
                    with self.assertRaises(QueryValidationError):
                        db.query("products").filter("price", bad_op, 10.0)

                # Invalid operand types
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("product_id", "=", "1")
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("product_id", "=", True)
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("price", ">", "500")
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("price", ">", float("nan"))
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("name", "=", 123)
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("price", "BETWEEN", (10.0,))
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("price", "BETWEEN", "10..20")
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("category", "IN", "Books")
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("product_id", "IN", [1, "bad"])

                # Invalid limit / batch_size / execution_mode
                for bad_limit in (-1, 1.5, True, "5"):
                    with self.assertRaises(QueryValidationError):
                        db.query("products").limit(bad_limit)
                for bad_bs in (0, -5, 2.5, False, "16"):
                    with self.assertRaises(QueryValidationError):
                        db.query("products").batch_size(bad_bs)
                with self.assertRaises(QueryValidationError):
                    db.query("products").execution_mode("magic")

                # execution_mode("index") with unindexable predicate
                with self.assertRaises(QueryValidationError):
                    db.query("products").filter("name", "=", "Keyboard").execution_mode("index").all()

                # SQL-like / Python-like strings are treated purely as literal data.
                payloads = [
                    "' OR '1'='1",
                    "Keyboard'; DROP TABLE products; --",
                    "__import__('os').system('echo pwned')",
                ]
                for payload in payloads:
                    got = db.query("products").filter("name", "=", payload).all()
                    self.assertEqual(got, [])

                # Stored data must remain untouched after invalid queries and payloads.
                self.assertEqual(db.query("products").count(), len(rows))
                self.assertEqual(db.pool.pinned_count(), 0)
            finally:
                db.close()

    def test_index_vs_scan_equivalence_btree_and_lsm(self):
        cols = [c for c, _ in ProductModel.__columns__]
        with tempfile.TemporaryDirectory() as d:
            db, rows = self._make_products_db(d, layout="row")
            try:
                # B+ Tree equality
                q_bt_eq = db.query("products").filter("product_id", "=", 3)
                scan_res = q_bt_eq.execution_mode("scan").all()
                idx_res = q_bt_eq.execution_mode("index").all()
                self.assertEqual(scan_res, idx_res)
                self.assertEqual(q_bt_eq.execution_mode("index").all(), idx_res)
                q_check = q_bt_eq.execution_mode("index")
                q_check.all()
                self.assertEqual(q_check.last_stats.access_method, "index_eq")
                self.assertEqual(q_check.last_stats.index_type, "btree")
                self.assertEqual(q_check.last_stats.index_column, "product_id")

                # B+ Tree range with duplicate prices
                q_bt_rng = db.query("products").filter("price", "BETWEEN", (25.0, 500.0))
                self.assertEqual(
                    dict_multiset(q_bt_rng.execution_mode("scan").all()),
                    dict_multiset(q_bt_rng.execution_mode("index").all()),
                )

                # LSM equality with duplicates + residual predicate
                q_lsm = (
                    db.query("products")
                    .filter("category", "=", "Electronics")
                    .filter("price", ">", 100.0)
                )
                lsm_idx_q = q_lsm.execution_mode("index")
                lsm_res = lsm_idx_q.all()
                scan_res = q_lsm.execution_mode("scan").all()
                self.assertEqual(dict_multiset(lsm_res), dict_multiset(scan_res))
                self.assertEqual(lsm_idx_q.last_stats.index_type, "lsm")
                self.assertEqual(lsm_idx_q.last_stats.access_method, "index_eq")

                # LSM range
                q_lsm_rng = db.query("products").filter("category", "BETWEEN", ("Books", "Home"))
                self.assertEqual(
                    dict_multiset(q_lsm_rng.execution_mode("scan").all()),
                    dict_multiset(q_lsm_rng.execution_mode("index").all()),
                )
                self.assertEqual(
                    dict_multiset(lsm_res),
                    dict_multiset(
                        ref_filter(rows, cols, [("category", "=", "Electronics"), ("price", ">", 100.0)])
                    ),
                )
            finally:
                db.close()

    def test_early_termination_leaves_zero_pinned_pages(self):
        with tempfile.TemporaryDirectory() as d:
            rows = [(i, f"Name-{i}", "Cat" + str(i % 5), float(i + 1)) for i in range(500)]
            db, _ = self._make_products_db(d, layout="column", pool_size=4, page_size=256, rows=rows, with_indexes=False)
            try:
                # Abandon iterator after 1 record
                it = iter(db.query("products").batch_size(4))
                first_row = next(it)
                self.assertEqual(first_row["product_id"], 0)
                it.close()
                self.assertEqual(db.pool.pinned_count(), 0)

                # Abandon batch iterator after 1 batch
                bit = db.query("products").batch_size(8).iter_batches()
                first_batch = next(bit)
                self.assertEqual(first_batch.length(), 8)
                bit.close()
                self.assertEqual(db.pool.pinned_count(), 0)

                # Early limit() and first()
                self.assertEqual(len(db.query("products").limit(5).batch_size(3).all()), 5)
                self.assertEqual(db.pool.pinned_count(), 0)
                self.assertIsNotNone(db.query("products").batch_size(3).first())
                self.assertEqual(db.pool.pinned_count(), 0)
            finally:
                db.close()

    def test_query_reuse_without_shared_mutable_state(self):
        with tempfile.TemporaryDirectory() as d:
            db, _ = self._make_products_db(d, layout="row")
            try:
                base = db.query("products").filter("category", "=", "Electronics")
                cheap = base.filter("price", "<=", 50.0)
                expensive = base.filter("price", ">", 500.0).select("name")
                limited = base.limit(2)

                self.assertEqual(base.count(), 5)
                self.assertEqual(cheap.count(), 3)
                self.assertEqual(expensive.count(), 2)
                self.assertEqual(len(limited.all()), 2)
                # Ensure base was never mutated by derived queries.
                self.assertIsNone(base.spec.columns)
                self.assertIsNone(base.spec.limit)
                self.assertEqual(len(base.spec.predicates), 1)
                self.assertEqual(base.count(), 5)
            finally:
                db.close()

    def test_select_where_backward_compatibility(self):
        with tempfile.TemporaryDirectory() as d:
            db, _ = self._make_products_db(d, layout="row")
            try:
                self.assertEqual(len(db.select_where("products", "product_id", "=", 3)), 1)
                self.assertEqual(len(db.select_where("products", "price", "between", (100.0, 500.0))), 4)
                self.assertEqual(len(db.select_where("products", "name", "=", "Keyboard")), 1)
            finally:
                db.close()

    def test_randomized_differential_against_python_reference(self):
        cols = [c for c, _ in ProductModel.__columns__]
        rng = random.Random(302)
        categories = ("Electronics", "Books", "Clothing", "Home", "Sports")
        rows = [
            (i, f"Prod-{i}", rng.choice(categories), round(rng.uniform(1.0, 1000.0), 2))
            for i in range(1, 301)
        ]

        for layout in ("row", "column"):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as d:
                db, _ = self._make_products_db(
                    d, layout=layout, pool_size=6, page_size=512, rows=rows, with_indexes=True
                )
                try:
                    # Delete a few rows so ColumnTable tombstones & RowTable dead slots are exercised.
                    t = db.table("products")
                    live_rows = []
                    for rid, row in list(t.scan()):
                        if row[0] % 17 == 0:
                            t.delete(rid)
                        else:
                            live_rows.append(row)

                    for trial in range(60):
                        n_preds = rng.randint(0, 3)
                        preds = []
                        for _ in range(n_preds):
                            col = rng.choice(cols)
                            if col == "product_id":
                                op = rng.choice(("=", "!=", ">", ">=", "<", "<=", "BETWEEN", "IN"))
                                if op == "BETWEEN":
                                    a, b = rng.randint(1, 300), rng.randint(1, 300)
                                    val = (min(a, b), max(a, b))
                                elif op == "IN":
                                    val = tuple(rng.randint(1, 310) for _ in range(rng.randint(0, 5)))
                                else:
                                    val = rng.randint(1, 310)
                            elif col == "price":
                                op = rng.choice(("=", "!=", ">", ">=", "<", "<=", "BETWEEN"))
                                if op == "BETWEEN":
                                    a = round(rng.uniform(0, 1000), 2)
                                    b = round(rng.uniform(0, 1000), 2)
                                    val = (min(a, b), max(a, b))
                                else:
                                    val = round(rng.uniform(0, 1000), 2)
                            else:
                                op = rng.choice(("=", "!=", "IN"))
                                if col == "category":
                                    val = (
                                        tuple(rng.sample(categories, rng.randint(0, 3)))
                                        if op == "IN"
                                        else rng.choice(categories)
                                    )
                                else:
                                    choices = [r[1] for r in rows[:20]]
                                    val = (
                                        tuple(rng.sample(choices, rng.randint(0, 3)))
                                        if op == "IN"
                                        else rng.choice(choices)
                                    )
                            preds.append((col, op, val))

                        proj = None if rng.random() < 0.5 else tuple(rng.sample(cols, rng.randint(1, 4)))
                        bsize = rng.choice((1, 7, 32, 1024))

                        q = db.query("products").batch_size(bsize)
                        if proj is not None:
                            q = q.select(*proj)
                        for col, op, val in preds:
                            q = q.filter(col, op, val)

                        expected = ref_filter(live_rows, cols, preds, proj=proj)
                        scan_got = q.execution_mode("scan").all()
                        auto_got = q.execution_mode("auto").all()
                        self.assertEqual(dict_multiset(scan_got), dict_multiset(expected), (layout, trial, preds))
                        self.assertEqual(dict_multiset(auto_got), dict_multiset(expected), (layout, trial, preds))
                        self.assertEqual(q.count(), len(expected))
                        self.assertEqual(db.pool.pinned_count(), 0)
                finally:
                    db.close()

    def test_retail_integration_queries_and_stats(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d, pool_size=16, page_size=1024)
            try:
                populate_retail_db(db, RetailConfig(customers=30, products=80, orders=100, seed=302))
                q = (
                    db.query(Product)
                    .filter("category", "=", "Electronics")
                    .filter("price", ">=", 100.0)
                )
                results = q.all()
                self.assertTrue(all(isinstance(p, Product) for p in results))
                self.assertTrue(all(p.category == "Electronics" and p.price >= 100.0 for p in results))
                self.assertIn(q.last_stats.access_method, ("index_eq", "table_scan"))
                self.assertEqual(q.last_stats.output_records, len(results))
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
