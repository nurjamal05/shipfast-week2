"""T4: shipment cleaning."""
from __future__ import annotations

import json
import pathlib

import pandas as pd

from .parsing import normalize_phone, parse_amount, parse_date, parse_datetime, parse_weight  # noqa: F401

CLEAN_COLUMNS = ["shipment_id", "customer_phone", "carrier_code", "origin_city", "dest_city", "created_at",
                 "promised_date", "weight_kg", "cost", "currency", "status", "updated_at"]


def load_reference(data_dir) -> tuple[list[dict], dict]:
    """Given: returns (carriers, cities) from carriers.json and cities.json."""
    d = pathlib.Path(data_dir)
    carriers = json.loads((d / "carriers.json").read_text(encoding="utf-8"))["carriers"]
    cities = json.loads((d / "cities.json").read_text(encoding="utf-8"))
    return carriers, cities


def read_shipments(path) -> pd.DataFrame:
    """Given: every column as a string, empty cells as "" (not NaN)."""
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")


VALID_STATUSES = {"created", "in_transit", "delivered", "cancelled", "lost"}


def normalize_status(value) -> str:
    """Trim, lower-case, '-' and ' ' -> '_', 'canceled' -> 'cancelled'. Validity is checked by the caller."""
    s = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    return "cancelled" if s == "canceled" else s


def _city_lookup(cities: dict) -> dict:
    """casefolded canonical name or alias -> canonical name."""
    lookup = {}
    for canonical, aliases in cities.items():
        lookup.setdefault(canonical.strip().casefold(), canonical)
        for alias in aliases:
            lookup.setdefault(alias.strip().casefold(), canonical)
    return lookup


def _positive(parser, text):
    """Parse text; None if it is empty, invalid or <= 0."""
    try:
        v = parser(text)
    except ValueError:
        return None
    return v if v is not None and v > 0 else None


def clean_shipments(raw: pd.DataFrame, carriers: list[dict], cities: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """T4. Returns (clean, rejects). See TASKS.md for the exact rules, columns and order."""
    carrier_codes = {c["code"].strip().upper() for c in carriers}
    city_of = _city_lookup(cities)

    rejects: list[dict] = []
    latest: dict[str, tuple] = {}  # shipment_id -> (updated_at, row number, row)

    # Steps 1 and 2: reject missing ids, keep the latest version of every other shipment.
    for n, row in enumerate(raw.to_dict("records"), start=1):
        sid = str(row["shipment_id"]).strip()
        if not sid:
            rejects.append({"row": n, "shipment_id": "", "reason": "MISSING_ID"})
            continue
        updated = parse_datetime(row["updated_at"])
        best = latest.get(sid)
        # ">=": on a tie the later row in the file wins
        if best is None or updated >= best[0]:
            latest[sid] = (updated, n, row)

    # Step 3: validate the kept rows, first failing reason wins.
    clean_rows = []
    for sid, (updated, n, row) in latest.items():
        reason, rec = _validate(sid, updated, row, carrier_codes, city_of)
        if reason:
            rejects.append({"row": n, "shipment_id": sid, "reason": reason})
        else:
            clean_rows.append(rec)

    clean = pd.DataFrame(clean_rows, columns=CLEAN_COLUMNS)
    clean = clean.sort_values("shipment_id", kind="stable").reset_index(drop=True)
    if clean.empty:
        clean = clean.astype({"created_at": "datetime64[ns]", "updated_at": "datetime64[ns]", "weight_kg": "float64"})
    rejects_df = pd.DataFrame(rejects, columns=["row", "shipment_id", "reason"])
    rejects_df = rejects_df.sort_values("row", kind="stable").reset_index(drop=True)
    rejects_df["row"] = rejects_df["row"].astype(int)
    return clean, rejects_df


def _validate(sid, updated, row, carrier_codes, city_of):
    """Return (reason, None) for the first rule that fails, or (None, clean record)."""
    try:
        created = parse_datetime(row["created_at"])
        promised = parse_date(row["promised_date"])
    except ValueError:
        return "BAD_DATE", None
    if created is None:
        return "BAD_DATE", None

    weight = _positive(parse_weight, row["weight_kg"])
    if weight is None:
        return "BAD_WEIGHT", None

    cost = _positive(parse_amount, row["cost"])
    if cost is None:
        return "BAD_COST", None

    carrier = str(row["carrier_code"]).strip().upper()
    if carrier not in carrier_codes:
        return "UNKNOWN_CARRIER", None

    origin = city_of.get(str(row["origin_city"]).strip().casefold())
    dest = city_of.get(str(row["dest_city"]).strip().casefold())
    if origin is None or dest is None:
        return "UNKNOWN_CITY", None

    status = normalize_status(row["status"])
    if status not in VALID_STATUSES:
        return "BAD_STATUS", None

    return None, {
        "shipment_id": sid,
        "customer_phone": normalize_phone(row["customer_phone"]),
        "carrier_code": carrier,
        "origin_city": origin,
        "dest_city": dest,
        "created_at": created,
        "promised_date": promised,
        "weight_kg": weight,
        "cost": cost,
        "currency": str(row["currency"]).strip().upper(),
        "status": status,
        "updated_at": updated,
    }
