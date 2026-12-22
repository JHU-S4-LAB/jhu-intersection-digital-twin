import xml.etree.ElementTree as ET

import numpy as np

from twin.demand import arrival_groups as AG


def _routes(tmp_path, n=600):
    rng = np.random.default_rng(1)
    t = np.sort(rng.uniform(0, 1800, n))
    lines = ["<routes>"]
    for i, x in enumerate(t):
        edges = "up_w w_in out_e" if i % 3 else "s_in out_n"
        lines.append(f'  <vehicle id="v{i}" depart="{x:.2f}" type="car"><route edges="{edges}"/></vehicle>')
    lines.append("</routes>")
    f = tmp_path / "demand_car.rou.xml"
    f.write_text("\n".join(lines), encoding="utf-8")
    return f


def _read(f):
    return {v.get("id"): (float(v.get("depart")), v.find("route").get("edges")) for v in ET.parse(f).getroot().iter("vehicle")}


def test_windows_cover_only_the_slot():
    w = AG.windows_in_slot(300.0, 90.0, 36.0, 0.0)
    assert w == [(300.0, 306.0), (360.0, 396.0), (450.0, 486.0), (540.0, 576.0)]       # the release of 270 to 306 is cut at the slot start
    assert all(300.0 <= a < b <= 600.0 for a, b in w)


def test_regroup_keeps_five_minute_totals_and_other_approaches(tmp_path):
    f = _routes(tmp_path)
    before = _read(f)
    moved = AG.regroup([f], {"W": "w_in", "S": "s_in"}, {"W": {"cycle": 90, "window": 36}}, seed=42)
    after = _read(f)
    west = [k for k, (_, e) in before.items() if "w_in" in e]
    assert moved == {"W": len(west)}
    assert all(after[k] == before[k] for k in before if k not in west)                  # other approaches untouched
    slot = lambda t: int(t // 300)
    assert sorted(slot(before[k][0]) for k in west) == sorted(slot(after[k][0]) for k in west)
    assert all((after[k][0] % 90) <= 36.0 + 1e-6 for k in west)                          # every moved departure is inside a release
    order = [float(v.get("depart")) for v in ET.parse(f).getroot().iter("vehicle")]
    assert order == sorted(order)


def test_share_and_seed(tmp_path):
    f = _routes(tmp_path)
    before = _read(f)
    moved = AG.regroup([f], {"W": "w_in"}, {"W": {"cycle": 120, "window": 48, "share": 0.5}}, seed=7)
    west = [k for k, (_, e) in before.items() if "w_in" in e]
    assert 0.4 * len(west) < moved["W"] < 0.6 * len(west)
    a = _read(f)
    g = _routes(tmp_path)
    AG.regroup([g], {"W": "w_in"}, {"W": {"cycle": 120, "window": 48, "share": 0.5}}, seed=7)
    assert _read(g) == a                                                                 # the same seed gives the same times
