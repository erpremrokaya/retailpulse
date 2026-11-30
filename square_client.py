"""Minimal Square REST API client (uses `requests`, no SDK needed).

Settings come from environment variables or a `.env` file in this folder:
    SQUARE_ACCESS_TOKEN   your token from developer.squareup.com (never commit it to GitHub)
    SQUARE_ENV            sandbox (default) or production
    SQUARE_LOCATION_IDS   optional, comma-separated; default = all active locations
    SQUARE_VERSION        optional API version, default below
"""
import os
import time
from pathlib import Path

import requests

DEFAULT_VERSION = "2026-08-19"
BASE_URLS = {
    "sandbox": "https://connect.squareupsandbox.com",
    "production": "https://connect.squareup.com",
}


def load_env_file(path: Path = Path(__file__).resolve().parent / ".env") -> None:
    """Read KEY=VALUE lines from .env into os.environ (without overriding real env vars)."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


class SquareError(RuntimeError):
    pass


class SquareClient:
    def __init__(self, token: str | None = None, env: str | None = None, version: str | None = None, session=None):
        load_env_file()
        self.token = token or os.environ.get("SQUARE_ACCESS_TOKEN", "")
        self.env = (env or os.environ.get("SQUARE_ENV", "sandbox")).lower()
        if not self.token:
            raise SquareError("SQUARE_ACCESS_TOKEN is not set. Add it to a .env file (see .env.example).")
        if self.env not in BASE_URLS:
            raise SquareError("SQUARE_ENV must be 'sandbox' or 'production'.")
        self.base = BASE_URLS[self.env]
        self.session = session or requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {self.token}",
            "Square-Version": version or os.environ.get("SQUARE_VERSION", DEFAULT_VERSION),
            "Content-Type": "application/json",
        })

    def _request(self, method: str, path: str, **kwargs) -> dict:
        for attempt in range(4):
            resp = self.session.request(method, self.base + path, timeout=30, **kwargs)
            if resp.status_code == 429 or resp.status_code >= 500:  # rate limited or Square hiccup: back off
                time.sleep(2 ** attempt)
                continue
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400:
                errs = "; ".join(f"{e.get('code')}: {e.get('detail')}" for e in data.get("errors", []))
                raise SquareError(f"{method} {path} failed ({resp.status_code}): {errs or resp.text[:200]}")
            return data
        raise SquareError(f"{method} {path} kept failing after retries.")

    # --- Locations -----------------------------------------------------------
    def list_locations(self) -> list[dict]:
        locs = self._request("GET", "/v2/locations").get("locations", [])
        wanted = [x.strip() for x in os.environ.get("SQUARE_LOCATION_IDS", "").split(",") if x.strip()]
        locs = [l for l in locs if l.get("status") == "ACTIVE"]
        return [l for l in locs if l["id"] in wanted] if wanted else locs

    # --- Orders --------------------------------------------------------------
    def search_completed_orders(self, location_ids: list[str], start_at: str, end_at: str | None = None):
        """Yield COMPLETED orders closed after start_at, oldest first, following pagination cursors."""
        closed_at = {"start_at": start_at}
        if end_at:
            closed_at["end_at"] = end_at
        body = {
            "location_ids": location_ids[:10],  # Square allows up to 10 per request
            "limit": 500,
            "return_entries": False,
            "query": {
                "filter": {
                    "date_time_filter": {"closed_at": closed_at},
                    "state_filter": {"states": ["COMPLETED"]},
                },
                "sort": {"sort_field": "CLOSED_AT", "sort_order": "ASC"},
            },
        }
        while True:
            data = self._request("POST", "/v2/orders/search", json=body)
            yield from data.get("orders", [])
            cursor = data.get("cursor")
            if not cursor:
                break
            body["cursor"] = cursor

    # --- Inventory -----------------------------------------------------------
    def inventory_counts(self, catalog_object_ids: list[str], location_id: str) -> dict[str, int]:
        """Current IN_STOCK quantity for each catalog item variation at a location."""
        counts: dict[str, int] = {}
        for i in range(0, len(catalog_object_ids), 1000):
            body = {"catalog_object_ids": catalog_object_ids[i:i + 1000], "location_ids": [location_id], "states": ["IN_STOCK"]}
            while True:
                data = self._request("POST", "/v2/inventory/counts/batch-retrieve", json=body)
                for c in data.get("counts", []):
                    counts[c["catalog_object_id"]] = int(float(c.get("quantity", "0")))
                if not data.get("cursor"):
                    break
                body["cursor"] = data["cursor"]
        return counts

    # --- Sandbox test helpers ------------------------------------------------
    def create_order(self, location_id: str, line_items: list[dict], idempotency_key: str) -> dict:
        body = {"idempotency_key": idempotency_key, "order": {"location_id": location_id, "line_items": line_items}}
        return self._request("POST", "/v2/orders", json=body)["order"]

    def pay_order(self, order: dict, idempotency_key: str) -> dict:
        if self.env != "sandbox":
            raise SquareError("Test payments are only allowed in the sandbox.")
        body = {
            "idempotency_key": idempotency_key,
            "source_id": "cnon:card-nonce-ok",  # Square's sandbox test card
            "amount_money": order["total_money"],
            "order_id": order["id"],
            "location_id": order["location_id"],
            "autocomplete": True,
        }
        return self._request("POST", "/v2/payments", json=body)["payment"]
