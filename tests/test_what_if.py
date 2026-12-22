import pandas as pd

from twin.calibration.what_if import effect, merged


def test_merged_replaces_leaves_and_keeps_the_rest():
    base = {"ring": {"max": {"1": 30, "2": 20}, "left_delay": 10.0}, "sog": "a"}
    out = merged(base, {"ring": {"max": {"2": 40}}})
    assert out == {"ring": {"max": {"1": 30, "2": 40}, "left_delay": 10.0}, "sog": "a"}
    assert base["ring"]["max"]["2"] == 20


def test_merged_replaces_lists():
    assert merged({"ring": {"max_recall": ["1"]}}, {"ring": {"max_recall": ["4", "8"]}}) == {"ring": {"max_recall": ["4", "8"]}}


def _rows(vals):
    return pd.DataFrame([{"day": d, "seed": s, "group": "x", "measure": "m", "value": v} for (d, s), v in vals.items()])


def test_effect_pairs_days_and_averages_seeds():
    base = _rows({("a", 1): 10, ("a", 2): 12, ("b", 1): 20, ("b", 2): 22, ("c", 1): 30, ("c", 2): 30})
    changed = _rows({("a", 1): 13.5, ("a", 2): 13.5, ("b", 1): 23, ("b", 2): 25, ("c", 1): 34, ("c", 2): 33})      # day effects 2.5, 3.0, 3.5
    e = effect(base, changed).iloc[0]
    assert e["days"] == 3 and e["days in agreement"] == 3
    assert abs(e["effect"] - 3.0) < 1e-9
    assert e["low"] < 3.0 < e["high"] and e["clear"]


def test_effect_that_changes_sign_is_not_clear():
    base = _rows({("a", 1): 10, ("b", 1): 10, ("c", 1): 10})
    changed = _rows({("a", 1): 12, ("b", 1): 8, ("c", 1): 10.3})
    e = effect(base, changed).iloc[0]
    assert not e["clear"]


def test_robustness_counts_the_variants_that_keep_the_reading():
    from twin.calibration.what_if import robustness

    def eff(effect_, low, high):
        return pd.DataFrame([{"group": "x", "measure": "m", "effect": effect_, "low": low, "high": high, "clear": low > 0 or high < 0}])

    r = robustness(eff(-3.0, -4.5, -1.5), {"a": eff(-2.0, -3.0, -1.0), "b": eff(-0.5, -1.5, 0.5), "c": eff(-4.0, -5.0, -3.0)}, [("x", "m")]).iloc[0]
    assert r["reading"] == "down" and r["variants with the same reading"] == 2 and r["variants"] == 3
    assert r["other reading under"] == "b"
    assert r["lowest over the variants"] == -4.0 and r["highest over the variants"] == -0.5
    assert not r["all inside the interval"]
