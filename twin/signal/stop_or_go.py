"""Stop or go at the yellow, decided per vehicle from its travel time to the stop line.

Why this is a controller and not a vehicle type. In SUMO 1.27.1 a vehicle type either stops at a yellow whenever it can
brake (about 1.5 s from the line at urban speeds, `MSVehicle::planMoveInternal`), or, with any `jmDriveAfterRedTime`,
passes every yellow wherever it is (`MSVehicle::ignoreRed`: "always drive at yellow when ignoring red"). Field drivers
choose by how far they are: the stop-or-go studies fit the probability of going against travel time to the stop line at
yellow onset (TTI 4027-2, pages 2-7 and 2-8), and BlueCity's red light feed shows the same here (entries per half
second from 1.5 s before the red to 3 s after it). So the choice is made here, once per vehicle, when its signal turns
yellow: go with probability P(tau), tau = travel time to the stop line. A vehicle that goes gets SUMO's speed mode bit
"brake hard to avoid passing a red light" cleared until it has left the approach (TraCI `setSpeedMode`), which makes
it ignore the yellow and the red and nothing else. A vehicle that stops keeps SUMO's default.

Site independent. Inputs: the signal id, {link index: movement}, the vehicles' movements and classes (read from the
route files in `prepare`), and one curve per group. A curve is a list of (upper edge of the tau bin in seconds,
probability of going), in rising order of tau, and 0 beyond the last edge.

The fit of the curves to the field's entry times is in `twin/calibration/stop_or_go.py`.
"""
from __future__ import annotations

import csv
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from twin.demand.driver_types import movement_of

ALL_CHECKS = 31          # SUMO's default speed mode
NO_RED_BRAKE = 31 & ~16  # the same without "brake hard to avoid passing a red light"


def travel_time(dist: float, v: float, accel: float = 2.0, v_max: float = 14.0) -> float:
    """Seconds to cover `dist` from speed `v`, accelerating at `accel` up to `v_max` (a vehicle already at speed keeps it)."""
    if dist <= 0:
        return 0.0
    if v >= v_max:
        return dist / v
    d1 = (v_max ** 2 - v ** 2) / (2 * accel)
    if dist <= d1:
        return (-v + math.sqrt(v * v + 2 * accel * dist)) / accel
    return (v_max - v) / accel + (dist - d1) / v_max


