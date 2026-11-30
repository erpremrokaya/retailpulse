"""Load a real retailer's sales export into RetailPulse.

Expected CSV columns (one row per line item; export from Square/Shopify/Clover or a spreadsheet):
    order_id, created_at, product, category, quantity, unit_price, channel(optional)

Usage:
    python import_csv.py sales.csv --store "My Store" --type grocery --open 8 --close 22
"""
import argparse
from datetime import datetime

import pandas as pd

from db import init_schema, transaction

FMT = "%Y-%m-%d %H:%M:%S"
REQUIRED = {"order_id", "created_at", "product", "category", "quantity", "unit_price"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--store", required=True)
    ap.add_argument("--type", default="retail")
    ap.add_argument("--open", type=int, default=9)
    ap.add_argument("--close", type=int, default=21)
    ap.add_argument("--stock", type=int, default=100, help="starting stock for every product")
    args = ap.parse_args()

    df = pd.read_csv(args.csv)
    df.columns = [c.strip().lower() for c in df.columns]
    missing = REQUIRED - set(df.columns)
    if missing:
        raise SystemExit(f"CSV is missing columns: {', '.join(sorted(missing))}")

    # Clean: parse dates, drop bad rows, normalise text
    df["created_at"] = pd.to_datetime(df["created_at"], errors="coerce")
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce")
    df["unit_price"] = pd.to_numeric(df["unit_price"], errors="coerce")
    before = len(df)
    df = df.dropna(subset=["created_at", "quantity", "unit_price", "product"])
    df = df[(df["quantity"] > 0) & (df["unit_price"] >= 0)]
    df["product"] = df["product"].astype(str).str.strip()
    df["category"] = df["category"].fillna("Other").astype(str).str.strip()
    df["channel"] = df.get("channel", "In-store")
    df["channel"] = df["channel"].where(df["channel"].isin(["In-store", "Online"]), "In-store")
    print(f"Validated {len(df):,} of {before:,} rows ({before - len(df):,} dropped).")

    init_schema()
    now = datetime.now().strftime(FMT)
    with transaction() as conn:
        store_id = conn.execute(
            "INSERT INTO stores (name, store_type, open_hour, close_hour) VALUES (?, ?, ?, ?)",
            (args.store, args.type, args.open, args.close),
        ).lastrowid

        products = df.groupby(["product", "category"], as_index=False)["unit_price"].median()
        ids = {}
        for r in products.itertuples():
            pid = conn.execute(
                "INSERT INTO products (store_id, name, category, price, reorder_level) VALUES (?, ?, ?, ?, ?)",
                (store_id, r.product, r.category, float(r.unit_price), 10),
            ).lastrowid
            ids[r.product] = pid
            conn.execute("INSERT INTO inventory (product_id, stock, updated_at) VALUES (?, ?, ?)", (pid, args.stock, now))

        for oid, g in df.groupby("order_id"):
            total = float((g["quantity"] * g["unit_price"]).sum())
            order_id = conn.execute(
                "INSERT INTO orders (store_id, created_at, channel, total) VALUES (?, ?, ?, ?)",
                (store_id, g["created_at"].iloc[0].strftime(FMT), g["channel"].iloc[0], round(total, 2)),
            ).lastrowid
            conn.executemany(
                "INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (?, ?, ?, ?)",
                [(order_id, ids[r.product], int(r.quantity), float(r.unit_price)) for r in g.itertuples()],
            )
    print(f"Imported {df['order_id'].nunique():,} orders for '{args.store}' (store_id {store_id}).")


if __name__ == "__main__":
    main()
