"""What a second intersection needed and Lottsford did not: approaches read from count zones, a lead interval, a left
turn with no arrow. Each is tested on made-up inputs, so the tests run with any site file."""
from twin.loaders.zones import Zone
from twin.network import site as S
from twin.signal import programs as PR
from twin.signal.ring_controller import Detector, Phase, RingController


def _square(label, x0, y0, x1, y1):
    lon0, lat0 = S.UTM_TO_WGS84.transform(x0, y0)
    lon1, lat1 = S.UTM_TO_WGS84.transform(x1, y1)
    return Zone(label, label, "Event Zone", [(lon0, lat0), (lon1, lat0), (lon1, lat1), (lon0, lat1)], [])


def test_approach_from_a_count_zone():
    """A count zone south of the box, 9 m wide and 30 m long: the stop bar is its edge on the box, the traffic heads
    north, and three lanes read by a person are laid out from the median (west, the driver's left) to the curb."""
    box = _square("box", 334000, 4303000, 334020, 4303020)
    zone = _square("count", 334010, 4302970, 334019, 4303000)
    a = S.approach_from_count_zone(zone, box, ["LT", "L1", "RT"], 19.0)
    assert abs(a["travel_bearing_deg"] - 0) < 3 or abs(a["travel_bearing_deg"] - 360) < 3
    x, y = S.WGS84_TO_UTM.transform(a["stop_bar_centre"]["lon"], a["stop_bar_centre"]["lat"])
    assert abs(y - 4303000) < 2.5 and abs(x - 334014.5) < 1.5
    xs = [S.WGS84_TO_UTM.transform(r["stop_bar_lon"], r["stop_bar_lat"])[0] for r in a["lanes"]]
    assert xs[0] < xs[1] < xs[2]
    assert [r["lane"] for r in a["lanes"]] == ["LT", "L1", "RT"] and all(r["zone_length_m"] == 19.0 for r in a["lanes"])


def _lead_controller(calls_5: bool):
    """Main street phases 2 and 6 with a lead 5 before 6, and a side street phase 3."""
    ph = {"2": Phase("2", 35, 35, 3, 4.5, 2, [Detector("d2")], recall=True),
          "5": Phase("5", 5, 15, 3, 3.5, 1.5, [Detector("d5")]),
          "6": Phase("6", 35, 35, 3, 4.5, 2, [Detector("d6")], recall=True),
          "3": Phase("3", 6, 20, 3, 4, 1, [Detector("d3")])}
    c = RingController("tls", [[["2"], ["5", "6"]], [["3"]]], ph, lambda ps: str(sorted(ps.items())), together=[["2", "6"]], rest_in_red=False)
    occ = {"d2": True, "d5": calls_5, "d6": True, "d3": True}
    t = 0.0
    while t < 200:
        c.advance(t, occ)
        t += 0.5
    return c.log


def test_lead_interval_holds_the_opposing_phase():
    log = _lead_controller(True)
    s2 = next(r for r in log if r[1] == "2")
    s5 = next(r for r in log if r[1] == "5")
    s6 = next(r for r in log if r[1] == "6")
    assert s5[0] == s2[0] and s5[2] == 15                      # the lead starts with phase 2 and runs to its maximum
    assert s6[0] == s5[0] + 15 + 3.5 + 1.5                     # phase 6 starts after the lead's green, yellow and red: 20 s
    assert s2[0] + s2[2] == s6[0] + s6[2] and s6[2] == 35      # both end together, phase 2 lasted 55 s
    assert s2[2] == 55


def test_lead_interval_is_skipped_without_a_call():
    log = _lead_controller(False)
    assert not [r for r in log if r[1] == "5"]
    s2 = next(r for r in log if r[1] == "2")
    s6 = next(r for r in log if r[1] == "6")
    assert s2[0] == s6[0] and s2[2] == s6[2] == 35


def test_a_left_turn_with_no_arrow_yields_on_its_through_green(monkeypatch):
    monkeypatch.setattr(PR, "PROTECTED", {"NS": "6"})
    monkeypatch.setattr(PR, "PERMISSIVE", {"NE": "6"})
    monkeypatch.setattr(PR, "RIGHT_ON_RED", set())
    assert PR.link_state("NE", {"6": "green"}) == "g" and PR.link_state("NS", {"6": "green"}) == "G"
    assert PR.link_state("NE", {"6": "yellow"}) == "y" and PR.link_state("NE", {}) == "r"


def test_lag_share_counts_the_greens_that_start_late():
    import pandas as pd
    from twin.calibration.procedure import lag_share
    g = pd.DataFrame({"phase": ["2", "6", "2", "6", "2", "6", "2", "6"],
                      "start": [30000.0, 30000.0, 30100.0, 30115.0, 30200.0, 30220.0, 30300.0, 30300.5]})
    assert lag_share(g, "2", "6") == 50.0


def test_the_calibration_tag_follows_the_settings():
    from twin.calibration.procedure import tag_of
    assert tag_of({"a": 1, "b": {"c": 2}}) == tag_of({"b": {"c": 2}, "a": 1}) != tag_of({"a": 1, "b": {"c": 3}})
