"""Arrivals of an approach released in groups, as a signal upstream of the model's edge would release them.

The model's vehicles enter with random departure times inside each 5 minute count. Where an approach is fed by a
signal a short way upstream, vehicles reach the stop line in groups: some greens meet a group and some meet almost
nobody. `regroup` moves the departures of one approach into the release windows of such a signal and keeps every
5 minute total, so counts stay exact.

    groups = {"W": {"cycle": 90, "window": 36, "share": 1.0, "offset": 0}}

    cycle    seconds between two releases
    window   seconds a release lasts
    share    share of the approach's vehicles that travel in the groups (the rest keep their random time)
    offset   start of the first release, seconds after midnight

Off unless a model's settings name it (`arrival_groups`). Site independent: an approach is its entry edge.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

SLOT = 300.0        # the counts the departures were drawn from are 5 minute totals


def windows_in_slot(slot_start: float, cycle: float, window: float, offset: float) -> list[tuple[float, float]]:
    """The parts of the release windows that lie inside one 5 minute slot, as (start, end)."""
    out = []
    m = int(np.floor((slot_start - offset - window) / cycle))
    while True:
        a = offset + m * cycle
        if a >= slot_start + SLOT:
            break
        lo, hi = max(a, slot_start), min(a + window, slot_start + SLOT)
        if hi > lo:
            out.append((lo, hi))
        m += 1
    return out


def new_time(t: float, cycle: float, window: float, offset: float, rng: np.random.Generator) -> float:
    """A departure time inside a release window of the 5 minute slot that holds `t`, every second of release equally likely."""
    slot = np.floor(t / SLOT) * SLOT
    parts = windows_in_slot(slot, cycle, window, offset)
    if not parts:
        return t
    length = np.array([b - a for a, b in parts])
    u = rng.uniform(0, length.sum())
    i = int(np.searchsorted(np.cumsum(length), u, side="right"))
    i = min(i, len(parts) - 1)
    return float(parts[i][0] + (u - (np.cumsum(length)[i] - length[i])))


def regroup(route_files: list, entry_edges: dict[str, str], groups: dict, seed: int) -> dict[str, int]:
    """Rewrite the departure times in the route files. `entry_edges`: approach letter -> edge id.
    Returns how many vehicles of each approach were moved."""
    moved = {k: 0 for k in groups}
    edge_to = {entry_edges[k]: k for k in groups}
    for n, f in enumerate(sorted(map(str, route_files))):
        rng = np.random.default_rng([int(seed), 7919, n])
        tree = ET.parse(f)
        root = tree.getroot()
        for v in root.iter("vehicle"):
            r = v.find("route")
            if r is None:
                continue
            k = next((edge_to[e] for e in r.get("edges").split() if e in edge_to), None)
            if k is None:
                continue
            g = groups[k]
            draw = rng.uniform()                 # drawn for every vehicle of the approach, so a share does not shift the other draws
            t = new_time(float(v.get("depart")), float(g["cycle"]), float(g["window"]), float(g.get("offset", 0.0)), rng)
            if draw < float(g.get("share", 1.0)):
                v.set("depart", f"{t:.2f}")
                moved[k] += 1
        vehicles = sorted(root.findall("vehicle"), key=lambda e: float(e.get("depart")))      # SUMO wants departures in order
        for e in root.findall("vehicle"):
            root.remove(e)
        for e in vehicles:
            root.append(e)
        tree.write(f, encoding="UTF-8", xml_declaration=True)
    return moved
