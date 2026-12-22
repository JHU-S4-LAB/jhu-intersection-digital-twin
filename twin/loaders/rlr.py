"""Loader for raw_api/rlr_phase_<label>_<id>.json: red light running records.

Schema: data = list of records, 237,520 in total (phase 1: 12,369; 2: 4,947; 3: 206,789; 4: 5,248;
7: 3,613; 8: 4,554). Phase 3 (1374, NB protected left SW) holds 87% of all records.
    red_light_runner_id      0 in every record inspected
    sensor                   site id
    phase                    BlueCity phase id of the MONITORED signal face
    object_id                lidar track id
    class_type               2 Passenger Vehicle | 3 Bicycle | 4 Truck | 5 Bus | 10 Pedestrian
    timestamp_enter, timestamp_exit               UTC (Z)
    timestamp_enter_local, timestamp_exit_local   local wall clock (Z suffix is decoration)
    speed                    null on every record of phases 1 and 7 inspected
    turning_movement         two letter movement code
    phase_start, phase_start_local                start of the red interval, UTC / local
    traffic_light_status     'red'
    time_enter_diff          seconds after red onset at entry (capped near 10 s; exact 0 is a suspect sentinel)
    time_exit_diff           seconds after red onset at exit
    recording_path, recording_detect_version      null
Rules: a record is a FLAG, not a violation (protected arrow dark during permissive green ball). Negative
time_enter_diff means the face turned red after entry. Phases 1, 2, 4, 7, 8 all end on 2026-02-19 (speed is null on every one of their 30,731 records);
phase 3 (1374) is the only RLR feed running to June 30.
The 162 MB phase 3 file is streamed, since it is too large to load whole.
"""
from __future__ import annotations

import pandas as pd

from twin import config as C
from twin.loaders.common import read_wrapped_json

CLASS_CODES = {2: "Passenger Vehicle", 3: "Bicycle", 4: "Truck", 5: "Bus", 10: "Pedestrian"}


def load_rlr(phase_id: int) -> pd.DataFrame:
    """Load one phase's RLR records. Do not call on phase 1374 (162 MB) without a cache strategy."""
    df = pd.DataFrame(read_wrapped_json(C.phase_file("rlr", phase_id)))
    df["class_name"] = df["class_type"].map(CLASS_CODES).fillna("Unknown")
    return df


def after_red(days: list[str], companion: dict[str, str] | None = None) -> pd.DataFrame:
    """Entries after the red in the red light feed on the given days: one row per vehicle with day, hour, movement,
    class and seconds after the red started. A record with zero or negative seconds entered before the red and is left
    out. `companion`: {phase label of a protected left: phase label of the through movement beside it}. A left turn
    that enters while that through phase shows green is a permitted turn, and is left out too."""
    import numpy as np

    from twin.loaders.phase_intervals import load_phase_intervals
    companion = companion or {}
    parts = []
    for pid, label in C.PHASE_IDS.items():
        df = load_rlr(pid)
        if df.empty:
            continue
        df["t"] = pd.to_datetime(df["timestamp_enter_local"].str.rstrip("Z"), format="ISO8601")
        df["day"], df["hour"] = df["t"].dt.strftime("%Y-%m-%d"), df["t"].dt.hour
        df = df[df["day"].isin(days)].copy()
        comp = np.zeros(len(df), dtype=bool)
        if label in companion and len(df):
            iv = load_phase_intervals(C.PHASE_LABELS[companion[label]])
            g0 = (iv["cycle_start"] + pd.to_timedelta(iv["red_duration_sec"], unit="s")).values
            g1 = g0 + pd.to_timedelta(iv["green_duration_sec"], unit="s").values
            order = np.argsort(g0)
            g0, g1 = g0[order], g1[order]
            idx = np.searchsorted(g0, df["t"].values, side="right") - 1
            ok = idx >= 0
            comp[ok] = df["t"].values[ok] < g1[idx[ok]]
        df = df[(df["time_enter_diff"] > 0) & ~comp]
        parts.append(df.rename(columns={"turning_movement": "movement", "time_enter_diff": "lateness"})[["day", "hour", "movement", "class_name", "lateness"]])
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["day", "hour", "movement", "class_name", "lateness"])
