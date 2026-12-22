import pandas as pd

from twin.calibration.margins import check, intervals, per_day, summary


def _values():
    rows = []
    for day, f, m1, m2 in (("a", 10.0, 11.0, 13.0), ("b", 12.0, 13.0, 13.0)):
        rows.append({"source": "field", "phase": "p", "measure": "median green s", "day": day, "seed": 0, "value": f})
        rows.append({"source": "model", "phase": "p", "measure": "median green s", "day": day, "seed": 1, "value": m1})
        rows.append({"source": "model", "phase": "p", "measure": "median green s", "day": day, "seed": 2, "value": m2})
    for day, f, m in (("a", 40.0, 46.0), ("b", 40.0, 46.0)):
        rows.append({"source": "field", "phase": "q", "measure": "wait", "day": day, "seed": 0, "value": f})
        rows.append({"source": "model", "phase": "q", "measure": "wait", "day": day, "seed": 1, "value": m})
    return pd.DataFrame(rows)


def test_absolute_margin_uses_day_means_of_seed_means():
    t = check(_values(), [{"measure": "median green s", "tolerance": 2.0, "kind": "absolute"}], "model")
    r = t.iloc[0]
    assert abs(r["gap"] - 1.5) < 1e-9 and r["within"]       # days: 12 against 10 and 13 against 12


def test_percent_margin_and_known_offset():
    t = check(_values(), [{"measure": "wait", "tolerance": 10, "kind": "percent", "offsets": ["q"]}], "model")
    r = t.iloc[0]
    assert abs(r["gap %"] - 15.0) < 1e-9 and not r["within"] and r["known offset"]
    s = summary(t).iloc[0]
    assert s["within"] == "0 of 0" and s["known offsets within"] == "0 of 1"


def _days(gaps, field=20.0):
    rows = []
    for i, g in enumerate(gaps):
        rows.append({"source": "field", "phase": "p", "measure": "median green s", "day": f"d{i}", "seed": 0, "value": field})
        rows.append({"source": "model", "phase": "p", "measure": "median green s", "day": f"d{i}", "seed": 1, "value": field + g})
    return pd.DataFrame(rows)


def test_per_day_counts_each_day_against_its_own_field_day():
    mg = [{"measure": "median green s", "tolerance": 2.0, "kind": "absolute"}, {"measure": "wait", "tolerance": 10, "kind": "percent", "offsets": ["q"]}]
    t = per_day(_values(), mg, "model").set_index("day")
    assert t.loc["a", "inside"] == 1 and t.loc["b", "inside"] == 1      # gaps 2.0 and 1.0, mean of the seeds within the day
    assert t.loc["a", "of"] == 1                                         # the known offset is not counted
    t = per_day(_values(), [{"measure": "median green s", "tolerance": 1.5, "kind": "absolute"}], "model").set_index("day")
    assert t.loc["a", "inside"] == 0 and t.loc["b", "inside"] == 1


def test_interval_verdicts():
    mg = [{"measure": "median green s", "tolerance": 2.0, "kind": "absolute"}]
    r = intervals(_days([0.9, 1.0, 1.1, 1.0]), mg, "model").iloc[0]
    assert r["verdict"] == "inside" and abs(r["gap"] - 1.0) < 1e-9 and r["low"] < 1.0 < r["high"] and r["days"] == 4
    assert intervals(_days([2.9, 3.0, 3.1, 3.0]), mg, "model").iloc[0]["verdict"] == "outside"
    assert intervals(_days([-2.9, -3.0, -3.1, -3.0]), mg, "model").iloc[0]["verdict"] == "outside"
    assert intervals(_days([0.0, 4.0, 1.0, 3.0]), mg, "model").iloc[0]["verdict"] == "not settled"       # mean 2.0, wide
    assert intervals(_days([1.0]), mg, "model").empty                                                     # one day gives no interval


def test_interval_half_width_is_students_t_over_the_days():
    r = intervals(_days([0.0, 2.0]), [{"measure": "median green s", "tolerance": 10, "kind": "percent"}], "model").iloc[0]
    # two days: mean 1, sd 1.41421, t(0.975, 1) = 12.7062, half width 12.7062 * 1.41421 / 1.41421
    assert abs(r["high"] - r["low"] - 2 * 12.7062) < 1e-3 and abs(r["margin"] - 2.0) < 1e-9 and r["verdict"] == "not settled"
