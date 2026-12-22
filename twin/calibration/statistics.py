"""Statistics for judging a model against field days, and one model against another on the same days.

Site independent. Input is always a long table with the columns day, phase, measure, value (field: one value per
day. model: one value per day and seed, column seed).

    field_bands        day to day mean, standard deviation, minimum and maximum of each field measure
    against_bands      a model's mean per measure as a z score in units of the field's day to day spread
    paired_comparison  per measure, the absolute gap to the field per day for two models, with a paired test over days
    overall_paired     the same with every measure standardized and averaged per day (one number per day and model)
    seed_noise         the spread over seeds of a model's daily values against the field's day to day spread
    ks_distance        two-sample Kolmogorov-Smirnov distance between two samples (e.g. green lengths)

Why these: FHWA Traffic Analysis Toolbox Volume III (2019) judges a calibration against the variation of the field
days. Hollander and Liu (2008) and Toledo and Koutsopoulos (2004) recommend tests on distributions next to tests on
means. With few days the paired tests are nonparametric (Wilcoxon signed-rank, sign test) and the interval is a
bootstrap over days. Sources and quotes: docs/SOURCES.md.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

KEY = ["phase", "measure"]


def field_bands(field: pd.DataFrame) -> pd.DataFrame:
    g = field.groupby(KEY)["value"]
    return pd.DataFrame({"field mean": g.mean(), "field sd over days": g.std(ddof=1), "field min": g.min(), "field max": g.max(), "days": g.size()})


def _daily(model: pd.DataFrame) -> pd.DataFrame:
    """Mean over seeds: one value per day, phase and measure."""
    return model.groupby(["day"] + KEY, as_index=False)["value"].mean()


def against_bands(field: pd.DataFrame, model: pd.DataFrame) -> pd.DataFrame:
    b = field_bands(field)
    m = _daily(model).groupby(KEY)["value"].mean().rename("model mean")
    t = b.join(m)
    t["gap"] = t["model mean"] - t["field mean"]
    t["z"] = t["gap"] / t["field sd over days"].replace(0, np.nan)
    t["inside the field's range of days"] = (t["model mean"] >= t["field min"]) & (t["model mean"] <= t["field max"])
    return t


def band_summary(t: pd.DataFrame) -> dict:
    z = t["z"].abs().dropna()
    return {"measures": len(z), "within 1 sd %": 100 * (z <= 1).mean(), "within 2 sd %": 100 * (z <= 2).mean(),
            "inside the field's range of days %": 100 * t["inside the field's range of days"].mean(), "median abs z": z.median(), "mean abs z": z.mean()}


def _paired(a: np.ndarray, b: np.ndarray, rng: np.random.Generator, n_boot: int = 10000) -> dict:
    """a, b: one value per day (lower is better). Difference b - a: negative means b is closer to the field."""
    d = b - a
    d = d[~np.isnan(d)]
    out = {"days": len(d), "mean difference": d.mean() if len(d) else np.nan, "days on which the second is closer": int((d < 0).sum()),
           "days on which the first is closer": int((d > 0).sum())}
    nz = d[d != 0]
    if len(nz) >= 5:
        out["Wilcoxon signed-rank p"] = float(stats.wilcoxon(nz, alternative="two-sided").pvalue)
        out["sign test p"] = float(stats.binomtest(int((nz < 0).sum()), len(nz), 0.5).pvalue)
        boot = rng.choice(d, size=(n_boot, len(d)), replace=True).mean(axis=1)
        out["bootstrap 95% low"], out["bootstrap 95% high"] = np.percentile(boot, [2.5, 97.5])
    return out


def paired_comparison(field: pd.DataFrame, first: pd.DataFrame, second: pd.DataFrame, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    f = field.set_index(["day"] + KEY)["value"]
    a = (_daily(first).set_index(["day"] + KEY)["value"] - f).abs().rename("a")
    b = (_daily(second).set_index(["day"] + KEY)["value"] - f).abs().rename("b")
    j = pd.concat([a, b], axis=1).dropna().reset_index()
    rows = {}
    for k, x in j.groupby(KEY):
        rows[k] = {"gap of the first, mean over days": x["a"].mean(), "gap of the second, mean over days": x["b"].mean(), **_paired(x["a"].values, x["b"].values, rng)}
    t = pd.DataFrame(rows).T
    t.index.names = KEY
    return t


def overall_paired(field: pd.DataFrame, first: pd.DataFrame, second: pd.DataFrame, seed: int = 1) -> tuple[dict, pd.DataFrame]:
    """Every measure in units of the field's day to day spread, averaged per day: one standardized gap per day and model."""
    rng = np.random.default_rng(seed)
    sd = field_bands(field)["field sd over days"].replace(0, np.nan)
    f = field.set_index(["day"] + KEY)["value"]
    cols = {}
    for name, m in (("first", first), ("second", second)):
        g = (_daily(m).set_index(["day"] + KEY)["value"] - f).abs()
        z = (g / sd.reindex(g.index.droplevel("day")).values).dropna()
        cols[name] = z.groupby(level="day").mean()
    per_day = pd.DataFrame(cols).dropna()
    return _paired(per_day["first"].values, per_day["second"].values, rng), per_day


