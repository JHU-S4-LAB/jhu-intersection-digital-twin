import json

import pandas as pd

from twin import search as SE

G, W = "median green s", "wait of the first in line at the green, s"


def _write(tmp_path, cand_gap):
    """Two views of three days each, one phase, two measures. Field 20 and 30, model as it is 2 off on both,
    the candidate `cand_gap` off on both, with a small day effect so the days are not ties."""
    cache = tmp_path / "cache"
    cache.mkdir()
    tags, d = ["t1", "t2"], 0
    for tag in tags:
        rows = {"field": [], "base": [], "cand": []}
        for _ in range(3):
            d += 1
            for meas, f in ((G, 20.0), (W, 30.0), (SE.SCO.WAIT_SEEN, 30.0)):       # the wait in both of its readings, as the cache holds it
                rows["field"].append({"day": f"d{d}", "seed": None, "phase": "p", "measure": meas, "value": f, "source": "field"})
                rows["base"].append({"day": f"d{d}", "seed": 42, "phase": "p", "measure": meas, "value": f + 2.0 + 0.01 * d, "source": SE.BASE, "teleports": 0})
                rows["cand"].append({"day": f"d{d}", "seed": 42, "phase": "p", "measure": meas, "value": f + cand_gap + 0.02 * d, "source": "cand", "teleports": 0})
        for w, r in rows.items():
            pd.DataFrame(r).to_csv(cache / f"{w}_{tag}.csv", index=False)
    spread = tmp_path / "spread.json"
    spread.write_text(json.dumps({"spread": [{"phase": "p", "measure": m, "sd": 1.0, "mean": 0.0, "days": 9} for m in (G, W, SE.SCO.WAIT_SEEN)]}), encoding="utf-8")
    margins = tmp_path / "margins.json"
    margins.write_text(json.dumps({"phase_measures": [{"measure": G, "tolerance": 3.0, "kind": "absolute"}, {"measure": W, "tolerance": 20, "kind": "percent"}]}), encoding="utf-8")
    return cache, tags, spread, margins


def test_final_rule_passes_when_closer_on_every_day_and_count_not_lower(tmp_path):
    cache, tags, spread, margins = _write(tmp_path, 1.0)
    text = SE.pooled_check("cand", tags, spread, margins, tmp_path / "out", cache, rule="final", alpha=0.05)
    assert "over 6 days in 2 views" in text and "days on which the candidate is closer: 6 of 6" in text
    assert "inside 2 sd: model as it is 0, candidate 2" in text and "**Passes.**" in text
    z = pd.read_csv(tmp_path / "out_z.csv")
    assert len(z) == 2 and set(z["measure"]) == {G, W} and (z["cand"].abs() < z[SE.BASE].abs()).all()


def test_final_rule_fails_when_the_candidate_is_farther(tmp_path):
    cache, tags, spread, margins = _write(tmp_path, 3.0)
    text = SE.pooled_check("cand", tags, spread, margins, tmp_path / "out", cache, rule="final")
    assert "days on which the candidate is closer: 0 of 6" in text and "**Fails.**" in text


def test_harm_rule_counts_registered_margins(tmp_path):
    cache, tags, spread, margins = _write(tmp_path, 1.0)
    text = SE.pooled_check("cand", tags, spread, margins, tmp_path / "out", cache, margins_needed=2, rule="harm")
    assert "inside the registered margins: model as it is 2, candidate 2, of 2" in text and "**Passes.**" in text
    text = SE.pooled_check("cand", tags, spread, margins, tmp_path / "out", cache, margins_needed=3, rule="harm")
    assert "**Fails.**" in text
