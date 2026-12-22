"""Stop line occupancy cycle by cycle, field and model on the same footing.

BlueCity's `occupancy_ratio` feed has three records per signal cycle of a phase: the red (whole interval), the first five
seconds of that red (`redFirst5`) and the green that follows. Checked on phase 1, Jan 7 2026: the `redFirst5` window
starts at the red, 4.0 s after the green ends (the yellow), and the per cycle `split_failure` record carries the
`redFirst5` value of the red that starts its cycle together with the occupancy of the green that follows it.

This module turns that feed and a simulated day into the same table, one row per red interval of a phase:

    start, hour, red (s), ror5 (% of the first 5 s of red occupied), ror (% of the whole red occupied),
    green (s) and gor (%) of the green AFTER the red, green_prev and gor_prev of the green BEFORE it.

The occupancy of the model is the union of presence over the phase's stop line zones, as in
`twin.demand.evaluate.zone_split_failure`. Works for any site whose phases and zones are declared in `twin.config`
and `twin.demand.evaluate.PHASE_ZONES`.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from twin import config as C

CACHE = C.CACHE_DIR
BANDS = {"06 to 08": (6, 8), "09 to 14": (9, 14), "15 to 18": (15, 18), "19 to 21": (19, 21)}
FULL = 99.5     # an interval counts as occupied throughout at or above this percentage


def stop_line_measures(sf: pd.DataFrame, hours: int = 16) -> pd.DataFrame:
    """Per phase, from a split_failure table (`twin.loaders.signal_performance.split_failure_table`), per day and then
    averaged over the days: start of red occupancy, green occupancy, split failure %, fully occupied greens %, greens per hour.
    The same per phase measures as the field columns of the validation scorecards."""
    sf = sf.assign(day=sf["start"].dt.strftime("%Y-%m-%d"))
    g = sf.groupby(["phase", "day"])
    d = pd.DataFrame({"red-onset occupancy": g["ror5"].mean(), "green occupancy": g["gor"].mean(),
                      "split failure %": 100 * g["split_failure"].mean(),
                      "fully occupied %": 100 * g["gor"].apply(lambda x: (x >= FULL).mean()),
                      "greens per hour": g.size() / hours})
    out = d.groupby("phase").mean()
    out["days"] = d.groupby("phase").size()
    return out


def _with_previous_green(m: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    m = m.sort_values(by + ["start"]).reset_index(drop=True)
    g = m.groupby(by) if by else None
    m["gor_prev"] = g["gor"].shift(1) if g is not None else m["gor"].shift(1)
    m["green_prev"] = g["green"].shift(1) if g is not None else m["green"].shift(1)
    return m


def cycle_table(df: pd.DataFrame) -> pd.DataFrame:
    """One row per red interval from the records of an occupancy_ratio feed (all hours, with `day` and `hour`)."""
    df = df.copy()
    df["start"] = pd.to_datetime(df["phase_start_local"].str.rstrip("Z"), format="ISO8601")
    df["end"] = pd.to_datetime(df["phase_end_local"].str.rstrip("Z"), format="ISO8601")
    df = df.sort_values("start")
    st = df["traffic_light_status"]
    r = df[st == "red"][["start", "end", "ratio", "phase_duration"]].rename(columns={"ratio": "ror", "phase_duration": "red"})
    f = df[st == "redFirst5"][["start", "ratio"]].rename(columns={"ratio": "ror5"})
    g = df[st == "green"][["start", "ratio", "phase_duration"]].rename(columns={"start": "gs", "ratio": "gor", "phase_duration": "green"})
    m = r.merge(f, on="start")
    m = pd.merge_asof(m.sort_values("end"), g.sort_values("gs"), left_on="end", right_on="gs", direction="nearest", tolerance=pd.Timedelta("1s"))
    m["day"] = m["start"].dt.strftime("%Y-%m-%d")
    m["hour"] = m["start"].dt.hour
    return _with_previous_green(m.drop(columns=["gs", "end"]), ["day"])


def field_cycles(phase_id: int, days: list[str] | None = None, hours: range = range(6, 22)) -> pd.DataFrame:
    """One row per red interval of a BlueCity phase, from the occupancy_ratio feed (cached under data/cache)."""
    from twin.loaders.common import read_wrapped_json
    CACHE.mkdir(parents=True, exist_ok=True)
    pk = CACHE / f"occupancy_cycles_{phase_id}.pkl"
    if pk.exists():
        m = pd.read_pickle(pk)
    else:
        m = cycle_table(pd.DataFrame(read_wrapped_json(C.phase_file("occupancy_ratio", phase_id))))
        m.to_pickle(pk)
    if days is not None:
        m = m[m["day"].isin(days)]
    return m[m["hour"].isin(hours)].reset_index(drop=True)


def store_cycles(site_id: str, phase_id: int, start: str, end: str, days: list[str] | None = None, hours: range = range(6, 22)) -> pd.DataFrame:
    """The same table for any site and date range, read from the acquisition pipeline's store (cached under data/cache)."""
    from twin.loaders import pipeline_store
    CACHE.mkdir(parents=True, exist_ok=True)
    pk = CACHE / f"store_occupancy_cycles_{site_id}_{phase_id}_{start}_{end}.pkl"
    if pk.exists():
        m = pd.read_pickle(pk)
    else:
        m = cycle_table(pipeline_store.phase_feed(site_id, "occupancy_ratio", phase_id, start, end))
        m = m[(m["day"] >= start) & (m["day"] <= end)].reset_index(drop=True)
        m.to_pickle(pk)
    if days is not None:
        m = m[m["day"].isin(days)]
    return m[m["hour"].isin(hours)].reset_index(drop=True)


