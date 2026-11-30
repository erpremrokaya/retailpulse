"""RetailPulse AI — live retail sales dashboard.

Run:   python seed.py      (first time only: builds the database)
       python app.py       (opens on http://127.0.0.1:8050)
"""
import os
import time
from datetime import datetime

import plotly.graph_objects as go
from dash import ALL, Dash, Input, Output, State, ctx, dash_table, dcc, html, no_update

import insights
import queries as q
from db import DB_PATH, init_schema
from seed import seed
from simulator import start_background
from square_client import load_env_file

load_env_file()
DEMO = os.environ.get("RETAILPULSE_DEMO", "1") == "1"            # 0 = real data only (no demo stores)

SKY, INK, MUTE, GRID = "#38bdf8", "#0a0a0a", "#5b6875", "#e2e9ef"

if not DB_PATH.exists():
    seed() if DEMO else init_schema()
if q.stores().empty:
    raise SystemExit("No stores yet. Run `python square_sync.py` (or import_csv.py) first, then start the app.")

app = Dash(__name__, title="RetailPulse AI")
server = app.server  # for gunicorn / cloud deployment


def kpi(label, value, note, note_class="note"):
    return html.Div([html.Span(label), html.B(value), html.Em(note, className=note_class)], className="kpi")


def card(title, subtitle, *children, cls="card"):
    return html.Div([html.H2(title), html.P(subtitle, className="sub"), *children], className=cls)


def base_layout(fig, height=300):
    fig.update_layout(
        height=height, margin=dict(l=10, r=10, t=10, b=10), paper_bgcolor="white", plot_bgcolor="white",
        font=dict(family="Inter, system-ui, sans-serif", color=INK, size=13), showlegend=False,
        hoverlabel=dict(bgcolor="white"),
    )
    fig.update_xaxes(showgrid=False, linecolor=GRID, tickfont=dict(color=MUTE))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, tickfont=dict(color=MUTE))
    return fig


stores = q.stores()
SUGGESTIONS = ["What's today's revenue?", "Best seller?", "What needs restocking?",
               "Forecast for today?", "Busiest hour?", "Compare with yesterday"]

app.layout = html.Div([
    html.Header([
        html.Div([html.Div("R", className="logo"),
                  html.Div([html.H1("RetailPulse AI"), html.Small("Live sales dashboard for any retailer")])],
                 className="brand"),
        html.Div([html.Span(className="dot"), html.Span(id="clock")], id="live-badge", className="live on"),
        dcc.Dropdown(id="store", options=[{"label": r.name, "value": r.store_id} for r in stores.itertuples()],
                     value=int(stores.store_id.iloc[0]), clearable=False, className="store-select"),
        html.Button("Pause live", id="pause", className="btn"),
    ], className="top"),

    html.Main([
        html.Div(id="kpis", className="kpis"),
        html.Div([
            card("Live revenue", "Revenue per minute, last 60 minutes — refreshes automatically",
                 dcc.Graph(id="live-chart", config={"displayModeBar": False})),
            card("AI insights", "Generated from your sales data on every refresh",
                 html.Ul(id="insights", className="ins"),
                 html.Div([dcc.Input(id="question", placeholder="Ask about your sales…", debounce=False, className="ask-input"),
                           html.Button("Ask", id="ask", className="btn primary")], className="ask"),
                 html.Div([html.Button(s, id={"type": "sugg", "i": i}, className="chip") for i, s in enumerate(SUGGESTIONS)],
                          className="chips"),
                 html.P(id="answer", className="answer"), cls="card ai"),
        ], className="row2"),
        html.Div([
            card("Today by hour", "Today's revenue (bars) vs your average day over the last 4 weeks (line)",
                 dcc.Graph(id="hour-chart", config={"displayModeBar": False})),
            card("7-day forecast", "Daily revenue — last 3 weeks actual, next 7 days predicted (linear regression)",
                 dcc.Graph(id="forecast-chart", config={"displayModeBar": False})),
        ], className="row3"),
        html.Div([
            card("Sales by category", "Share of today's revenue",
                 dcc.Graph(id="cat-chart", config={"displayModeBar": False})),
            card("Update stock", "Record a delivery or type in an exact shelf count",
                 html.Div(id="low-list"),
                 dcc.RadioItems(id="stock-mode", value="add", inline=True, className="mode",
                                options=[{"label": " Add a delivery", "value": "add"},
                                         {"label": " Set exact count", "value": "set"}]),
                 html.Div([dcc.Dropdown(id="restock-product", placeholder="Choose a product", className="restock-select"),
                           html.Label(["Units", dcc.Input(id="restock-qty", type="number", min=0, value=50, className="qty")]),
                           html.Label(["Reorder at", dcc.Input(id="reorder-level", type="number", min=0, placeholder="keep", className="qty")]),
                           html.Button("Save", id="restock", className="btn primary")], className="restock-row"),
                 html.P(id="restock-msg", className="answer"),
                 html.P("Counting everything? Fill a spreadsheet and run: python stock_count.py counts.csv --store \"Store name\"",
                        className="note")),
        ], className="row3"),
        html.Div([
            card("Products & inventory", "Today's sales and current stock",
                 dash_table.DataTable(id="products", page_size=10, sort_action="native", style_as_list_view=True,
                                      style_table={"overflowX": "auto"}, style_cell={"fontFamily": "Inter", "padding": "8px"})),
            card("Live orders", "Most recent first",
                 dash_table.DataTable(id="orders", style_as_list_view=True, style_table={"overflowX": "auto"},
                                      style_cell={"fontFamily": "Inter", "padding": "8px", "whiteSpace": "normal", "textAlign": "left"})),
        ], className="row3"),
        html.P("Data sources: simulator.py (demo), square_sync.py (live Square sales) or import_csv.py (any CSV export).",
               className="note"),
    ]),
    dcc.Interval(id="tick", interval=int(os.environ.get("RETAILPULSE_REFRESH_MS", 5000))),
])


