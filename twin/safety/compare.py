"""Compare simulated near misses with BlueCity's heat map. Site independent.

The field side is the heat map (events at or under 2 s, no timestamps, bins of about 1 m whose PET is the bin mean) and
the declared conflict window in days. The model side is `pet_events.csv` from twin/safety/pet.py for one or more
simulated days. Following CONTEXT.md section 6, the comparison is on shape and ranking, with
the daily count reported beside them and never used alone:

- ranking: Spearman correlation of events per movement pair over the field's most frequent pairs,
- severity mix: the share of events at or under 1 s among those at or under 2 s,
- timing: PET quantiles per pair (field: single-event bins only, because a multi-event bin stores a mean),
- kinematics: the speed recorded with the event (field: one speed per event; model: follower and leader),
- level: events a day at or under 2 s, per pair.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

VEHICLE_CODES = (102, 103, 104)


def field_pairs(field: pd.DataFrame, days: int, vehicles_only: bool = True) -> pd.DataFrame:
    """`field`: twin.loaders.pet.load_pet_events(). One row per movement pair (follower,leader)."""
    f = field
    if vehicles_only:
        f = f[f["class_type"].isin(VEHICLE_CODES) & f["shadow_type"].isin(VEHICLE_CODES)]
    f = f.assign(pair=f["following_movement"] + "," + f["leading_movement"])
    rows = []
    for pair, g in f.groupby("pair"):
        single = g.loc[g["count"] == 1, "pet_sec"].astype(float)
        speeds = np.array([s for lst in g["speeds_kph"] for s in lst], dtype=float)
        rows.append({"pair": pair, "field events/day": g["count"].sum() / days,
                     "field share <= 1 s %": 100 * (single <= 1).mean() if len(single) else np.nan,
                     "field PET p10": single.quantile(0.1) if len(single) else np.nan,
                     "field PET median": single.median() if len(single) else np.nan,
                     "field speed median km/h": np.median(speeds) if len(speeds) else np.nan})
    return pd.DataFrame(rows).set_index("pair").sort_values("field events/day", ascending=False)


def model_pairs(events: pd.DataFrame, days: float = 1.0, kinds: tuple[str, ...] = ("crossing",)) -> pd.DataFrame:
    e = events[events["kind"].isin(kinds)]
    e = e.assign(pair=e["movement_follower"] + "," + e["movement_leader"])
    rows = []
    for pair, g in e.groupby("pair"):
        le2 = g[g["pet"] <= 2]
        rows.append({"pair": pair, "model events/day <= 2 s": len(le2) / days, "model events/day <= 3 s": (g["pet"] <= 3).sum() / days,
                     "model events/day <= 5 s": (g["pet"] <= 5).sum() / days,
                     "model share <= 1 s %": 100 * (le2["pet"] <= 1).mean() if len(le2) else np.nan,
                     "model PET p10": g["pet"].quantile(0.1), "model PET median (<= 2 s)": le2["pet"].median() if len(le2) else np.nan,
                     "model follower speed km/h (<= 3 s)": 3.6 * g.loc[g["pet"] <= 3, "speed_follower"].median(),
                     "model leader speed km/h (<= 3 s)": 3.6 * g.loc[g["pet"] <= 3, "speed_leader"].median()})
    return pd.DataFrame(rows).set_index("pair") if rows else pd.DataFrame()


def summary(field_p: pd.DataFrame, model_p: pd.DataFrame, top: int = 8) -> dict:
    """One line per model: how its events compare with the field over the field's `top` pairs."""
    from scipy.stats import spearmanr
    pairs = list(field_p.index[:top])
    m = model_p.reindex(pairs).fillna(0) if len(model_p) else pd.DataFrame(0, index=pairs, columns=["model events/day <= 2 s", "model events/day <= 3 s", "model events/day <= 5 s"])
    f = field_p.loc[pairs, "field events/day"]
    out = {"events/day <= 2 s (field's top pairs)": float(m["model events/day <= 2 s"].sum()), "field events/day <= 2 s": float(f.sum()),
           "level ratio model/field": float(m["model events/day <= 2 s"].sum() / f.sum())}
    for col, key in (("model events/day <= 2 s", "rank correlation, <= 2 s"), ("model events/day <= 3 s", "rank correlation, <= 3 s")):
        out[key] = float(spearmanr(f.values, m[col].values).statistic) if m[col].sum() > 0 else np.nan
    all2 = model_p["model events/day <= 2 s"].sum() if len(model_p) else 0
    out["share of model events <= 2 s on the field's top pairs %"] = float(100 * m["model events/day <= 2 s"].sum() / all2) if all2 else np.nan
    return out


