"""Gap acceptance of a permitted turn against the stream it yields to, measured the way a field study measures it.

Inputs are plain arrays, nothing of a site: the times at which vehicles of the yielding movement and of the priority
stream cross their stop lines, the periods in which the turn is permitted, and a per-step record of whether a turner is
standing at its stop line. A gap is the time between two successive priority vehicles inside one permitted period. It is
OFFERED when a turner has stood at the line for some seconds at its start, and ACCEPTED when at least one turner leaves the line during it.

Published values to compare with (Highway Capacity Manual, permitted left turn at a signal): critical headway 4.5 s,
follow-up headway 2.5 s (sources in `docs/sources.md`).

Limits: the two stop lines are not the conflict point. The travel times from each line to it differ by a constant of
about a second, which shifts every gap alike and leaves the shape of the acceptance curve. Lags (the time from the start
of the permitted period to the first priority vehicle) are left out, as in a field study.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BINS = [0, 2, 3, 4, 5, 6, 8, 12, 1e9]
LABELS = ["under 2 s", "2 to 3", "3 to 4", "4 to 5", "5 to 6", "6 to 8", "8 to 12", "12 s and over"]


def gaps(turn_t: np.ndarray, priority_t: np.ndarray, periods: list[tuple[float, float]], waiting: np.ndarray, step: float,
         standing: float = 4.0, turn_shift: float = 0.0, priority_shift: float = 0.0) -> pd.DataFrame:
    """One row per gap between successive priority vehicles inside a permitted period: its length, whether a turner stood
    at the line at its start, and how many turners left during it. A turner counts as standing at the line when its zone has
    been occupied without a break for `standing` seconds before the gap begins, which leaves out a turner still arriving.
    turn_shift, priority_shift: seconds from each stop line to the conflict point. With them the gaps and the turners' times are
    taken at the conflict point, which is needed when turners leave their stop line before the vehicle they cross behind has
    passed. The turner then has to have stood at the line `turn_shift` and one more second before the gap begins."""
    turn_t, priority_t = np.sort(np.asarray(turn_t, float)) + turn_shift, np.sort(np.asarray(priority_t, float))
    back = turn_shift + 1.0 if turn_shift else 0.0
    rows = []
    for s, e in periods:
        o = priority_t[(priority_t >= s) & (priority_t < e)] + priority_shift
        for a, b in zip(o[:-1], o[1:]):
            k = max(0, min(int(round((a - back) / step)), len(waiting) - 1))
            n = int(round(standing / step))
            rows.append((a, b - a, bool(waiting[max(0, k - n):k + 1].all()), int(((turn_t > a) & (turn_t <= b)).sum())))
    return pd.DataFrame(rows, columns=["start", "gap", "offered", "turners"])


def by_size(g: pd.DataFrame) -> pd.DataFrame:
    x = g[g["offered"]].copy()
    x["size"] = pd.cut(x["gap"], BINS, labels=LABELS, right=False)
    t = x.groupby("size", observed=False).agg(offered=("gap", "size"), accepted=("turners", lambda v: int((v > 0).sum())),
                                              turners_per_accepted_gap=("turners", lambda v: float(v[v > 0].mean()) if (v > 0).any() else np.nan))
    t["accepted %"] = 100 * t["accepted"] / t["offered"].replace(0, np.nan)
    return t[["offered", "accepted", "accepted %", "turners_per_accepted_gap"]]


def critical_gap(g: pd.DataFrame) -> dict:
    """The gap accepted by half of the turners it is offered to, from a logistic curve fitted by maximum likelihood, and
    Raff's value: the gap at which as many shorter gaps were accepted as longer gaps were rejected."""
    from scipy.optimize import minimize
    x = g[g["offered"]]
    if len(x) < 30 or (x["turners"] > 0).all() or (x["turners"] == 0).all():
        return {"critical gap, logistic s": np.nan, "spread of the curve s": np.nan, "critical gap, Raff s": np.nan, "gaps offered": int(len(x))}
    size, acc = x["gap"].to_numpy(), (x["turners"] > 0).to_numpy(float)

    def nll(p):
        z = np.clip((size - p[0]) / max(p[1], 0.05), -30, 30)
        pr = 1 / (1 + np.exp(-z))
        return -(acc * np.log(pr + 1e-12) + (1 - acc) * np.log(1 - pr + 1e-12)).sum()

    r = minimize(nll, [4.0, 1.0], method="Nelder-Mead")
    grid = np.arange(0.5, 15.01, 0.1)
    acc_shorter = np.array([(acc[size < v] > 0).sum() for v in grid])
    rej_longer = np.array([(acc[size > v] == 0).sum() for v in grid])
    raff = float(grid[np.argmin(np.abs(acc_shorter - rej_longer))])
    return {"critical gap, logistic s": float(r.x[0]), "spread of the curve s": float(abs(r.x[1])), "critical gap, Raff s": raff, "gaps offered": int(len(x))}


def follow_up(turn_t: np.ndarray, g: pd.DataFrame) -> dict:
    """Headway between successive turners that leave inside the same gap."""
    turn_t = np.sort(np.asarray(turn_t, float))
    h = []
    for a, d in g[g["turners"] >= 2][["start", "gap"]].itertuples(index=False):
        t = turn_t[(turn_t > a) & (turn_t <= a + d)]
        h += list(np.diff(t))
    h = np.array(h)
    return {"follow-up headway, median s": float(np.median(h)) if len(h) else np.nan, "follow-up headway, mean s": float(h.mean()) if len(h) else np.nan,
            "headways": int(len(h))}


def capacity(tc: float, tf: float, flows=(200, 400, 600, 800)) -> dict:
    """Vehicles an hour a permitted turn can pass against a priority flow, from the critical gap and the follow-up headway
    (the gap acceptance formula of the Highway Capacity Manual)."""
    return {f"capacity against {v} veh/h": float(v * np.exp(-v * tc / 3600) / (1 - np.exp(-v * tf / 3600))) for v in flows}
