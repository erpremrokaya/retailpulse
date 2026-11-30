"""Create the database and fill it with 60 days of sales history for 4 demo stores.

Usage:  python seed.py            (keeps existing data)
        python seed.py --reset    (deletes and rebuilds)
"""
import random
import sys
from datetime import datetime, timedelta

from catalog import PRODUCTS, STORES
from db import DB_PATH, init_schema, transaction
from simulator import FMT, build_order, hour_weight, insert_order, load_store_products

HISTORY_DAYS = 60


def seed(reset: bool = False) -> None:
    if reset and DB_PATH.exists():
        DB_PATH.unlink()
        for ext in ("-wal", "-shm"):
            p = DB_PATH.with_name(DB_PATH.name + ext)
            if p.exists():
                p.unlink()
    init_schema()
    rng = random.Random(42)
    now = datetime.now()

    with transaction() as conn:
        if conn.execute("SELECT COUNT(*) FROM stores").fetchone()[0]:
            print("Database already seeded. Use --reset to rebuild.")
            return

        for s in STORES:
            cur = conn.execute(
                "INSERT INTO stores (name, store_type, open_hour, close_hour) VALUES (?, ?, ?, ?)",
                (s["name"], s["type"], s["open"], s["close"]),
            )
            store_id = cur.lastrowid
            for name, category, price in PRODUCTS[s["type"]]:
                conn.execute(
                    "INSERT INTO products (store_id, name, category, price, reorder_level) VALUES (?, ?, ?, ?, ?)",
                    (store_id, name, category, price, 15 if s["type"] in ("grocery", "cafe") else 5),
                )
            products = load_store_products(conn, store_id)

            # --- sales history: a slow upward trend, busier weekends, random noise per day
            for d in range(HISTORY_DAYS, -1, -1):
                day = (now - timedelta(days=d)).replace(hour=0, minute=0, second=0, microsecond=0)
                weekend = 1.25 if day.weekday() >= 5 else 1.0
                trend = 1 + 0.004 * (HISTORY_DAYS - d)
                noise = rng.uniform(0.85, 1.15)
                for minute in range(s["open"] * 60, s["close"] * 60):
                    ts = day + timedelta(minutes=minute, seconds=rng.randint(0, 59))
                    if ts > now:
                        break
                    lam = s["rate"] * hour_weight(minute / 60, s["type"]) * weekend * trend * noise
                    for _ in range(int(lam) + (rng.random() < lam % 1)):
                        lines = build_order(products, s["max_items"], rng)
                        channel = "Online" if rng.random() < 0.3 else "In-store"
                        insert_order(conn, store_id, ts, lines, channel, update_stock=False)

            # --- inventory: enough stock for most items, a couple running low today
            today = now.strftime("%Y-%m-%d 00:00:00")
            sold_today = dict(conn.execute(
                """SELECT oi.product_id, SUM(oi.quantity) FROM order_items oi
                   JOIN orders o ON o.order_id = oi.order_id
                   WHERE o.store_id = ? AND o.created_at >= ? GROUP BY oi.product_id""",
                (store_id, today),
            ).fetchall())
            low = set(rng.sample([p[0] for p in products], 2))
            for pid, _price, _w in products:
                sold = sold_today.get(pid, 0)
                stock = rng.randint(2, 8) if pid in low else int(sold * rng.uniform(0.8, 2.5)) + rng.randint(25, 60)
                conn.execute(
                    "INSERT INTO inventory (product_id, stock, updated_at) VALUES (?, ?, ?)",
                    (pid, stock, now.strftime(FMT)),
                )
            print(f"Seeded {s['name']}")

    with transaction() as conn:
        n = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    print(f"Done: {n:,} orders in {DB_PATH.name}")


if __name__ == "__main__":
    seed(reset="--reset" in sys.argv)
