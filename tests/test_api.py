import datetime as dt
import threading
from unittest import mock

import pytest
import requests

from shipfast.api import ApiClient, ApiError


class Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        return self._body


def client(responses, **kw):
    """ApiClient whose requests.get returns/raises the scripted `responses`; records sleeps and calls."""
    sleeps, calls = [], []
    it = iter(responses)

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append((url, params, headers, timeout))
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return r

    c = ApiClient("http://x", "key", sleep=sleeps.append, **kw)
    patcher = mock.patch("requests.get", fake_get)
    patcher.start()
    return c, sleeps, calls, patcher


@pytest.fixture(autouse=True)
def _stop_patches():
    yield
    mock.patch.stopall()


def test_success_sends_key_and_timeout():
    c, sleeps, calls, _ = client([Resp(200, {"a": 1})], timeout=1.5)
    assert c.get_json("/p", {"q": 1}) == {"a": 1}
    assert calls == [("http://x/p", {"q": 1}, {"X-API-Key": "key"}, 1.5)] and sleeps == []


def test_retry_backoff_and_retry_after():
    c, sleeps, calls, _ = client([Resp(503), Resp(429, headers={"Retry-After": "3"}), Resp(500), Resp(200, {"ok": 1})])
    assert c.get_json("/p") == {"ok": 1}
    assert sleeps == [0.5, 3.0, 2.0] and len(calls) == 4   # backoff * 2**k, Retry-After replaces it


def test_timeout_and_connection_errors_are_retried():
    c, sleeps, _, _ = client([requests.Timeout(), requests.ConnectionError(), Resp(200, [])])
    assert c.get_json("/p") == [] and sleeps == [0.5, 1.0]


def test_gives_up_after_max_retries():
    c, sleeps, calls, _ = client([Resp(503)] * 5, max_retries=4)
    with pytest.raises(ApiError) as e:
        c.get_json("/p")
    assert e.value.status == 503 and len(calls) == 5 and sleeps == [0.5, 1.0, 2.0, 4.0]


def test_status_none_when_last_attempt_is_timeout():
    c, _, calls, _ = client([Resp(503), requests.Timeout()], max_retries=1)
    with pytest.raises(ApiError) as e:
        c.get_json("/p")
    assert e.value.status is None and len(calls) == 2


@pytest.mark.parametrize("status", [401, 404, 400, 403])
def test_other_statuses_fail_at_once(status):
    c, sleeps, calls, _ = client([Resp(status)])
    with pytest.raises(ApiError) as e:
        c.get_json("/p")
    assert e.value.status == status and len(calls) == 1 and sleeps == []


def test_rates_fallback_cache_and_usd():
    rates = {"UZS": 12000.0}
    c, _, calls, _ = client([Resp(404), Resp(404), Resp(200, {"rates": rates})])
    day = dt.date(2026, 11, 22)
    assert c.get_rates(day) == rates
    assert [p["date"] for _, p, _, _ in calls] == ["2026-11-22", "2026-11-21", "2026-11-20"]
    assert c.get_rate(day, "UZS") == 12000.0 and c.get_rate(day, "USD") == 1.0
    assert len(calls) == 3                                   # cached: no new request
    assert c.get_rate(dt.date(2030, 1, 1), "usd") == 1.0 and len(calls) == 3   # USD needs no request


def test_rates_fail_after_seven_days_back():
    c, _, calls, _ = client([Resp(404)] * 20)
    with pytest.raises(ApiError):
        c.get_rates(dt.date(2026, 11, 22))
    assert len(calls) == 8


def test_customers_follow_next_page():
    c, _, calls, _ = client([Resp(200, {"items": [1, 2], "next_page": 2}), Resp(200, {"items": [3], "next_page": None})])
    assert c.get_all_customers() == [1, 2, 3]
    assert [p["page"] for _, p, _, _ in calls] == [1, 2]


def test_against_real_mock_server():
    """Full round trip against the flaky partner API (no real waiting: sleep is replaced)."""
    import importlib.util
    import pathlib
    spec = importlib.util.spec_from_file_location("mock_server", pathlib.Path(__file__).parents[1] / "mock_api" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    srv = mod.make_server(port=0, slow_seconds=0.6)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = ApiClient(f"http://127.0.0.1:{srv.server_address[1]}", "dev-key", timeout=0.3, sleep=lambda s: None)
        assert len(c.get_all_customers()) == 2500
        assert c.get_rate(dt.date(2026, 11, 22), "UZS") > 1000      # a Sunday: falls back to Saturday
        with pytest.raises(ApiError) as e:
            ApiClient(f"http://127.0.0.1:{srv.server_address[1]}", "wrong").get_json("/customers")
        assert e.value.status == 401
    finally:
        srv.shutdown()
