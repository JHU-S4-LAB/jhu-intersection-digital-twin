"""Signal programs for the main junction.

`replay_program(day)`: a static program that plays back, second by second, what BlueCity recorded for every phase
on that day (per cycle red / green / yellow intervals). Only possible when all six phases are on disk
(2026-01-01 to 2026-02-19). This is the "signal replay" mode: the controller is not modelled, it
is replayed, so driver behaviour is the only unknown.

`provisional_actuated_program()`: a first draft actuated controller from the structure and limits read from
the signal records, for days without full signal data. It is NOT the fitted controller: it cannot skip
phases and its detector settings are SUMO defaults.

Link states: 'G' protected green, 'g' permissive green (must yield), 'y' yellow, 'r' red,
's' right turn on red after stopping. Pedestrian crossing links are held red (no pedestrian demand yet).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from twin import config as C
from twin.loaders.common import read_wrapped_json

# movement -> the NEMA phase label that gives it a protected green
PROTECTED = dict(C.SITE["protected"])
# left turns that may also turn on the ordinary green of their own approach's through phase, yielding to
# oncoming traffic (protected then permissive). Assumption:
# tied to the same approach's through green (five section head logic) rather than the opposing through.
PERMISSIVE = dict(C.SITE["permissive"])
RIGHT_ON_RED = set(C.SITE["right_on_red"])


def junction_links() -> tuple[str, dict[int, str], int]:
    """(tls id, {link index: movement}, total number of links incl. pedestrian crossings)."""
    audit = json.load(open(C.NET_AUDIT_JSON))
    links = {c["link_index"]: c["movement"] for c in audit["connections"]}
    tls = audit["main_junction"]["id"]
    n_cross = len(audit["crossings"])
    return tls, links, max(links) + 1 + n_cross


def link_state(movement: str, phase_state: dict[str, str]) -> str:
    own = phase_state.get(PROTECTED.get(movement), "red")      # a movement with no protected phase (a left turn with no arrow) has none
    if own == "green":
        return "G"
    if own == "yellow":
        return "y"
    perm = PERMISSIVE.get(movement)
    if perm:
        ps = phase_state.get(perm, "red")
        if ps == "green":
            return "g"
        if ps == "yellow":
            return "y"
    if movement in RIGHT_ON_RED:
        return "s"
    return "r"


def state_string(phase_state: dict[str, str], links: dict[int, str], n_links: int) -> str:
    out = ["r"] * n_links
    for idx, mov in links.items():
        out[idx] = link_state(mov, phase_state)
    return "".join(out)


def load_day_intervals(day: str) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Per phase label: (start seconds since the day's 00:00 label clock, state) for every colour interval."""
    t0 = pd.Timestamp(day)
    out = {}
    for pid, label in C.PHASE_IDS.items():
        df = pd.DataFrame(read_wrapped_json(C.phase_file("phase_interval", pid)))
        cs = pd.to_datetime(df["cycle_start"].str.rstrip("Z"), format="ISO8601")
        keep = (cs >= t0 - pd.Timedelta(hours=1)) & (cs < t0 + pd.Timedelta(hours=25))
        df, cs = df[keep], cs[keep]
        s = (cs - t0).dt.total_seconds().to_numpy()
        red, green, yellow = (df[c].to_numpy() for c in ("red_duration_sec", "green_duration_sec", "yellow_duration_sec"))
        starts = np.concatenate([s, s + red, s + red + green, s + red + green + yellow])
        states = np.concatenate([np.full(len(s), "red"), np.full(len(s), "green"), np.full(len(s), "yellow"),
                                 np.full(len(s), "red")])  # after the cycle ends: red until the next record
        order = np.argsort(starts, kind="stable")
        out[label] = (starts[order], states[order])
    return out