def severity_share(events: pd.DataFrame, kinds: tuple[str, ...] = ("crossing",)) -> float:
    e = events[events["kind"].isin(kinds) & (events["pet"] <= 2)]
    return float(100 * (e["pet"] <= 1).mean()) if len(e) else np.nan


def run_health(run_dir: Path) -> dict:
    """Things a gap setting must not break: no collisions, no teleports, emergency braking not inflated."""
    log = (run_dir / "sumo.log").read_text(errors="ignore")
    st = (run_dir / "statistics.xml").read_text(errors="ignore")
    tp = re.search(r'<teleports total="(\d+)"', st)
    col = re.search(r'<safety collisions="(\d+)" emergencyStops="(\d+)" emergencyBraking="(\d+)"', st)
    return {"ended": "Simulation ended at time: 87300" in log, "errors": len(re.findall(r"^Error", log, re.M)),
            "teleports": int(tp.group(1)) if tp else -1,
            "collisions": int(col.group(1)) if col else len(re.findall(r"collision", log, re.I)),
            "emergency braking": int(col.group(3)) if col else len(re.findall(r"emergency braking", log))}


def operations(run_dir: Path) -> dict:
    """Day means of the operations measures, to check a gap setting leaves the validated operations alone."""
    m = pd.read_json(run_dir / "week4_metrics.json")
    out = {}
    for meas in ("split_failure_pct", "gor_pct", "ror5_pct", "geh"):
        x = m[m["measure"] == meas]
        if len(x):
            out[meas + (" max" if meas == "geh" else " mean")] = float(x["value"].max() if meas == "geh" else x["value"].mean())
    return out


# ------------------------------------------------------------------ comparison with a stated time offset
def _pair_counts(events: pd.DataFrame, threshold: float, pairs: list[str], days: float = 1.0) -> pd.Series:
    e = events[(events["kind"] == "crossing") & (events["pet"] <= threshold)]
    c = (e["movement_follower"] + "," + e["movement_leader"]).value_counts() / days
    return c.reindex(pairs).fillna(0.0)


def fit_offset(events: pd.DataFrame, field_p: pd.DataFrame, top: int = 5, days: float = 1.0, grid=None) -> float:
    """The offset d for which the model's crossing events at or under 2 + d seconds, on the field's `top` pairs, number
    as many per day as the field's events at or under 2 s on those pairs. One number, fitted on one simulated day."""
    grid = np.arange(0.0, 4.01, 0.05) if grid is None else grid
    pairs = list(field_p.index[:top])
    target = field_p.loc[pairs, "field events/day"].sum()
    counts = np.array([_pair_counts(events, 2.0 + d, pairs, days).sum() for d in grid])
    return float(grid[np.argmin(np.abs(counts - target))])


