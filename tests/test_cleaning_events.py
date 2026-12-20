import datetime as dt
import json
from decimal import Decimal

import pandas as pd

from shipfast.cleaning import clean_shipments
from shipfast.events import delivery_metrics, read_events
from shipfast.report import carrier_report

CARRIERS = [{"code": "SWF", "name": "Swift"}, {"code": "ORZ", "name": "Orzu"}, {"code": "AAA", "name": "Empty"}]
CITIES = {"Tashkent": ["toshkent", "ташкент"], "Bukhara": ["buxoro"]}
COLS = ["shipment_id", "customer_phone", "carrier_code", "origin_city", "dest_city", "created_at", "promised_date",
        "weight_kg", "cost", "currency", "status", "updated_at"]


def row(**kw):
    base = dict(shipment_id="SF-1", customer_phone="90 123 45 67", carrier_code=" swf ", origin_city="toshkent",
                dest_city="buxoro", created_at="2026-11-03 10:00", promised_date="2026-11-05",
                weight_kg="1,5", cost="125 000", currency=" uzs", status="In-Transit",
                updated_at="2026-11-03 12:00:00")
    base.update(kw)
    return base


def raw(*rows):
    return pd.DataFrame(list(rows), columns=COLS, dtype=str)


def test_clean_basic_and_normalisation():
    clean, rejects = clean_shipments(raw(row()), CARRIERS, CITIES)
    assert rejects.empty
    r = clean.iloc[0]
    assert list(clean.columns) == COLS
    assert (r.customer_phone, r.carrier_code, r.origin_city, r.dest_city) == ("+998901234567", "SWF", "Tashkent", "Bukhara")
    assert r.created_at == dt.datetime(2026, 11, 3, 10) and r.promised_date == dt.date(2026, 11, 5)
    assert r.weight_kg == 1.5 and r.cost == Decimal("125000.00") and r.currency == "UZS" and r.status == "in_transit"


def test_latest_version_and_ties():
    rows = [row(updated_at="2026-11-03 12:00:00", status="created"),
            row(updated_at="2026-11-04 12:00:00", status="delivered"),
            row(updated_at="2026-11-03 13:00:00", status="lost"),
            row(shipment_id="SF-2", updated_at="2026-11-03 12:00:00", status="created"),
            row(shipment_id="SF-2", updated_at="2026-11-03 12:00:00", status="lost")]  # tie: later row wins
    clean, rejects = clean_shipments(raw(*rows), CARRIERS, CITIES)
    assert rejects.empty
    assert dict(zip(clean.shipment_id, clean.status)) == {"SF-1": "delivered", "SF-2": "lost"}


def test_latest_invalid_version_rejects_whole_shipment():
    rows = [row(), row(updated_at="2026-11-05 00:00:00", weight_kg="abc")]
    clean, rejects = clean_shipments(raw(*rows), CARRIERS, CITIES)
    assert clean.empty
    assert rejects.to_dict("records") == [{"row": 2, "shipment_id": "SF-1", "reason": "BAD_WEIGHT"}]


def test_reject_reasons_and_order():
    cases = [
        (row(shipment_id="  "), "MISSING_ID"),
        (row(created_at=""), "BAD_DATE"),
        (row(created_at="31.11.2026 10:00", weight_kg="x"), "BAD_DATE"),  # first failing rule wins
        (row(promised_date="soon"), "BAD_DATE"),
        (row(weight_kg=""), "BAD_WEIGHT"),
        (row(weight_kg="0"), "BAD_WEIGHT"),
        (row(cost="-5", carrier_code="zzz"), "BAD_COST"),
        (row(cost="n/a"), "BAD_COST"),
        (row(carrier_code="ZZZ", origin_city="nowhere"), "UNKNOWN_CARRIER"),
        (row(dest_city="Paris", status="bogus"), "UNKNOWN_CITY"),
        (row(status="on the way"), "BAD_STATUS"),
    ]
    frame = raw(*[row(**{**r, "shipment_id": f"SF-{i}"}) if r["shipment_id"].strip() else r for i, (r, _) in enumerate(cases)])
    clean, rejects = clean_shipments(frame, CARRIERS, CITIES)
    assert clean.empty
    assert list(rejects.row) == list(range(1, len(cases) + 1))
    assert list(rejects.reason) == [reason for _, reason in cases]
    assert rejects.iloc[0].shipment_id == ""


def test_empty_promised_ok_and_canceled_spelling():
    clean, rejects = clean_shipments(raw(row(promised_date="", status="Canceled", customer_phone="n/a")), CARRIERS, CITIES)
    assert rejects.empty and clean.iloc[0].promised_date is None
    assert clean.iloc[0].status == "cancelled" and clean.iloc[0].customer_phone is None