@app.callback(
    Output("kpis", "children"), Output("live-chart", "figure"), Output("hour-chart", "figure"),
    Output("cat-chart", "figure"), Output("insights", "children"), Output("products", "data"),
    Output("products", "columns"), Output("products", "style_data_conditional"),
    Output("orders", "data"), Output("orders", "columns"), Output("clock", "children"),
    Output("low-list", "children"), Output("restock-product", "options"),
    Input("tick", "n_intervals"), Input("store", "value"),
)
def refresh(_n, store_id):
    now = datetime.now()
    k = q.kpis(store_id, now)
    fc = insights.end_of_day_forecast(store_id, now)
    prods = q.product_performance(store_id, now)
    low = prods[prods["status"] != "OK"]

    def delta(a, b):
        if not b:
            return "—", "note"
        p = (a / b - 1) * 100
        return f"{'▲' if p >= 0 else '▼'} {abs(p):.1f}% vs same time yesterday", "up" if p >= 0 else "down"

    kpis = [
        kpi("Revenue today", f"${k['revenue']:,.2f}", *delta(k["revenue"], k["revenue_yday"])),
        kpi("Orders", f"{k['orders']:,}", *delta(k["orders"], k["orders_yday"])),
        kpi("Avg order value", f"${k['aov']:,.2f}", f"{k['items']:,} items sold"),
        kpi("Forecast by close", f"${fc:,.0f}", "AI projection from your usual daily pattern"),
        kpi("Low-stock items", f"{len(low)}", "Needs restock" if len(low) else "All stocked", "warn" if len(low) else "up"),
    ]

    # Live per-minute revenue
    m = q.revenue_by_minute(store_id, now)
    live = go.Figure(go.Scatter(x=m["minute"].str[11:], y=m["revenue"], mode="lines", line=dict(color=SKY, width=3, shape="spline"),
                                fill="tozeroy", fillcolor="rgba(56,189,248,.15)", hovertemplate="%{x}<br>$%{y:,.2f}<extra></extra>"))
    live.add_trace(go.Scatter(x=[m["minute"].str[11:].iloc[-1]], y=[m["revenue"].iloc[-1]], mode="markers", marker=dict(color=SKY, size=10)))
    base_layout(live, 400).update_yaxes(tickprefix="$")
    live.update_xaxes(nticks=6)

    # Today by hour vs average day
    h = q.revenue_by_hour_today(store_id, now)
    prof = q.avg_hourly_profile(store_id, now)
    hour_fig = go.Figure(go.Bar(x=h["hour"], y=h["revenue"], marker_color=SKY, name="Today", hovertemplate="%{x}:00 — $%{y:,.0f}<extra>Today</extra>"))
    hour_fig.add_trace(go.Scatter(x=prof["hour"], y=prof["avg_revenue"], mode="lines+markers", line=dict(color=INK, width=2, dash="dot"),
                                  marker=dict(size=5), name="Average day", hovertemplate="%{x}:00 — $%{y:,.0f}<extra>Average</extra>"))
    base_layout(hour_fig, 280).update_yaxes(tickprefix="$")
    hour_fig.update_xaxes(tickmode="array", tickvals=list(range(0, 24, 2)), ticktext=[insights._hour(x) for x in range(0, 24, 2)])

    # Category share
    c = q.category_revenue_today(store_id, now).sort_values("revenue")
    cat_fig = go.Figure(go.Bar(x=c["revenue"], y=c["category"], orientation="h", marker_color=SKY,
                               text=[f"${v:,.0f}" for v in c["revenue"]], textposition="outside", cliponaxis=False,
                               hovertemplate="%{y}: $%{x:,.0f}<extra></extra>"))
    base_layout(cat_fig, 260).update_xaxes(showticklabels=False, showgrid=False)
    cat_fig.update_layout(margin=dict(l=10, r=60, t=10, b=10))

    # Product table
    table = prods.assign(price=prods["price"].map("${:,.2f}".format),
                         revenue_today=prods["revenue_today"].map("${:,.0f}".format),
                         hours_left=prods["hours_left"].map(lambda v: "—" if v is None or v != v else f"{v:.1f} h"))
    cols = [("product", "Product"), ("units_today", "Sold"), ("revenue_today", "Revenue"),
            ("stock", "Stock"), ("hours_left", "Stock lasts"), ("status", "Status")]
    prod_cols = [{"name": n, "id": i} for i, n in cols]
    prod_style = [
        {"if": {"filter_query": '{status} = "Low"', "column_id": "status"}, "color": "#b45309", "fontWeight": 600},
        {"if": {"filter_query": '{status} = "Sold out"', "column_id": "status"}, "color": "#dc2626", "fontWeight": 600},
        {"if": {"filter_query": '{status} = "OK"', "column_id": "status"}, "color": "#15803d"},
    ]

    o = q.recent_orders(store_id)
    o["total"] = o["total"].map("${:,.2f}".format)
    order_cols = [{"name": n, "id": i} for i, n in [("time", "Time"), ("items", "Items"), ("channel", "Channel"), ("total", "Total")]]

    low_list = (html.Ul([html.Li(f"{r.product} — {int(r.stock)} left") for r in low.itertuples()], className="low")
                if not low.empty else html.P("Everything is above its reorder level.", className="note"))
    options = [{"label": f"{r.product} ({int(r.stock)} in stock)", "value": int(r.product_id)} for r in prods.itertuples()]

    return (kpis, live, hour_fig, cat_fig, [html.Li(t) for t in insights.generate_insights(store_id, now)],
            table[[c for c, _ in cols]].to_dict("records"), prod_cols, prod_style,
            o.to_dict("records"), order_cols, f"Live · {now:%I:%M:%S %p}".replace(" 0", " "), low_list, options)


