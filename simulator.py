"""Point-of-sale simulator.

Writes realistic orders into the database so the dashboard has live data.
In a real deployment this file is replaced by a POS integration
(Square / Shopify / Clover webhooks) that inserts the same rows.

Run on its own:  python simulator.py
"""
import math
import random
import threading
import time
from datetime import datetime

from db import connect, transaction

FMT = "%Y-%m-%d %H:%M:%S"


def hour_weight(hour: float, store_type: str) -> float:
    """Shape of a typical day: lunch peak and evening peak (morning peak for cafés)."""
    if store_type == "cafe":
        return 0.4 + 1.6 * math.exp(-((hour - 8.5) ** 2) / 2) + 0.7 * math.exp(-((hour - 13) ** 2) / 2)
    return 0.45 + math.exp(-((hour - 12.5) ** 2) / 3) + 0.9 * math.exp(-((hour - 18) ** 2) / 2.5)


def load_store_products(conn, store_id: int):
    rows = conn.execute(
        "SELECT p.product_id, p.price FROM products p WHERE p.store_id = ? ORDER BY p.product_id",
        (store_id,),
    ).fetchall()
    # Earlier products in the catalog sell more often (a simple popularity curve)
    return [(pid, price, 1 / (1 + i * 0.2)) for i, (pid, price) in enumerate(rows)]


def build_order(products, max_items: int, rng: random.Random, in_stock=None):
    """Pick products (weighted by popularity) and quantities for one basket."""
    candidates = [p for p in products if in_stock is None or in_stock.get(p[0], 0) > 0]
    if not candidates:
        return []
    basket = {}
    for _ in range(rng.randint(1, max_items)):
        pid, price, _w = rng.choices(candidates, weights=[c[2] for c in candidates])[0]
        qty = 1 if max_items <= 3 else rng.choice([1, 1, 1, 2, 2, 3])
        if in_stock is not None:
            qty = min(qty, in_stock[pid] - basket.get(pid, (0, 0))[0])
            if qty <= 0:
                continue
        basket[pid] = (basket.get(pid, (0, price))[0] + qty, price)
    return [(pid, q, price) for pid, (q, price) in basket.items()]


def insert_order(conn, store_id: int, ts: datetime, lines, channel: str, update_stock: bool) -> int:
    total = round(sum(q * price for _pid, q, price in lines), 2)
    cur = conn.execute(
        "INSERT INTO orders (store_id, created_at, channel, total) VALUES (?, ?, ?, ?)",
        (store_id, ts.strftime(FMT), channel, total),
    )
    order_id = cur.lastrowid
    conn.executemany(
        "INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (?, ?, ?, ?)",
        [(order_id, pid, q, price) for pid, q, price in lines],
    )
    if update_stock:
        conn.executemany(
            "UPDATE inventory SET stock = stock - ?, updated_at = ? WHERE product_id = ?",
            [(q, ts.strftime(FMT), pid) for pid, q, _price in lines],
        )
    return order_id


def simulate_tick(rng: random.Random) -> int:
    """Create live orders for every open store. Returns how many orders were written."""
    now = datetime.now()
    written = 0
    with transaction() as conn:
        stores = conn.execute(
            "SELECT store_id, store_type, open_hour, close_hour FROM stores"
        ).fetchall()
        for store_id, store_type, open_h, close_h in stores:
            hour = now.hour + now.minute / 60
            # Outside opening hours we still trickle orders so the demo stays alive
            factor = hour_weight(hour, store_type) if open_h <= hour < close_h else 0.6
            base = {"grocery": 0.55, "fashion": 0.18, "electronics": 0.12, "cafe": 0.9}.get(store_type, 0.3)
            expected = base * factor * (TICK_SECONDS / 60) * SPEEDUP
            n = sum(1 for _ in range(10) if rng.random() < expected / 10)
            if not n:
                continue
            products = load_store_products(conn, store_id)
            stock = dict(conn.execute(
                "SELECT i.product_id, i.stock FROM inventory i JOIN products p USING (product_id) WHERE p.store_id = ?",
                (store_id,),
            ).fetchall())
            max_items = {"grocery": 6, "fashion": 3, "electronics": 2, "cafe": 4}.get(store_type, 3)
            for _ in range(n):
                lines = build_order(products, max_items, rng, stock)
                if not lines:
                    break
                for pid, q, _p in lines:
                    stock[pid] -= q
                channel = "Online" if rng.random() < 0.3 else "In-store"
                insert_order(conn, store_id, now, lines, channel, update_stock=True)
                written += 1
    return written


TICK_SECONDS = 2
SPEEDUP = 15  # demo runs faster than real life so you can watch it move


def run_forever(stop: threading.Event | None = None) -> None:
    rng = random.Random()
    while stop is None or not stop.is_set():
        try:
            simulate_tick(rng)
        except Exception as exc:  # keep the simulator alive if one tick fails
            print("simulator error:", exc)
        time.sleep(TICK_SECONDS)


def start_background() -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=run_forever, args=(stop,), daemon=True).start()
    return stop


if __name__ == "__main__":
    print("Simulating live orders. Press Ctrl+C to stop.")
    try:
        run_forever()
    except KeyboardInterrupt:
        pass