def replay_program(day: str, grid: float = 0.5) -> tuple[str, dict]:
    """Return (tlLogic XML, info) replaying the observed states of all six phases for `day` (86,400 s)."""
    tls, links, n_links = junction_links()
    iv = load_day_intervals(day)
    missing = [lab for lab, (s, _) in iv.items() if len(s) == 0]
    if missing:
        raise ValueError(f"no per cycle data on {day} for phases {missing}: replay not possible")
    bps = {0.0, 86400.0}
    for starts, _ in iv.values():
        g = np.round(starts / grid) * grid
        bps.update(float(x) for x in g[(g > 0) & (g < 86400)])
    bps = np.array(sorted(bps))
    mids = (bps[:-1] + bps[1:]) / 2
    phase_states = {}
    for lab, (starts, states) in iv.items():
        idx = np.searchsorted(starts, mids, side="right") - 1
        phase_states[lab] = np.where(idx >= 0, states[np.clip(idx, 0, len(states) - 1)], "red")
    lines = [f'  <tlLogic id="{tls}" type="static" programID="replay_{day}" offset="0">']
    prev, dur, n_phases = None, 0.0, 0
    for i in range(len(mids)):
        st = state_string({lab: phase_states[lab][i] for lab in phase_states}, links, n_links)
        d = bps[i + 1] - bps[i]
        if st == prev:
            dur += d
        else:
            if prev is not None:
                lines.append(f'    <phase duration="{dur:.1f}" state="{prev}"/>')
                n_phases += 1
            prev, dur = st, d
    lines.append(f'    <phase duration="{dur:.1f}" state="{prev}"/>')
    lines.append("  </tlLogic>")
    info = {"mode": "replay", "day": day, "phases_written": n_phases + 1,
            "records": {lab: int(len(s) // 4) for lab, (s, _) in iv.items()}}
    return "\n".join(lines), info


def provisional_actuated_program() -> tuple[str, dict]:
    tls, links, n_links = junction_links()

    def st(ps):
        return state_string(ps, links, n_links)

    stages = [
        ({"1": "green"}, 10, 30), ({"1": "yellow"}, 4, 4), ({}, 2, 2),
        ({"2": "green"}, 10, 20), ({"2": "yellow"}, 4, 4), ({}, 2, 2),
        ({"3": "green", "7": "green"}, 5, 10), ({"3": "yellow", "7": "yellow"}, 4, 4), ({}, 2, 2),
        ({"4": "green", "8": "green"}, 7, 34), ({"4": "yellow", "8": "yellow"}, 4, 4), ({}, 2, 2),
    ]
    lines = [f'  <tlLogic id="{tls}" type="actuated" programID="provisional" offset="0">',
             '    <param key="max-gap" value="3.0"/>', '    <param key="detector-gap" value="2.0"/>']
    for ps, lo, hi in stages:
        if lo == hi:
            lines.append(f'    <phase duration="{lo}" state="{st(ps)}"/>')
        else:
            lines.append(f'    <phase duration="{lo}" minDur="{lo}" maxDur="{hi}" state="{st(ps)}"/>')
    lines.append("  </tlLogic>")
    return "\n".join(lines), {"mode": "provisional_actuated",
                              "note": "first draft from SIGNAL_STRUCTURE.md limits; cannot skip phases"}


REPLAY_HOURS = (6, 22)  # replay is only meaningful while every phase is served nearly every cycle


# NEMA dual ring controller. Structure from the January per cycle records:
# ring 1 = 1, 2, 3, 4; ring 2 has no phase while 1 and 2 run (split phasing), then 7, 8. Phases 4 and 8 end
# together (barrier); 3 and 7 gap out or are skipped independently. Limits from the green duration quantiles
# of nine calibration weekdays (p1 / p99): 1: 10 / 30, 2: 10 / 20, 3 and 7: 5 / 10, 4 and 8: 7 / 34.
# The values of a site are in its settings file (`site.signal_defaults`, `phase_order`, `ring_groups`, `ring_together`).
NEMA_DEFAULTS = json.loads(json.dumps(C.SITE["signal_defaults"]))
NEMA_ORDER = list(C.SITE["phase_order"])
# The same structure for twin/signal/ring_controller.py: groups between barriers, each a list of rings, each ring its phases in order.
RING_GROUPS = json.loads(json.dumps(C.SITE["ring_groups"]))
RING_TOGETHER = json.loads(json.dumps(C.SITE["ring_together"]))        # phases that end together at the barrier (simultaneous gap-out)
# Rings of SUMO's own NEMA program, for a site that can be written as one (`site.nema_program`). A site without it gets a
# resting all-red program in its place: the ring and barrier controller of twin/signal/ring_controller.py sets every state.
NEMA_RINGS = C.SITE.get("nema_program")


def placeholder_program() -> tuple[str, dict]:
    tls, links, n_links = junction_links()
    xml = f'  <tlLogic id="{tls}" type="static" programID="placeholder" offset="0">' + chr(10) + f'    <phase duration="3600" state="{"r" * n_links}"/>' + chr(10) + "  </tlLogic>"
    return xml, {"mode": "placeholder", "note": "all red until the ring and barrier controller sets the state"}


def nema_program(params: dict | None = None) -> tuple[str, dict]:
    """tlLogic of type NEMA. `params` overrides NEMA_DEFAULTS (same keys; vehext may be a number for all phases)."""
    p = {**NEMA_DEFAULTS, **(params or {})}
    if "max" in (params or {}):  # partial override of the maximum greens
        p["max"] = {**NEMA_DEFAULTS["max"], **params["max"]}
    if not isinstance(p["vehext"], dict):
        p["vehext"] = {ph: float(p["vehext"]) for ph in NEMA_ORDER}
    tls, links, n_links = junction_links()
    lines = [f'  <tlLogic id="{tls}" type="NEMA" programID="nema" offset="0">',
             f'    <param key="detector-length" value="{p["detector_length"]}"/>',
             f'    <param key="detector-length-leftTurnLane" value="{p["detector_length_left"]}"/>',
             '    <param key="total-cycle-length" value="120"/>',
             f'    <param key="ring1" value="{NEMA_RINGS["ring1"]}"/>', f'    <param key="ring2" value="{NEMA_RINGS["ring2"]}"/>',
             f'    <param key="barrierPhases" value="{NEMA_RINGS["barrierPhases"]}"/>', f'    <param key="barrier2Phases" value="{NEMA_RINGS["barrier2Phases"]}"/>',
             '    <param key="coordinate-mode" value="false"/>',
             f'    <param key="minRecall" value="{p["min_recall"]}"/>', f'    <param key="maxRecall" value="{p["max_recall"]}"/>',
             '    <param key="fixForceOff" value="false"/>', '    <param key="whetherOutputState" value="false"/>']
    # Optional custom detectors (SUMO NEMA: key = incoming lane id, value = laneAreaDetector id defined in an additional
    # file). Lanes not listed keep the controller's own stop-bar detector of detector_length.
    for lane_id, det_id in (p.get("custom_detectors") or {}).items():
        lines.append(f'    <param key="{lane_id}" value="{det_id}"/>')
    if p.get("latching"):   # phases whose detector call stays on until served (a locking call), e.g. "1,2,4,8"
        lines.append(f'    <param key="latchingDetectors" value="{p["latching"]}"/>')
    # Optional walk indication (twin/demand/pedestrians.py): {crosswalk index: phase label}. A crosswalk link shows green
    # with that phase and is red otherwise. Absent by default, which leaves every crosswalk link red as before.
    ped_walk = {int(k): str(v) for k, v in (p.get("ped_walk") or {}).items()}
    n_veh = max(links) + 1
    for ph in NEMA_ORDER:
        st = state_string({ph: "green"}, links, n_links)
        if ped_walk:
            st = "".join("G" if (i >= n_veh and ped_walk.get(i - n_veh) == ph) else ch for i, ch in enumerate(st))
        # Optional other permissive phase for the protected-permissive lefts: {movement: phase label}. The default
        # (PERMISSIVE) ties the permissive turn to the same approach's through green. Tying it to the OPPOSING through
        # green is the flashing yellow arrow logic: the opposing through follows the arrow in the same ring, so the
        # turn's link stays green from the arrow into the permissive period and the turners are not stopped in between.
        perm = p.get("permissive")
        if perm:
            chars = list(st)
            for idx, mov in links.items():
                if mov in perm and PROTECTED.get(mov) != ph:
                    if perm[mov] == ph:
                        chars[idx] = "g"
                    elif PERMISSIVE.get(mov) == ph:
                        chars[idx] = "r"
            st = "".join(chars)
        # all-red after the phase: one number for every phase, or {phase label: seconds} with the number under "default"
        red = p["red"].get(ph, p["red"].get("default", NEMA_DEFAULTS["red"])) if isinstance(p["red"], dict) else p["red"]
        lines.append(f'    <phase duration="99" minDur="{p["min"][ph]}" maxDur="{p["max"][ph]}" vehext="{p["vehext"][ph]}" '
                     f'yellow="{p["yellow"]}" red="{red}" name="{ph}" state="{st}"/>')
    lines.append("  </tlLogic>")
    return chr(10).join(lines), {"mode": "nema", "params": {k: v for k, v in p.items()}}


def write_program(path: Path, day: str, mode: str, params: dict | None = None) -> dict:
    """mode: 'replay' (recorded states all day), 'provisional' (actuated draft all day), 'hybrid'
    (recorded states 06:00 to 22:00, actuated draft at night, switched by a WAUT) or 'nema' (dual ring
    controller, `params` override NEMA_DEFAULTS)."""
    if mode == "nema":
        xml, info = nema_program(params) if NEMA_RINGS else placeholder_program()
        path.write_text("<additional>" + chr(10) + xml + chr(10) + "</additional>" + chr(10), encoding="utf-8")
        return info
    if mode == "hybrid":
        rx, rinfo = replay_program(day)
        px, _ = provisional_actuated_program()
        tls = junction_links()[0]
        a, b = REPLAY_HOURS
        waut = (f'  <WAUT refTime="0" id="day_night" startProg="provisional">\n'
                f'    <wautSwitch time="{a * 3600}" to="replay_{day}"/>\n'
                f'    <wautSwitch time="{b * 3600}" to="provisional"/>\n'
                f'  </WAUT>\n  <wautJunction wautID="day_night" junctionID="{tls}"/>')
        path.write_text("<additional>\n" + rx + "\n" + px + "\n" + waut + "\n</additional>\n", encoding="utf-8")
        return {**rinfo, "mode": "hybrid", "replay_hours": list(REPLAY_HOURS)}
    xml, info = replay_program(day) if mode == "replay" else provisional_actuated_program()
    path.write_text("<additional>\n" + xml + "\n</additional>\n", encoding="utf-8")
    return info
