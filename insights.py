"""The 'AI' layer: forecasting, anomaly detection, written insights and Q&A.

- End-of-day forecast: today's revenue so far divided by the share of a normal
  day's revenue that usually comes in by this hour (from 4 weeks of history).
- 7-day forecast: scikit-learn linear regression on trend + weekday pattern.
- Anomalies: compares the last 15 minutes with the typical rate for this hour.
- Q&A: matches the question to an intent and answers from SQL results.
"""
import re
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

import queries as q


def end_of_day_forecast(store_id: int, now: datetime) -> float:
    so_far = q.kpis(store_id, now)["revenue"]
    profile = q.avg_hourly_profile(store_id, now)
    if profile.empty or profile["avg_revenue"].sum() == 0:
        return so_far
    hour_frac = now.hour + now.minute / 60
    done = profile.loc[profile["hour"] < now.hour, "avg_revenue"].sum()
    cur = profile.loc[profile["hour"] == now.hour, "avg_revenue"].sum() * (hour_frac - now.hour)
    share = (done + cur) / profile["avg_revenue"].sum()
    if share < 0.05:  # too early in the day to trust the ratio
        return profile["avg_revenue"].sum()
    return so_far / min(share, 1.0)


def weekly_forecast(store_id: int, now: datetime, horizon: int = 7) -> pd.DataFrame:
    """Fit revenue ~ trend + day-of-week and predict the next `horizon` days."""
    hist = q.daily_revenue(store_id, now)
    if len(hist) < 14:
        return pd.DataFrame(columns=["day", "revenue", "kind"])
    hist["day"] = pd.to_datetime(hist["day"])

    def features(days: pd.Series, start: pd.Timestamp) -> np.ndarray:
        t = (days - start).dt.days.to_numpy().reshape(-1, 1)
        dow = pd.get_dummies(days.dt.dayofweek).reindex(columns=range(7), fill_value=0).to_numpy()
        return np.hstack([t, dow])

    start = hist["day"].min()
    model = LinearRegression().fit(features(hist["day"], start), hist["revenue"])
    future = pd.Series(pd.date_range(now.date(), periods=horizon, freq="D"))
    pred = model.predict(features(future, start)).clip(min=0)

    past = hist.tail(21).assign(kind="Actual")[["day", "revenue", "kind"]]
    fut = pd.DataFrame({"day": future, "revenue": pred, "kind": "Forecast"})
    return pd.concat([past, fut], ignore_index=True)


def sales_pace(store_id: int, now: datetime) -> float | None:
    """Last 15 minutes vs the normal rate for this hour. 1.0 = normal, 2.0 = double."""
    recent = q.revenue_by_minute(store_id, now, minutes=15)["revenue"].sum()
    profile = q.avg_hourly_profile(store_id, now)
    row = profile.loc[profile["hour"] == now.hour, "avg_revenue"]
    if row.empty or row.iloc[0] == 0:
        return None
    return recent / (row.iloc[0] / 4)


def _pct(a: float, b: float) -> str:
    if not b:
        return "n/a"
    p = (a / b - 1) * 100
    return f"{'up' if p >= 0 else 'down'} {abs(p):.0f}%"


