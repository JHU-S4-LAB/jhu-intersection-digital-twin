"""Crosswalk pedestrians from the hourly crossing counts. Optional: the default model has no pedestrians.

Site independent given the network, the junction, the approach and exit edge of each leg and BlueCity's count table.

Geometry. Each crosswalk joins two corners. A sidewalk is lane 0 of an approach or exit edge, so every corner is the end
of one approach sidewalk and the start of one exit sidewalk. A crosswalk crosses leg X when leg X's approach sidewalk
ends at one of its ends and leg X's exit sidewalk starts at the other. A person crossing it walks from the approach
edge at one corner to the exit edge at the other; SUMO routes the walk over the crosswalk between them.

Signal. BlueCity has no pedestrian signal data and SUMO's NEMA controller has no pedestrian phases, so the walk
indication is approximated (CONTEXT.md section 6): a crosswalk shows walk during the vehicle phase whose right turn
exits into the leg it crosses. That is the standard concurrent pedestrian phase: the crosswalk on the right of the
through movement, which never times with the opposing protected left. No pedestrian recall, no walk or clearance
timers, so a green shorter than the crossing time leaves a pedestrian finishing on yellow and red.

Counts. `count_api_flat.csv` has, per hour and class, one column per crosswalk and direction (`wrl`, `wlr`, `nrl`,
...): leg letter, then the direction as the sensor labels it (left to right, right to left). Which corner is "left" is
not documented, so the two directions are assigned to the two corners in a fixed order; conflicts do not depend on it.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

PED_COLUMNS = ("lr", "rl")


def crosswalks(net, junction_id: str, approach_edges: dict[str, str], exit_edges: dict[str, str]) -> list[dict]:
    """One entry per crosswalk in signal link order: leg crossed, crossing id, and the (from edge, to edge) of the two
    walking directions."""
    def near(pt, pts):
        return min(pts, key=lambda k: math.hypot(pts[k][0] - pt[0], pts[k][1] - pt[1]))
    a_end = {leg: net.getEdge(e).getLane(0).getShape()[-1] for leg, e in approach_edges.items()}
    x_start = {leg: net.getEdge(e).getLane(0).getShape()[0] for leg, e in exit_edges.items()}
    out = []
    cross = sorted((e for e in net.getEdges(withInternal=True) if e.getFunction() == "crossing" and e.getID().startswith(":" + junction_id)),
                   key=lambda e: int(e.getID().rsplit("_c", 1)[1]))
    for k, e in enumerate(cross):
        sh = e.getLane(0).getShape()
        p, q = sh[0], sh[-1]
        ap, aq, xp, xq = near(p, a_end), near(q, a_end), near(p, x_start), near(q, x_start)
        if aq == xp:        # leg's approach sidewalk ends at q, its exit sidewalk starts at p
            leg, d1, d2 = aq, (approach_edges[aq], exit_edges[xp]), (approach_edges[ap], exit_edges[xq])
        elif ap == xq:
            leg, d1, d2 = ap, (approach_edges[ap], exit_edges[xq]), (approach_edges[aq], exit_edges[xp])
        else:
            raise ValueError(f"cannot tell which leg {e.getID()} crosses")
        out.append({"index": k, "id": e.getID(), "leg": leg, "length": e.getLength(), "lr": d1, "rl": d2})
    return out


def walk_phases(cw: list[dict], protected: dict[str, str], right_turns: set[str]) -> dict[int, str]:
    """Crosswalk index -> the phase label it walks with: the phase of the right turn that exits into the leg it crosses."""
    by_exit = {m[1]: protected[m] for m in right_turns}
    return {c["index"]: by_exit[c["leg"]] for c in cw}


def hourly_counts(count_csv: Path, day: str, classes: tuple[str, ...] = ("Pedestrian",)) -> pd.DataFrame:
    """Long table for one day: hour, leg, direction (lr/rl), count."""
    c = pd.read_csv(count_csv)
    c = c[c["class_type"].isin(classes) & (c["timestamp"].str[:10] == day)]
    cols = [k for k in c.columns if len(k) == 3 and k[1:] in PED_COLUMNS]
    hour = c["timestamp"].str[11:13].astype(int)
    long = c[cols].assign(hour=hour.values).melt(id_vars="hour", var_name="col", value_name="count")
    long["leg"], long["direction"] = long["col"].str[0].str.upper(), long["col"].str[1:]
    return long.groupby(["hour", "leg", "direction"])["count"].sum().reset_index()


def write_demand(path: Path, counts: pd.DataFrame, cw: list[dict], net, seed: int = 42, setback: float = 20.0) -> dict:
    """Person trips over the crosswalks, uniform inside each hour. Returns totals per leg."""
    rng = np.random.default_rng(seed + 7919)
    by_leg = {c["leg"]: c for c in cw}
    rows = []
    for r in counts.itertuples():
        c = by_leg.get(r.leg)
        if c is None or r.count <= 0:
            continue
        frm, to = c[r.direction]
        for t in np.sort(rng.uniform(r.hour * 3600, (r.hour + 1) * 3600, int(round(r.count)))):
            rows.append((float(t), r.leg, r.direction, frm, to))
    rows.sort()
    lines = ['<routes>', '  <vType id="ped" vClass="pedestrian"/>']
    for i, (t, leg, d, frm, to) in enumerate(rows):
        dep = max(0.0, net.getEdge(frm).getLength() - setback)
        arr = min(setback, net.getEdge(to).getLength())
        lines.append(f'  <person id="ped_{leg}{d}_{i}" depart="{t:.1f}" departPos="{dep:.1f}" type="ped"><walk from="{frm}" to="{to}" arrivalPos="{arr:.1f}"/></person>')
    lines.append('</routes>')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tot = pd.DataFrame(rows, columns=["t", "leg", "direction", "from", "to"]).groupby("leg").size().to_dict() if rows else {}
    return {"persons": len(rows), "by_leg": tot}
