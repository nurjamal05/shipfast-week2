"""T10: the pipeline.

    python -m shipfast.main --data data --out out --api-url http://localhost:8000 --api-key dev-key [--dsn ...]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import functools
import json
import pathlib
import sys
from collections import Counter

import pandas as pd

from .api import ApiClient
from .cleaning import CLEAN_COLUMNS, clean_shipments, load_reference, read_shipments
from .events import delivery_metrics, read_events
from .load import load_shipments
from .report import carrier_report


def _missing(v) -> bool:
    return v is None or (not isinstance(v, (str, dt.date)) and pd.isna(v)) or v is pd.NaT


def _dt(v) -> str:
    return "" if _missing(v) else pd.Timestamp(v).strftime("%Y-%m-%d %H:%M:%S")


def _date(v) -> str:
    return "" if _missing(v) else pd.Timestamp(v).strftime("%Y-%m-%d")


def _num(v, places: int) -> str:
    return "" if _missing(v) else f"{float(v):.{places}f}"


def _cost(v) -> str:
    return "" if _missing(v) else f"{v:.2f}"  # Decimal keeps the exact cents


def _bool(v) -> str:
    return "" if _missing(v) else ("true" if v else "false")


def _text(v) -> str:
    return "" if _missing(v) else str(v)


def write_csv(path: pathlib.Path, header: list[str], df: pd.DataFrame, formatters: dict) -> None:
    """Write `df` to `path`; formatters maps column -> function(value) -> str (default: plain text)."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for rec in df[header].to_dict("records"):
            w.writerow([formatters.get(c, _text)(rec[c]) for c in header])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--api-url", required=True)
    ap.add_argument("--api-key", required=True)
    ap.add_argument("--dsn", help="optional: also load the clean shipments into PostgreSQL")
    a = ap.parse_args(argv)

    data, out = pathlib.Path(a.data), pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    # 1. reference data + shipments -> clean / rejects (T4)
    carriers, cities = load_reference(data)
    raw = read_shipments(data / "shipments.csv")
    clean, rejects = clean_shipments(raw, carriers, cities)

    # 2. events and delivery metrics (T5, T6)
    events, event_stats = read_events(data / "events")
    metrics = delivery_metrics(clean, events)

    # 3. carrier report with live exchange rates (T7, T8)
    client = ApiClient(a.api_url, a.api_key)
    rate = functools.lru_cache(maxsize=None)(client.get_rate)  # many shipments share a (day, currency)
    report = carrier_report(clean, metrics, carriers, rate)

    # 4. customers (T7)
    customers = client.get_all_customers()

    # 5. optional database load (T9)
    if a.dsn:
        load_shipments(clean, a.dsn)

    write_csv(out / "clean_shipments.csv", CLEAN_COLUMNS, clean, {
        "created_at": _dt, "updated_at": _dt, "promised_date": _date,
        "weight_kg": lambda v: _num(v, 3), "cost": _cost})
    write_csv(out / "rejects.csv", ["row", "shipment_id", "reason"], rejects, {})
    write_csv(out / "delivery_metrics.csv", ["shipment_id", "delivered_at", "transit_hours", "on_time"], metrics, {
        "delivered_at": _dt, "transit_hours": lambda v: _num(v, 2), "on_time": _bool})
    write_csv(out / "carrier_report.csv", list(report.columns), report, {
        "on_time_rate": lambda v: _num(v, 4), "avg_transit_hours": lambda v: _num(v, 2),
        "revenue_usd": lambda v: _num(v, 2)})

    summary = {
        "rows_read": len(raw),
        "clean": len(clean),
        "rejected": len(rejects),
        "rejects_by_reason": dict(sorted(Counter(rejects["reason"]).items())),
        "events": event_stats,
        "customers": len(customers),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
