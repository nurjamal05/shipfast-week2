"""T8: carrier report."""
from __future__ import annotations

import pandas as pd

REPORT_COLUMNS = ["carrier_code", "carrier_name", "shipments", "delivered", "on_time_rate",
                  "avg_transit_hours", "revenue_usd"]


def carrier_report(clean: pd.DataFrame, metrics: pd.DataFrame, carriers: list[dict], get_rate) -> pd.DataFrame:
    """T8. One row per carrier in carriers.json (cancelled shipments excluded)."""
    data = clean.merge(metrics, on="shipment_id", how="left")
    data = data[data["status"] != "cancelled"]
    by_carrier = {code: group for code, group in data.groupby("carrier_code")}

    rows = []
    for carrier in sorted(carriers, key=lambda c: c["code"].strip().upper()):
        code = carrier["code"].strip().upper()
        group = by_carrier.get(code)
        if group is None:
            group = data.iloc[0:0]

        delivered = group[group["delivered_at"].notna()]
        judged = [v for v in group["on_time"] if v is not None and not pd.isna(v)]  # on_time is not None
        transit = delivered["transit_hours"].dropna()

        revenue = 0.0
        for rec in group.itertuples(index=False):
            revenue += float(rec.cost) / get_rate(pd.Timestamp(rec.created_at).date(), rec.currency)

        rows.append({
            "carrier_code": code,
            "carrier_name": carrier["name"],
            "shipments": len(group),
            "delivered": len(delivered),
            "on_time_rate": round(sum(1 for v in judged if v) / len(judged), 4) if judged else None,
            "avg_transit_hours": round(float(transit.mean()), 2) if len(transit) else None,
            "revenue_usd": round(revenue, 2),
        })
    return pd.DataFrame(rows, columns=REPORT_COLUMNS)
