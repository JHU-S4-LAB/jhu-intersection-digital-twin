"""Loaders for the hourly / per interval signal performance feeds.

All files are raw_api/<kind>_phase_<label>_<id>.json with data = list of records. Schemas inspected:

green_allocation (2.9 MB each, 17,372 records per phase = 15 minute intervals, Jan 1 to Jun 30):
    interval_start, interval_end   '2026-01-01T05:00:00Z' (15 min bins)
    green_allocation               SECONDS of green per cycle in the interval (not a percentage)
    phase_id

occupancy_ratio (39 to 133 MB, 111,625 to 379,827 records per phase; one record per phase interval):
    phase_start, phase_end                 UTC
    phase_start_local, phase_end_local     local wall clock (both carry a Z suffix)
    phase                                  phase id
    ratio                                  share of the interval a vehicle was present over the zone, percent
    traffic_light_status                   'red' | 'redFirst5' | 'green' (three records per cycle; read by twin/metrics/red_onset.py)
    phase_duration                         seconds

simple_delay (12 to 40 MB, 37,212 to 126,894 records; one record per red interval):
    phase_start, phase_end, phase_start_local, phase_end_local, traffic_light_status ('red'),
    delay                                  mean seconds waited before service
    phase_id

split_failure (7 to 23 MB, 36,632 to 125,166 records; one per cycle):
    cycle_start, cycle_end                 local wall clock with Z suffix
    gor                                    green occupancy ratio, percent
    ror5                                   occupancy in the first five seconds of the red that STARTS the cycle (the red before the green), percent
    phase_id
    Split failure = gor >= 80 and ror5 >= 80 (both, pipeline METRICS.md).

split_trends (1.5 to 5 MB, 4,543 to 15,774 records; 15 minute bins):
    interval_start, interval_end, split_failure_percentage, heavy_traffic_percentage, ok_percentage,
    random_arrivals_percentage, spare_capacity_percentage, phase_id

Files over 50 MB (occupancy_ratio for phases 1, 2, 3, 7) are not loaded whole this week; use
`iter_records()` to stream or `head_schema()` to inspect.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pandas as pd

from twin import config as C
from twin.loaders.common import head_of_wrapped_json, read_wrapped_json

KINDS = ("green_allocation", "occupancy_ratio", "simple_delay", "split_failure", "split_trends")


def head_schema(kind: str, phase_id: int, n_bytes: int = 3000) -> str:
    return head_of_wrapped_json(C.phase_file(kind, phase_id), n_bytes)


def load_small(kind: str, phase_id: int) -> pd.DataFrame:
    """Load a feed fully (fine for green_allocation, split_trends, split_failure, simple_delay)."""
    return pd.DataFrame(read_wrapped_json(C.phase_file(kind, phase_id)))


def iter_records(kind: str, phase_id: int) -> Iterator[dict]:
    """Stream records of a large feed without holding the file (json is loaded once)."""
    path: Path = C.phase_file(kind, phase_id)
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)["data"]
    yield from data


def _local(df: pd.DataFrame, col: str) -> pd.Series:
    return pd.to_datetime(df[col].str.rstrip("Z"), format="ISO8601")


def load_simple_delay(phase_id: int) -> pd.DataFrame:
    # One row per red interval: phase label, start/end on the label clock (UTC minus 4 h, as the count CSV), delay (s).
    df = pd.DataFrame(read_wrapped_json(C.phase_file("simple_delay", phase_id)))
    out = pd.DataFrame({"phase": C.PHASE_IDS[phase_id], "start": _local(df, "phase_start_local"),
                        "end": _local(df, "phase_end_local"), "delay": df["delay"].astype(float)})
    return out


def split_failure_table(df: pd.DataFrame, phase_label: str) -> pd.DataFrame:
    # One row per cycle: phase label, cycle start/end (label clock), gor, ror5 (percent), split_failure flag.
    out = pd.DataFrame({"phase": phase_label, "start": _local(df, "cycle_start"), "end": _local(df, "cycle_end"),
                        "gor": df["gor"].astype(float), "ror5": df["ror5"].astype(float)})
    out["split_failure"] = (out["gor"] >= 80) & (out["ror5"] >= 80)
    return out


def load_split_failure(phase_id: int) -> pd.DataFrame:
    """The split_failure feed of a phase from the six-month evidence folder."""
    return split_failure_table(pd.DataFrame(read_wrapped_json(C.phase_file("split_failure", phase_id))), C.PHASE_IDS[phase_id])


def store_split_failure(site_id: str, phase_id: int, phase_label: str, start: str, end: str) -> pd.DataFrame:
    """The same table for any site and date range, read from the acquisition pipeline's store."""
    from twin.loaders import pipeline_store
    df = pipeline_store.phase_feed(site_id, "split_failure", phase_id, start, end)
    if df.empty:
        return pd.DataFrame(columns=["phase", "start", "end", "gor", "ror5", "split_failure"])
    return split_failure_table(df, phase_label).sort_values("start").reset_index(drop=True)
