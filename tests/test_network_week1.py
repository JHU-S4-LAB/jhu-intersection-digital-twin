"""The network checkpoint as a test: reads the committed audit and drive test results (no SUMO needed)."""
import json
from pathlib import Path

import pytest

from twin import config as C

AUDIT = C.REPORTS_DIR / "net_audit_final.json"
DRIVE = C.REPORTS_DIR / "drive_test.json"
pytestmark = pytest.mark.skipif(not AUDIT.exists(), reason="build the network first")


def test_all_sixteen_movements_connected_on_one_junction():
    a = json.load(open(AUDIT))
    assert a["joined"] is True
    cov = a["movement_coverage"]
    assert all(cov[m]["connected"] for m in C.ALL_MOVEMENTS)
    assert len(a["crossings"]) == 4


def test_lane_counts_match_zones():
    a = json.load(open(AUDIT))
    dir_of = {"W": "EB", "E": "WB", "S": "NB", "N": "SB"}
    for letter, recs in a["incoming"].items():
        veh = [r for r in recs if r["is_vehicle_edge"]]
        assert len(veh) == 1, letter
        assert veh[0]["vehicle_lane_count"] == a["expected_lanes_from_zones"][dir_of[letter]]


def test_drive_test_all_pass():
    if not DRIVE.exists():
        pytest.skip("drive test not run")
    results = json.load(open(DRIVE))
    assert len(results) == 16
    assert all(r["pass"] for r in results)


def test_detectors_cover_every_lane_zone():
    det = C.DETECTORS_ADD.read_text(encoding="utf-8")
    site = json.load(open(C.SITE_JSON))
    for d, a in site["approaches"].items():
        for ln in a["lanes"]:
            assert f'id="{d}_{ln["lane"]}_{a["approach"]}"' in det
