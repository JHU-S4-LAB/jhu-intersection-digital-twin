"""Crosswalk pedestrians: leg matching from the network, walk phases from the phase table, default program untouched."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twin import config as C  # noqa: E402
from twin.demand import build as demand  # noqa: E402
from twin.demand import pedestrians as PD  # noqa: E402
from twin.signal import programs as PR  # noqa: E402


def _crosswalks():
    import sumolib
    net = sumolib.net.readNet(str(C.NET_FINAL), withInternal=True)
    jid = json.load(open(C.REPORTS_DIR / "net_audit_final.json"))["main_junction"]["id"]
    spec = demand.spec()
    return net, PD.crosswalks(net, jid, spec["approach_edges"], spec["exit_edges"]), spec


def test_each_crosswalk_crosses_one_leg_and_walks_with_the_right_turn_phase():
    net, cw, spec = _crosswalks()
    assert sorted(c["leg"] for c in cw) == ["E", "N", "S", "W"]
    for c in cw:
        assert c["lr"][0] == spec["approach_edges"][c["leg"]] and c["lr"][1] == spec["exit_edges"][c["leg"]]
        assert c["rl"][0] != c["lr"][0] and c["rl"][1] != c["lr"][1]
    wp = PD.walk_phases(cw, PR.PROTECTED, PR.RIGHT_ON_RED)
    by_leg = {c["leg"]: wp[c["index"]] for c in cw}
    assert by_leg == {"N": "2", "E": "8", "S": "1", "W": "4"}


def test_walk_option_changes_only_the_crosswalk_links():
    _, cw, _ = _crosswalks()
    wp = PD.walk_phases(cw, PR.PROTECTED, PR.RIGHT_ON_RED)
    base = dict(re.findall(r'name="(\d)" state="([^"]*)"', PR.nema_program({})[0]))
    walk = dict(re.findall(r'name="(\d)" state="([^"]*)"', PR.nema_program({"ped_walk": wp})[0]))
    n_veh = len(next(iter(base.values()))) - len(cw)
    for ph in base:
        assert base[ph][:n_veh] == walk[ph][:n_veh]
        assert set(base[ph][n_veh:]) == {"r"}
        assert walk[ph][n_veh:].count("G") == sum(1 for v in wp.values() if v == ph)


if __name__ == "__main__":
    test_each_crosswalk_crosses_one_leg_and_walks_with_the_right_turn_phase()
    test_walk_option_changes_only_the_crosswalk_links()
    print("pedestrian tests pass")
