#!/usr/bin/env python3
"""Milestone 3.1 demonstration: Retail schema, ORM queries, batch SELECT, and indexes.

    python demo_m31.py

Uses an isolated temporary directory by default so no user data is modified.
"""
import tempfile

from minidb import Database, QueryValidationError
from minidb.retail import (
    Customer,
    Order,
    Product,
    RetailConfig,
    populate_retail_db,
    validate_retail_db,
)


def banner(title):
    print(f"\n=== {title} " + "=" * max(2, 66 - len(title)))


def main():
    with tempfile.TemporaryDirectory(prefix="minidb_m31_demo_") as db_dir:
        banner("1. Create isolated DB, retail schema, sample data & M2 indexes")
        db = Database(db_dir, pool_size=64, policy="lru")
        cfg = RetailConfig(customers=100, products=250, orders=400, seed=302)
        _, report = populate_retail_db(db, config=cfg, layout="column")
        print("  generated & validated:", report)
        print("  product indexes:", db.index_stats("products")["indexes"])
        print("  order indexes  :", db.index_stats("orders")["indexes"])

        banner("2. Model-based ORM query (returns Product instances)")
        q_model = (
            db.query(Product)
            .filter("category", "=", "Electronics")
            .filter("price", ">=", 500.0)
            .limit(5)
        )
        electronics = q_model.all()
        for item in electronics:
            print(" ", item)
        print("  stats:", q_model.last_stats.to_dict())

        banner("3. Projected SELECT (returns dicts, filters on non-projected col)")
        q_proj = (
            db.query("products")
            .select("name", "price")
            .filter("category", "=", "Books")
            .filter("price", "<=", 1000.0)
            .batch_size(64)
            .execution_mode("scan")
            .limit(5)
        )
        for row in q_proj.all():
            print(" ", row)
        print("  stats:", q_proj.last_stats.to_dict())

        banner("4. Multi-condition AND + BETWEEN query")
        q_between = (
            db.query(Order)
            .filter("status", "=", "delivered")
            .filter("total", "BETWEEN", (1000.0, 5000.0))
        )
        print("  matching delivered orders (1000..5000):", q_between.count())
        print("  first match:", q_between.first())
        print("  stats:", q_between.last_stats.to_dict())

        banner("5. IN membership query")
        q_in = db.query(Customer).filter("region", "IN", ["North", "East"])
        print("  customers in North/East:", q_in.count())
        print("  sample:", q_in.first())

        banner("6. Indexed vs full-scan equivalence")
        q_base = (
            db.query("products")
            .filter("price", "BETWEEN", (100.0, 500.0))
            .filter("category", "=", "Electronics")
        )
        scan_q = q_base.execution_mode("scan")
        idx_q = q_base.execution_mode("index")
        scan_res = scan_q.all()
        idx_res = idx_q.all()
        same = sorted(tuple(sorted(r.items())) for r in scan_res) == sorted(
            tuple(sorted(r.items())) for r in idx_res
        )
        print(f"  scan count={len(scan_res)} ({scan_q.last_stats.access_method}, "
              f"{scan_q.last_stats.batches_processed} batch(es), "
              f"{scan_q.last_stats.execution_time_ms:.3f} ms)")
        print(f"  idx  count={len(idx_res)} ({idx_q.last_stats.access_method}/"
              f"{idx_q.last_stats.index_type}, "
              f"{idx_q.last_stats.batches_processed} batch(es), "
              f"{idx_q.last_stats.execution_time_ms:.3f} ms)")
        print("  exact multiset equivalence:", same)

        banner("7. Invalid query rejection & SQL-injection safety")
        for label, fn in (
            ("unknown column", lambda: db.query("products").filter("bad_col", "=", 1)),
            ("bad operator", lambda: db.query("products").filter("price", "LIKE", 10.0)),
            ("wrong type", lambda: db.query("products").filter("product_id", "=", "not-an-int")),
            ("bad batch_size", lambda: db.query("products").batch_size(0)),
            ("missing table", lambda: db.query("products; DROP TABLE products")),
        ):
            try:
                fn()
            except QueryValidationError as exc:
                print(f"  rejected [{label}]: {exc}")

        sql_like = db.query("products").filter("name", "=", "' OR '1'='1; DROP TABLE products;--").all()
        print("  SQL-like literal result count:", len(sql_like), "(stored data untouched)")

        banner("8. Persistence across close and reopen")
        before_count = db.query(Product).count()
        db.close()

        db2 = Database(db_dir, pool_size=32, policy="lru")
        try:
            reopened_report = validate_retail_db(db2)
            after_count = db2.query(Product).count()
            print("  reopened validation:", reopened_report["valid"], reopened_report["counts"])
            print(f"  product count before={before_count}, after={after_count}, identical={before_count == after_count}")
            print("  pinned buffer frames:", db2.pool.pinned_count())
        finally:
            db2.close()


if __name__ == "__main__":
    main()
