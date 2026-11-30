"""Enter a full stock count from a spreadsheet.

1. Make a template with every product and its current stock:
       python stock_count.py --template --store "Joe's Café"
   This writes stock_count_template.csv (open it in Excel or Google Sheets).
2. Type the real counts in the `stock` column (and optionally change `reorder_level`), save as CSV.
3. Load it:
       python stock_count.py stock_count_template.csv --store "Joe's Café"
"""
import argparse
from datetime import datetime

import pandas as pd

from db import query_df, transaction

FMT = "%Y-%m-%d %H:%M:%S"


def find_store(name: str) -> int:
    stores = query_df("SELECT store_id, name FROM stores")
    match = stores[stores["name"].str.lower() == name.lower()]
    if match.empty:
        raise SystemExit(f"Store '{name}' not found. Stores: {', '.join(stores['name'])}")
    return int(match["store_id"].iloc[0])


def write_template(store_id: int, path: str) -> None:
    df = query_df(
        """SELECT p.name AS product, p.category, i.stock, p.reorder_level
           FROM products p JOIN inventory i USING (product_id)
           WHERE p.store_id = ? ORDER BY p.category, p.name""",
        (store_id,),
    )
    df.to_csv(path, index=False)
    print(f"Wrote {len(df)} products to {path}. Fill in the stock column, then load it back.")


def load_counts(store_id: int, path: str) -> None:
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    if not {"product", "stock"} <= set(df.columns):
        raise SystemExit("The CSV needs at least two columns: product, stock")
    df["stock"] = pd.to_numeric(df["stock"], errors="coerce")
    if "reorder_level" in df.columns:
        df["reorder_level"] = pd.to_numeric(df["reorder_level"], errors="coerce")
    bad = df[df["stock"].isna() | (df["stock"] < 0)]
    df = df.drop(bad.index)

    products = query_df("SELECT product_id, lower(name) AS key FROM products WHERE store_id = ?", (store_id,))
    df["key"] = df["product"].astype(str).str.strip().str.lower()
    merged = df.merge(products, on="key", how="left")
    unknown = merged[merged["product_id"].isna()]
    merged = merged.dropna(subset=["product_id"])

    now = datetime.now().strftime(FMT)
    with transaction() as conn:
        conn.executemany("UPDATE inventory SET stock = ?, updated_at = ? WHERE product_id = ?",
                         [(int(r.stock), now, int(r.product_id)) for r in merged.itertuples()])
        if "reorder_level" in merged.columns:
            rl = merged.dropna(subset=["reorder_level"])
            conn.executemany("UPDATE products SET reorder_level = ? WHERE product_id = ?",
                             [(int(r.reorder_level), int(r.product_id)) for r in rl.itertuples()])

    print(f"Updated stock for {len(merged)} product(s).")
    if len(bad):
        print(f"Skipped {len(bad)} row(s) with a missing or negative stock number.")
    if len(unknown):
        print("Not found (check spelling): " + ", ".join(unknown["product"].astype(str)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="?", default="stock_count_template.csv")
    ap.add_argument("--store", required=True)
    ap.add_argument("--template", action="store_true", help="write a template CSV instead of loading one")
    args = ap.parse_args()
    store_id = find_store(args.store)
    write_template(store_id, args.csv) if args.template else load_counts(store_id, args.csv)


if __name__ == "__main__":
    main()
