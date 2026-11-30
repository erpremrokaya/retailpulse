-- RetailPulse database schema
-- Works on SQLite (default) and PostgreSQL with minor type changes
-- (INTEGER PRIMARY KEY -> SERIAL, TEXT timestamps -> TIMESTAMP).

CREATE TABLE IF NOT EXISTS stores (
    store_id    INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL,
    store_type  TEXT    NOT NULL,          -- grocery, fashion, electronics, cafe ...
    open_hour   INTEGER NOT NULL DEFAULT 9,
    close_hour  INTEGER NOT NULL DEFAULT 21,
    external_id TEXT UNIQUE                -- e.g. Square location ID
);

CREATE TABLE IF NOT EXISTS products (
    product_id    INTEGER PRIMARY KEY,
    store_id      INTEGER NOT NULL REFERENCES stores(store_id),
    name          TEXT    NOT NULL,
    category      TEXT    NOT NULL,
    price         REAL    NOT NULL CHECK (price >= 0),
    reorder_level INTEGER NOT NULL DEFAULT 10,
    external_id   TEXT                     -- e.g. Square catalog variation ID
);

CREATE TABLE IF NOT EXISTS inventory (
    product_id  INTEGER PRIMARY KEY REFERENCES products(product_id),
    stock       INTEGER NOT NULL CHECK (stock >= 0),
    updated_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id    INTEGER PRIMARY KEY,
    store_id    INTEGER NOT NULL REFERENCES stores(store_id),
    created_at  TEXT    NOT NULL,           -- 'YYYY-MM-DD HH:MM:SS', store local time
    channel     TEXT    NOT NULL CHECK (channel IN ('In-store', 'Online')),
    total       REAL    NOT NULL,
    external_id TEXT UNIQUE                -- e.g. Square order ID (prevents duplicates)
);

CREATE TABLE IF NOT EXISTS order_items (
    order_item_id INTEGER PRIMARY KEY,
    order_id      INTEGER NOT NULL REFERENCES orders(order_id),
    product_id    INTEGER NOT NULL REFERENCES products(product_id),
    quantity      INTEGER NOT NULL CHECK (quantity > 0),
    unit_price    REAL    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_store_time ON orders(store_id, created_at);
CREATE INDEX IF NOT EXISTS idx_items_order       ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_items_product     ON order_items(product_id);
CREATE INDEX IF NOT EXISTS idx_products_store    ON products(store_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_products_ext ON products(store_id, external_id);
