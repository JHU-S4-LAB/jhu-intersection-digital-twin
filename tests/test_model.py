"""The settings file of the model and the pieces of the run and report that need no simulation."""
import numpy as np
import pandas as pd
import pytest

from twin import model as M
from twin import scoring as SCO
from twin.calibration.what_if import merged


def test_settings_file_is_complete():
    m = M.load()
    assert {"name", "site", "base_params", "spec"} <= set(m)
    assert set(m["spec"]) <= M.KNOWN
    for key in ("phase_names", "approach_lanes", "left_pockets", "permitted_lefts", "red_running_movements", "companion_phase"):
        assert key in m["site"]
    for key in ("tau", "startup_delay", "accel", "min_gap", "speed_mean", "startup_delay_heavy", "vehext", "detector_length"):
        assert key in m["base_params"]


def test_every_phase_has_a_name_and_a_passage_time():
    m = M.load()
    assert set(m["spec"]["vehext_phase"]) == set(m["site"]["phase_names"])


def test_unknown_setting_is_refused(tmp_path):
    spec = merged(M.load()["spec"], {"no_such_setting": 1})
    with pytest.raises(ValueError, match="no_such_setting"):
        M.simulate(spec, 42, "2026-10-05", tmp_path / "run")
    assert not (tmp_path / "run").exists()      # refused before anything is written


def test_a_change_touches_only_what_it_names():
    base = M.load()["spec"]
    changed = merged(base, {"ring": {"max": {"3": 15}}})
    assert changed["ring"]["max"]["3"] == 15
    assert changed["ring"]["max"]["4"] == base["ring"]["max"]["4"]
    assert changed["ring"]["detectors"] == base["ring"]["detectors"]
    assert "3" not in base["ring"]["max"]         # the base is left as it was
    assert changed["gap_entry"] == base["gap_entry"]


def test_stop_or_go_groups():
    assert M.group_of("Passenger Vehicle", "WE") == "car WE"
    assert M.group_of("Truck", "WE") == "heavy"
    assert M.group_of("Bus", "NS") == "heavy"
    assert M.group_of("Pedestrian", "NS") == ""


def test_metrics_file_accepts_the_older_name(tmp_path):
    assert M.metrics_file(tmp_path).name == "metrics.json"
    assert not M.done(tmp_path)
    (tmp_path / "week4_metrics.json").write_text("[]")
    assert M.metrics_file(tmp_path).name == "week4_metrics.json"
    (tmp_path / "metrics.json").write_text("[]")
    assert M.metrics_file(tmp_path).name == "metrics.json"
    assert M.done(tmp_path)


def test_delay_spread_reports_the_tail():
    phases = list(M.phase_names())
    loss = np.concatenate([np.full(95, 10.0), np.full(5, 200.0)])        # 95 drivers lose 10 s, 5 lose 200 s
    trips = pd.DataFrame({"phase": [phases[0]] * 100, "hour": [8] * 100, "time_loss": loss})
    rows = {(r["group"], r["measure"]): r["value"] for r in SCO.delay_spread(trips)}
    name = M.phase_names()[phases[0]]
    assert rows[(name, "delay of the median driver, s")] == 10.0
    assert rows[(name, "longest delay, s")] == 200.0
    assert rows[(name, "drivers delayed more than 120 s, %")] == pytest.approx(5.0)
    assert rows[("whole intersection", "delay of the 95th percentile driver, s")] > 10.0
    assert trips["time_loss"].mean() == pytest.approx(19.5)             # the mean alone would hide the five


def test_delay_spread_ignores_hours_outside_the_scored_day():
    phases = list(M.phase_names())
    trips = pd.DataFrame({"phase": [phases[0]] * 2, "hour": [3, 8], "time_loss": [500.0, 10.0]})
    rows = {(r["group"], r["measure"]): r["value"] for r in SCO.delay_spread(trips)}
    assert rows[("whole intersection", "longest delay, s")] == 10.0
