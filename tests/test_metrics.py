import numpy as np
import pandas as pd

from twin.metrics import compare_by_movement_hour, geh, geh_pass_share
from twin import config as C


def test_geh_scalar_and_zero():
    assert geh(100, 100) == 0.0
    assert abs(geh(120, 100) - np.sqrt(2 * 400 / 220)) < 1e-9
    assert geh(0, 0) == 0.0


def test_compare_by_movement_hour_restricts_hours():
    counted = pd.DataFrame({"NS": [100, 200, 300]}, index=[5, 6, 7])
    modelled = pd.DataFrame({"NS": [100, 320, 300]}, index=[5, 6, 7])
    cmp_ = compare_by_movement_hour(modelled, counted, hours=range(6, 8))
    assert set(cmp_["hour"]) == {6, 7}
    assert not bool(cmp_.loc[cmp_["hour"] == 6, "pass"].item())
    assert bool(cmp_.loc[cmp_["hour"] == 7, "pass"].item())
    assert 0 < geh_pass_share(cmp_) < 1


def test_movement_algebra():
    assert C.turn_type("SW") == "left"
    assert C.turn_type("SE") == "right"
    assert C.turn_type("SN") == "through"
    assert C.turn_type("NN") == "uturn"
    assert C.turn_type("ES") == "left"
    assert C.turn_type("EN") == "right"
    assert C.opposing_through("SW") == "NS"
    assert len(C.ALL_MOVEMENTS) == 16