def seed_noise(field: pd.DataFrame, model: pd.DataFrame) -> pd.DataFrame:
    sd_seed = model.groupby(["day"] + KEY)["value"].std(ddof=1).groupby(KEY).mean().rename("model sd over seeds, mean of days")
    n = model.groupby(["day"] + KEY)["value"].size().groupby(KEY).mean().rename("seeds per day")
    t = pd.concat([sd_seed, n, field_bands(field)["field sd over days"]], axis=1)
    t["standard error of a day's model mean"] = t["model sd over seeds, mean of days"] / np.sqrt(t["seeds per day"])
    t["that error as a share of the field's sd %"] = 100 * t["standard error of a day's model mean"] / t["field sd over days"].replace(0, np.nan)
    return t


def runs_needed(sd: float, tolerance: float, confidence: float = 0.95, start: int = 3) -> int:
    """Replications so that the half width of the confidence interval of the mean is at most `tolerance`:
    n >= (t(n-1) * sd / tolerance)^2, solved by iteration because t depends on n."""
    if not np.isfinite(sd) or sd <= 0 or tolerance <= 0:
        return start
    n = start
    for _ in range(200):
        need = int(np.ceil((stats.t.ppf(1 - (1 - confidence) / 2, n - 1) * sd / tolerance) ** 2))
        if need <= n:
            return n
        n += 1
    return n


def ks_distance(a: np.ndarray, b: np.ndarray) -> float:
    a, b = np.asarray(a, float), np.asarray(b, float)
    return float(stats.ks_2samp(a[~np.isnan(a)], b[~np.isnan(b)]).statistic)


# ---------------------------------------------------------------- FHWA Traffic Analysis Toolbox Volume III (2019), chapter 5
# Input: long tables with the columns day, phase, measure, interval, value (interval: e.g. the hour).
SERIES = ["phase", "measure"]


def representative_day(field: pd.DataFrame) -> tuple[str, pd.Series]:
    """The real day closest to the mean of the days: smallest summed percent difference from the mean over all
    measures and intervals (the rule of the guideline, which does not recommend a synthetic average day)."""
    w = field.pivot_table(index=SERIES + ["interval"], columns="day", values="value")
    mean = w.mean(axis=1)
    ok = mean.abs() > 1e-9
    score = (w[ok].sub(mean[ok], axis=0).abs().div(mean[ok].abs(), axis=0)).sum(axis=0)
    return str(score.idxmin()), score.sort_values()


def fhwa_criteria(field: pd.DataFrame, model: pd.DataFrame, rep: str) -> pd.DataFrame:
    """The four criteria per series (phase and measure), for a model run of the representative day (`model` has the
    columns phase, measure, interval, value for that day).
      I   95% of the intervals inside the representative day +- 1.96 sigma(t) (one miss allowed under 20 intervals)
      II  two thirds of the intervals inside +- 1 sigma(t)
      III mean absolute error against the representative day no larger than the mean absolute difference of the other days from it
      IV  absolute mean signed error no larger than one third of that threshold
    sigma(t): standard deviation over the days of the cluster, per interval."""
    w = field.pivot_table(index=SERIES + ["interval"], columns="day", values="value")
    sd = w.std(axis=1, ddof=1)
    r = w[rep]
    m = model.set_index(SERIES + ["interval"])["value"].reindex(w.index)
    others = w.drop(columns=[rep])
    rows = {}
    for k in sorted(set(zip(w.index.get_level_values(0), w.index.get_level_values(1)))):
        rk, mk, sk, ok_ = r.loc[k], m.loc[k], sd.loc[k], others.loc[k]
        good = rk.notna() & mk.notna() & sk.notna()
        if good.sum() < 4:
            continue
        e = (mk - rk)[good]
        n = int(good.sum())
        in2, in1 = (e.abs() <= 1.96 * sk[good]).sum(), (e.abs() <= sk[good]).sum()
        need2 = n - 1 if n < 20 else int(np.ceil(0.95 * n))
        thr = float(ok_[good].sub(rk[good], axis=0).abs().mean(axis=0).mean())
        rows[k] = {"intervals": n, "inside 2 sigma": int(in2), "inside 1 sigma": int(in1), "I": bool(in2 >= need2), "II": bool(in1 >= np.ceil(2 * n / 3)),
                   "mean absolute error": float(e.abs().mean()), "threshold": thr, "III": bool(e.abs().mean() <= thr),
                   "mean signed error": float(e.mean()), "IV": bool(abs(e.mean()) <= thr / 3)}
    t = pd.DataFrame(rows).T
    t.index.names = SERIES
    t["all four"] = t[["I", "II", "III", "IV"]].astype(bool).all(axis=1)
    return t
