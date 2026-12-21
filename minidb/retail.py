"""Reusable Retail Orders domain schema, models, generator, and validator.

Kept separate from the generic MiniDB storage/query engine. All persistence
uses the existing MiniDB `Database` and M2 index APIs.

Monetary values use IEEE-754 `FLOAT` (the only floating-point type supported
by MiniDB). Totals are rounded to 2 decimal places via `round(math.fsum(...), 2)`.
Exact decimal arithmetic would require a DECIMAL type or scaled integer cents.
Referential checks in `validate_retail_data()` / `validate_retail_db()` are
application-level checks; MiniDB does not enforce foreign key constraints.
"""
from dataclasses import dataclass
from datetime import date, timedelta
import math
import random
from typing import Dict, List, Optional, Tuple

from .errors import MiniDBError
from .query.models import Model


# --------------------------------------------------------------------------- ORM models
class Customer(Model):
    __tablename__ = "customers"
    __columns__ = (
        ("customer_id", "INT"),
        ("name", "TEXT"),
        ("email", "TEXT"),
        ("region", "TEXT"),
    )


class Product(Model):
    __tablename__ = "products"
    __columns__ = (
        ("product_id", "INT"),
        ("name", "TEXT"),
        ("category", "TEXT"),
        ("price", "FLOAT"),
    )


class Order(Model):
    __tablename__ = "orders"
    __columns__ = (
        ("order_id", "INT"),
        ("customer_id", "INT"),
        ("order_date", "TEXT"),
        ("status", "TEXT"),
        ("total", "FLOAT"),
    )


class OrderItem(Model):
    __tablename__ = "order_items"
    __columns__ = (
        ("item_id", "INT"),
        ("order_id", "INT"),
        ("product_id", "INT"),
        ("quantity", "INT"),
        ("unit_price", "FLOAT"),
    )


class Inventory(Model):
    __tablename__ = "inventory"
    __columns__ = (
        ("inventory_id", "INT"),
        ("product_id", "INT"),
        ("warehouse_id", "INT"),
        ("stock", "INT"),
    )


RETAIL_MODELS = (Customer, Product, Order, OrderItem, Inventory)
RETAIL_SCHEMAS: Dict[str, tuple] = {m.__tablename__: m.__columns__ for m in RETAIL_MODELS}

REGIONS = ("North", "South", "East", "West", "Central")
CATEGORIES = ("Electronics", "Books", "Clothing", "Home", "Sports", "Toys", "Grocery")
STATUSES = ("pending", "paid", "shipped", "delivered", "cancelled")
ADJECTIVES = (
    "Classic", "Compact", "Deluxe", "Eco", "Ergonomic",
    "Modern", "Portable", "Premium", "Smart", "Wireless",
)
NOUNS = (
    "Adapter", "Backpack", "Blender", "Chair", "Headphones",
    "Keyboard", "Lamp", "Monitor", "Notebook", "Sensor",
)
FIRST_NAMES = ("Amir", "Elena", "Hana", "Karim", "Lina", "Nadia", "Omar", "Salma", "Tarek", "Youssef")
LAST_NAMES = ("Ali", "Hassan", "Ibrahim", "Kamel", "Mansour", "Nasser", "Saeed", "Soliman", "Taha", "Zaki")


# --------------------------------------------------------------------------- configuration
@dataclass(frozen=True)
class RetailConfig:
    """Configurable deterministic retail dataset parameters."""

    customers: int = 1000
    products: int = 5000
    orders: int = 10000
    min_items_per_order: int = 1
    max_items_per_order: int = 5
    warehouses: int = 3
    seed: int = 302
    start_date: str = "2024-01-01"
    date_span_days: int = 730

    def __post_init__(self):
        if self.customers < 1 or self.products < 1 or self.orders < 0:
            raise ValueError("customers >= 1, products >= 1, and orders >= 0 are required")
        if self.min_items_per_order < 1 or self.max_items_per_order < self.min_items_per_order:
            raise ValueError("require 1 <= min_items_per_order <= max_items_per_order")
        if self.warehouses < 1:
            raise ValueError("warehouses must be >= 1")
        if self.date_span_days < 0:
            raise ValueError("date_span_days must be >= 0")
        date.fromisoformat(self.start_date)


DEMO_CONFIG = RetailConfig()
SMALL_CONFIG = RetailConfig(
    customers=50,
    products=100,
    orders=200,
    min_items_per_order=1,
    max_items_per_order=5,
    warehouses=3,
    seed=302,
)


