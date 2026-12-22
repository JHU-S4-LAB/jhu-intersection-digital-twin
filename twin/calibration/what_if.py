"""A what-if: one stated change put on a model, and the size of its effect with an interval.

The base model and the changed model are run on the same days with the same seeds, so they see the same traffic and
the same random draws. The effect of the change on a measure is then the difference within each day, and the days
are the replications:

    value of a day      the mean over that day's seeds, for each model
    effect              the mean over the days of (changed minus base)
    95% interval        Student's t on the day differences
    days in agreement   how many days moved in the direction of the mean

Nothing here knows a site. `merged` puts a change on a scenario given as nested settings.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def merged(base: dict, change: dict) -> dict:
    """`change` put on `base`: nested dictionaries are merged key by key, every other value replaces the old one."""
    out = dict(base)
    for k, v in change.items():
        out[k] = merged(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def effect(base: pd.DataFrame, changed: pd.DataFrame, by: tuple = ("group", "measure")) -> pd.DataFrame:
    """Rows with day, seed, value and the columns of `by`, one table per model. Returns per `by`: base, changed, effect,
    its 95% interval, the effect in percent of the base, days in agreement and days."""
    from scipy import stats
    keys = list(by)
    b = base.groupby(keys + ["day"])["value"].mean().rename("base")
    c = changed.groupby(keys + ["day"])["value"].mean().rename("changed")
    d = pd.concat([b, c], axis=1).dropna()
    d["diff"] = d["changed"] - d["base"]
    rows = []
    for key, g in d.groupby(keys, sort=False):
        n, m = len(g), g["diff"].mean()
        half = stats.t.ppf(0.975, n - 1) * g["diff"].std(ddof=1) / np.sqrt(n) if n > 1 else np.nan
        rows.append({**dict(zip(keys, key if isinstance(key, tuple) else (key,))), "base": g["base"].mean(), "changed": g["changed"].mean(), "effect": m,
                     "low": m - half, "high": m + half, "effect %": 100 * m / g["base"].mean() if g["base"].mean() else np.nan,
                     "days in agreement": int((np.sign(g["diff"]) == np.sign(m)).sum()), "days": n,
                     "clear": bool(n > 1 and (m - half > 0 or m + half < 0))})
    return pd.DataFrame(rows)


def reading(row) -> str:
    """One row of `effect` in a word: `up` or `down` when its interval excludes zero, `no clear change` otherwise."""
    if not row["clear"]:
        return "no clear change"
    return "up" if row["effect"] > 0 else "down"


def robustness(reference: pd.DataFrame, variants: dict, rows: list, by: tuple = ("group", "measure")) -> pd.DataFrame:
    """Does the effect of a change hold when settings the data do not determine take other values?

    `reference`: the table of `effect` for the model as it stands. `variants`: {name: the same table for the model with one such
    setting at another value, its own base and its own changed runs}. `rows`: the keys of `by` to report. Per row: the reference
    effect and interval, the lowest and the highest effect over the variants, how many variants give the reference's reading
    (see `reading`), which do not, and whether every variant's effect lies inside the reference's interval."""
    keys = list(by)
    ref = reference.set_index(keys)
    var = {n: v.set_index(keys) for n, v in variants.items()}
    out = []
    for key in rows:
        r = ref.loc[key]
        effects = {n: v.loc[key] for n, v in var.items() if key in v.index}
        same = [n for n, x in effects.items() if reading(x) == reading(r)]
        vals = [float(x["effect"]) for x in effects.values()]
        out.append({**dict(zip(keys, key)), "effect": float(r["effect"]), "low": float(r["low"]), "high": float(r["high"]), "reading": reading(r),
                    "lowest over the variants": min(vals) if vals else np.nan, "highest over the variants": max(vals) if vals else np.nan,
                    "variants with the same reading": len(same), "variants": len(effects),
                    "other reading under": ", ".join(n for n in effects if n not in same),
                    "all inside the interval": bool(vals and all(r["low"] <= x <= r["high"] for x in vals))})
    return pd.DataFrame(out)