def offset_scores(events: pd.DataFrame, field_p: pd.DataFrame, field_single: np.ndarray, d: float, top: int = 5, days: float = 1.0) -> tuple[dict, pd.Series]:
    """How the model compares once its time gaps are read against a threshold of 2 + d: level, split over the field's
    top pairs, ranking, severity mix and distribution shape (two-sample KS against the field's single-event bins)."""
    from scipy.stats import ks_2samp, spearmanr
    pairs = list(field_p.index[:top])
    f = field_p.loc[pairs, "field events/day"]
    m = _pair_counts(events, 2.0 + d, pairs, days)
    e = events[(events["kind"] == "crossing") & (events["pet"] <= 2.0 + d)]
    shifted = (e["pet"] - d).clip(lower=0.01)
    on_top = (e["movement_follower"] + "," + e["movement_leader"]).isin(pairs)
    out = {"events/day on the field's top pairs": float(m.sum()), "field events/day": float(f.sum()), "level ratio": float(m.sum() / f.sum()),
           "rank correlation over the top pairs": float(spearmanr(f.values, m.values).statistic) if m.sum() else np.nan,
           "share of the model's events on the field's top pairs %": float(100 * on_top.mean()) if len(e) else np.nan,
           "share at or under 1 s after the offset %": float(100 * (shifted[on_top] <= 1).mean()) if on_top.any() else np.nan,
           "KS distance to the field's PET distribution": float(ks_2samp(shifted[on_top], field_single).statistic) if on_top.any() else np.nan}
    return out, m


# ------------------------------------------------------------------ field targets that do not depend on bin means
def field_bands(two_s: pd.DataFrame, one_s: pd.DataFrame, days: int) -> pd.DataFrame:
    """Events a day per pair at or under 2 s and at or under 1 s, from the two heat map files. A bin's PET is the mean
    of its events, so the single-event bins (14% of events here, and the less severe ones) do not give the severity
    share. The 1 s file is the subset at or under 1 s, so the two counts do."""
    def per_pair(f):
        f = f[f["class_type"].isin(VEHICLE_CODES) & f["shadow_type"].isin(VEHICLE_CODES)]
        return f.assign(pair=f["following_movement"] + "," + f["leading_movement"]).groupby("pair")["count"].sum() / days
    t = pd.DataFrame({"field <= 2 s a day": per_pair(two_s), "field <= 1 s a day": per_pair(one_s)}).fillna(0.0)
    t["field share <= 1 s %"] = 100 * t["field <= 1 s a day"] / t["field <= 2 s a day"]
    return t.sort_values("field <= 2 s a day", ascending=False)


# ------------------------------------------------------------------ where the events fall
def _metres(lon, lat, lon0, lat0):
    return (np.asarray(lon, float) - lon0) * 111320.0 * np.cos(np.deg2rad(lat0)), (np.asarray(lat, float) - lat0) * 110540.0


def locations(field: pd.DataFrame, events: pd.DataFrame, pairs: list[str], threshold: float) -> pd.DataFrame:
    """Per pair: distance between the field's and the model's event centroids, the spread of each, the share of model
    events within 2 m of a field bin, and the share of the field's events within 2 m of a model event."""
    f = field[field["class_type"].isin(VEHICLE_CODES) & field["shadow_type"].isin(VEHICLE_CODES)]
    f = f.assign(pair=f["following_movement"] + "," + f["leading_movement"])
    e = events[(events["kind"] == "crossing") & (events["pet"] <= threshold)]
    e = e.assign(pair=e["movement_follower"] + "," + e["movement_leader"])
    lon0, lat0 = float(f["lon"].mean()), float(f["lat"].mean())
    rows = []
    for pair in pairs:
        a, b = f[f["pair"] == pair], e[e["pair"] == pair]
        if a.empty or b.empty:
            continue
        fx, fy = _metres(a["lon"], a["lat"], lon0, lat0); w = a["count"].to_numpy(float)
        mx, my = _metres(b["lon"], b["lat"], lon0, lat0)
        cf, cm = (np.average(fx, weights=w), np.average(fy, weights=w)), (mx.mean(), my.mean())
        d = np.hypot(mx[:, None] - fx[None, :], my[:, None] - fy[None, :])
        rows.append({"pair": pair, "field events": int(w.sum()), "model events": len(b),
                     "centroid distance m": float(np.hypot(cm[0] - cf[0], cm[1] - cf[1])),
                     "field spread m": float(np.sqrt(np.average((fx - cf[0]) ** 2 + (fy - cf[1]) ** 2, weights=w))),
                     "model spread m": float(np.sqrt(((mx - cm[0]) ** 2 + (my - cm[1]) ** 2).mean())),
                     "model events within 2 m of a field bin %": float(100 * (d.min(axis=1) <= 2).mean()),
                     "field events within 2 m of a model event %": float(100 * w[d.min(axis=0) <= 2].sum() / w.sum())})
    return pd.DataFrame(rows).set_index("pair")


