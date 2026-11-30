"""Database connection helpers.

SQLite is used by default so the project runs with zero setup.
Set RETAILPULSE_DB to choose another file path.
"""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("RETAILPULSE_DB", BASE_DIR / "retailpulse.db"))
SCHEMA_PATH = BASE_DIR / "sql" / "schema.sql"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")  # lets the dashboard read while the simulator writes
    return conn


@contextmanager
def transaction():
    """Open a connection, commit on success, roll back on error."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema() -> None:
    with transaction() as conn:
        # Older databases (created before the Square connector) lack external_id columns: add them first
        for table in ("stores", "products", "orders"):
            exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
            if exists and "external_id" not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN external_id TEXT")
        conn.executescript(SCHEMA_PATH.read_text())
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_stores_ext ON stores(external_id)")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_ext ON orders(external_id)")


def query_df(sql: str, params: tuple | dict = ()) -> pd.DataFrame:
    """Run a SELECT and return a pandas DataFrame."""
    conn = connect()
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


def query_one(sql: str, params: tuple | dict = ()):
    conn = connect()
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()
