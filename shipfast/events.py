"""T5–T6: tracking events and delivery metrics."""
from __future__ import annotations

import json
import pathlib

import pandas as pd

from .parsing import parse_datetime

EVENT_FIELDS = ("event_id", "shipment_id", "type", "ts")
EVENT_COLUMNS = list(EVENT_FIELDS)


def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value == [] or value == {}


def _parse_line(line: str):
    """Return an event dict, or None if the line is a bad line."""
    try:
        obj = json.loads(line)
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None
    if any(f not in obj or _empty(obj[f]) for f in EVENT_FIELDS):
        return None
    try:
        ts = parse_datetime(obj["ts"])
    except ValueError:
        return None
    if ts is None:
        return None
    return {"event_id": str(obj["event_id"]), "shipment_id": str(obj["shipment_id"]),
            "type": str(obj["type"]), "ts": ts}


def read_events(folder) -> tuple[pd.DataFrame, dict]:
    """T5. Read every *.jsonl file in folder -> (events DataFrame, stats dict)."""
    files = sorted(p for p in pathlib.Path(folder).glob("*.jsonl") if p.is_file())
    stats = {"files": len(files), "lines": 0, "bad_lines": 0, "duplicates": 0, "events": 0}
    seen: set[str] = set()
    rows: list[dict] = []

    for path in files:
        data = path.read_bytes()
        if data.startswith(b"\xef\xbb\xbf"):  # UTF-8 byte order mark
            data = data[3:]
        for raw_line in data.splitlines():
            try:
                line = raw_line.decode("utf-8")
            except UnicodeDecodeError:
                line = None
            if line is not None and not line.strip():
                continue  # blank lines are skipped, not counted
            stats["lines"] += 1
            event = _parse_line(line) if line is not None else None
            if event is None:
                stats["bad_lines"] += 1
            elif event["event_id"] in seen:
                stats["duplicates"] += 1
            else:
                seen.add(event["event_id"])
                rows.append(event)

    events = pd.DataFrame(rows, columns=EVENT_COLUMNS)
    events["ts"] = pd.to_datetime(events["ts"])
    events = events.sort_values(["ts", "event_id"], kind="stable").reset_index(drop=True)
    stats["events"] = len(events)
    return events, stats


def delivery_metrics(clean: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """T6. One row per clean shipment: shipment_id, delivered_at, transit_hours, on_time."""
    delivered = events[events["type"] == "delivered"][["shipment_id", "ts"]]
    # earliest delivered event that is NOT before the shipment was created
    joined = delivered.merge(clean[["shipment_id", "created_at"]], on="shipment_id")
    joined = joined[joined["ts"] >= joined["created_at"]]
    first = joined.groupby("shipment_id")["ts"].min().to_dict()

    rows = []
    for rec in clean.sort_values("shipment_id").itertuples(index=False):
        delivered_at = None if rec.status == "cancelled" else first.get(rec.shipment_id)
        transit = on_time = None
        if delivered_at is not None:
            delivered_at = pd.Timestamp(delivered_at).to_pydatetime()
            created = pd.Timestamp(rec.created_at).to_pydatetime()
            transit = round((delivered_at - created).total_seconds() / 3600, 2)
            promised = rec.promised_date
            if promised is not None and not pd.isna(promised):
                on_time = bool(delivered_at.date() <= promised)
        rows.append({"shipment_id": rec.shipment_id, "delivered_at": delivered_at,
                     "transit_hours": transit, "on_time": on_time})

    return pd.DataFrame(rows, columns=["shipment_id", "delivered_at", "transit_hours", "on_time"])
