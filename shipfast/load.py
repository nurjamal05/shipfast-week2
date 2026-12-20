"""T9: idempotent load into PostgreSQL."""
from __future__ import annotations

import pandas as pd
import psycopg

DDL = """
CREATE SCHEMA IF NOT EXISTS shipfast;
CREATE TABLE IF NOT EXISTS shipfast.shipments (
    shipment_id    text PRIMARY KEY,
    customer_phone text,
    carrier_code   text NOT NULL,
    origin_city    text NOT NULL,
    dest_city      text NOT NULL,
    created_at     timestamp NOT NULL,
    promised_date  date,
    weight_kg      numeric(10,3) NOT NULL,
    cost           numeric(14,2) NOT NULL,
    currency       char(3) NOT NULL,
    status         text NOT NULL,
    updated_at     timestamp NOT NULL
);
"""


COLUMNS = ["shipment_id", "customer_phone", "carrier_code", "origin_city", "dest_city", "created_at",
           "promised_date", "weight_kg", "cost", "currency", "status", "updated_at"]

UPSERT = f"""
INSERT INTO shipfast.shipments ({", ".join(COLUMNS)})
VALUES ({", ".join(["%s"] * len(COLUMNS))})
ON CONFLICT (shipment_id) DO UPDATE SET
    {", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS[1:])}
WHERE shipfast.shipments.updated_at < EXCLUDED.updated_at
"""


def _py(value):
    """pandas value -> plain Python value for psycopg (NaN/NaT -> None, Timestamp -> datetime)."""
    if value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    return value


def load_shipments(clean, dsn: str) -> None:
    """T9. Create the table if needed and upsert `clean` (re-running must not duplicate; older data never wins)."""
    latest: dict = {}
    for rec in clean.to_dict("records"):  # one row per id, in case `clean` has repeated ids
        row = {c: _py(rec[c]) for c in COLUMNS}
        best = latest.get(row["shipment_id"])
        if best is None or row["updated_at"] >= best["updated_at"]:
            latest[row["shipment_id"]] = row
    params = [tuple(r[c] for c in COLUMNS) for r in latest.values()]

    with psycopg.connect(dsn) as conn:  # commits on success, rolls back on error
        with conn.cursor() as cur:
            cur.execute(DDL)
            if params:
                cur.executemany(UPSERT, params)
