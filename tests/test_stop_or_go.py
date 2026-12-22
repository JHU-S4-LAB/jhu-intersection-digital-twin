"""Pure-function tests of the stop-or-go controller, its fit and the driver trait builder (no simulation)."""
from pathlib import Path

import numpy as np
import pandas as pd

from twin.calibration import stop_or_go as SG
from twin.demand import driver_types as DT
from twin.signal.stop_or_go import StopOrGo, travel_time


def test_travel_time_at_speed_and_from_rest():
    assert abs(travel_time(28.0, 14.0) - 2.0) < 1e-9                      # already at speed: distance over speed
    assert abs(travel_time(4.0, 0.0, accel=2.0) - 2.0) < 1e-9              # from rest: sqrt(2 d / a)
    assert travel_time(0.0, 5.0) == 0.0
    assert travel_time(200.0, 0.0) > travel_time(200.0, 10.0)


def test_go_probability_reads_the_curve_and_is_zero_beyond_it():
    s = StopOrGo("tls", {0: "WE"}, {"W": "a"}, {"E": "b"}, {"car WE": [(2.5, 1.0), (4.0, 0.8), (5.0, 0.3)]}, SG.group_of, {"car": "Passenger Vehicle"}, seed=1)
    assert s.p_go("car WE", 1.0) == 1.0
    assert s.p_go("car WE", 3.9) == 0.8
    assert s.p_go("car WE", 4.5) == 0.3
    assert s.p_go("car WE", 6.0) == 0.0


def test_fit_step_moves_toward_the_field_and_stays_monotone():
    groups = ["car WE"]
    curves = SG.first_curves(groups, [(4.0, 1.0), (5.0, 0.5), (7.0, 0.2)])
    edges = SG.ENTRY_EDGES[:-1]
    field = pd.DataFrame([np.full(len(edges), 10.0)], index=groups, columns=edges)
    model = pd.DataFrame([np.full(len(edges), 20.0)], index=groups, columns=edges)       # twice the field everywhere
    new = SG.update(curves, field, model)["car WE"]
    p_old, p_new = [q for _, q in curves["car WE"]], [q for _, q in new]
    assert p_new[0] == 1.0                                                  # closer than the first entry bin: always go
    assert all(b <= a + 1e-12 for a, b in zip(p_old[1:], p_new[1:]))        # too many entries: probabilities fall
    assert abs(p_new[1] - 0.5 * p_old[1]) < 1e-9
    assert all(p_new[i] >= p_new[i + 1] - 1e-12 for i in range(len(p_new) - 1))


def test_driver_traits_are_written_as_one_distribution_per_movement(tmp_path: Path):
    vt = tmp_path / "vtypes.add.xml"
    vt.write_text('<additional>\n  <vType id="car" vClass="passenger" tau="1.2"/>\n</additional>', encoding="utf-8")
    rou = tmp_path / "demand.rou.xml"
    rou.write_text('<routes>\n  <vehicle id="v1" type="car" depart="0"><route edges="feed a b"/></vehicle>\n'
                   '  <vehicle id="v2" type="car" depart="1"><route edges="feed a c"/></vehicle>\n</routes>', encoding="utf-8")

    def traits_for(base, move):
        return [[({"tau": 2.0}, 1.0)], [({}, 0.8), ({"jmIgnoreJunctionFoeProb": 1}, 0.2)]] if move == "WE" else []

    new = DT.apply(vt, [rou], {"W": "a"}, {"E": "b", "N": "c"}, traits_for)
    txt, routes = vt.read_text(encoding="utf-8"), rou.read_text(encoding="utf-8")
    assert 'vTypeDistribution id="car__WE"' in txt and 'probabilities="0.800000 0.200000"' in txt
    assert txt.count('tau="2.0"') == 2 and 'tau="1.2"' in txt             # the copies carry the new value, the base keeps its own
    assert 'id="v1" type="car__WE"' in routes and 'id="v2" type="car"' in routes
    assert new["car__WE"] == "car" and len(new) == 3
