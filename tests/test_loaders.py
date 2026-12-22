import pytest

from twin import config as C
from twin.loaders.phase_table import load_phase_table
from twin.loaders.zones import load_zones, lane_zones

pytestmark = pytest.mark.skipif(not C.EVIDENCE_DIR.exists(), reason="pipeline data not on this machine")


def test_phase_table():
    pt = load_phase_table()
    assert [p.label for p in pt.phases] == ["1", "2", "3", "4", "7", "8"]
    assert pt.by_label("3").protected() == ["SW"]
    assert pt.by_label("8").permissive() == ["SE"]
    mp = pt.movement_phase_map()
    assert mp["SW"]["status"] == "protected"
    assert mp["WS"]["status"] == "permissive"
    assert mp["NN"]["status"] == "unserved"


def test_zones():
    zones = load_zones()
    assert len(zones) == 35
    lanes = lane_zones(zones)
    assert len(lanes) == 16
    by_dir = {}
    for z in lanes:
        by_dir.setdefault(z.lane_info["direction"], []).append(z.lane_info["lane"])
    assert sorted(by_dir["EB"]) == ["L1", "L2", "LT", "LTS"]
    assert sorted(by_dir["NB"]) == ["L1", "L2", "LT", "RT"]
