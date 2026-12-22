"""Loader for raw_api/jaywalking_ocw.json: outside crosswalk pedestrian events.

Schema: data = list of 2,441 records (all class_type 10 = Pedestrian)
    timestamp_enter, timestamp_exit                UTC
    timestamp_enter_local, timestamp_exit_local    local wall clock (Z suffix is decoration)
    time_difference          seconds in the zone
    sensor, object_id
    class_type               10 Pedestrian (11 Bicycle possible, none present)
    trajectory               flat list [x0, y0, x1, y1, ...] in sensor local metres; pipeline ARCHITECTURE.md
                             says +x = north, +y = east with a site verified (x, -y) correction before applying
                             the zone derived affine to map coordinates
    distance_to_sensor       metres
    entry_point              [x, y]
    recording_path           'Edge-*.../data.gz' string (not fetched; no replay work this semester)
    recording_detect_version
Coverage: first local entry 2026-01-01 11:43 (a handful in January), bulk from 2026-02-01; last 2026-06-30.
"""
from __future__ import annotations

import pandas as pd

from twin import config as C
from twin.loaders.common import read_wrapped_json


def load_ocw() -> pd.DataFrame:
    df = pd.DataFrame(read_wrapped_json(C.OCW_JSON))
    for col in ("timestamp_enter_local", "timestamp_exit_local"):
        df[col] = pd.to_datetime(df[col].str.rstrip("Z"))
    return df
