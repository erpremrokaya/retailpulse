"""All analytics SQL lives here, one function per question the dashboard asks.

Timestamps are passed in from Python (store local time) instead of using
SQLite's 'now', which is UTC.
"""
from datetime import datetime, timedelta
from functools import lru_cache

import pandas as pd

from db import query_df, query_one, transaction

FMT = "%Y-%m-%d %H:%M:%S"


def _day_bounds(now: datetime):
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.strftime(FMT), now.strftime(FMT)


def stores() -> pd.DataFrame:
    return query_df("SELECT store_id, name, store_type, open_hour, close_hour FROM stores ORDER BY store_id")


def kpis(store_id: int, now: datetime) -> dict:
    """Revenue, orders, AOV and items sold today, compared with the same time yesterday."""
    sql = """
        SELECT COUNT(*)                 AS orders,
               COALESCE(SUM(total), 0)  AS revenue,
               COALESCE(AVG(total), 0)  AS aov
        FROM orders
        WHERE store_id = ? AND created_at BETWEEN ? AND ?
    """
    start, end = _day_bounds(now)
    y_start, y_end = _day_bounds(now - timedelta(days=1))
    today = query_one(sql, (store_id, start, end))
    yday = query_one(sql, (store_id, y_start, y_end))
    items = query_one(
        """
        SELECT COALESCE(SUM(oi.quantity), 0)
        FROM order_items oi
        JOIN orders o ON o.order_id = oi.order_id
        WHERE o.store_id = ? AND o.created_at BETWEEN ? AND ?
        """,
        (store_id, start, end),
    )[0]
    return {
        "orders": today[0], "revenue": today[1], "aov": today[2], "items": items,
        "orders_yday": yday[0], "revenue_yday": yday[1],
    }


def revenue_by_minute(store_id: int, now: datetime, minutes: int = 60) -> pd.DataFrame:
    """Live chart: revenue per minute for the last N minutes (empty minutes filled with 0)."""
    since = (now - timedelta(minutes=minutes)).strftime(FMT)
    df = query_df(
        """
        SELECT substr(created_at, 1, 16) AS minute,
               SUM(total)                AS revenue,
               COUNT(*)                  AS orders
        FROM orders
        WHERE store_id = ? AND created_at > ?
        GROUP BY minute
        ORDER BY minute
        """,
        (store_id, since),
    )
    full = pd.DataFrame({"minute": pd.date_range(now - timedelta(minutes=minutes - 1), now, freq="min").strftime("%Y-%m-%d %H:%M")})
    return full.merge(df, on="minute", how="left").fillna(0)


def revenue_by_hour_today(store_id: int, now: datetime) -> pd.DataFrame:
    start, end = _day_bounds(now)
    return query_df(
        """
        SELECT CAST(strftime('%H', created_at) AS INTEGER) AS hour,
               SUM(total) AS revenue,
               COUNT(*)   AS orders
        FROM orders
        WHERE store_id = ? AND created_at BETWEEN ? AND ?
        GROUP BY hour
        ORDER BY hour
        """,
        (store_id, start, end),
    )


def avg_hourly_profile(store_id: int, now: datetime, days: int = 28) -> pd.DataFrame:
    """Average revenue per hour over past days (excluding today) - the 'normal' day shape.
    Cached per store per day, because past days don't change."""
    return _avg_hourly_profile(store_id, now.strftime("%Y-%m-%d"), days).copy()


@lru_cache(maxsize=64)
def _avg_hourly_profile(store_id: int, day: str, days: int) -> pd.DataFrame:
    now = datetime.strptime(day, "%Y-%m-%d")
    start = (now - timedelta(days=days)).strftime("%Y-%m-%d 00:00:00")
    today = now.strftime("%Y-%m-%d 00:00:00")
    return query_df(
        """
        WITH hourly AS (
            SELECT substr(created_at, 1, 10)                    AS day,
                   CAST(strftime('%H', created_at) AS INTEGER)  AS hour,
                   SUM(total)                                   AS revenue
            FROM orders
            WHERE store_id = ? AND created_at >= ? AND created_at < ?
            GROUP BY day, hour
        )
        SELECT hour,
               SUM(revenue) * 1.0 / (SELECT COUNT(DISTINCT day) FROM hourly) AS avg_revenue
        FROM hourly
        GROUP BY hour
        ORDER BY hour
        """,
        (store_id, start, today),
    )


