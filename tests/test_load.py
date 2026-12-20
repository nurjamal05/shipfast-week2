"""T9 needs a PostgreSQL: set SHIPFAST_TEST_DSN (e.g. postgresql://shipfast:shipfast@localhost:5433/shipfast)."""
import datetime as dt
import os
from decimal import Decimal

import pandas as pd
import pytest

from shipfast.cleaning import CLEAN_COLUMNS
from shipfast.load import load_shipments

DSN = os.environ.get("SHIPFAST_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="SHIPFAST_TEST_DSN is not set")


def frame(*rows):
    return pd.DataFrame(list(rows), columns=CLEAN_COLUMNS)


def rec(sid, updated, status="created", phone=None, promised=None):
    return (sid, phone, "SWF", "Tashkent", "Bukhara", dt.datetime(2026, 11, 3, 10), promised, 1.5, Decimal("100.00"),
            "UZS", status, updated)


def fetch():
    import psycopg
    with psycopg.connect(DSN) as conn:
        return {r[0]: r for r in conn.execute("SELECT shipment_id, status, updated_at, promised_date, customer_phone "
                                              "FROM shipfast.shipments")}


def test_upsert_is_idempotent_and_never_goes_backwards():
    import psycopg
    with psycopg.connect(DSN) as conn:
        conn.execute("DROP SCHEMA IF EXISTS shipfast CASCADE")
    t1, t2 = dt.datetime(2026, 11, 3, 12), dt.datetime(2026, 11, 4, 12)
    load_shipments(frame(rec("A", t1), rec("B", t1, promised=dt.date(2026, 11, 5), phone="+998901234567")), DSN)
    load_shipments(frame(rec("A", t1), rec("B", t1, promised=dt.date(2026, 11, 5), phone="+998901234567")), DSN)  # again
    rows = fetch()
    assert len(rows) == 2 and rows["B"][3] == dt.date(2026, 11, 5) and rows["A"][3] is None

    load_shipments(frame(rec("A", t2, "delivered"), rec("C", t1)), DSN)                       # newer wins, new id inserted
    assert fetch()["A"][1:3] == ("delivered", t2) and len(fetch()) == 3

    load_shipments(frame(rec("A", t1, "lost")), DSN)                                          # older data never wins
    load_shipments(frame(rec("A", t2, "lost")), DSN)                                          # same timestamp: no change
    assert fetch()["A"][1] == "delivered"
    load_shipments(frame(), DSN)                                                              # empty load is fine
