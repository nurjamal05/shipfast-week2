"""T7: client for the ShipFast partner API (mock_api/server.py)."""
from __future__ import annotations

import datetime as dt
import time

import requests  # noqa: F401


class ApiError(Exception):
    """Raised for API failures. `status` is the HTTP status code, or None for a timeout/connection error."""

    def __init__(self, status, message=""):
        super().__init__(f"API error {status}: {message}")
        self.status = status


RETRY_STATUSES = {429, 500, 502, 503, 504}


class ApiClient:
    def __init__(self, base_url, api_key, timeout=2.0, max_retries=4, backoff=0.5, sleep=time.sleep):
        """Keep every argument. Always wait with self.sleep (never time.sleep directly): tests replace it."""
        self.base_url = base_url
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.sleep = sleep
        self._rates_cache: dict[dt.date, dict] = {}
        self._no_rates: set[dt.date] = set()  # days the API answered 404 for

    def _url(self, path: str) -> str:
        if self.base_url.endswith("/") and path.startswith("/"):
            return self.base_url[:-1] + path
        return self.base_url + path

    def _wait_time(self, attempt: int, response) -> float:
        """Seconds to wait before retry number `attempt` (0, 1, 2, ...)."""
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after is not None:
                try:
                    return max(0.0, float(retry_after))
                except ValueError:
                    pass  # e.g. an HTTP date: fall back to the backoff
        return self.backoff * 2 ** attempt

    def get_json(self, path, params=None):
        """GET base_url + path with retries. Returns the parsed JSON body."""
        url = self._url(path)
        headers = {"X-API-Key": self.api_key}
        last_status = None
        for attempt in range(self.max_retries + 1):
            response = None
            try:
                response = requests.get(url, params=params, headers=headers, timeout=self.timeout)
                last_status = response.status_code
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
                last_status = None  # a timeout / connection error has no HTTP status

            if response is not None:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise ApiError(200, "response is not valid JSON") from exc
                if response.status_code not in RETRY_STATUSES:
                    raise ApiError(response.status_code, f"GET {path}")  # 401, 404, ...: no retry

            if attempt < self.max_retries:
                self.sleep(self._wait_time(attempt, response))
        raise ApiError(last_status, f"GET {path} failed after {self.max_retries + 1} attempts")

    def get_rates(self, day: dt.date) -> dict:
        """Rates for `day` (or the closest earlier day that has rates, at most 7 days back). Cached."""
        if isinstance(day, dt.datetime):
            day = day.date()
        if day in self._rates_cache:
            return self._rates_cache[day]
        for back in range(8):  # the day itself + up to 7 days earlier
            candidate = day - dt.timedelta(days=back)
            if candidate in self._no_rates:
                continue
            try:
                body = self.get_json("/rates", {"date": candidate.isoformat()})
            except ApiError as err:
                if err.status == 404:
                    self._no_rates.add(candidate)
                    continue
                raise
            self._rates_cache[day] = body["rates"]
            return self._rates_cache[day]
        raise ApiError(404, f"no rates for {day} or the 7 days before")

    def get_rate(self, day: dt.date, currency: str) -> float:
        """Units of `currency` per 1 USD on `day`. USD is always 1.0 (no request)."""
        currency = str(currency).strip().upper()
        if currency == "USD":
            return 1.0
        rates = self.get_rates(day)
        if currency not in rates:
            raise ApiError(None, f"no {currency} rate for {day}")
        return float(rates[currency])

    def get_all_customers(self) -> list:
        """Every customer, following next_page until it is null."""
        customers: list = []
        page = 1
        while page is not None:
            body = self.get_json("/customers", {"page": page})
            customers.extend(body["items"])
            page = body.get("next_page")
        return customers