def daily_revenue(store_id: int, now: datetime, days: int = 60) -> pd.DataFrame:
    """Completed days only, for the forecasting model."""
    start = (now - timedelta(days=days)).strftime("%Y-%m-%d 00:00:00")
    today = now.strftime("%Y-%m-%d 00:00:00")
    return query_df(
        """
        SELECT substr(created_at, 1, 10) AS day,
               SUM(total)                AS revenue,
               COUNT(*)                  AS orders
        FROM orders
        WHERE store_id = ? AND created_at >= ? AND created_at < ?
        GROUP BY day
        ORDER BY day
        """,
        (store_id, start, today),
    )


def category_revenue_today(store_id: int, now: datetime) -> pd.DataFrame:
    start, end = _day_bounds(now)
    return query_df(
        """
        SELECT p.category,
               SUM(oi.quantity * oi.unit_price) AS revenue,
               SUM(oi.quantity)                 AS units
        FROM order_items oi
        JOIN orders   o ON o.order_id   = oi.order_id
        JOIN products p ON p.product_id = oi.product_id
        WHERE o.store_id = ? AND o.created_at BETWEEN ? AND ?
        GROUP BY p.category
        ORDER BY revenue DESC
        """,
        (store_id, start, end),
    )


def product_performance(store_id: int, now: datetime) -> pd.DataFrame:
    """Every product with today's units/revenue, current stock and hours of stock left."""
    start, end = _day_bounds(now)
    df = query_df(
        """
        SELECT p.product_id,
               p.name                                         AS product,
               p.category,
               p.price,
               i.stock,
               p.reorder_level,
               COALESCE(SUM(oi.quantity), 0)                  AS units_today,
               COALESCE(SUM(oi.quantity * oi.unit_price), 0)  AS revenue_today
        FROM products p
        JOIN inventory i ON i.product_id = p.product_id
        LEFT JOIN order_items oi ON oi.product_id = p.product_id
             AND oi.order_id IN (SELECT order_id FROM orders
                                 WHERE store_id = ? AND created_at BETWEEN ? AND ?)
        WHERE p.store_id = ?
        GROUP BY p.product_id
        ORDER BY revenue_today DESC
        """,
        (store_id, start, end, store_id),
    )
    store = query_one("SELECT open_hour FROM stores WHERE store_id = ?", (store_id,))
    hours_open = max(now.hour + now.minute / 60 - store[0], 0.5)
    rate = df["units_today"] / hours_open
    df["hours_left"] = (df["stock"] / rate.replace(0, pd.NA)).astype("Float64").round(1)
    df["status"] = "OK"
    df.loc[df["stock"] <= df["reorder_level"], "status"] = "Low"
    df.loc[df["stock"] == 0, "status"] = "Sold out"
    return df


def recent_orders(store_id: int, limit: int = 15) -> pd.DataFrame:
    """Latest orders with their items. Picks the newest orders first, then joins only those."""
    return query_df(
        """
        WITH recent AS (
            SELECT order_id, created_at, channel, total
            FROM orders
            WHERE store_id = ?
            ORDER BY created_at DESC, order_id DESC
            LIMIT ?
        )
        SELECT r.order_id,
               substr(r.created_at, 12, 8) AS time,
               GROUP_CONCAT(
                   CASE WHEN oi.quantity > 1 THEN oi.quantity || '× ' ELSE '' END || p.name,
                   ', '
               )                           AS items,
               r.channel,
               r.total
        FROM recent r
        JOIN order_items oi ON oi.order_id  = r.order_id
        JOIN products    p  ON p.product_id = oi.product_id
        GROUP BY r.order_id
        ORDER BY r.created_at DESC, r.order_id DESC
        """,
        (store_id, limit),
    )


def peak_hour_today(store_id: int, now: datetime):
    df = revenue_by_hour_today(store_id, now)
    if df.empty:
        return None
    row = df.loc[df["revenue"].idxmax()]
    return int(row["hour"]), float(row["revenue"])


def set_stock(product_id: int, count: int, now: datetime, reorder_level: int | None = None) -> None:
    """Record an exact shelf count (and optionally a new reorder level) for one product."""
    with transaction() as conn:
        conn.execute("UPDATE inventory SET stock = ?, updated_at = ? WHERE product_id = ?",
                     (count, now.strftime(FMT), product_id))
        if reorder_level is not None:
            conn.execute("UPDATE products SET reorder_level = ? WHERE product_id = ?", (reorder_level, product_id))


def restock(product_id: int, quantity: int, now: datetime) -> None:
    with transaction() as conn:
        conn.execute(
            "UPDATE inventory SET stock = stock + ?, updated_at = ? WHERE product_id = ?",
            (quantity, now.strftime(FMT), product_id),
        )
