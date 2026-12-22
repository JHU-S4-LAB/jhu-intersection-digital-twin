"""A model held against margins of error that were stated before the read.

Input: a values table with one row per source, phase, measure and day (the format `twin.scoring.score`
writes), where the source `field` is the sensor and the others are models.
A model's value for a day is the mean of its seeds. A margin is a tolerance on the gap between the model's mean over
the days and the field's mean over the days:

    {"measure": "median green s", "tolerance": 2.0, "kind": "absolute"}     gap in the measure's own unit
    {"measure": "wait of the first in line at the green, s", "tolerance": 20, "kind": "percent"}     gap in % of the field
    optional "phases": [...] restricts a margin to those phases, "offsets": [...] names phases whose reading is a
    known offset of the measurement: they are shown and counted apart.

A second yardstick needs no chosen tolerance: the spread of the field's own days (`spread`, `check_spread`). A measure
is inside when the model's mean is within k standard deviations of a field day from the field's mean of the same days.

Site independent.
"""
from __future__ import annotations

import pandas as pd


def day_means(values: pd.DataFrame) -> pd.DataFrame:
    """Mean over the days of each source, phase and measure (seeds averaged within a day first)."""
    per_day = values.groupby(["source", "phase", "measure", "day"])["value"].mean().reset_index()
    return per_day.groupby(["source", "phase", "measure"])["value"].mean().unstack("source")


def check(values: pd.DataFrame, margins: list[dict], model: str) -> pd.DataFrame:
    """One row per phase and measure that has a margin: field, model, gap, tolerance, within, known offset."""
    m = day_means(values)
    rows = []
    for mg in margins:
        if mg["measure"] not in m.index.get_level_values("measure"):
            continue
        x = m.xs(mg["measure"], level="measure")
        for ph, r in x.iterrows():
            if mg.get("phases") and ph not in mg["phases"]:
                continue
            if pd.isna(r.get("field")) or pd.isna(r.get(model)):
                continue
            gap = r[model] - r["field"]
            size = abs(gap) if mg["kind"] == "absolute" else (abs(100 * gap / r["field"]) if r["field"] else float("inf"))
            rows.append({"phase": ph, "measure": mg["measure"], "field": r["field"], "model": r[model], "gap": gap,
                         "gap %": 100 * gap / r["field"] if r["field"] else float("nan"),
                         "margin": f"{mg['tolerance']:g}{' %' if mg['kind'] == 'percent' else ''}", "within": bool(size <= mg["tolerance"]),
                         "known offset": ph in (mg.get("offsets") or [])})
    return pd.DataFrame(rows)


def summary(t: pd.DataFrame) -> pd.DataFrame:
    """Per measure: how many phases are within the margin, counted without and with the known offsets."""
    rows = []
    for meas, g in t.groupby("measure", sort=False):
        clean = g[~g["known offset"]]
        rows.append({"measure": meas, "margin": g["margin"].iloc[0], "within": f"{int(clean['within'].sum())} of {len(clean)}",
                     "known offsets within": f"{int(g[g['known offset']]['within'].sum())} of {int(g['known offset'].sum())}",
                     "largest gap": clean["gap"].abs().max() if len(clean) else float("nan")})
    return pd.DataFrame(rows)


def spread(field: pd.DataFrame) -> pd.DataFrame:
    """Day to day spread of the field. Rows of day, phase, measure, value (one per day) -> per phase and measure the
    standard deviation over the days, their mean and how many days."""
    g = field.groupby(["phase", "measure"])["value"]
    return pd.DataFrame({"sd": g.std(), "mean": g.mean(), "days": g.count()}).reset_index()


def counted(margins: list[dict], values: pd.DataFrame, swap: dict | None = None) -> list[tuple]:
    """The (phase, measure) pairs that count: every phase of a measure with a margin, less the known offsets.
    `swap` replaces a measure by another reading of the same quantity, {registered measure: reading used}."""
    have = set(map(tuple, values[["phase", "measure"]].drop_duplicates().values))
    out = []
    for mg in margins:
        for ph in sorted({p for p, m in have if m == mg["measure"]}):
            if (mg.get("phases") and ph not in mg["phases"]) or ph in (mg.get("offsets") or []):
                continue
            out.append((ph, (swap or {}).get(mg["measure"], mg["measure"])))
    return out


def check_spread(values: pd.DataFrame, sd: pd.DataFrame, model: str, pairs: list[tuple], k: float = 2.0) -> pd.DataFrame:
    """One row per counted phase and measure: field, model, gap, sd of a field day, z = gap / sd, within k sd."""
    m = day_means(values)
    s = sd.set_index(["phase", "measure"])["sd"]
    rows = []
    for ph, meas in pairs:
        if (ph, meas) not in m.index or (ph, meas) not in s.index or pd.isna(m.loc[(ph, meas)].get(model)) or pd.isna(m.loc[(ph, meas)].get("field")):
            continue
        f, x = m.loc[(ph, meas), "field"], m.loc[(ph, meas), model]
        z = (x - f) / s[(ph, meas)]
        rows.append({"phase": ph, "measure": meas, "field": f, "model": x, "gap": x - f, "sd": s[(ph, meas)], "z": z, "within": bool(abs(z) <= k)})
    return pd.DataFrame(rows)


