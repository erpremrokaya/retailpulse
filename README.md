# RetailPulse AI — Live Retail Sales Dashboard

A live sales dashboard any retailer can use to track revenue, orders, inventory and trends as they happen. It also includes an AI layer that forecasts the day, flags low stock and answers questions in plain English.

**Built with:** Python · SQL (SQLite / PostgreSQL) · Pandas · Plotly Dash (Flask) · scikit-learn

![Dashboard screenshot](docs/screenshot.png)

## Features

- **Live KPIs:** today's revenue, orders, average order value and items sold, compared with the same time yesterday
- **Live revenue chart:** revenue per minute for the last hour, refreshed every 3 seconds
- **AI insights:** best seller, end-of-day forecast, restock alerts and unusual sales spikes or slowdowns
- **Ask your data:** plain-English questions ("What needs restocking?", "Compare with yesterday") answered from SQL
- **Forecasting:**
  - End-of-day forecast based on the store's normal hourly pattern over the last 4 weeks
  - 7-day revenue forecast using linear regression on trend plus day of week
- **Inventory:** stock levels and how many hours each item will last at today's pace. You can record deliveries, set exact shelf counts and reorder levels in the dashboard, or load a full count from a spreadsheet with `stock_count.py`
- **Works for any retailer:** 4 demo store types (grocery, clothing, electronics, café), and `import_csv.py` loads a real store's sales export

## How it works

```
Square API / CSV ──► SQL database ──► queries.py (analytics SQL) ──► insights.py (forecasts, AI) ──► app.py (Dash UI)
   ▲
simulator.py (demo live orders)
```

| File | Purpose |
|---|---|
| `sql/schema.sql` | Normalized schema: stores, products, inventory, orders, order_items, plus indexes |
| `db.py` | Connections, transactions, query → DataFrame helpers |
| `queries.py` | Every analytics query: KPIs, time series, CTEs, joins, aggregations |
| `insights.py` | Forecasting (scikit-learn), anomaly detection, insight text, Q&A |
| `simulator.py` | Simulated point-of-sale that writes live orders and updates stock |
| `seed.py` | Builds the database with 60 days of realistic history (~85k orders) |
| `import_csv.py` | Cleans, validates and loads a real sales CSV |
| `stock_count.py` | Full stock count from a spreadsheet (template out, counts in) |
| `square_client.py` | Square REST API client: locations, order search with pagination, inventory, retries |
| `square_sync.py` | Live sync of completed Square orders into SQL (safe to re-run) |
| `square_test_orders.py` | Creates paid test orders in the Square sandbox |
| `app.py` | Dash dashboard and callbacks |

## Run it locally

```bash
git clone https://github.com/erpremrokaya/retailpulse.git
cd retailpulse
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python seed.py          # first time only
python app.py           # open http://127.0.0.1:8050
```

The simulator starts automatically with the app. To turn it off, set `RETAILPULSE_SIMULATE=0`.

## Use your own store's data

Export line-item sales as a CSV with these columns: `order_id, created_at, product, category, quantity, unit_price, channel`. Then run:

```bash
python import_csv.py sample_data/sample_sales.csv --store "My Store" --type cafe --open 8 --close 20
```

The script validates the data, drops bad rows, normalizes text and loads everything in one transaction.

## Connect a real Square store (live)

`square_sync.py` pulls **completed orders** from the Square Orders API into the same SQL tables. Each Square location becomes a store, and products are created automatically. Re-running the script never duplicates orders.

1. Create a free account at [developer.squareup.com](https://developer.squareup.com), then create an application.
2. Copy the **Sandbox access token**, which is for testing with fake money.
3. Copy `.env.example` to `.env` and paste the token. Never upload `.env` to GitHub.
4. Run:

```bash
python square_test_orders.py --count 30   # creates paid test orders in the sandbox
python square_sync.py --days 30           # imports them into RetailPulse
python app.py                             # dashboard shows Square data, synced every minute
```

To go live with a real business, the owner authorizes your app. You then use the **production** token and set `SQUARE_ENV=production`. Add `--inventory` (or `RETAILPULSE_SQUARE_INVENTORY=1`) to copy stock counts from Square if the seller tracks inventory there.

Notes:
- Products are imported under the "Uncategorized" category.
- Refunds are not yet subtracted from revenue.
- Square times are converted to your computer's local time.

## Example SQL (from `queries.py`)

```sql
-- Average revenue per hour across past days: the shape of a "normal" day
WITH hourly AS (
    SELECT substr(created_at, 1, 10)                   AS day,
           CAST(strftime('%H', created_at) AS INTEGER) AS hour,
           SUM(total)                                  AS revenue
    FROM orders
    WHERE store_id = ? AND created_at >= ? AND created_at < ?
    GROUP BY day, hour
)
SELECT hour, SUM(revenue) * 1.0 / (SELECT COUNT(DISTINCT day) FROM hourly) AS avg_revenue
FROM hourly
GROUP BY hour
ORDER BY hour;
```

## Roadmap

- [ ] Move to PostgreSQL and add user logins, with one account per retailer
- [x] Square integration (Orders + Inventory APIs)
- [ ] Square webhooks for instant updates; Shopify and Clover connectors
- [ ] Seasonal forecasting with Prophet or ARIMA
- [ ] LLM-powered questions that turn natural language into SQL
- [ ] Deploy to AWS or Render

## Author

**Prem Rokaya** — M.S. Data Analytics, Webster University · [LinkedIn](https://www.linkedin.com/in/premrokaya) · [Portfolio](https://erpremrokaya.github.io)