class StopOrGo:
    def __init__(self, tls_id: str, link_movement: dict[int, str], approach_edges: dict[str, str], exit_edges: dict[str, str],
                 curves: dict[str, list], group_of, vtype_class: dict[str, str], seed: int, horizon: float = 9.0, hold: float = 9.0):
        self.tls, self.link_movement = tls_id, link_movement
        self.appr = {v: k for k, v in approach_edges.items()}
        self.exits = {v: k for k, v in exit_edges.items()}
        self.curves, self.group_of, self.vtype_class = curves, group_of, vtype_class
        self.rng = np.random.default_rng(seed + 977)
        self.horizon, self.hold = horizon, hold
        self.by_move: dict[str, set] = {}
        self.veh: dict[str, tuple[str, str, tuple]] = {}      # id -> (movement, group, route edges)
        self.prev = None
        self.active: dict[str, float] = {}                   # vehicles told to go -> time their speed mode is restored
        self.log: list[tuple] = []
        self.edges: list[str] = []

    # ---- before the run
    def prepare(self, route_files: list, out_dir: Path) -> None:
        wanted = set(self.link_movement.values())
        route_edges = set()
        for f in route_files:
            for _, el in ET.iterparse(f, events=("end",)):
                if el.tag != "vehicle":
                    continue
                r = el.find("route")
                if r is not None:
                    edges = r.get("edges", "").split()
                    move = movement_of(edges, self.appr, self.exits)
                    if move in wanted:
                        t = el.get("type")
                        cls = self.vtype_class.get(t) or self.vtype_class.get(t.split("__")[0]) or self.vtype_class.get(t.split("_")[0])
                        g = self.group_of(cls, move)
                        if g in self.curves:
                            o = next(i for i, e in enumerate(edges) if e in self.appr)
                            self.veh[el.get("id")] = (move, g)
                            route_edges.update(edges[:o + 1])
                el.clear()
        self.edges = sorted(route_edges)

    def p_go(self, group: str, tau: float) -> float:
        for edge, p in self.curves[group]:
            if tau <= edge:
                return float(p)
        return 0.0

    # ---- during the run
    def start(self, traci) -> None:
        import traci.constants as tc
        self.tc = tc
        traci.trafficlight.subscribe(self.tls, [tc.TL_RED_YELLOW_GREEN_STATE])
        for e in self.edges:
            traci.edge.subscribe(e, [tc.LAST_STEP_VEHICLE_ID_LIST])

    def step(self, traci, t: float) -> None:
        tc = self.tc
        state = traci.trafficlight.getSubscriptionResults(self.tls)[tc.TL_RED_YELLOW_GREEN_STATE]
        for vid, until in list(self.active.items()):
            if t >= until:
                self._restore(traci, vid)
        if self.prev is not None and state != self.prev:
            # A protected green ("G") turning yellow. The yellow that ends a permitted period ("g") is left to SUMO: a turner
            # told to go there enters in front of the last oncoming cars, where a real one follows them (May 21 test, Nov 13).
            onset = {m for i, m in self.link_movement.items() if state[i] == "y" and self.prev[i] == "G"}
            if onset:
                res = traci.edge.getAllSubscriptionResults()
                on_road = [v for e in self.edges for v in res.get(e, {}).get(tc.LAST_STEP_VEHICLE_ID_LIST, ())]
                for vid in on_road:
                    info = self.veh.get(vid)
                    if info is None or info[0] not in onset or vid in self.active:
                        continue
                    nxt = traci.vehicle.getNextTLS(vid)
                    if not nxt or nxt[0][0] != self.tls:
                        continue
                    dist, v = float(nxt[0][2]), traci.vehicle.getSpeed(vid)
                    tau = travel_time(dist, v)
                    if tau > self.horizon:
                        continue
                    p = self.p_go(info[1], tau)
                    go = bool(self.rng.random() < p)
                    if go:
                        traci.vehicle.setSpeedMode(vid, NO_RED_BRAKE)
                        self.active[vid] = t + self.hold
                    self.log.append((t, info[0], info[1], vid, round(dist, 1), round(v, 2), round(tau, 2), round(p, 3), int(go)))
        self.prev = state

    def _restore(self, traci, vid: str) -> None:
        self.active.pop(vid, None)
        try:
            traci.vehicle.setSpeedMode(vid, ALL_CHECKS)
        except Exception:       # the vehicle has left the network
            pass

    # ---- after the run
    def finish(self, out_dir: Path) -> None:
        with open(Path(out_dir) / "stop_or_go_log.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["t", "movement", "group", "veh_id", "dist", "speed", "tau", "p_go", "go"])
            w.writerows(self.log)


class CoupledGapOut:
    """Two phases that must end together only end when both approaches are clear.

    SUMO's NEMA controller, 1.27.1: a phase that gaps out before its partner at a barrier goes to "green transfer" and no
    longer reads its own detector (`NEMAPhase::update`: the vehicle extension is checked "as long as not in green
    transfer"), so the pair ends when the partner gaps out, whatever is approaching on the first. A field controller
    with simultaneous gap-out lets either phase extend the pair. This hook restores that: while either approach's
    detectors hold a vehicle, the detectors of the other approach are overridden to report one (TraCI
    `lanearea.overrideVehicleNumber`), so neither phase gaps out before both are clear. Occupancy is read from a second
    set of detectors with the same geometry, because an overridden detector reports its override.

    groups: [(controller detector ids, sensor detector ids), (controller detector ids, sensor detector ids)].
    tls, green_links: the signal id and one link index per group (a movement of that group's phase). When given, the
    override is applied only while both links show green. Without them the override also acts during the red, where it
    turns a vehicle on one approach into a call for both phases: the pair is then served together in nearly every
    cycle, which the field's records do not show (Lottsford, Nov 14: a third of the evening cycles serve one of the two).
    no_call: per group, controller detectors that must not call the phase (a right-only lane whose drivers turn on red).
    While the group's link is not green such a detector is overridden to report no vehicle. During the green it reads
    normally, so its vehicles extend the phase. Needs tls and green_links.
    call_delay: seconds a `no_call` detector has to be occupied without a break before it does call the phase. This is
    the detector delay of a field controller for a right-turn lane with turns on red (FHWA Traffic Signal Timing Manual
    2008, section 5.6.1: 8 to 12 s; NCHRP Report 812, section 6.2.1: the delay timer runs only while the phase is not
    green). None: such a detector never calls.
    """

    def __init__(self, groups: list[tuple[list[str], list[str]]], tls: str | None = None, green_links: list[int] | None = None,
                 no_call: list[list[str]] | None = None, call_delay: float | None = None):
        self.groups = groups
        self.tls, self.green_links = tls, green_links
        self.no_call = no_call or [[], []]
        self.call_delay = call_delay
        self.sensor_of = {c: s for ctrl, sens in groups for c, s in zip(ctrl, sens)}     # controller detector -> its reading twin
        self.since: dict[str, float] = {}       # sensor -> time since which it has been occupied without a break
        self.applied: dict[str, int] = {}       # detector -> override in force (1, 0) or absent

    def prepare(self, route_files: list, out_dir: Path) -> None:
        pass

    def start(self, traci) -> None:
        import traci.constants as tc
        self.tc = tc
        for _, sensors in self.groups:
            for s in sensors:
                traci.lanearea.subscribe(s, [tc.LAST_STEP_VEHICLE_NUMBER])

    def step(self, traci, t: float) -> None:
        tc = self.tc
        res = traci.lanearea.getAllSubscriptionResults()
        occ = [any(res.get(s, {}).get(tc.LAST_STEP_VEHICLE_NUMBER, 0) > 0 for s in sensors) for _, sensors in self.groups]
        green = [True, True]
        if self.tls is not None:
            state = traci.trafficlight.getRedYellowGreenState(self.tls)
            green = [state[i] in "Gg" for i in self.green_links]
        active = all(green)
        for k in (0, 1):
            want = active and occ[1 - k] and not occ[k]        # my approach is empty and my partner's is not: report a vehicle
            for d in self.groups[k][0]:
                muted = False
                if d in self.no_call[k]:
                    s = self.sensor_of[d]
                    if res.get(s, {}).get(tc.LAST_STEP_VEHICLE_NUMBER, 0) > 0:
                        self.since.setdefault(s, t)
                    else:
                        self.since.pop(s, None)
                    waited = t - self.since[s] if s in self.since else 0.0
                    muted = not green[k] and not (self.call_delay is not None and waited >= self.call_delay)
                target = 1 if want else (0 if muted else None)
                if target != self.applied.get(d):
                    traci.lanearea.overrideVehicleNumber(d, -1 if target is None else target)
                    if target is None:
                        self.applied.pop(d, None)
                    else:
                        self.applied[d] = target

    def finish(self, out_dir: Path) -> None:
        pass
