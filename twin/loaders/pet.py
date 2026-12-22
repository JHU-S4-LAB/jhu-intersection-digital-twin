"""Loaders for the PET near miss feeds.

raw_api/pet_heatmap.json (1.9 MB): events with PET <= 2 s. data = list of 343 class pair groups
    classType, shadowType    100 Pedestrian | 101 Bicycle | 102 Passenger Vehicle | 103 Truck | 104 Bus
    turningMovements         {"A,B": [event, ...]}  A = FOLLOWING road user's movement, B = LEADING one's
                             'N/A' = no movement (pedestrian outside a lane). 129 distinct pairs, 5,756 events.
    event = [lon, lat, pet_seconds, count, [object_ids], [speeds_kph]]
raw_api/pet_heatmap_1s.json (0.36 MB): the <= 1 s subset, 159 groups, 1,273 events. The 2 s file is
    NOT a superset of the 1 s file in the pipeline's CSV form (bands partition); verify for the JSON form
    before combining.
No timestamps in the heat map; the window must be declared (conflict window 2026-04-23 to 2026-06-30).
raw_api/pet_rate_conflict_type_1.json (VRU to vehicle) and _3.json (vehicle to vehicle): data = [[{time, value}]]
    time    '2026-04-23T09:00:00' hourly, local; 1,353 (type 1) and 1,626 (type 3) hours to 2026-06-30 23:00
    value   [n_0_2s, n_2_5s, n_5_10s]  hourly bucket counts
"""
from __future__ import annotations

import pandas as pd

from twin import config as C
from twin.loaders.common import read_wrapped_json

CLASS_CODES = {100: "Pedestrian", 101: "Bicycle", 102: "Passenger Vehicle", 103: "Truck", 104: "Bus"}


def load_pet_events(one_second: bool = False) -> pd.DataFrame:
    """Flatten the heat map into one row per event: class pair, following/leading movement, lon, lat, pet, ..."""
    data = read_wrapped_json(C.PET_HEATMAP_1S_JSON if one_second else C.PET_HEATMAP_JSON)
    rows = []
    for group in data:
        for pair, events in group["turningMovements"].items():
            following, leading = pair.split(",")
            for ev in events:
                lon, lat, pet, n, ids, speeds = ev
                rows.append(
                    {
                        "class_type": group["classType"],
                        "shadow_type": group["shadowType"],
                        "following_movement": following,
                        "leading_movement": leading,
                        "lon": lon,
                        "lat": lat,
                        "pet_sec": pet,
                        "count": n,
                        "object_ids": ids,
                        "speeds_kph": speeds,
                    }
                )
    return pd.DataFrame(rows)


def load_pet_rate(conflict_type: int) -> pd.DataFrame:
    path = C.PET_RATE_VRU_JSON if conflict_type == 1 else C.PET_RATE_VEH_JSON
    data = read_wrapped_json(path)[0]
    df = pd.DataFrame(data)
    df["time"] = pd.to_datetime(df["time"])
    df[["n_0_2s", "n_2_5s", "n_5_10s"]] = pd.DataFrame(df["value"].tolist(), index=df.index)
    return df.drop(columns=["value"])


def store_pieces(site_id: str, start: str, end: str, one_second: bool = False) -> pd.DataFrame:
    """Near misses of the heat map feed as the acquisition pipeline's store holds them. One row per stored response
    (a: first day, b: last day of the range it was requested for), class pair (c1 follower, c2 leader, codes of
    `CLASS_CODES`), movement pair "follower,leader" and time gap `pet`, with the number of events `n`. The feed carries
    no event time, so a response of one day (a equal to b) is the finest view there is. When the store holds two
    responses for the same range, the later one is kept."""
    from twin.loaders import pipeline_store as S
    last = {}
    for a, b, decoded in S.chunks(site_id, "pet_heatmap_1s" if one_second else "pet_heatmap", start, end):
        last[(str(a), str(b))] = decoded
    rows = []
    for (a, b), decoded in sorted(last.items()):
        for group in S._payload_rows(decoded):
            for pair, events in group["turningMovements"].items():
                for e in events:
                    rows.append({"a": a, "b": b, "c1": group["classType"], "c2": group["shadowType"], "pair": pair, "pet": e[2], "n": e[3]})
    return pd.DataFrame(rows, columns=["a", "b", "c1", "c2", "pair", "pet", "n"])