def write_events(folder, name, lines):
    (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def ev(i, sid="SF-1", typ="delivered", ts="2026-11-04T10:00:00+05:00"):
    return json.dumps({"event_id": i, "shipment_id": sid, "type": typ, "ts": ts})


def test_read_events(tmp_path):
    write_events(tmp_path, "2026-11-02.jsonl", [ev("E2", ts="2026-11-02T05:00:00Z"), "", "   ", '{"event_id": "E3", "ship',
                                               "[1, 2]", json.dumps({"event_id": "E4", "shipment_id": "", "type": "x", "ts": "2026-11-02T05:00:00Z"}),
                                               json.dumps({"event_id": "E5", "shipment_id": "S", "type": "x"}),
                                               ev("E6", ts="not a time"), ev("E1", ts="2026-11-02T08:00:00+03:00")])
    write_events(tmp_path, "2026-11-01.jsonl", [ev("E1", sid="OTHER"), ev("E7", ts="2026-11-01T00:00:00Z")])
    (tmp_path / "notes.txt").write_text("ignore me")
    events, stats = read_events(tmp_path)
    # files are read in name order, so 2026-11-01's E1 is the first E1 and the later one is a duplicate
    assert stats == {"files": 2, "lines": 9, "bad_lines": 5, "duplicates": 1, "events": 3}
    assert list(events.columns) == ["event_id", "shipment_id", "type", "ts"]
    assert list(events.event_id) == ["E7", "E1", "E2"] or list(events.event_id) == ["E7", "E2", "E1"]
    assert events.iloc[0].ts == dt.datetime(2026, 11, 1, 5)  # Z -> Tashkent
    assert events[events.event_id == "E1"].iloc[0].shipment_id == "OTHER"


def test_delivery_metrics():
    clean, _ = clean_shipments(raw(
        row(shipment_id="A"), row(shipment_id="B", status="cancelled"), row(shipment_id="C", promised_date=""),
        row(shipment_id="D"), row(shipment_id="E", promised_date="2026-11-04")), CARRIERS, CITIES)
    events = pd.DataFrame([
        ("1", "A", "delivered", dt.datetime(2026, 11, 3, 9)),    # before creation (10:00): ignored
        ("2", "A", "delivered", dt.datetime(2026, 11, 5, 23, 59)),
        ("3", "A", "delivered", dt.datetime(2026, 11, 6, 1)),
        ("4", "B", "delivered", dt.datetime(2026, 11, 4, 10)),   # cancelled: never delivered
        ("5", "C", "delivered", dt.datetime(2026, 11, 4, 10, 30)),
        ("6", "E", "delivered", dt.datetime(2026, 11, 5, 0, 1)),  # late by one minute across midnight
        ("7", "D", "in_transit", dt.datetime(2026, 11, 4, 10)),
    ], columns=["event_id", "shipment_id", "type", "ts"])
    m = delivery_metrics(clean, events).set_index("shipment_id")
    assert list(m.index) == ["A", "B", "C", "D", "E"]
    assert m.loc["A", "delivered_at"] == dt.datetime(2026, 11, 5, 23, 59)
    assert m.loc["A", "transit_hours"] == 61.98 and m.loc["A", "on_time"] is True
    assert pd.isna(m.loc["B", "delivered_at"]) and pd.isna(m.loc["B", "transit_hours"]) and m.loc["B", "on_time"] is None
    assert m.loc["C", "transit_hours"] == 24.5 and m.loc["C", "on_time"] is None
    assert pd.isna(m.loc["D", "delivered_at"]) and m.loc["E", "on_time"] is False


def test_carrier_report():
    clean, _ = clean_shipments(raw(
        row(shipment_id="A", cost="1000", currency="UZS"), row(shipment_id="B", cost="10", currency="USD"),
        row(shipment_id="C", cost="999", status="cancelled"), row(shipment_id="D", carrier_code="ORZ", cost="500", currency="KZT"),
    ), CARRIERS, CITIES)
    events = pd.DataFrame([("1", "A", "delivered", dt.datetime(2026, 11, 4, 10)), ("2", "B", "delivered", dt.datetime(2026, 11, 9, 10))],
                          columns=["event_id", "shipment_id", "type", "ts"])
    rates = {"UZS": 10.0, "KZT": 5.0, "USD": 1.0}
    rep = carrier_report(clean, delivery_metrics(clean, events), CARRIERS, lambda day, cur: rates[cur]).set_index("carrier_code")
    assert list(rep.index) == ["AAA", "ORZ", "SWF"]
    assert rep.loc["SWF", "shipments"] == 2 and rep.loc["SWF", "delivered"] == 2
    assert rep.loc["SWF", "on_time_rate"] == 0.5 and rep.loc["SWF", "avg_transit_hours"] == 84.0
    assert rep.loc["SWF", "revenue_usd"] == 110.0               # cancelled one excluded
    assert rep.loc["ORZ", "revenue_usd"] == 100.0 and pd.isna(rep.loc["ORZ", "on_time_rate"])
    assert rep.loc["AAA", "shipments"] == 0 and rep.loc["AAA", "revenue_usd"] == 0.0 and pd.isna(rep.loc["AAA", "avg_transit_hours"])