# ------------------------------------------------------------------ exposure: entries after the arrow ends
ENTRY_LABELS = ["on the arrow"] + [f"{i} to {i + 1} s after" for i in range(10)] + ["later, on the ball"]


def entry_bin(lateness: np.ndarray) -> np.ndarray:
    """0 = entered while the arrow was green or yellow; 1..10 = whole second after the arrow turned red; 11 = later."""
    b = np.full(len(lateness), 11)
    b[np.isnan(lateness) | (lateness <= 0)] = 0
    for i in range(10):
        b[(lateness > i) & (lateness <= i + 1)] = i + 1
    return b


def exposure_weights(model_entries: np.ndarray, field_entries_1_to_10: np.ndarray) -> np.ndarray:
    """Field entries over model entries for the ten seconds the field feed covers, 1 elsewhere (post-stratification
    weights). `model_entries`: 12 counts from entry_bin; `field_entries_1_to_10`: 10 daily counts."""
    w = np.ones(12)
    w[1:11] = np.asarray(field_entries_1_to_10, float) / np.maximum(model_entries[1:11], 1.0)
    return w


def reweighted_count(events: pd.DataFrame, weights: np.ndarray, pair: str, threshold: float) -> float:
    """Events of one pair at or under the threshold, each weighted by its turner's entry bin (column `entry_bin`)."""
    g = events[(events["kind"] == "crossing") & (events["movement_follower"] + "," + events["movement_leader"] == pair)
               & (events["pet"] <= threshold) & events["entry_bin"].notna()]
    return float(weights[g["entry_bin"].astype(int)].sum())


# ------------------------------------------------------------------ where the turner waits
def arrow_red_starts(intervals: pd.DataFrame, phase: str) -> np.ndarray:
    """Starts of the red that follows the turn's own arrow (green, then yellow). `intervals`: one row per colour
    interval (phase, state, start). A protected-permissive turn's link also shows a yellow and a red at the end of
    its permitted period, which the field's feed of the arrow phase does not contain, so those are left out."""
    x = intervals[intervals["phase"] == phase].sort_values("start").reset_index(drop=True)
    ok = (x["state"] == "red") & (x["state"].shift(1) == "yellow") & (x["state"].shift(2) == "green")
    return x.loc[ok, "start"].to_numpy()


def zone_passages(fcd: pd.DataFrame, ids: set, polygon_xy: list[tuple[float, float]]) -> pd.DataFrame:
    """Each vehicle's passage through a sensor zone, as the sensor would record it: the time its centre enters and
    leaves the polygon (interpolated between position samples) and whether it stood still inside."""
    from shapely.geometry import LineString, Point, Polygon
    pg = Polygon(polygon_xy)

    def cross(t0, p0, t1, p1):
        seg = LineString([p0, p1])
        hit = seg.intersection(pg.exterior)
        if hit.is_empty:
            return t1
        pt = hit if hit.geom_type == "Point" else hit.representative_point()
        return t0 + (seg.project(pt) / max(seg.length, 1e-9)) * (t1 - t0)

    rows = []
    for vid, g in fcd[fcd["id"].isin(ids)].sort_values(["id", "t"]).groupby("id", sort=False):
        t, x, y, s = g["t"].to_numpy(), g["x"].to_numpy(), g["y"].to_numpy(), g["speed"].to_numpy()
        inside = np.fromiter((pg.contains(Point(a, b)) for a, b in zip(x, y)), bool, len(t))
        if not inside.any():
            continue
        i0, i1 = int(np.argmax(inside)), len(inside) - 1 - int(np.argmax(inside[::-1]))
        te = cross(t[i0 - 1], (x[i0 - 1], y[i0 - 1]), t[i0], (x[i0], y[i0])) if i0 > 0 else t[i0]
        tx = cross(t[i1], (x[i1], y[i1]), t[i1 + 1], (x[i1 + 1], y[i1 + 1])) if i1 + 1 < len(t) else t[i1]
        rows.append((vid, te, tx, bool((s[i0:i1 + 1] < 0.5).any())))
    return pd.DataFrame(rows, columns=["id", "enter", "exit", "stopped_inside"])


