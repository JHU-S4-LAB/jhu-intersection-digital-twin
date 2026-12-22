"""The site's file of key results is complete and the small pieces of `twin/results.py` do what they say."""
import pandas as pd

from twin import results as RP
from twin.safety import compare as CMP

KEY = RP.key()


def test_every_result_names_a_test_and_sets_that_exist():
    for name, res in KEY["results"].items():
        assert res["test"] in RP.TESTS, name
        assert RP.sets_of(res), name
        for s in RP.sets_of(res):
            assert s in KEY["sets"], s


def test_every_set_is_complete_and_inside_its_view():
    for name, st in KEY["sets"].items():
        assert st["tables"] and st["seeds"] and st["what"], name
        start, end = st["view"]
        assert all(start <= d <= end for d in st["days"]), name
        assert set(st.get("measure_days") or []) <= set(st["days"]), name
        assert set(st.get("seeds_of_day") or {}) <= set(st["days"]), name


def test_runs_of_a_set_follow_the_seeds_of_a_day():
    st = {"days": ["2026-06-08", "2026-06-09"], "seeds": [42, 43], "seeds_of_day": {"2026-06-09": [42]}}
    assert RP.runs_of(st) == [("2026-06-08", 42), ("2026-06-08", 43), ("2026-06-09", 42)]


def test_a_half_rounds_upward_also_when_stored_just_below():
    assert RP.r0(188.49999999999997) == 189
    assert RP.r0(188.4) == 188
    assert RP.r0(-10.7) == -11


def test_expected_numbers_cover_every_result():
    for name in KEY["results"]:
        assert KEY["expected"].get(name), name


def test_near_misses_of_a_run_by_pair(tmp_path):
    (tmp_path / "pet").mkdir()
    pd.DataFrame({"kind": ["crossing", "crossing", "crossing", "vru", "crossing"], "pet": [1.0, 2.0, 2.5, 1.0, 0.5],
                  "movement_follower": ["SW", "SW", "SW", "SW", "NE"], "movement_leader": ["NS", "NS", "NS", "NS", "SN"],
                  "t": [100.0, 40000.0, 200.0, 300.0, 50.0]}).to_csv(tmp_path / "pet" / "pet_events.csv", index=False)
    t = CMP.run_pairs(tmp_path, 2.0, cut=32400).set_index("pair")
    assert t.loc["SW,NS", "n"] == 2 and t.loc["SW,NS", "early"] == 1          # the 2.5 s event and the pedestrian event are left out
    assert t.loc["NE,SN", "n"] == 1 and t.loc["NE,SN", "early"] == 1