def generate_insights(store_id: int, now: datetime) -> list[str]:
    k = q.kpis(store_id, now)
    prods = q.product_performance(store_id, now)
    out = []

    if k["revenue"] > 0 and not prods.empty:
        top = prods.iloc[0]
        out.append(f"{top['product']} is your best seller today — {top['revenue_today'] / k['revenue']:.0%} of revenue.")

    fc = end_of_day_forecast(store_id, now)
    cmp = f" Revenue is {_pct(k['revenue'], k['revenue_yday'])} versus the same time yesterday." if k["revenue_yday"] else ""
    out.append(f"Projected to close at ${fc:,.0f} today.{cmp}")

    low = prods[prods["status"] != "OK"].sort_values("hours_left", na_position="last")
    if not low.empty:
        r = low.iloc[0]
        if r["stock"] == 0:
            out.append(f"{r['product']} is sold out — restock now to avoid lost sales.")
        elif pd.notna(r["hours_left"]):
            out.append(f"Restock {r['product']}: {int(r['stock'])} left, about {r['hours_left']:.1f} hours at today's pace.")
        else:
            out.append(f"{r['product']} is below its reorder level ({int(r['stock'])} left).")

    pace = sales_pace(store_id, now)
    if pace is not None and pace > 1.5:
        out.append(f"Sales are running {pace:.1f}× the normal rate for this hour — consider extra staff at checkout.")
    elif pace is not None and pace < 0.5:
        out.append("Sales are slower than usual for this hour — a good moment for a flash promotion.")
    else:
        peak = q.peak_hour_today(store_id, now)
        if peak:
            out.append(f"Busiest hour so far: {_hour(peak[0])} with ${peak[1]:,.0f} in sales.")
    return out


def _hour(h: int) -> str:
    return f"{(h + 11) % 12 + 1}{'pm' if h >= 12 else 'am'}"


INTENTS = [
    ("restock", r"restock|stock|inventory|sold out|running low"),
    ("forecast", r"forecast|predict|projection|end of day|close|tomorrow|next week"),
    ("top", r"best|top product|popular|selling|seller"),
    ("category", r"categor"),
    ("peak", r"busy|busiest|peak|hour|staff"),
    ("aov", r"average|aov|basket"),
    ("compare", r"yesterday|compare|vs|versus|growth"),
    ("orders", r"order"),
    ("revenue", r"revenue|sales|money|made|earn|income"),
]


def answer(question: str, store_id: int, now: datetime) -> str:
    """Answer a plain-English question using SQL results."""
    text = (question or "").lower()
    intent = next((name for name, pat in INTENTS if re.search(pat, text)), None)
    k = q.kpis(store_id, now)

    if intent == "restock":
        low = q.product_performance(store_id, now)
        low = low[low["status"] != "OK"]
        if low.empty:
            return "Everything is above its reorder level right now."
        return "Restock soon: " + ", ".join(f"{r.product} ({int(r.stock)} left)" for r in low.itertuples()) + "."
    if intent == "forecast":
        wk = weekly_forecast(store_id, now)
        nxt = wk[wk["kind"] == "Forecast"]
        tail = f" Next 7 days: about ${nxt['revenue'].sum():,.0f} in total." if not nxt.empty else ""
        return f"Today should close around ${end_of_day_forecast(store_id, now):,.0f} (${k['revenue']:,.2f} so far).{tail}"
    if intent == "top":
        p = q.product_performance(store_id, now).head(3)
        return "Top sellers today: " + "; ".join(f"{r.product} — {int(r.units_today)} sold, ${r.revenue_today:,.0f}" for r in p.itertuples()) + "."
    if intent == "category":
        c = q.category_revenue_today(store_id, now)
        if c.empty:
            return "No sales yet today."
        r = c.iloc[0]
        return f"{r['category']} leads with ${r['revenue']:,.0f} ({r['revenue'] / c['revenue'].sum():.0%} of today's sales)."
    if intent == "peak":
        peak = q.peak_hour_today(store_id, now)
        return f"Your busiest hour today was {_hour(peak[0])} with ${peak[1]:,.0f}." if peak else "No sales yet today."
    if intent == "aov":
        return f"The average order today is ${k['aov']:,.2f} across {k['orders']:,} orders."
    if intent == "compare":
        return (f"Revenue is {_pct(k['revenue'], k['revenue_yday'])} and orders are "
                f"{_pct(k['orders'], k['orders_yday'])} versus the same time yesterday.")
    if intent == "orders":
        return f"{k['orders']:,} orders so far today ({k['items']:,} items)."
    if intent == "revenue":
        return f"You've made ${k['revenue']:,.2f} today from {k['orders']:,} orders."
    return "Try asking about revenue, orders, best sellers, categories, restocking, busiest hours, forecasts or comparisons with yesterday."
