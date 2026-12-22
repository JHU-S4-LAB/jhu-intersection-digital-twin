"""Synthetic check of the near miss post processor: two road users crossing at a known point with a known time gap."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twin.safety import pet as P  # noqa: E402


def _track(vid, heading, t_at_point, speed, point=(50.0, 50.0), length=5.0, t0=4.0, t1=17.0, step=0.5):
    """Front bumper positions of a vehicle whose centre passes `point` at `t_at_point`."""
    rad = np.deg2rad(heading)
    ux, uy = np.sin(rad), np.cos(rad)
    t = np.arange(t0, t1 + 1e-9, step)
    s = speed * (t - t_at_point) + length / 2.0
    return pd.DataFrame({"t": t, "id": vid, "kind": "vehicle", "x": point[0] + s * ux, "y": point[1] + s * uy,
                         "angle": heading, "speed": speed, "vtype": "car"})


def _events(gap, same_exit=False):
    fcd = pd.concat([_track("a", 90.0, 10.0, 10.0), _track("b", 0.0, 10.0 + gap, 10.0)], ignore_index=True)
    users = pd.DataFrame({"veh_id": ["a", "b"], "movement": ["WE", "SE" if same_exit else "SN"], "class_type": ["Passenger Vehicle"] * 2})
    f = P.attach_users(fcd, users)
    shape = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    return P.events(f, shape, cell=1.0, max_pet=10.0, step=0.5)[0]


def test_point_arrival_pet_matches_the_gap():
    for gap in (0.7, 1.2, 3.4):
        e = _events(gap)
        assert len(e) == 1
        r = e.iloc[0]
        assert r["id_leader"] == "a" and r["id_follower"] == "b"
        assert abs(r["pet"] - gap) < 0.12, (gap, r["pet"])
        assert abs(r["x"] - 50) <= 1.5 and abs(r["y"] - 50) <= 1.5
        assert abs(r["angle"] - 90) < 1e-6
        assert r["kind"] == "crossing"
        # the leader needs about (length + width) / speed = 0.68 s to clear, so the encroachment PET is smaller
        assert r["pet_encroachment"] < r["pet"] - 0.3


def test_same_approach_is_not_a_conflict_and_same_exit_is_a_merge():
    fcd = pd.concat([_track("a", 90.0, 10.0, 10.0), _track("b", 90.0, 11.5, 10.0)], ignore_index=True)
    users = pd.DataFrame({"veh_id": ["a", "b"], "movement": ["WE", "WE"], "class_type": ["Passenger Vehicle"] * 2})
    shape = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    assert P.events(P.attach_users(fcd, users), shape)[0].empty
    assert _events(1.2, same_exit=True).iloc[0]["kind"] == "merging"


def test_bluecity_shape():
    e = _events(1.2)
    e["lon"], e["lat"] = -76.8417, 38.9038
    recs = P.heatmap_records(e, 2.0)
    assert recs[0]["classType"] == 102 and recs[0]["shadowType"] == 102
    cell = recs[0]["turningMovements"]["SN,WE"][0]            # follower movement first, then the leader's
    assert cell[3] == 1 and abs(cell[2] - 1.2) < 0.12 and cell[5] == [36.0]
    rate = P.rate_records(e, "2026-05-21", vru=False)
    assert rate[0][0]["value"] == [1, 0, 0] and len(rate[0]) == 24


if __name__ == "__main__":
    test_point_arrival_pet_matches_the_gap()
    test_same_approach_is_not_a_conflict_and_same_exit_is_a_merge()
    test_bluecity_shape()
    print("pet tests pass")