@app.callback(Output("forecast-chart", "figure"), Input("store", "value"), Input("tick", "n_intervals"))
def forecast(store_id, n):
    if n and n % 20:  # the model only needs refitting about once a minute
        return no_update
    wk = insights.weekly_forecast(store_id, datetime.now())
    fig = go.Figure()
    for kind, color, dash in [("Actual", SKY, None), ("Forecast", INK, "dash")]:
        d = wk[wk["kind"] == kind]
        fig.add_trace(go.Scatter(x=d["day"], y=d["revenue"], mode="lines+markers", name=kind,
                                 line=dict(color=color, width=2.5, dash=dash), marker=dict(size=6),
                                 hovertemplate="%{x|%a %b %d}: $%{y:,.0f}<extra>" + kind + "</extra>"))
    base_layout(fig, 280).update_yaxes(tickprefix="$")
    return fig


@app.callback(Output("answer", "children"), Output("question", "value"),
              Input("ask", "n_clicks"), Input("question", "n_submit"), Input({"type": "sugg", "i": ALL}, "n_clicks"),
              State("question", "value"), State("store", "value"), prevent_initial_call=True)
def ask(_c, _s, _sugg, question, store_id):
    trig = ctx.triggered_id
    if isinstance(trig, dict):
        question = SUGGESTIONS[trig["i"]]
    if not question:
        return no_update, no_update
    return insights.answer(question, store_id, datetime.now()), question


@app.callback(Output("restock-msg", "children"), Input("restock", "n_clicks"),
              State("stock-mode", "value"), State("restock-product", "value"), State("restock-qty", "value"),
              State("reorder-level", "value"), prevent_initial_call=True)
def save_stock(_n, mode, product_id, qty, reorder):
    if not product_id or qty is None or qty < 0 or (mode == "add" and qty == 0):
        return "Choose a product and enter a number of units first."
    now = datetime.now()
    if mode == "set":
        q.set_stock(int(product_id), int(qty), now, None if reorder is None else int(reorder))
        msg = f"Stock set to {int(qty)} units."
    else:
        q.restock(int(product_id), int(qty), now)
        if reorder is not None:
            q.set_stock(int(product_id), int(q.query_one("SELECT stock FROM inventory WHERE product_id = ?", (int(product_id),))[0]), now, int(reorder))
        msg = f"Added {int(qty)} units."
    if reorder is not None:
        msg += f" Reorder level is now {int(reorder)}."
    return msg + " The dashboard updates within 3 seconds."


@app.callback(Output("tick", "disabled"), Output("pause", "children"), Output("live-badge", "className"),
              Input("pause", "n_clicks"), prevent_initial_call=True)
def toggle(n):
    paused = bool(n % 2)
    return paused, "Resume live" if paused else "Pause live", "live off" if paused else "live on"


def start_background_jobs():
    """Start the demo simulator and/or live Square sync. Runs under `python app.py` and under gunicorn."""
    if os.environ.get("RETAILPULSE_SIMULATE", "1" if DEMO else "0") == "1":
        start_background()
    if os.environ.get("RETAILPULSE_SQUARE_SYNC") == "1":  # keep pulling new Square orders while the app runs
        import threading
        import square_sync
        from square_client import SquareClient

        def _loop():
            client = SquareClient()
            while True:
                try:
                    square_sync.sync_once(client, 30, 100, os.environ.get("RETAILPULSE_SQUARE_INVENTORY") == "1")
                except Exception as exc:
                    print("Square sync error:", exc)
                time.sleep(60)
        threading.Thread(target=_loop, daemon=True).start()


start_background_jobs()

if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=int(os.environ.get("PORT", 8050)))
