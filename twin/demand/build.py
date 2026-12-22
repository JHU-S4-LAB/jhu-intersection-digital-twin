"""Demand for one day from the BlueCity hourly counts, via SUMO's routeSampler.

For a day: one candidate route per movement (feeder edges + approach edge + exit edge + continuation), one
turn count file per vehicle class (hourly intervals, one edgeRelation per movement = approach edge -> exit edge),
then routeSampler picks vehicles so every hourly turn count is met, with random departure times in the hour.
U turns have no counts in the BlueCity file and get no demand.

Time base: simulation second 0 = 00:00 on the BlueCity label clock (fixed UTC-4) of that day.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np  # noqa: F401 (used in annotations and helpers)

import pandas as pd

from twin import config as C
from twin.loaders.counts import counts_long, load_counts

CLASS_TO_VTYPE = {"Passenger Vehicle": "car", "Truck": "truck", "Bus": "bus"}

# Driver speed factor: literature prior (NCHRP 504 fit). One deviation is used
# for both streets because the factor belongs to the driver, not the road: 0.13 = midpoint of 0.12 and 0.14.
VTYPES = {
    "prior": {
        "car": 'vClass="passenger" speedFactor="normc(1.06,0.13,0.6,1.5)"',
        "truck": 'vClass="truck" speedFactor="normc(1.0,0.05,0.6,1.3)"',
        "bus": 'vClass="bus" speedFactor="normc(1.0,0.05,0.6,1.3)"',
    },
    "default": {  # SUMO defaults, the stated baseline
        "car": 'vClass="passenger"',
        "truck": 'vClass="truck"',
        "bus": 'vClass="bus"',
    },
    "slow_start": {  # diagnostic only: slower queue discharge (start up delay, longer following headway)
        "car": 'vClass="passenger" speedFactor="normc(1.06,0.13,0.6,1.5)" startupDelay="1.0" tau="1.2"',
        "truck": 'vClass="truck" speedFactor="normc(1.0,0.05,0.6,1.3)" startupDelay="1.5" tau="1.5"',
        "bus": 'vClass="bus" speedFactor="normc(1.0,0.05,0.6,1.3)" startupDelay="1.5" tau="1.5"',
    },
}

# Variants for lane steered runs: the vehicle keeps the lane it was assigned (no discretionary lane changes).
for _k in ("prior", "default", "slow_start"):
    VTYPES[_k + "_hold"] = {t: a + ' lcKeepRight="0" lcSpeedGain="0"' for t, a in VTYPES[_k].items()}


def spec() -> dict:
    return json.load(open(C.CORRECTIONS_JSON))


def movement_routes() -> dict[str, list[str]]:
    """movement code -> list of edge ids, for the 12 counted movements."""
    s = spec()
    up = s["route_chains"]["upstream"]
    routes = {}
    for m in C.TURNING_MOVEMENTS:
        o, d = m[0], m[1]
        routes[m] = up[o] + [s["approach_edges"][o], s["exit_edges"][d]]
    return routes


HOLD = ' lcKeepRight="0" lcSpeedGain="0"'


def vtype_set(params: dict, hold: bool = True) -> dict[str, str]:
    """Vehicle type attributes from calibration parameters: speed_mean (car speed factor mean), speed_sd, tau (s),
    startup_delay (s), accel (m/s2), min_gap (m), accel_profile ((alpha, beta) of an acceleration that falls with speed).
    Unset keys keep the prior / SUMO default."""
    sm, sd = params.get("speed_mean", 1.06), params.get("speed_sd", 0.13)
    extra = "".join(f' {k}="{params[j]}"' for j, k in (("tau", "tau"), ("startup_delay", "startupDelay"), ("accel", "accel"), ("min_gap", "minGap")) if j in params)
    if params.get("accel_profile"):
        # Acceleration that falls with speed, a = alpha - beta * v (Long 2000, TRR 1737: 2.0 m/s2 and 0.12 1/s for the average
        # passenger car driver starting from rest). SUMO 1.23 and later: `speedTable` with `desAccelProfile`, the smaller of the
        # profile and `accel` applies. The line is used down to 0.3 m/s2 and that value is held above, because the line reaches
        # zero near 16.7 m/s and the side street's limit is 17.9 m/s.
        al, be = params["accel_profile"]
        floor = 0.3
        pts = [(v, al - be * v) for v in (0.0, 5.0, 10.0) if al - be * v > floor] + [((al - floor) / be, floor), (40.0, floor)]
        extra += f' speedTable="{" ".join(f"{v:g}" for v, _ in pts)}" desAccelProfile="{" ".join(f"{x:.3f}" for _, x in pts)}"'
    heavy = "".join(f' {k}="{params[j]}"' for j, k in (("tau_heavy", "tau"), ("startup_delay_heavy", "startupDelay")) if j in params)
    out = {"car": f'vClass="passenger" speedFactor="normc({sm},{sd},0.6,1.5)"' + extra,
           "truck": 'vClass="truck" speedFactor="normc(1.0,0.05,0.6,1.3)"' + heavy,
           "bus": 'vClass="bus" speedFactor="normc(1.0,0.05,0.6,1.3)"' + heavy}
    return {t: a + (HOLD if hold else "") for t, a in out.items()}


def write_vtypes(path: Path, variant="prior") -> Path:
    lines = ["<additional>"]
    types = variant if isinstance(variant, dict) else VTYPES[variant]
    for vid, attrs in types.items():
        lines.append(f'  <vType id="{vid}" {attrs}/>')
    lines.append("</additional>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_route_candidates(path: Path) -> Path:
    lines = ["<routes>"]
    for m, edges in movement_routes().items():
        lines.append(f'  <route id="{m}" edges="{" ".join(edges)}"/>')
    lines.append("</routes>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def day_counts(day: str, counts: pd.DataFrame | None = None) -> pd.DataFrame:
    """Long table for one day: hour, class_type, movement, count (vehicle classes only)."""
    counts = counts if counts is not None else load_counts()
    long = counts_long(counts)
    d = long[long["timestamp"].dt.strftime("%Y-%m-%d") == day].copy()
    d["hour"] = d["timestamp"].dt.hour
    return d[["hour", "class_type", "movement", "count"]]


OUTAGE_MIN_ENTRIES = 120    # entries an hour over all approaches above which a 5 minute slot with none on any approach is an outage


def outage_slots(entries: "pd.DataFrame") -> "np.ndarray":
    """24 x 12 booleans: the 5 minute slots of a day in which the lane telemetry was down. A slot counts as down when no
    approach has an entry in it and the hour has at least OUTAGE_MIN_ENTRIES entries over all approaches: at ten entries
    expected per slot an empty one happens by chance less than once in twenty thousand. `entries`: columns t, entries."""
    import numpy as np

    w = np.zeros((24, 12))
    for t, v in entries.groupby("t")["entries"].sum().items():
        w[t.hour, t.minute // 5] += v
    return (w <= 0) & (w.sum(axis=1, keepdims=True) >= OUTAGE_MIN_ENTRIES)


def arrival_weights(day: str) -> dict[str, "np.ndarray"] | None:
    """Per approach letter: 24 x 12 array, the share of each hour's stop bar lane zone entries in each 5 minutes.

    BlueCity's lane telemetry shows real flow inside an hour is two to three times more variable than evenly
    spread arrivals. The hourly counts stay exact; only their spread inside the hour follows the telemetry.
    Returns None when the day has no telemetry.

    Outages (`outage_slots`): following an empty slot would pack the hour's count into the slots that remain. A slot
    that was down is given the mean of the hour's other slots, and an hour with more than half of its slots down is
    spread evenly. Found on 2026-06-08, when the telemetry was down from 06:40 to 07:40 and the hourly counts were not.
    """
    import numpy as np
    from twin.loaders.zone_telemetry import load_lane_entries

    ent = load_lane_entries()
    d = ent[ent["t"].dt.strftime("%Y-%m-%d") == day]
    if d.empty:
        return None
    down = outage_slots(d)
    letter = {"EB": "W", "WB": "E", "NB": "S", "SB": "N"}
    out = {}
    for direction, g in d.groupby("direction"):
        s = g.groupby("t")["entries"].sum()
        w = np.zeros((24, 12))
        for t, v in s.items():
            w[t.hour, t.minute // 5] += v
        for h in np.nonzero(down.any(axis=1))[0]:
            up = ~down[h]
            w[h] = np.where(down[h], w[h][up].mean(), w[h]) if up.sum() >= 6 else 1.0
        row = w.sum(axis=1, keepdims=True)
        w = np.where(row > 0, w / np.where(row > 0, row, 1), 1 / 12)
        out[letter[direction]] = w
    return out


def _split(n: int, weights) -> list[int]:
    """Split integer n over bins in proportion to weights, keeping the total (largest remainder)."""
    import numpy as np

    raw = n * np.asarray(weights, dtype=float)
    base = np.floor(raw).astype(int)
    for i in np.argsort(-(raw - base))[: n - int(base.sum())]:
        base[i] += 1
    return base.tolist()


def write_turn_file(path: Path, table: pd.DataFrame, class_type: str, weights: dict | None = None) -> int:
    """edgeRelation counts for one class: hourly, or in 5 minute intervals when arrival weights are given.
    Returns the day's total for that class."""
    s = spec()
    sub = table[table["class_type"] == class_type]
    total = 0
    bins = 12 if weights else 1
    cells = {}  # (hour, bin) -> list of (movement, n)
    for _, r in sub.iterrows():
        n = int(round(r["count"]))
        if n <= 0:
            continue
        m, hour = r["movement"], int(r["hour"])
        parts = _split(n, weights[m[0]][hour]) if weights else [n]
        for b, k in enumerate(parts):
            if k > 0:
                cells.setdefault((hour, b), []).append((m, k))
        total += n
    lines = ["<data>"]
    width = 3600 // bins
    for hour in range(24):
        for b in range(bins):
            begin = hour * 3600 + b * width
            lines.append(f'  <interval id="h{hour:02d}_{b:02d}" begin="{begin}" end="{begin + width}">')
            for m, k in cells.get((hour, b), []):
                lines.append(f'    <edgeRelation from="{s["approach_edges"][m[0]]}" to="{s["exit_edges"][m[1]]}" count="{k}"/>')
            lines.append("  </interval>")
    lines.append("</data>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return total


def run_route_sampler(routes: Path, turns: Path, out: Path, vtype: str, seed: int) -> None:
    sumo_home = os.environ["SUMO_HOME"]
    cmd = [
        sys.executable, str(Path(sumo_home) / "tools" / "routeSampler.py"),
        "-r", str(routes), "-t", str(turns), "-o", str(out),
        "--prefix", f"{vtype}_", "--seed", str(seed), "--optimize", "full",
        "--attributes", f'type="{vtype}" departLane="best" departSpeed="max"',
    ]
    cp = subprocess.run(cmd, capture_output=True, text=True)
    (out.parent / f"routeSampler_{vtype}.log").write_text(" ".join(cmd) + "\n\n" + cp.stdout + cp.stderr, encoding="utf-8")
    if cp.returncode != 0:
        raise RuntimeError(f"routeSampler failed for {vtype}: {cp.stderr[-500:]}")


def build_day(day: str, out_dir: Path, seed: int = 42, table: pd.DataFrame | None = None, variant: str = "prior",
              profile: str = "telemetry") -> dict:
    """Write vtypes, candidate routes, turn files and sampled routes for one day. Returns paths and totals.

    `table` overrides the counts (used for the typical day); otherwise the day's own counts are used.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    table = table if table is not None else day_counts(day)
    routes = write_route_candidates(out_dir / "candidates.rou.xml")
    vtypes = write_vtypes(out_dir / "vtypes.add.xml", variant)
    route_files, totals = [], {}
    weights = arrival_weights(day) if profile == "telemetry" else None
    for cls, vtype in CLASS_TO_VTYPE.items():
        turns = out_dir / f"turns_{vtype}.xml"
        totals[cls] = write_turn_file(turns, table, cls, weights)
        if totals[cls] == 0:
            continue
        out = out_dir / f"demand_{vtype}.rou.xml"
        run_route_sampler(routes, turns, out, vtype, seed)
        route_files.append(out)
    table.to_csv(out_dir / "input_counts.csv", index=False)
    return {"route_files": route_files, "vtypes": vtypes, "totals": totals,
            "profile": "telemetry (5 minute)" if weights else "uniform within the hour"}
