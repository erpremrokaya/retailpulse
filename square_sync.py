"""Sync real sales from Square into RetailPulse.

Each Square location becomes a RetailPulse store. Completed orders are copied
into the orders / order_items tables; products are created automatically.
Re-running is safe: orders already imported are skipped.

Usage:
    python square_sync.py                  # import the last 30 days once
    python square_sync.py --days 90        # longer history on the first run
    python square_sync.py --watch          # keep syncing every 60 seconds (live)
    python square_sync.py --watch --inventory   # also copy stock levels from Square
"""
import argparse
import time
from datetime import datetime, timedelta, timezone

from db import init_schema, transaction
from square_client import SquareClient, SquareError

FMT = "%Y-%m-%d %H:%M:%S"
OVERLAP = timedelta(minutes=10)  # re-check a small window so late-closing orders are never missed


def to_local(iso: str) -> datetime:
    """Square timestamps are UTC ('2026-11-27T18:04:11.123Z'); the dashboard uses this computer's local time."""
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)


def to_utc_iso(local: datetime) -> str:
    return local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def money(m: dict | None) -> float:
    return (m or {}).get("amount", 0) / 100  # Square stores money in cents


def product_key(li: dict) -> tuple[str, str]:
    """(external_id, display name) for a line item. Custom-amount items have no catalog ID."""
    name = li.get("name") or "Custom amount"
    variation = li.get("variation_name")
    if variation and variation.lower() not in ("regular", ""):
        name = f"{name} – {variation}"
    return li.get("catalog_object_id") or f"name:{name.lower()}", name


def channel_of(order: dict) -> str:
    source = (order.get("source") or {}).get("name", "").lower()
    ftypes = {f.get("type") for f in order.get("fulfillments", [])}
    return "Online" if ("online" in source or ftypes & {"SHIPMENT", "DELIVERY", "PICKUP"}) else "In-store"


def ensure_store(conn, location: dict) -> int:
    row = conn.execute("SELECT store_id FROM stores WHERE external_id = ?", (location["id"],)).fetchone()
    if row:
        return row[0]
    return conn.execute(
        "INSERT INTO stores (name, store_type, open_hour, close_hour, external_id) VALUES (?, ?, ?, ?, ?)",
        (location.get("name", "Square store"), "square", 8, 21, location["id"]),
    ).lastrowid


def ensure_product(conn, store_id: int, ext_id: str, name: str, price: float, default_stock: int) -> int:
    row = conn.execute("SELECT product_id FROM products WHERE store_id = ? AND external_id = ?", (store_id, ext_id)).fetchone()
    if row:
        return row[0]
    pid = conn.execute(
        "INSERT INTO products (store_id, name, category, price, reorder_level, external_id) VALUES (?, ?, ?, ?, ?, ?)",
        (store_id, name, "Uncategorized", price, 10, ext_id),
    ).lastrowid
    conn.execute("INSERT INTO inventory (product_id, stock, updated_at) VALUES (?, ?, ?)",
                 (pid, default_stock, datetime.now().strftime(FMT)))
    return pid


def import_order(conn, store_id: int, order: dict, default_stock: int, track_stock_locally: bool) -> bool:
    """Insert one Square order. Returns False if it was already imported or has no items."""
    if conn.execute("SELECT 1 FROM orders WHERE external_id = ?", (order["id"],)).fetchone():
        return False
    items = []
    for li in order.get("line_items", []):
        qty = max(1, round(float(li.get("quantity", "1"))))
        unit = money(li.get("base_price_money")) or money(li.get("gross_sales_money")) / qty
        ext_id, name = product_key(li)
        items.append((ensure_product(conn, store_id, ext_id, name, unit, default_stock), qty, unit))
    if not items:
        return False
    created = to_local(order.get("closed_at") or order["created_at"]).strftime(FMT)
    order_id = conn.execute(
        "INSERT INTO orders (store_id, created_at, channel, total, external_id) VALUES (?, ?, ?, ?, ?)",
        (store_id, created, channel_of(order), money(order.get("total_money")), order["id"]),
    ).lastrowid
    conn.executemany("INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (?, ?, ?, ?)",
                     [(order_id, pid, q, u) for pid, q, u in items])
    if track_stock_locally:
        # Only sales that happen after a product's stock was counted reduce it;
        # past orders imported on the first run must not empty the shelves.
        conn.executemany(
            "UPDATE inventory SET stock = MAX(stock - ?, 0), updated_at = ? WHERE product_id = ? AND updated_at <= ?",
            [(q, created, pid, created) for pid, q, _u in items])
    return True


def sync_once(client: SquareClient, days: int, default_stock: int, use_square_inventory: bool) -> int:
    init_schema()
    total = 0
    for loc in client.list_locations():
        with transaction() as conn:
            store_id = ensure_store(conn, loc)
            last = conn.execute(
                "SELECT MAX(created_at) FROM orders WHERE store_id = ? AND external_id IS NOT NULL", (store_id,)
            ).fetchone()[0]
        start = datetime.strptime(last, FMT) - OVERLAP if last else datetime.now() - timedelta(days=days)

        new = 0
        with transaction() as conn:
            for order in client.search_completed_orders([loc["id"]], to_utc_iso(start)):
                new += import_order(conn, store_id, order, default_stock, track_stock_locally=not use_square_inventory)

        if use_square_inventory:
            with transaction() as conn:
                ids = [r[0] for r in conn.execute(
                    "SELECT external_id FROM products WHERE store_id = ? AND external_id NOT LIKE 'name:%'", (store_id,))]
            counts = client.inventory_counts(ids, loc["id"]) if ids else {}
            with transaction() as conn:
                conn.executemany(
                    """UPDATE inventory SET stock = ?, updated_at = ?
                       WHERE product_id = (SELECT product_id FROM products WHERE store_id = ? AND external_id = ?)""",
                    [(qty, datetime.now().strftime(FMT), store_id, ext) for ext, qty in counts.items()],
                )
        print(f"{datetime.now():%H:%M:%S}  {loc.get('name')}: {new} new order(s)")
        total += new
    return total


def main() -> None:
    ap = argparse.ArgumentParser(description="Sync Square sales into RetailPulse")
    ap.add_argument("--days", type=int, default=30, help="history to import on the first run")
    ap.add_argument("--watch", action="store_true", help="keep running and sync every --every seconds")
    ap.add_argument("--every", type=int, default=60)
    ap.add_argument("--inventory", action="store_true", help="copy stock counts from Square Inventory")
    ap.add_argument("--default-stock", type=int, default=100, help="starting stock for new products when not using --inventory")
    args = ap.parse_args()

    try:
        client = SquareClient()
        print(f"Connected to Square ({client.env}).")
        while True:
            sync_once(client, args.days, args.default_stock, args.inventory)
            if not args.watch:
                break
            time.sleep(args.every)
    except SquareError as e:
        raise SystemExit(f"Square error: {e}")
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