def daily_distance(values: pd.DataFrame, sd: pd.DataFrame, model: str, pairs: list[tuple], cap: float = 10.0) -> pd.Series:
    """Per day: the mean over the counted measures of |model of the day - field of the day| / sd, each capped."""
    v = values.groupby(["source", "phase", "measure", "day"])["value"].mean().unstack("source")
    s = sd.set_index(["phase", "measure"])["sd"]
    keep = v.index.droplevel("day").isin(pairs)
    v = v[keep].dropna(subset=["field", model])
    z = ((v[model] - v["field"]).abs() / s.reindex(v.index.droplevel("day")).values).clip(upper=cap)
    return z.groupby(level="day").mean()


def from_spread(sd: pd.DataFrame, base: list[dict], k: float = 2.0, published: dict | None = None, floors: dict | None = None) -> list[dict]:
    """Margins by rule, one per phase and measure, in the layout `check` reads.

    `base`: the measures that count and their known offsets (a margins list, its tolerances are not used).
    `published`: {measure: {"tolerance": x, "kind": "percent" or "absolute", "source": text}} for a measure that has a
    published tolerance. Every other measure gets k standard deviations of a field day for that phase (`sd` from
    `spread`), never below `floors[measure]`, the smallest gap the measurement and the simulation step can resolve."""
    out = []
    s = sd.set_index(["phase", "measure"])["sd"]
    for mg in base:
        meas, offs = mg["measure"], mg.get("offsets") or []
        if meas in (published or {}):
            out.append({"measure": meas, "tolerance": published[meas]["tolerance"], "kind": published[meas]["kind"], "offsets": offs,
                        "basis": "published: " + published[meas]["source"]})
            continue
        for ph in sorted(p_ for p_, m_ in s.index if m_ == meas):
            if mg.get("phases") and ph not in mg["phases"]:
                continue
            tol, floor = k * float(s[(ph, meas)]), float((floors or {}).get(meas, 0.0))
            out.append({"measure": meas, "phases": [ph], "tolerance": round(max(tol, floor), 4), "kind": "absolute", "offsets": [o for o in offs if o == ph],
                        "basis": f"{k:g} standard deviations of a field day" + (f", floor {floor:g}" if floor and floor > tol else "")})
    return out


def per_day(values: pd.DataFrame, margins: list[dict], model: str) -> pd.DataFrame:
    """Each model day against the field of the same day: per day the count of measures inside their margin
    (known offsets apart). One row per day: day, inside, of."""
    rows = []
    for d, g in values.groupby("day"):
        t = check(g, margins, model)
        if t.empty:
            continue
        c = t[~t["known offset"]]
        rows.append({"day": d, "inside": int(c["within"].sum()), "of": len(c)})
    return pd.DataFrame(rows)


def intervals(values: pd.DataFrame, margins: list[dict], model: str, level: float = 0.95) -> pd.DataFrame:
    """Per phase and measure the mean over the days of the gap of a day (model less field) with its interval
    (Student's t, the day as the unit). Verdict: inside when the whole interval is inside the margin, outside when
    the whole interval is outside it, otherwise not settled by these days."""
    from scipy import stats
    d = values.groupby(["source", "phase", "measure", "day"])["value"].mean().unstack("source")
    rows = []
    for mg in margins:
        if mg["measure"] not in d.index.get_level_values("measure"):
            continue
        for ph, g in d.xs(mg["measure"], level="measure").groupby(level="phase"):
            if mg.get("phases") and ph not in mg["phases"]:
                continue
            g = g.dropna(subset=["field", model])
            n = len(g)
            if n < 2:
                continue
            gap = g[model] - g["field"]
            field = g["field"].mean()
            m = mg["tolerance"] if mg["kind"] == "absolute" else abs(mg["tolerance"] / 100 * field)
            h = stats.t.ppf(0.5 + level / 2, n - 1) * gap.std(ddof=1) / n ** 0.5
            lo, hi = gap.mean() - h, gap.mean() + h
            verdict = "inside" if max(abs(lo), abs(hi)) <= m else ("outside" if lo > m or hi < -m else "not settled")
            rows.append({"phase": ph, "measure": mg["measure"], "days": n, "field": field, "model": g[model].mean(), "gap": gap.mean(), "low": lo, "high": hi,
                         "gap %": 100 * gap.mean() / field if field else float("nan"), "margin": m, "verdict": verdict,
                         "known offset": ph in (mg.get("offsets") or [])})
    return pd.DataFrame(rows)
