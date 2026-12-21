"""Tests for the reusable M3.1 Retail domain module."""
import tempfile
import unittest

from minidb import Database, MiniDBError
from minidb.retail import (
    Customer,
    Inventory,
    Order,
    OrderItem,
    Product,
    RETAIL_MODELS,
    RETAIL_SCHEMAS,
    RetailConfig,
    SMALL_CONFIG,
    generate_retail_data,
    populate_retail_db,
    validate_retail_data,
    validate_retail_db,
)


class TestRetailDomain(unittest.TestCase):
    def test_deterministic_generation(self):
        cfg = RetailConfig(customers=20, products=40, orders=60, seed=302)
        d1 = generate_retail_data(cfg)
        d2 = generate_retail_data(cfg)
        self.assertEqual(d1, d2)

        d3 = generate_retail_data(RetailConfig(customers=20, products=40, orders=60, seed=303))
        self.assertNotEqual(d1["orders"], d3["orders"])

    def test_generated_data_satisfies_all_invariants(self):
        data = generate_retail_data(SMALL_CONFIG)
        report = validate_retail_data(data)
        self.assertTrue(report["valid"])
        self.assertEqual(report["counts"]["customers"], SMALL_CONFIG.customers)
        self.assertEqual(report["counts"]["products"], SMALL_CONFIG.products)
        self.assertEqual(report["counts"]["orders"], SMALL_CONFIG.orders)
        self.assertEqual(report["products_covered_in_inventory"], SMALL_CONFIG.products)
        self.assertGreaterEqual(report["counts"]["order_items"], SMALL_CONFIG.orders)
        self.assertLessEqual(report["counts"]["order_items"], SMALL_CONFIG.orders * 5)

    def test_validator_catches_bad_data(self):
        base = generate_retail_data(RetailConfig(customers=5, products=5, orders=5, seed=7))

        # Broken customer FK
        bad_fk = {k: list(v) for k, v in base.items()}
        oid, _, dt, st, tot = bad_fk["orders"][0]
        bad_fk["orders"][0] = (oid, 99999, dt, st, tot)
        with self.assertRaises(ValueError):
            validate_retail_data(bad_fk)

        # Negative stock
        bad_stock = {k: list(v) for k, v in base.items()}
        inv_id, pid, wh, _ = bad_stock["inventory"][0]
        bad_stock["inventory"][0] = (inv_id, pid, wh, -1)
        with self.assertRaises(ValueError):
            validate_retail_data(bad_stock)

        # Non-positive price
        bad_price = {k: list(v) for k, v in base.items()}
        pid, name, cat, _ = bad_price["products"][0]
        bad_price["products"][0] = (pid, name, cat, 0.0)
        with self.assertRaises(ValueError):
            validate_retail_data(bad_price)

        # Mismatched order total
        bad_total = {k: list(v) for k, v in base.items()}
        oid, cid, dt, st, tot = bad_total["orders"][0]
        bad_total["orders"][0] = (oid, cid, dt, st, tot + 1.0)
        with self.assertRaises(ValueError):
            validate_retail_data(bad_total)

        # Missing inventory coverage
        bad_inv = {k: list(v) for k, v in base.items()}
        bad_inv["inventory"] = [r for r in bad_inv["inventory"] if r[1] != 1]
        with self.assertRaises(ValueError):
            validate_retail_data(bad_inv)

    def test_populate_persist_and_validate_both_layouts(self):
        for layout in ("row", "column"):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as d:
                db = Database(d, pool_size=16, page_size=1024)
                _, gen_report = populate_retail_db(db, SMALL_CONFIG, layout=layout)
                self.assertTrue(gen_report["valid"])
                # Verify models match schemas and return mapped objects.
                for model_cls in RETAIL_MODELS:
                    rows = db.query(model_cls).all()
                    self.assertEqual(len(rows), gen_report["counts"][model_cls.__tablename__])
                    self.assertIsInstance(rows[0], model_cls)
                # Verify join-supporting indexes exist.
                self.assertIn("customer_id", db.index_managers["orders"].indexes)
                self.assertIn("order_id", db.index_managers["order_items"].indexes)
                self.assertIn("product_id", db.index_managers["order_items"].indexes)
                self.assertIn("product_id", db.index_managers["inventory"].indexes)
                db.close()

                # Restart and verify persisted records & validation.
                db2 = Database(d, pool_size=16, page_size=1024)
                try:
                    db_report = validate_retail_db(db2)
                    self.assertEqual(db_report["counts"], gen_report["counts"])
                    self.assertEqual(db2.query(Product).count(), SMALL_CONFIG.products)
                    self.assertEqual(db2.query(Customer).count(), SMALL_CONFIG.customers)
                    self.assertEqual(db2.query(Order).count(), SMALL_CONFIG.orders)
                finally:
                    db2.close()

    def test_populate_refuses_to_overwrite_existing_tables(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(d)
            try:
                populate_retail_db(db, RetailConfig(customers=5, products=5, orders=5))
                with self.assertRaises(MiniDBError):
                    populate_retail_db(db, RetailConfig(customers=5, products=5, orders=5))
            finally:
                db.close()

    def test_invalid_config_rejected(self):
        with self.assertRaises(ValueError):
            RetailConfig(customers=0)
        with self.assertRaises(ValueError):
            RetailConfig(min_items_per_order=4, max_items_per_order=2)
        with self.assertRaises(ValueError):
            RetailConfig(warehouses=0)
        with self.assertRaises(ValueError):
            RetailConfig(start_date="not-a-date")


if __name__ == "__main__":
    unittest.main(verbosity=2)