def model_cycles(run_dir: Path, phase: str, hours: range = range(6, 22)) -> pd.DataFrame:
    """The same table from a simulated day (zone_occupancy.npz and tls_states.xml of the run).
    Not for a protected-permitted left: see `model_cycles_from_greens`."""
    from twin.demand import evaluate as ev
    occ, step = ev.zone_occupancy(run_dir)
    arrs = [v > 0 for k, v in occ.items() if any(k.startswith(p) for p in ev.PHASE_ZONES[phase])]
    present = np.logical_or.reduce(arrs)
    iv = ev.simulated_phase_intervals(run_dir)
    iv = iv[iv["phase"] == phase].sort_values("start")
    n5 = int(round(5 / step))
    rows, cur = [], None
    for state, start, end in zip(iv["state"], iv["start"], iv["end"]):
        a, b = int(start / step), min(int(end / step), len(present))
        if state == "red":
            if cur is not None:
                rows.append(cur)
            cur = None
            if b - a >= n5:
                cur = {"start": start, "hour": int(start // 3600), "red": end - start, "ror5": 100 * present[a:a + n5].mean(),
                       "ror": 100 * present[a:b].mean(), "green": np.nan, "gor": np.nan}
        elif state == "green" and cur is not None and b > a:
            cur["green"], cur["gor"] = end - start, 100 * present[a:b].mean()
    if cur is not None:
        rows.append(cur)
    m = _with_previous_green(pd.DataFrame(rows), [])
    return m[m["hour"].isin(hours)].reset_index(drop=True)


def model_cycles_from_greens(run_dir: Path, phase: str, greens: pd.DataFrame, hours: range = range(6, 22)) -> pd.DataFrame:
    """The cycle table of a simulated day built from the phase's protected greens: one row per stretch between two of
    them (from the end of the yellow to the next green), with that next green. Use this for a protected-permitted
    left: `model_cycles` reads the permitted period as a red of its own and returns two rows per cycle for such a phase.
    `greens` has the columns phase, start, green, yellow (s), as `week3_controller.sim_greens` returns."""
    from twin.demand import evaluate as ev
    occ, step = ev.zone_occupancy(run_dir)
    present = np.logical_or.reduce([v > 0 for k, v in occ.items() if any(k.startswith(p) for p in ev.PHASE_ZONES[phase])])
    g = greens[greens["phase"] == phase].sort_values("start")
    st, gr, ye = g["start"].values, g["green"].values, g["yellow"].fillna(4.0).values
    n5 = int(round(5 / step))
    rows = []
    for i in range(1, len(st)):
        r0, r1 = int((st[i - 1] + gr[i - 1] + ye[i - 1]) / step), int(st[i] / step)
        a, b = int(st[i] / step), min(int((st[i] + gr[i]) / step), len(present))
        if r1 - r0 >= n5 and b > a:
            t0 = r0 * step
            rows.append({"start": t0, "hour": int(t0 // 3600), "red": (r1 - r0) * step, "ror5": 100 * present[r0:r0 + n5].mean(),
                         "ror": 100 * present[r0:r1].mean(), "green": gr[i], "gor": 100 * present[a:b].mean()})
    m = _with_previous_green(pd.DataFrame(rows), [])
    return m[m["hour"].isin(hours)].reset_index(drop=True)


def summary(m: pd.DataFrame, runs: int = 1, hours: int = 16) -> dict:
    """Day level measures of one phase from a cycle table (several runs or days may be stacked; `runs` is how many)."""
    full = m[m["gor_prev"] >= FULL]
    out = {"greens per hour": len(m) / hours / runs, "median green s": m["green"].median(), "green occupancy": m["gor"].mean(),
           "fully occupied greens %": 100 * (m["gor"] >= FULL).mean(),
           "split failure %": 100 * ((m["gor"] >= 80) & (m["ror5"] >= 80)).mean(),
           "red-onset occupancy": m["ror5"].mean()}
    for lab, (a, b) in BANDS.items():
        out[f"red-onset occupancy {lab}"] = m.loc[m["hour"].between(a, b), "ror5"].mean()
    out["standing at red onset %"] = 100 * (m["ror5"] >= FULL).mean()
    out["after a full green, standing at red onset %"] = 100 * (full["ror5"] >= FULL).mean() if len(full) else np.nan
    out["reds never occupied %"] = 100 * (m["ror"] <= 0.5).mean()
    return out


def chain(m: pd.DataFrame) -> dict:
    """What stands at the line at the start of red, and whether it stays: shares over the red intervals of a cycle table."""
    st = m[m["ror5"] >= FULL]
    left = st[st["ror"] < 95]
    full = m[m["gor_prev"] >= FULL]
    return {"reds": len(m), "standing at red onset %": 100 * len(st) / max(1, len(m)),
            "of those, zone occupied for the whole red %": 100 * (st["ror"] >= FULL).mean() if len(st) else np.nan,
            "of those, zone empties during the red %": 100 * len(left) / max(1, len(st)),
            "after it empties, next green never occupied %": 100 * (left["gor"] <= 0.5).mean() if len(left) else np.nan,
            "greens occupied throughout %": 100 * (m["gor"] >= FULL).mean(),
            "after a green occupied throughout, standing at red onset %": 100 * (full["ror5"] >= FULL).mean() if len(full) else np.nan,
            "split failure, green paired with the red before it %": 100 * ((m["gor"] >= 80) & (m["ror5"] >= 80)).mean(),
            "split failure, green paired with the red after it %": 100 * ((m["gor_prev"] >= 80) & (m["ror5"] >= 80)).mean()}


def cycle_loss(model: pd.DataFrame, field: pd.DataFrame, runs: int = 1, field_days: int = 1) -> dict:
    """How far a phase's simulated cycles are from the field's, on distributions and not only on means. Per part of the day:
    the earth mover's distance between the two green length distributions (s, scaled by 2 s), and the absolute gaps in the
    share of reds with a vehicle standing from their first instant, the share of greens occupied throughout, green
    occupancy and red-onset occupancy (points, scaled by 10, 10, 5 and 10). Over the day: split failure (points over 10)
    and greens per hour (percent over 5). Returns the parts and their mean, "loss"."""
    from scipy.stats import wasserstein_distance
    parts = {}
    for lab, (a, b) in BANDS.items():
        m, f = model[model["hour"].between(a, b)], field[field["hour"].between(a, b)]
        if len(m) < 5 or len(f) < 5:
            continue
        parts[f"{lab} green length"] = wasserstein_distance(m["green"].dropna(), f["green"].dropna()) / 2.0
        parts[f"{lab} standing"] = abs(100 * (m["ror5"] >= FULL).mean() - 100 * (f["ror5"] >= FULL).mean()) / 10.0
        parts[f"{lab} full greens"] = abs(100 * (m["gor"] >= FULL).mean() - 100 * (f["gor"] >= FULL).mean()) / 10.0
        parts[f"{lab} green occupancy"] = abs(m["gor"].mean() - f["gor"].mean()) / 5.0
        parts[f"{lab} red-onset occupancy"] = abs(m["ror5"].mean() - f["ror5"].mean()) / 10.0
    sf = lambda x: 100 * ((x["gor"] >= 80) & (x["ror5"] >= 80)).mean()
    parts["split failure"] = abs(sf(model) - sf(field)) / 10.0
    gm, gf = len(model) / runs, len(field) / field_days
    parts["greens per hour"] = abs(100 * (gm - gf) / gf) / 5.0
    parts["loss"] = float(np.mean(list(parts.values())))
    return parts


def standing_window(cycles: pd.DataFrame, flow_per_s: pd.Series) -> pd.DataFrame:
    """Per hour: the share of reds with a vehicle standing from their first instant, and the arrival window that share
    corresponds to under independent arrivals, -ln(1 - share) / flow. `flow_per_s`: vehicles per second by hour."""
    st = cycles.groupby("hour")["ror5"].apply(lambda x: (x >= FULL).mean())
    return pd.DataFrame({"standing %": 100 * st, "window s": -np.log(1 - st) / flow_per_s.reindex(st.index)})


GREEN_BINS = [0, 10.6, 14, 18, 22, 26, 29.4, 1000]
GREEN_LABELS = ["minimum (10 s)", "10.6 to 14 s", "14 to 18 s", "18 to 22 s", "22 to 26 s", "26 to 29.4 s", "maximum (30 s)"]


def green_length_table(cycles: pd.DataFrame) -> pd.DataFrame:
    """By length of the green before each red: share of greens, share followed by a vehicle standing at red onset, share
    occupied throughout, mean occupancy."""
    c = cycles.dropna(subset=["green_prev"])
    b = pd.cut(c["green_prev"], GREEN_BINS, labels=GREEN_LABELS)
    g = c.groupby(b, observed=False)
    return pd.DataFrame({"share of greens %": 100 * g.size() / len(c), "standing after %": g["ror5"].apply(lambda x: 100 * (x >= FULL).mean()),
                         "occupied throughout %": g["gor_prev"].apply(lambda x: 100 * (x >= FULL).mean()), "green occupancy": g["gor_prev"].mean()})


def zone_subset_measures(run_dir: Path, phase: str, prefixes: list[str], greens: pd.DataFrame, hours: range = range(6, 22)) -> dict:
    """A phase's per-green measures computed over a chosen set of its lane zones (to test which zones a field feed covers)."""
    from twin.demand import evaluate as ev
    occ, step = ev.zone_occupancy(run_dir)
    present = np.logical_or.reduce([v > 0 for k, v in occ.items() if any(k.startswith(q) for q in prefixes)])
    n5 = int(round(5 / step))
    rows = []
    g = greens[(greens["phase"] == phase) & greens["hour"].isin(hours)]
    for st, gr, ye in zip(g["start"], g["green"], g["yellow"]):
        a, b = int(st / step), int((st + gr) / step)
        r0 = int((st + gr + (ye if pd.notna(ye) else 4.0)) / step)
        if b > a and r0 + n5 <= len(present):
            rows.append((100 * present[a:b].mean(), 100 * present[r0:r0 + n5].mean()))
    r = np.array(rows)
    return {"green occupancy": r[:, 0].mean(), "red-onset occupancy": r[:, 1].mean(), "split failure %": 100 * ((r[:, 0] >= 80) & (r[:, 1] >= 80)).mean(),
            "fully occupied %": 100 * (r[:, 0] >= FULL).mean()}
