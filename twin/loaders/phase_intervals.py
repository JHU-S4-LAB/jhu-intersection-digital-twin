"""Loader for raw_api/phase_interval_phase_<label>_<id>.json: per cycle phase intervals.

Schema: data = list of records, one per cycle of that phase
    cycle_start         '2026-01-01T05:00:26.154517Z'  LOCAL wall clock despite the Z suffix
                        (pipeline FIELD_REFERENCE.md section 8: the interval feed's cycle_start is local)
    cycle_end           same convention
    red_duration_sec    seconds of red in the cycle
    green_duration_sec  seconds of green
    yellow_duration_sec seconds of yellow (about 4.0 s at this site)
    phase_id            BlueCity phase id
Record counts (api_probe_summary.json): phase 1: 68,474; 2: 68,379; 3: 126,750; 4: 37,198; 7: 67,979; 8: 40,942.
Coverage (measured, reports/feed_ranges.json): phases 1, 2, 4, 8 stop on 2026-02-19 12:25 (four of six
phases stopped reporting, pipeline FIELD_REFERENCE section 10); phases 3 and 7 (the two protected lefts)
continue to 2026-06-30. Timestamp convention: cycle_start carries a Z but its values line up with the
*_local columns of simple_delay / occupancy_ratio (UTC minus 4 h, fixed), not with their UTC columns;
the first record is 2026-01-01T05:00 and the last 2026-07-01T03:58, so the offset has to be settled
against the count CSV wall clock before any per hour comparison. Exact per phase ranges are measured by
`inventory()`.
A skipped actuated phase inflates its own red duration; do not reconstruct cycle length from durations.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from twin import config as C
from twin.loaders.common import read_wrapped_json


def load_phase_intervals(phase_id: int, path: Path | None = None) -> pd.DataFrame:
    data = read_wrapped_json(path or C.phase_file("phase_interval", phase_id))
    df = pd.DataFrame(data)
    for col in ("cycle_start", "cycle_end"):
        df[col] = pd.to_datetime(df[col].str.rstrip("Z"), format="ISO8601")  # local wall clock, drop the misleading Z
    df["cycle_length_sec"] = df["red_duration_sec"] + df["green_duration_sec"] + df["yellow_duration_sec"]
    return df


def inventory(phase_id: int) -> dict:
    df = load_phase_intervals(phase_id)
    return {
        "phase_id": phase_id,
        "phase_label": C.PHASE_IDS[phase_id],
        "records": int(len(df)),
        "first": str(df["cycle_start"].min()),
        "last": str(df["cycle_start"].max()),
        "median_green_sec": float(df["green_duration_sec"].median()),
        "median_yellow_sec": float(df["yellow_duration_sec"].median()),
        "median_red_sec": float(df["red_duration_sec"].median()),
    }
