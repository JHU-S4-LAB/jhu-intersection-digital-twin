"""Loader for count_api_flat.csv: hourly turning movement counts by class and movement.

Schema (17,994 rows; 4,343 hours x up to 5 classes; a class row is absent when it counted nothing):
    timestamp   local wall clock with a fixed '-04:00' suffix, e.g. '2026-01-01 00:00:00-04:00'.
                Keep the wall clock; do NOT convert to UTC (it shifts every hour of day).
    class_type  'Passenger Vehicle' | 'Truck' | 'Bus' | 'Pedestrian' | 'Bicycle'
    ns sn en es ew ne nw se sw we wn ws   twelve turning movements (from approach -> to approach), counts
    wrl wlr nrl nlr erl elr srl slr        eight crossing columns (leg + clockwise / counter clockwise);
                                           pedestrian and bicycle only; NOT movements, never summed with them
Coverage: 2026-01-01 00:00 to 2026-06-30 23:00 local; one hour missing (2026-06-22 17:00).
U turns (NN, SS, EE, WW) are NOT counted in this file; they appear only in the PET heat map pairs.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from twin import config as C

MOVEMENT_COLUMNS = [m.lower() for m in C.TURNING_MOVEMENTS]


def load_counts(path: Path | None = None) -> pd.DataFrame:
    """Return the flat count table with a naive local 'timestamp' column (offset stripped)."""
    path = path or C.COUNT_CSV
    df = pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"].str.slice(0, 19))
    df["hour"] = df["timestamp"].dt.hour
    df["date"] = df["timestamp"].dt.strftime("%Y-%m-%d")
    return df


def counts_long(df: pd.DataFrame, classes: list[str] | None = None) -> pd.DataFrame:
    """Long form: timestamp, class_type, movement (upper case code), count. Crossing columns excluded."""
    classes = classes or C.VEHICLE_CLASSES
    sub = df[df["class_type"].isin(classes)]
    long = sub.melt(
        id_vars=["timestamp", "class_type"],
        value_vars=MOVEMENT_COLUMNS,
        var_name="movement",
        value_name="count",
    )
    long["movement"] = long["movement"].str.upper()
    return long


def crossings_long(df: pd.DataFrame) -> pd.DataFrame:
    """Long form of the eight crossing columns for Pedestrian and Bicycle rows."""
    sub = df[df["class_type"].isin(C.VRU_CLASSES)]
    return sub.melt(
        id_vars=["timestamp", "class_type"],
        value_vars=C.CROSSING_COLUMNS,
        var_name="crossing",
        value_name="count",
    )


def hourly_by_movement(df: pd.DataFrame, day: str, classes: list[str] | None = None) -> pd.DataFrame:
    """Pivot one local day: rows = hour 0..23, columns = movement, values = count summed over classes."""
    long = counts_long(df, classes)
    sel = long[long["timestamp"].dt.strftime("%Y-%m-%d") == day]
    pv = sel.pivot_table(index=sel["timestamp"].dt.hour, columns="movement", values="count", aggfunc="sum")
    pv.index.name = "hour"
    return pv.reindex(columns=C.TURNING_MOVEMENTS)


def inventory(df: pd.DataFrame) -> dict:
    """Facts used by DATA_INVENTORY.md and NEXT_WEEK.md."""
    long_all = counts_long(df, C.VEHICLE_CLASSES + C.VRU_CLASSES)
    hours = df["timestamp"].drop_duplicates()
    full = pd.date_range(hours.min(), hours.max(), freq="h")
    missing = sorted(set(full) - set(hours))
    return {
        "rows": int(len(df)),
        "hours": int(len(hours)),
        "first": str(hours.min()),
        "last": str(hours.max()),
        "missing_hours": [str(m) for m in missing],
        "classes": sorted(df["class_type"].unique().tolist()),
        "movements": [m.upper() for m in MOVEMENT_COLUMNS],
        "crossing_columns": C.CROSSING_COLUMNS,
        "class_totals": {k: float(v) for k, v in long_all.groupby("class_type")["count"].sum().items()},
        "movement_totals_vehicles": {
            k: float(v) for k, v in counts_long(df).groupby("movement")["count"].sum().items()
        },
    }


_WALL_CLOCK = re.compile(r"(\d{4}-\d\d-\d\d)[ T](\d{1,2}):\d{1,2}(?::\d{1,2})?([+-]\d\d)?")


def store_counts(site_id: str, start: str, end: str) -> pd.DataFrame:
    """The same flat table for any site and date range, read from the acquisition pipeline's store.

    The feed labels its hours with an offset that is not the same in every response ('-04:00' in some, '-05:00'
    in others). As in `load_counts`, `timestamp` is the label's wall clock. The label's offset is kept in
    `utc_offset_h`, because an hour of the day only compares between two periods after both are put on one clock.
    A response in 15 minute bins is summed to hours. When two responses hold the same hour, the later one is kept.
    """
    from collections import Counter, defaultdict

    from twin.loaders import pipeline_store
    table: dict[tuple[str, str], Counter] = {}
    offset: dict[str, float] = {}
    for block in pipeline_store.records(site_id, "count", start, end):
        hours: dict[tuple[str, str], Counter] = defaultdict(Counter)
        for stamp, classes in (block.get("values") or {}).items():
            m = _WALL_CLOCK.match(stamp)
            if not m:
                continue
            hour = f"{m.group(1)} {int(m.group(2)):02d}:00:00"
            offset[hour] = float(m.group(3)) if m.group(3) else float("nan")
            for class_type, moves in (classes or {}).items():
                hours[(hour, class_type)].update(moves)
        table.update(hours)
    if not table:
        return pd.DataFrame(columns=["timestamp", "class_type", "utc_offset_h", "hour", "date"])
    df = pd.DataFrame([{"timestamp": t, "class_type": c, "utc_offset_h": offset[t], **moves} for (t, c), moves in table.items()])
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.sort_values(["timestamp", "class_type"]).reset_index(drop=True)
    num = [c for c in df.columns if c not in ("timestamp", "class_type", "utc_offset_h")]
    df[num] = df[num].fillna(0)
    df = df[(df["timestamp"] >= pd.Timestamp(start)) & (df["timestamp"] < pd.Timestamp(end) + pd.Timedelta(days=1))]
    df["hour"] = df["timestamp"].dt.hour
    df["date"] = df["timestamp"].dt.strftime("%Y-%m-%d")
    return df