# --------------------------------------------------------------------------- generator
def generate_retail_data(config: Optional[RetailConfig] = None) -> Dict[str, List[tuple]]:
    """Generate deterministic retail records matching `RETAIL_SCHEMAS`."""
    cfg = config or DEMO_CONFIG
    rng = random.Random(cfg.seed)
    base_date = date.fromisoformat(cfg.start_date)

    customers: List[tuple] = []
    for cid in range(1, cfg.customers + 1):
        fname = rng.choice(FIRST_NAMES)
        lname = rng.choice(LAST_NAMES)
        region = rng.choice(REGIONS)
        customers.append((cid, f"{fname} {lname}", f"{fname.lower()}.{lname.lower()}.{cid}@retail.local", region))

    products: List[tuple] = []
    product_prices: Dict[int, float] = {}
    for pid in range(1, cfg.products + 1):
        category = rng.choice(CATEGORIES)
        name = f"{rng.choice(ADJECTIVES)} {rng.choice(NOUNS)} {pid}"
        price = round(rng.uniform(5.0, 2500.0), 2)
        product_prices[pid] = price
        products.append((pid, name, category, price))

    orders: List[tuple] = []
    order_items: List[tuple] = []
    next_item_id = 1
    for oid in range(1, cfg.orders + 1):
        cid = rng.randint(1, cfg.customers)
        order_date = (base_date + timedelta(days=rng.randint(0, cfg.date_span_days))).isoformat()
        status = rng.choice(STATUSES)
        item_count = rng.randint(cfg.min_items_per_order, cfg.max_items_per_order)
        line_totals: List[float] = []
        for _ in range(item_count):
            pid = rng.randint(1, cfg.products)
            qty = rng.randint(1, 5)
            unit_price = product_prices[pid]
            order_items.append((next_item_id, oid, pid, qty, unit_price))
            line_totals.append(qty * unit_price)
            next_item_id += 1
        total = round(math.fsum(line_totals), 2)
        orders.append((oid, cid, order_date, status, total))

    inventory: List[tuple] = []
    next_inv_id = 1
    for pid in range(1, cfg.products + 1):
        # Guarantee at least one warehouse record per product.
        primary_wh = ((pid - 1) % cfg.warehouses) + 1
        inventory.append((next_inv_id, pid, primary_wh, rng.randint(0, 500)))
        next_inv_id += 1
        for wh in range(1, cfg.warehouses + 1):
            if wh != primary_wh and rng.random() < 0.35:
                inventory.append((next_inv_id, pid, wh, rng.randint(0, 500)))
                next_inv_id += 1

    return {
        "customers": customers,
        "products": products,
        "orders": orders,
        "order_items": order_items,
        "inventory": inventory,
    }


# --------------------------------------------------------------------------- DB setup
def create_retail_schema(
    db,
    layout: str = "row",
    layouts: Optional[Dict[str, str]] = None,
) -> Dict[str, object]:
    """Create the 5 retail tables without deleting or overwriting existing tables."""
    existing = [name for name in RETAIL_SCHEMAS if name in db.tables]
    if existing:
        raise MiniDBError(
            f"retail table(s) already exist and will not be overwritten: {sorted(existing)}"
        )
    layout_map = layouts or {}
    tables = {}
    for name, columns in RETAIL_SCHEMAS.items():
        tables[name] = db.create_table(name, list(columns), layout=layout_map.get(name, layout))
    return tables


def create_retail_indexes(db) -> Dict[str, str]:
    """Create M2 secondary indexes suited for lookups and future M3.2 joins.

    Returns a mapping of `"<table>.<column>" -> selected_index_kind`.
    """
    specs = (
        ("customers", "customer_id", "btree"),
        ("products", "product_id", "btree"),
        ("products", "category", "lsm"),
        ("products", "price", "btree"),
        ("orders", "order_id", "btree"),
        ("orders", "customer_id", "btree"),
        ("orders", "status", "lsm"),
        ("order_items", "order_id", "btree"),
        ("order_items", "product_id", "btree"),
        ("inventory", "product_id", "btree"),
    )
    created = {}
    for table_name, column, kind in specs:
        created[f"{table_name}.{column}"] = db.create_index(table_name, column, kind=kind)
    return created