def feed_records(passages: pd.DataFrame, red_starts: np.ndarray, before: float = 5.0, after: float = 10.0) -> pd.DataFrame:
    """The passages a red light feed would keep: entry from `before` s ahead of a red start to `after` s past it, and
    exit after that red start. Adds enter_diff, exit_diff and traversal (exit minus entry), the feed's own columns."""
    p = passages.copy()
    j = np.clip(np.searchsorted(red_starts, p["enter"].to_numpy() + before, side="right") - 1, 0, len(red_starts) - 1)
    p["enter_diff"] = p["enter"].to_numpy() - red_starts[j]
    p["exit_diff"] = p["exit"].to_numpy() - red_starts[j]
    p["traversal"] = p["exit"] - p["enter"]
    return p[(p["enter_diff"] >= -before) & (p["enter_diff"] < after) & (p["exit_diff"] > 0)]


def traversal_summary(traversal: pd.Series) -> dict:
    return {"traversal p10 s": float(traversal.quantile(.1)), "traversal p50 s": float(traversal.median()), "traversal p90 s": float(traversal.quantile(.9)),
            "over 4 s %": float(100 * (traversal > 4).mean()), "over 5 s %": float(100 * (traversal > 5).mean())}


def follower_state(events: pd.DataFrame, fcd: pd.DataFrame, pair: str, max_pet: float = 4.0) -> dict:
    """What the follower of a movement pair is doing at the instant the leader passes the conflict cell: share
    standing still, its speed then and at the cell. From the position output, for events at or under `max_pet`."""
    g = events[(events["kind"] == "crossing") & (events["movement_follower"] + "," + events["movement_leader"] == pair) & (events["pet"] <= max_pet)]
    tr = {i: x for i, x in fcd[fcd["id"].isin(set(g["id_follower"]))].sort_values(["id", "t"]).groupby("id")}
    then, at = [], []
    for _, r in g.iterrows():
        a = tr.get(r["id_follower"])
        if a is None:
            continue
        then.append(np.interp(r["t"] - r["pet"], a["t"], a["speed"]))
        at.append(np.interp(r["t"], a["t"], a["speed"]))
    then, at = np.array(then), np.array(at)
    if not len(then):
        return {}
    return {"events": int(len(then)), "follower standing when the leader passes %": float(100 * (then < 0.5).mean()),
            "follower speed then km/h": float(3.6 * np.median(then)), "follower speed at the conflict point km/h": float(3.6 * np.median(at))}


def run_pairs(run_dir: Path, threshold: float = 2.0, cut: float | None = None) -> pd.DataFrame:
    """Near misses of one run that saved positions, per movement pair "follower,leader": `n` within `threshold` seconds
    over the day and, when `cut` is given, `early`, those before that second of the day. Crossing paths only."""
    e = pd.read_csv(Path(run_dir) / "pet" / "pet_events.csv", keep_default_na=False)
    e = e[(e["kind"] == "crossing") & (e["pet"] <= threshold)]
    pair = e["movement_follower"] + "," + e["movement_leader"]
    out = pd.DataFrame({"n": pair.value_counts()})
    out["early"] = pair[e["t"] < cut].value_counts().reindex(out.index).fillna(0).astype(int) if cut is not None else 0
    return out.rename_axis("pair").reset_index()
