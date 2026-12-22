"""Loader for speed_api_flat.csv / speed.json: hourly speed per movement.

Schema of count_speed_api/speed_api_flat.csv (4,344 rows, one per local hour, no offset suffix):
    Timestamp (Local)   '2026-01-01 00:00:00'  local wall clock
    EW (KPH), NS (KPH), SN (KPH), WE (KPH)   hourly MEAN speed in km/h for the FOUR THROUGH movements only
Schema of raw_api/speed.json: data = list of 27 chunk objects (7 day chunks), each
    {UDID, date_from, date_to, aggregation: 2, fields: ['NS','EW','SN','WE'], values: {ts: {mov: kph}}}
Coverage: 2026-01-01 00:00 to 2026-06-30 23:00, 4,344 hours, no gaps.
Known gap versus CONTEXT.md: only a mean per hour is on disk, and only for the four through movements.
No median / p85 / p95 and no turning movement speeds exist in these files (the boxplot endpoint returned
HTTP 400 and was not stored). The speed target is therefore the hourly mean speed of NS, SN, EW, WE.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from twin import config as C

SPEED_MOVEMENTS = ["NS", "SN", "EW", "WE"]


def load_speeds(path: Path | None = None) -> pd.DataFrame:
    """Return a table with columns timestamp (naive local), NS, SN, EW, WE in km/h."""
    df = pd.read_csv(path or C.SPEED_CSV)
    df = df.rename(columns={"Timestamp (Local)": "timestamp", **{f"{m} (KPH)": m for m in SPEED_MOVEMENTS}})
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df[["timestamp"] + SPEED_MOVEMENTS]


def speeds_long(df: pd.DataFrame) -> pd.DataFrame:
    long = df.melt(id_vars=["timestamp"], value_vars=SPEED_MOVEMENTS, var_name="movement", value_name="kph")
    long["mps"] = long["kph"] / 3.6
    return long
