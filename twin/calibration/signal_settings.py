"""Signal settings read from the field's cycle records, and the same statistics from a simulated day.

An actuated phase ends in one of two ways: it reaches its maximum, or its detector stays empty for the passage time
(gap out). The per cycle occupancy of the phase's stop line zone separates the two and says how long the zone was
empty inside a green. These statistics are tied to one controller setting each, so a setting can be chosen by
matching its own statistic instead of by a search over everything at once:

    maximum green      the cap of the green length distribution (a high percentile)
    minimum green      its floor (a low percentile)
    passage time       seconds of a green with the zone empty, on greens that ended below the cap
    call of a phase    share of cycles in which the phase is served, against the share with an arrival

Input: a cycle table of `twin.metrics.red_onset` (field: `field_cycles` or `store_cycles`; model: `model_cycles`, or
`model_cycles_from_greens` for a protected-permitted left). Site independent.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FULL = 99.5


def limits(cycles: pd.DataFrame, low: float = 1, high: float = 99) -> dict:
    """Minimum and maximum green as percentiles of the green lengths (p1 and p99)."""
    g = cycles["green"].dropna()
    return {"minimum green s": float(np.percentile(g, low)), "maximum green s": float(np.percentile(g, high))}


def gap_statistics(cycles: pd.DataFrame, cap: float, tolerance: float = 0.5) -> dict:
    """How greens end. `cap` is the phase's maximum green. A green within `tolerance` of it counts as ended at the cap."""
    g = cycles.dropna(subset=["green", "gor"]).copy()
    g["empty"] = (1 - g["gor"] / 100) * g["green"]
    at_cap = g["green"] >= cap - tolerance
    below = g[~at_cap]
    return {"greens": len(g), "ended at the cap %": 100 * at_cap.mean(),
            "below the cap: median green s": below["green"].median(),
            "below the cap: occupancy": below["gor"].mean(),
            "below the cap: empty seconds, median": below["empty"].median(),
            "below the cap: empty seconds, mean": below["empty"].mean(),
            "below the cap: never empty %": 100 * (below["gor"] >= FULL).mean(),
            "at the cap: occupancy": g[at_cap]["gor"].mean(),
            "all greens: empty seconds, mean": g["empty"].mean()}


def cycle_accounting(greens: pd.DataFrame, main: str, hours: range = range(6, 22)) -> pd.DataFrame:
    """One row per red of `main` (from the end of its yellow to its next green): its length, the seconds of it covered
    by no recorded green or yellow of any other phase, and the phases recorded inside it.

    This is the test of whether a signal feed is complete. A phase that was skipped leaves no hole: the red of the main
    phase is shorter and still covered up to the clearance intervals. A green the feed did not register leaves a hole
    of its own length. `greens` has the columns phase, start, green, yellow (seconds of the day)."""
    g = greens.sort_values("start")
    m, o = g[g["phase"] == main], g[g["phase"] != main]
    os_, oe, op = o["start"].values, (o["start"] + o["green"] + o["yellow"].fillna(4.0)).values, o["phase"].values
    ms, me = m["start"].values, (m["start"] + m["green"] + m["yellow"].fillna(4.0)).values
    rows = []
    for i in range(len(ms) - 1):
        a, b = me[i], ms[i + 1]
        k = (oe > a) & (os_ < b)
        covered, end = 0.0, a
        for s, e in sorted(zip(np.maximum(os_[k], a), np.minimum(oe[k], b))):
            if e > end:
                covered += e - max(s, end)
                end = e
        rows.append({"start": a, "hour": int(a // 3600), "red": b - a, "uncovered": b - a - covered, "phases": "+".join(sorted(set(op[k])))})
    t = pd.DataFrame(rows)
    return t[t["hour"].isin(hours)].reset_index(drop=True)


def served_share(greens: pd.DataFrame, main: str, hours: range = range(6, 22)) -> dict:
    """Share of cycles in which each phase is served. A cycle runs from one green of `main` to the next.
    `greens` has the columns phase and start (seconds of the day)."""
    g = greens[(greens["start"] >= hours[0] * 3600) & (greens["start"] < (hours[-1] + 1) * 3600)].sort_values("start")
    s1 = g[g["phase"] == main]["start"].values
    idx = np.searchsorted(s1, g["start"].values, side="right") - 1
    g = g.assign(cyc=idx)[idx >= 0]
    return {ph: g[g["phase"] == ph]["cyc"].nunique() / max(1, len(s1)) for ph in sorted(set(g["phase"])) if ph != main}


def timer_spikes(greens, share: float = 1.0, ratio: float = 3.0) -> list[tuple[float, float]]:
    """Green lengths at which a phase's greens pile up: [(length s, % of greens)], in half second bins.
    A gap in traffic can end a green at any length, a timer ends it at one exact length. A bin is a spike when it holds
    at least `share` % of the greens and at least `ratio` times the mean of its four neighbouring bins. The spikes are the
    phase's minimum, its vehicle maximum and its pedestrian interval, and sums of those with another ring's phase."""
    import numpy as np
    g = np.asarray(greens, dtype=float)
    g = g[np.isfinite(g)]
    if len(g) == 0:
        return []
    r = np.round(g * 2) / 2
    vals, counts = np.unique(r, return_counts=True)
    pct = dict(zip(vals.tolist(), (100 * counts / len(g)).tolist()))
    out = []
    for v in vals.tolist():
        nb = np.mean([pct.get(v + d, 0.0) for d in (-1.0, -0.5, 0.5, 1.0)])
        if pct[v] >= share and pct[v] >= ratio * (nb + 0.05):
            out.append((float(v), float(pct[v])))
    return out


def paired_services(greens: pd.DataFrame, pair: tuple[str, str], hours: range = range(6, 22), tolerance: float = 1.5) -> pd.DataFrame:
    """Greens of two phases that end together at a barrier, one row per pair: start and green of each, the green of the one
    that started LATER (`later`), by how much the first of the pair started later than the second (`lead`, s), and the hour.

    Why the later green: when a pedestrian interval holds such a pair, the phase that started later shows the interval's
    length exactly, while the one that started earlier is longer by its head start. Counting pairs whose later green is at
    the interval's length counts pedestrian services the same way in a field record and in a model run. Services in which
    the phase carrying the interval started first are hidden from this count on both sides alike."""
    a, b = pair
    x = greens[greens["phase"] == a].sort_values("start").assign(end=lambda t: t["start"] + t["green"])
    y = greens[greens["phase"] == b].sort_values("start").assign(end=lambda t: t["start"] + t["green"])
    y = y.rename(columns={"start": "start_b", "green": "green_b", "end": "end_b"})[["start_b", "green_b", "end_b"]]
    m = pd.merge_asof(x.sort_values("end"), y.sort_values("end_b"), left_on="end", right_on="end_b", direction="nearest", tolerance=tolerance).dropna(subset=["start_b"])
    m["lead"] = m["start"] - m["start_b"]
    m["later"] = m["green"].where(m["lead"] >= 0, m["green_b"])
    m["hour"] = (m["start"] // 3600).astype(int)
    return m[m["hour"].isin(hours)].sort_values("start")[["start", "green", "start_b", "green_b", "lead", "later", "hour"]].reset_index(drop=True)


def counted_services(greens: pd.DataFrame, pair: tuple[str, str], interval: float, hours: range = range(6, 22)) -> int:
    """Pedestrian services of a pair of phases countable from a signal record: pairs whose later green lasts the interval or more."""
    return int((paired_services(greens, pair, hours)["later"] >= interval - 0.5).sum())
