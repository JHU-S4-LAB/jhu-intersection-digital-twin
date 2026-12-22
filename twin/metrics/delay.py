"""Delay the way the sensor reports it, field and model on the same footing.

BlueCity's `simple_delay` feed has one record per red interval of a phase with one number, `delay`, described only as
"mean seconds a road user waited before being served". What the number is was read from the feed itself, against the
occupancy of the same red (`twin.metrics.red_onset`), on Lottsford Rd & Medical Center Dr, Oct 5 to 23 2026:

    it never exceeds the length of the red, and it has a resolution of 0.1 s
    it is zero when the zone was occupied during the red but empty at the green (94 to 100% of such reds):
        a road user that left within the red, a right turn on red or a permitted left turn, is not counted
    on a phase read from its own zones it is at most the occupied seconds of the red, and close to them:
        median 0.93 to 0.96 of them on the two through phases, at or above 0.99 in a quarter of the reds
    that share RISES with the length of the queue, so it is not an average over the vehicles of the queue
    a red occupied throughout can still have a short delay: the user at the line was replaced during the red

So the number is the wait of the road user at the stop line when the green starts, counted from its arrival on the
zone or from the start of the red, whichever is later. `model_delay` computes that from a simulated day, with no
vehicle ids needed: a lane zone is first in first out, so the per step vehicle count of the zone gives each user's
arrival. Three readings are returned, because the feed does not say how several users at the line are combined:

    first   the longest wait among the users on the phase's zones at the green (the first in line)
    fronts  the mean over the lanes of the wait of each lane's first user
    mean    the mean over all users standing on the zones at the green

Works for any site whose phases and zones are declared in `twin.config` and `twin.demand.evaluate.PHASE_ZONES`.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from twin import config as C

READINGS = ("first", "fronts", "mean")


def delay_table(df: pd.DataFrame) -> pd.DataFrame:
    """One row per red interval from the records of a simple_delay feed: start, day, hour, red (s), delay (s)."""
    st = pd.to_datetime(df["phase_start_local"].str.rstrip("Z"), format="ISO8601")
    en = pd.to_datetime(df["phase_end_local"].str.rstrip("Z"), format="ISO8601")
    m = pd.DataFrame({"start": st, "red_delay_feed": (en - st).dt.total_seconds(), "delay": pd.to_numeric(df["delay"], errors="coerce")})
    m["day"] = m["start"].dt.strftime("%Y-%m-%d")
    m["hour"] = m["start"].dt.hour
    return m.sort_values("start").reset_index(drop=True)


def field_delay(phase_id: int, days: list[str] | None = None, hours: range = range(6, 22)) -> pd.DataFrame:
    """The field's delay per red interval of a phase, joined to the occupancy of the same red (cached under the view).
    Columns: start, day, hour, red, delay, ror, ror5, green, gor, occ_s (occupied seconds of the red)."""
    from twin.loaders.common import read_wrapped_json
    from twin.metrics import red_onset as RO
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    pk = C.CACHE_DIR / f"delay_reds_{phase_id}.pkl"
    if pk.exists():
        m = pd.read_pickle(pk)
    else:
        d = delay_table(pd.DataFrame(read_wrapped_json(C.phase_file("simple_delay", phase_id))))
        o = RO.field_cycles(phase_id, None, range(0, 24))[["start", "red", "ror", "ror5", "green", "gor"]]
        m = d.merge(o, on="start", how="left")
        m["red"] = m["red"].fillna(m["red_delay_feed"])
        m["occ_s"] = m["ror"] * m["red"] / 100
        m = m.drop(columns=["red_delay_feed"])
        m.to_pickle(pk)
    if days is not None:
        m = m[m["day"].isin(days)]
    return m[m["hour"].isin(hours)].reset_index(drop=True)


def zone_waits(count: np.ndarray, r0: int, r1: int, step: float) -> list[float]:
    """Waits (s) of the users standing on one lane zone at step r1, counted from step r0 at the earliest.
    `count`: vehicles on the zone per step. First in first out: a rise in the count is an arrival, a fall is the
    departure of the user that has been there longest."""
    c = count[r0:r1 + 1].astype(int)
    if len(c) == 0:
        return []
    fifo = [0] * int(c[0])
    d = np.diff(c)
    for k in np.nonzero(d)[0]:
        if d[k] > 0:
            fifo.extend([k + 1] * int(d[k]))
        else:
            del fifo[:int(-d[k])]
    n = len(c) - 1
    return [(n - e) * step for e in fifo]


def model_delay(run_dir: Path, phase: str, greens: pd.DataFrame, prefixes: list[str] | None = None, hours: range = range(6, 22),
                occupancy: tuple | None = None) -> pd.DataFrame:
    """One row per red interval of a simulated day, the reds of `twin.metrics.red_onset.model_cycles_from_greens`
    (from the end of a yellow to the phase's next green). Columns: start, hour, red, first, fronts, mean (the three
    readings, 0 when no user stands on the zones at the green), users, ror, occ_s.
    `prefixes`: the zones to read, by detector id prefix. Default: the phase's zones in `evaluate.PHASE_ZONES`.
    `occupancy`: the result of `evaluate.zone_occupancy(run_dir)` when the caller already holds it."""
    from twin.demand import evaluate as ev
    occ, step = occupancy if occupancy is not None else ev.zone_occupancy(run_dir)
    pre = prefixes if prefixes is not None else ev.PHASE_ZONES[phase]
    zones = [v for k, v in sorted(occ.items()) if any(k.startswith(p) for p in pre)]
    present = np.logical_or.reduce([z > 0 for z in zones])
    g = greens[greens["phase"] == phase].sort_values("start")
    st, gr, ye = g["start"].values, g["green"].values, g["yellow"].fillna(4.0).values
    rows = []
    for i in range(1, len(st)):
        r0, r1 = int((st[i - 1] + gr[i - 1] + ye[i - 1]) / step), int(st[i] / step)
        if r1 - r0 < int(round(5 / step)) or r1 >= len(present):
            continue
        waits = [zone_waits(z, r0, r1, step) for z in zones]
        fronts = [max(w) for w in waits if w]
        every = [x for w in waits for x in w]
        t0 = r0 * step
        rows.append({"start": t0, "hour": int(t0 // 3600), "red": (r1 - r0) * step, "first": max(every) if every else 0.0,
                     "fronts": float(np.mean(fronts)) if fronts else 0.0, "mean": float(np.mean(every)) if every else 0.0,
                     "users": len(every), "ror": 100 * present[r0:r1].mean(), "occ_s": present[r0:r1].sum() * step})
    m = pd.DataFrame(rows)
    return m[m["hour"].isin(hours)].reset_index(drop=True)


def summary(m: pd.DataFrame, col: str = "delay") -> dict:
    """Day level figures of one phase from a per red table. `col`: the delay column (field: delay, model: a reading)."""
    d, nz = m[col], m[m[col] > 0]
    r = (nz[col] / nz["occ_s"].where(nz["occ_s"] > 0.5)).dropna()
    return {"reds": len(m), "mean delay s": d.mean(), "reds with no delay %": 100 * (d <= 0).mean(), "mean of the others s": nz[col].mean(),
            "delay over red": (d / m["red"]).mean(), "median delay s": d.median(), "90th percentile s": d.quantile(0.9),
            "delay over occupied seconds, median": r.median(), "at or above 0.99 of them %": 100 * (r >= 0.99).mean(),
            "above them %": 100 * (r > 1.02).mean()}
