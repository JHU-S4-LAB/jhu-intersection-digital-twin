"""Which lanes do drivers of each movement use? Estimated from data, measured in simulation, applied by steering.

Observed: BlueCity gives hourly counts per movement and 5 minute entries per lane zone, but not the two together.
For each approach the lane entries of an hour are modelled as a mix of that hour's movement counts,
    entries[lane, hour] = sum over movements of A[lane, movement] * count[movement, hour],   A >= 0,
solved by non negative least squares over many hours, allowing only the lane / turn pairs the lane configuration
permits. Column sums of A exceed 1 by the zone over count (lane changers are counted in two zones); dividing each
column by its sum gives the share of a movement's vehicles using each lane. Only days after the 2026-03-26 zone
re-save are usable, and sealed days are never used.

Applied: each simulated vehicle draws its stop bar lane from the table for its movement and period of day. On the
REAL feeder geometry it is inserted in the feeder lane that leads there and, once on the four lane section, is
steered into the assigned lane through TraCI (twin.demand.evaluate). Lane use is therefore a measured input, like
the turning counts.

Simulated: instant induction loops near the stop bar give the lane each vehicle used.
"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import nnls

from twin import config as C
from twin.loaders.counts import counts_long, load_counts
from twin.loaders.zone_telemetry import load_lane_entries

LANE_ORDER = {k: list(v) for k, v in C.SITE["lane_order"].items()}        # of the site, from its settings file
APPROACH_OF = {"EB": "W", "WB": "E", "NB": "S", "SB": "N"}
DIRECTION_OF = {v: k for k, v in APPROACH_OF.items()}
PERIODS = {"am": range(6, 10), "midday": range(10, 15), "pm": range(15, 20)}
TABLE_JSON = C.DATA_DIR / "lane_use_table.json"


def movements_of(direction: str) -> list[str]:
    """left, through, right movement codes of an approach, in that order."""
    o = APPROACH_OF[direction]
    by = {C.turn_type(m): m for m in C.TURNING_MOVEMENTS if m[0] == o}
    return [by["left"], by["through"], by["right"]]


def allowed_pairs() -> dict[str, dict[str, list[str]]]:
    """direction -> lane label -> movements that lane serves, from net/plain/corrections.json (median to curb)."""
    spec = json.load(open(C.CORRECTIONS_JSON))
    out = {}
    for letter, la in spec["lane_assignment"].items():
        if letter.startswith("_"):
            continue
        d = DIRECTION_OF[letter]
        out[d] = {}
        for label, idx in zip(LANE_ORDER[d], ("3", "2", "1", "0")):
            out[d][label] = [m for m, _ in la["lanes"][idx] if m[0] != m[1]]
    return out


def estimate(days: list[str], hours) -> dict[str, pd.DataFrame]:
    """direction -> DataFrame(rows = lanes median to curb, columns = movements): share of the movement per lane."""
    hours = list(hours)
    ent = load_lane_entries()
    ent = ent[ent["t"].dt.strftime("%Y-%m-%d").isin(days) & ent["t"].dt.hour.isin(hours)].copy()
    ent["hour_ts"] = ent["t"].dt.floor("h")
    lanes_h = ent.groupby(["direction", "lane", "hour_ts"])["entries"].sum()
    long = counts_long(load_counts())
    long = long[long["timestamp"].dt.strftime("%Y-%m-%d").isin(days) & long["timestamp"].dt.hour.isin(hours)]
    mov_h = long.groupby(["movement", "timestamp"])["count"].sum()
    allowed = allowed_pairs()
    out = {}
    for d, lanes in LANE_ORDER.items():
        movs = movements_of(d)
        X = pd.concat([mov_h[m].rename(m) for m in movs], axis=1).dropna()
        A = np.zeros((len(lanes), len(movs)))
        r2 = {}
        for i, lane in enumerate(lanes):
            y = lanes_h[(d, lane)].reindex(X.index).dropna()
            cols = [movs.index(m) for m in allowed[d][lane]]
            Xi = X.loc[y.index].to_numpy(float)[:, cols]
            coef, _ = nnls(Xi, y.to_numpy(float))
            A[i, cols] = coef
            r2[lane] = round(float(1 - ((y - Xi @ coef) ** 2).sum() / ((y - y.mean()) ** 2).sum()), 3)
        col = A.sum(axis=0)
        share = pd.DataFrame(A / np.where(col > 0, col, 1), index=lanes, columns=movs)
        # a movement whose lanes all fitted to zero falls back to its first allowed lane
        for j, m in enumerate(movs):
            if col[j] == 0:
                first = next(l for l in lanes if m in allowed[d][l])
                share.loc[first, m] = 1.0
        # entries a lane zone logs per vehicle that really used the lane (lane changers, re-acquired tracks)
        veh = (share.to_numpy() * X.to_numpy(float).sum(axis=0)).sum(axis=1)
        ents = (A * X.to_numpy(float).sum(axis=0)).sum(axis=1)
        share.attrs["zone_factor"] = {lane: round(float(e / v), 3) if v > 0 else 1.0 for lane, e, v in zip(lanes, ents, veh)}
        share.attrs["r2"] = r2
        share.attrs["overcount"] = {m: round(float(c), 3) for m, c in zip(movs, col)}
        share.attrs["hours"] = int(len(X))
        out[d] = share
    return out


def spring_calibration_weekdays() -> list[str]:
    """Weekdays from 2026-03-30 to 2026-06-14 that are neither sealed nor excluded in the validation register."""
    reg = json.load(open(C.DATA_DIR / "validation_register.json"))
    blocked = set()
    for w in reg["sealed_for_testing"]:
        blocked |= {d.strftime("%Y-%m-%d") for d in pd.date_range(w["from"], w["to"])}
    for x in reg["excluded"]:
        if "date" in x:
            blocked.add(x["date"])
        else:
            blocked |= {d.strftime("%Y-%m-%d") for d in pd.date_range(x["from"], x["to"])}
    return [d.strftime("%Y-%m-%d") for d in pd.date_range("2026-03-30", "2026-06-14")
            if d.dayofweek < 5 and d.strftime("%Y-%m-%d") not in blocked]


def build_table(write: bool = True) -> dict:
    """Lane use table by period (am, midday, pm) and for the whole day (used at night)."""
    days = spring_calibration_weekdays()
    table = {"_source": f"{len(days)} spring weekdays, {days[0]} to {days[-1]}, sealed and excluded days removed",
             "_periods": {k: [v.start, v.stop] for k, v in PERIODS.items()}, "periods": {}, "fit": {}}
    for name, hours in {**PERIODS, "all": range(6, 20)}.items():
        est = estimate(days, hours)
        table["periods"][name] = {d: {m: {lane: round(float(t.loc[lane, m]), 4) for lane in t.index} for m in t.columns}
                                  for d, t in est.items()}
        table["fit"][name] = {d: {"r2": t.attrs["r2"], "overcount": t.attrs["overcount"], "hours": t.attrs["hours"]}
                              for d, t in est.items()}
    # Zone factors: entries logged per vehicle, per lane zone, for the two zone regimes (zones re-saved 2026-03-26).
    reg = json.load(open(C.DATA_DIR / "validation_register.json"))
    jan_days = reg["calibration_days_window_A"]["weekdays"]
    table["zone_factor"] = {
        "_note": "Divide observed lane zone entries by this before comparing lane shares. 'january' applies before "
                 "2026-03-26 (older zone outlines), 'spring' from then on. Estimated on calibration days only.",
        "spring": {d: t.attrs["zone_factor"] for d, t in estimate(days, range(6, 20)).items()},
        "january": {d: t.attrs["zone_factor"] for d, t in estimate(jan_days, range(6, 20)).items()},
    }
    jan = estimate(jan_days, range(6, 20))
    table["january_check"] = {d: {m: {lane: round(float(t.loc[lane, m]), 3) for lane in t.index} for m in t.columns} for d, t in jan.items()}
    table["january_check_fit"] = {d: t.attrs["r2"] for d, t in jan.items()}
    if write:
        json.dump(table, open(TABLE_JSON, "w"), indent=1)
    return table


def zone_factors(day: str) -> dict:
    """Per direction, per lane: entries a BlueCity lane zone logs per vehicle, for the zone regime of `day`."""
    t = load_table()["zone_factor"]
    return t["january"] if day < "2026-03-26" else t["spring"]


def load_table() -> dict:
    if not TABLE_JSON.exists():
        return build_table()
    return json.load(open(TABLE_JSON))


def period_of(hour: int) -> str:
    for name, hours in PERIODS.items():
        if hour in hours:
            return name
    return "all"


def target_frame(table: dict, period: str = "all") -> dict[str, pd.DataFrame]:
    return {d: pd.DataFrame(t).reindex(LANE_ORDER[d]) for d, t in table["periods"][period].items()}


def write_lane_loops(path: Path, audit: dict, offset_m: float = 8.0) -> Path:
    """Instant induction loops on every approach vehicle lane, `offset_m` before the lane end."""
    lines = ["<additional>"]
    for letter, recs in audit["incoming"].items():
        rec = recs[0]
        d = DIRECTION_OF[letter]
        veh = sorted([ln for ln in rec["lanes"] if ln["allows_passenger"]], key=lambda l: -l["index"])
        for label, ln in zip(LANE_ORDER[d], veh):
            lines.append(f'  <instantInductionLoop id="{d}_{label}" lane="{ln["id"]}" pos="{max(1.0, ln["length_m"] - offset_m):.1f}" file="lane_loops.out.xml" friendlyPos="true"/>')
    lines.append("</additional>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def simulated_lane_use(out_dir: Path, veh_movement: dict[str, str], hours=range(6, 20)) -> dict[str, pd.DataFrame]:
    """Same shape as `estimate`, from lane_loops.out.xml (enter events) and a vehicle -> movement map."""
    rows = []
    seen = set()
    hours = set(hours)
    for _, el in ET.iterparse(out_dir / "lane_loops.out.xml", events=("end",)):
        if el.tag == "instantOut" and el.get("state") == "enter":
            vid = el.get("vehID")
            if vid not in seen and int(float(el.get("time")) // 3600) in hours:
                seen.add(vid)
                d, lane = el.get("id").split("_")
                rows.append((d, lane, veh_movement.get(vid)))
        el.clear()
    df = pd.DataFrame(rows, columns=["direction", "lane", "movement"]).dropna()
    out = {}
    for d, lanes in LANE_ORDER.items():
        movs = movements_of(d)
        t = df[df["direction"] == d].groupby(["lane", "movement"]).size().unstack("movement").reindex(index=lanes, columns=movs).fillna(0)
        out[d] = t / t.sum(axis=0).replace(0, 1)
    return out
