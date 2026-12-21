"""Run from the project root with python demo_advanced.py."""

from tempfile import TemporaryDirectory
from pathlib import Path
from minidb.retail import Product, Inventory, Order, OrderItem, Customer
from minidb.transactions import Store
from minidb.cluster import Cluster
from minidb.relations import put, snapshot, key
from bench import tpch
from minidb import Database


def demo(root):
    with Database(root / "analytics") as db:
        rows = tpch.load(db)
        for n in (1, 6):
            q = tpch.query(db, n)
            result = tpch.execute(q, n)
            assert result == tpch.reference(rows, n)
            print("Q", n, q.explain(), result)
    with Store(root / "shop") as s:
        with s.begin() as t:
            put(t, Inventory, (1, 42, 1, 5))
            put(t, Product, (42, "Keyboard", "Accessories", 35.0))
            put(t, Customer, (1, "Ali", "demo@example.org", "Cairo"))
    with Store(root / "shop") as s, Cluster(root / "nodes") as c:
        with s.begin() as t:
            stock = t.get(key(Inventory, 1))
            if stock[-1] < 1:
                raise ValueError("sold out")
            stock[-1] -= 1
            put(t, Inventory, stock)
            put(t, Order, (101, 1, "2026-12-21", "paid", 35.0))
            put(t, OrderItem, (1, 101, 42, 1, 35.0))
        with s.begin() as t:
            payload = {k: t.get(k) for k in s.versions}
        assert len({c.shard(k) for k in payload}) == 2
        c.atomic(payload)
        c.put_vector("42", [1, 0, 0])
        c.put_vector("43", [0, 1, 0])
        c.stop(c.leader(0))
        print("After leader loss, nearest product:", c.nearest([1, 0, 0], 1))
        assert c.get(key(Inventory, 1))[-1] == 4
        with snapshot(c, Customer, Order, OrderItem, Product) as db:
            q = (
                db.query(Customer)
                .join(Order, "customer_id", "customer_id")
                .join(OrderItem, "orders.order_id", "order_id")
                .join(Product, "order_items.product_id", "product_id")
                .select("customers.name", "products.name", "orders.total")
            )
            print(q.explain())
            print(q.all())
            assert q.all() == [
                {
                    "customers.name": "Ali",
                    "products.name": "Keyboard",
                    "orders.total": 35.0,
                }
            ]
    print("PASS")


if __name__ == "__main__":
    with TemporaryDirectory() as d:
        demo(Path(d))