def populate_retail_db(
    db,
    config: Optional[RetailConfig] = None,
    layout: str = "row",
    layouts: Optional[Dict[str, str]] = None,
    build_indexes: bool = True,
) -> Tuple[Dict[str, List[tuple]], dict]:
    """Create schema, bulk-load deterministic data, optionally index, and validate.

    Indexes are created after bulk loading so ColumnTable uses batched
    `insert_many()` instead of per-row index maintenance during initial load.
    """
    tables = create_retail_schema(db, layout=layout, layouts=layouts)
    data = generate_retail_data(config)
    for name, rows in data.items():
        tables[name].insert_many(rows)
    if build_indexes:
        create_retail_indexes(db)
    report = validate_retail_data(data)
    return data, report


# --------------------------------------------------------------------------- validation
def validate_retail_data(data: Dict[str, List[tuple]], tolerance: float = 1e-6) -> dict:
    """Explicitly verify uniqueness, referential consistency, ranges, and totals.

    This is application-level validation; MiniDB itself does not enforce foreign
    key constraints. Raises `ValueError` on the first violated invariant.
    """
    required_tables = set(RETAIL_SCHEMAS)
    missing = required_tables - set(data)
    if missing:
        raise ValueError(f"missing retail table(s): {sorted(missing)}")

    # Uniqueness checks and ID sets.
    customer_ids = set()
    for row in data["customers"]:
        cid = row[0]
        if cid in customer_ids:
            raise ValueError(f"duplicate customer_id {cid}")
        customer_ids.add(cid)

    product_ids = set()
    for row in data["products"]:
        pid, _, _, price = row
        if pid in product_ids:
            raise ValueError(f"duplicate product_id {pid}")
        if price <= 0:
            raise ValueError(f"product {pid} has non-positive price {price}")
        product_ids.add(pid)

    order_ids = set()
    order_totals: Dict[int, float] = {}
    for row in data["orders"]:
        oid, cid, order_date, _, total = row
        if oid in order_ids:
            raise ValueError(f"duplicate order_id {oid}")
        if cid not in customer_ids:
            raise ValueError(f"order {oid} references missing customer_id {cid}")
        date.fromisoformat(order_date)  # raises ValueError if not valid ISO date
        order_ids.add(oid)
        order_totals[oid] = total

    item_ids = set()
    computed_totals: Dict[int, List[float]] = {oid: [] for oid in order_ids}
    for row in data["order_items"]:
        item_id, oid, pid, qty, unit_price = row
        if item_id in item_ids:
            raise ValueError(f"duplicate item_id {item_id}")
        if oid not in order_ids:
            raise ValueError(f"order_item {item_id} references missing order_id {oid}")
        if pid not in product_ids:
            raise ValueError(f"order_item {item_id} references missing product_id {pid}")
        if qty <= 0:
            raise ValueError(f"order_item {item_id} has non-positive quantity {qty}")
        if unit_price <= 0:
            raise ValueError(f"order_item {item_id} has non-positive unit_price {unit_price}")
        item_ids.add(item_id)
        computed_totals[oid].append(qty * unit_price)

    for oid, stored_total in order_totals.items():
        expected_total = round(math.fsum(computed_totals[oid]), 2)
        if not math.isclose(stored_total, expected_total, abs_tol=tolerance):
            raise ValueError(
                f"order {oid} total mismatch: stored={stored_total}, expected={expected_total}"
            )

    inventory_ids = set()
    covered_products = set()
    for row in data["inventory"]:
        inv_id, pid, wh_id, stock = row
        if inv_id in inventory_ids:
            raise ValueError(f"duplicate inventory_id {inv_id}")
        if pid not in product_ids:
            raise ValueError(f"inventory {inv_id} references missing product_id {pid}")
        if wh_id < 1:
            raise ValueError(f"inventory {inv_id} has invalid warehouse_id {wh_id}")
        if stock < 0:
            raise ValueError(f"inventory {inv_id} has negative stock {stock}")
        inventory_ids.add(inv_id)
        covered_products.add(pid)

    uncovered = product_ids - covered_products
    if uncovered:
        raise ValueError(f"{len(uncovered)} product(s) have no inventory record")

    return {
        "valid": True,
        "counts": {name: len(data[name]) for name in RETAIL_SCHEMAS},
        "products_covered_in_inventory": len(covered_products),
    }


def validate_retail_db(db, tolerance: float = 1e-6) -> dict:
    """Read all 5 retail tables from MiniDB and validate their invariants."""
    data = {}
    for name in RETAIL_SCHEMAS:
        if name not in db.tables:
            raise ValueError(f"missing retail table {name!r} in database")
        data[name] = list(db.table(name).rows())
    return validate_retail_data(data, tolerance=tolerance)
