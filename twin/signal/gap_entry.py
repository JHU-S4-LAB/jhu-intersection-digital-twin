"""A permitted turn taken the way drivers take it: rolling in behind an oncoming vehicle, into a gap that is long enough.

Why this is a controller and not a vehicle type. In SUMO 1.27.1 a turner that yields starts from a standstill once the
oncoming vehicle has cleared the junction. Standing at the stop line it then needs four to five seconds to reach the
conflict point, so it never arrives within two seconds of that vehicle, and it needs a gap about twice the published
critical gap (measured with `twin.calibration.gap_acceptance`). Field drivers start to roll before the oncoming vehicle
has passed and cross close behind it: at Lottsford 160 of the 240 near misses a day are a left turner behind an oncoming
through vehicle. The only vehicle type setting that produced such events was a share of turners that ignore oncoming
traffic altogether, which gives the count and the wrong gap acceptance.

What it does. For the first turner standing at its stop line while its turn is permitted, every step:
    arrival = now + time the turner needs to reach the conflict point with each oncoming vehicle
    an oncoming vehicle that reaches that point BEFORE the turner: the turner must arrive at least `lag` behind it
    an oncoming vehicle that reaches it AFTER the turner: it must arrive at least `critical gap - lag` after the turner
When every oncoming vehicle passes one of the two tests the turner is released: it is told to ignore those oncoming vehicles
by name (`junctionModel.ignoreIDs`) until it has left the junction, and the ones it crosses behind are told to ignore it. Every
other vehicle, and every other check, counts as always. So it enters a gap between two oncoming
vehicles when that gap is at least its critical gap, and it crosses `lag` seconds behind the first of them.
`critical gap` and `lag` are drawn once per driver.

Published: critical headway of a permitted left turn at a signal 4.5 s, follow-up headway 2.5 s (Highway Capacity
Manual). The lag has no published value here and is the one quantity to match to the field: the split of the near misses
of a turner behind an oncoming vehicle between "within 1 s" and "1 to 2 s".

Site independent. Inputs: the network file, the signal id, per turn movement its link index and the oncoming movements
it yields to, the approach and exit edges by leg, and the vehicles' movements (read from the route files in `prepare`).
"""
from __future__ import annotations

import csv
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from twin.demand.driver_types import movement_of
from twin.signal.stop_or_go import travel_time

ALL_CHECKS = 31
IGNORE = "junctionModel.ignoreIDs"      # SUMO since 1.10: a vehicle ignores the NAMED vehicles at a junction, approaching or on it, and no others


def _crossing(a: list, b: list):
    """Distances along polylines a and b to their first crossing, or None."""
    da = 0.0
    for (x1, y1), (x2, y2) in zip(a[:-1], a[1:]):
        la = math.hypot(x2 - x1, y2 - y1)
        db = 0.0
        for (x3, y3), (x4, y4) in zip(b[:-1], b[1:]):
            lb = math.hypot(x4 - x3, y4 - y3)
            den = (x2 - x1) * (y4 - y3) - (y2 - y1) * (x4 - x3)
            if abs(den) > 1e-9:
                s = ((x3 - x1) * (y4 - y3) - (y3 - y1) * (x4 - x3)) / den
                u = ((x3 - x1) * (y2 - y1) - (y3 - y1) * (x2 - x1)) / den
                if 0 <= s <= 1 and 0 <= u <= 1:
                    return da + s * la, db + u * lb
            db += lb
        da += la
    return None


def paths(net, from_edge: str, to_edge: str) -> dict:
    """{approach lane id: (shape of the path through the junction, its length, the lane it ends in)} for one movement."""
    out = {}
    for lane in net.getEdge(from_edge).getLanes():
        for c in lane.getOutgoing():
            if c.getTo().getID() != to_edge:
                continue
            shape, via = [], c.getViaLaneID()
            while via:
                il = net.getLane(via)
                shape += [p[:2] for p in il.getShape()]
                nxt = il.getOutgoing()
                via = nxt[0].getViaLaneID() if nxt else ""
            if len(shape) >= 2:
                length = sum(math.hypot(x2 - x1, y2 - y1) for (x1, y1), (x2, y2) in zip(shape[:-1], shape[1:]))
                out[lane.getID()] = (shape, length, c.getToLane().getID())
    return out


def accepts(pairs: list, critical: float, lag: float) -> bool:
    """pairs: (time an oncoming vehicle is at its conflict point with the turn, time the turner would be there if released now).
    True when the turner would cross at least `lag` behind every oncoming vehicle that gets there first, at least
    `critical - lag` ahead of every one that gets there later, and there is one to cross behind. With no oncoming vehicle to
    follow, SUMO's own rule decides."""
    behind = False
    for e, arr in pairs:
        if e != e:               # an oncoming vehicle whose arrival is not known (standing in a queue)
            return False
        if e < arr:
            if arr - e < lag:
                return False
            behind = True
        elif e - arr < critical - lag:
            return False
    return behind


def follows(pairs: list, margin: float, lag: float) -> bool:
    """A turner that is rolling when its protected green has ended. pairs: (time an oncoming vehicle is at the conflict point, time
    the turner would be there if it kept going). True when it would be at least `lag` behind every oncoming vehicle that gets there
    first and at least `margin` ahead of every one that gets there later. A queue that is only starting gets there late, which is
    how the tail of a left turn platoon clears ahead of it. A negative margin lets the turner go although the oncoming vehicle
    would have been first, and that vehicle then waits for it."""
    for e, arr in pairs:
        if e != e:
            return False
        if e < arr:
            if arr - e < lag:
                return False
        elif e - arr < margin:
            return False
    return True


class GapEntry:
    def __init__(self, tls: str, net_file, turns: dict, approach_edges: dict, exit_edges: dict, seed: int,
                 critical: tuple = (4.5, 0.8), lag: tuple = (1.5, 0.35), accel: float = 2.06, startup: float = 0.5, step: float = 0.5,
                 foe_accel: float = 1.35, follow: float | None = None, follow_reach: float = 15.0, follow_speed: float = 2.0,
                 ahead: float = 2.0):
        # turns: {turn movement: {"link": link index, "priority": {oncoming movement: its link index}}}
        # critical: mean and standard deviation of the drivers' critical gap, s. lag: median and log standard deviation of the lag, s.
        import sumolib
        self.tls, self.turns = tls, turns
        self.appr_of = {v: k for k, v in approach_edges.items()}
        self.exit_of = {v: k for k, v in exit_edges.items()}
        self.critical, self.lag, self.accel, self.startup, self.step_len, self.foe_accel = critical, lag, accel, startup, step, foe_accel
        # follow: a turner that is still rolling near the stop line on a permitted green keeps going when every oncoming vehicle would reach
        # the conflict point at least `follow` seconds after it (an oncoming vehicle standing at a fresh green is timed from rest). None: off.
        self.follow, self.follow_reach, self.follow_speed = follow, follow_reach, follow_speed
        # ahead: the least time a turner wants to be clear of the conflict point before the next oncoming vehicle gets there, s. A driver's
        # margin is its critical gap minus its lag, and the lag is capped so that the margin is never below this.
        self.ahead = ahead
        self.rng = np.random.default_rng(seed + 4513)
        net = sumolib.net.readNet(str(net_file), withInternal=True)
        self.geo = {}                    # turn movement -> {"edge", "lanes": {turn lane: {foe lane: (d turn, d foe)}}, "foe_edges": {edge: movements}}
        for m, cfg in turns.items():
            tp = paths(net, approach_edges[m[0]], exit_edges[m[1]])
            lanes, foe_edges = {tl: {} for tl in tp}, {}
            for pm in cfg["priority"]:
                fp = paths(net, approach_edges[pm[0]], exit_edges[pm[1]])
                foe_edges.setdefault(approach_edges[pm[0]], set()).add(pm)
                for tl, (ts, tlen, tend) in tp.items():
                    for fl, (fs, flen, fend) in fp.items():
                        x = _crossing(ts, fs)
                        if x is None and tend == fend:
                            x = (tlen, flen)             # the two paths merge into one lane
                        if x is not None:
                            lanes[tl][(fl, pm)] = x
            # the edges that feed each oncoming approach: an oncoming vehicle is seen before it reaches the approach edge itself
            up = {}
            for fe in foe_edges:
                e_ = net.getEdge(fe)
                for inc in e_.getIncoming():
                    if not inc.getID().startswith(":"):
                        up[inc.getID()] = (fe, e_.getLength())
            self.geo[m] = {"edge": approach_edges[m[0]], "lanes": lanes, "foe_edges": foe_edges, "up_edges": up}
        self.move: dict[str, str] = {}
        self.driver: dict[str, tuple] = {}       # turner -> (critical gap, lag)
        self.eta: dict[str, dict] = {m: {} for m in turns}       # turn -> {foe id: (time at its conflict point, foe lane, movement)}
        self.active: dict[str, tuple] = {}       # released turner -> (time of release, turn movement, {foe key: planned arrival})
        self.lane_len: dict[str, float] = {}
        self.log: list[list] = []
        self.type_startup: dict[str, float] = {}  # driver type -> start-up delay
        self.own_accel: dict[str, float] = {}    # released turner -> its acceleration outside the manoeuvre
        self.passing: dict[str, tuple] = {}      # oncoming vehicle -> (time until which it ignores, the turners it ignores)
        self.watch: dict[str, tuple] = {}        # vehicle -> (row of the log, distance into the junction, "turn" or "foe")
        self.actual: dict[int, dict] = {}        # row of the log -> {"turn": time at the conflict point, "foe": time}

    def prepare(self, route_files: list, out_dir: Path) -> None:
        import re
        vt = Path(out_dir) / "vtypes.add.xml"       # the start-up delay of every driver type, when drivers differ in it
        if vt.exists():
            for m_ in re.finditer(r'<vType id="([^"]+)"[^>]*\bstartupDelay="([^"]+)"', vt.read_text(encoding="utf-8")):
                self.type_startup[m_.group(1)] = float(m_.group(2))
        wanted = set(self.turns) | {p for c in self.turns.values() for p in c["priority"]}
        for f in route_files:
            for _, el in ET.iterparse(f, events=("end",)):
                if el.tag == "vehicle":
                    r = el.find("route")
                    if r is not None:
                        mv = movement_of(r.get("edges", "").split(), self.appr_of, self.exit_of)
                        if mv in wanted:
                            self.move[el.get("id")] = mv
                    el.clear()

    def start(self, traci) -> None:
        pass

    def _len(self, traci, lane: str) -> float:
        if lane not in self.lane_len:
            self.lane_len[lane] = traci.lane.getLength(lane)
        return self.lane_len[lane]

    def travel(self, d: float, startup: float | None = None) -> float:
        """Seconds from the release of a standing turner to the point `d` m into the junction."""
        return self.step_len + (self.startup if startup is None else startup) + math.sqrt(2 * max(d, 0.1) / self.accel)

    def _foes(self, traci, m: str, t: float, state: str) -> dict:
        """Time at which each oncoming vehicle reaches its conflict point with the turn. A vehicle that has left its approach
        keeps the time it had when last seen there. Oncoming vehicles held by a red are not counted."""
        eta = self.eta[m]
        links = self.turns[m]["priority"]
        g = self.geo[m]
        d_foe = {}
        for per_foe in g["lanes"].values():
            for (fl, pm), (_, df) in per_foe.items():
                d_foe[(fl, pm)] = df
        seen = set()
        for edge, moves in g["foe_edges"].items():
            for vid in traci.edge.getLastStepVehicleIDs(edge):
                seen.add(vid)
                pm = self.move.get(vid)
                if pm not in moves or state[links[pm]] not in "Gg":
                    eta.pop(vid, None)
                    continue
                lane = traci.vehicle.getLaneID(vid)
                if (lane, pm) not in d_foe:
                    continue
                rem = self._len(traci, lane) - traci.vehicle.getLanePosition(vid) + d_foe[(lane, pm)]
                v = traci.vehicle.getSpeed(vid)
                if rem > 250:
                    continue
                if v < 1.0:              # standing in a queue: when it starts depends on the vehicles ahead of it, so no turner follows it
                    eta[vid] = (float("nan"), lane, pm, v, rem)
                    continue
                # a vehicle that is speeding up keeps doing so up to the speed it is allowed (a queue pulling away), any other keeps its speed
                speeding_up = traci.vehicle.getAcceleration(vid) > 0.2
                dt = travel_time(rem, v, self.foe_accel, max(v, traci.vehicle.getAllowedSpeed(vid))) if speeding_up else rem / v
                eta[vid] = (t + dt, lane, pm, v, rem)
        nearest = {}                 # oncoming movement -> its lane with the shortest way to the conflict point, for vehicles still upstream
        for (fl, pm), df in d_foe.items():
            if pm not in nearest or df < d_foe[(nearest[pm], pm)]:
                nearest[pm] = fl
        for up, (fe, length) in g["up_edges"].items():
            moves = g["foe_edges"][fe]
            for vid in traci.edge.getLastStepVehicleIDs(up):
                seen.add(vid)
                pm = self.move.get(vid)
                if pm not in moves or pm not in nearest or state[links[pm]] not in "Gg":
                    eta.pop(vid, None)
                    continue
                rem = self._len(traci, traci.vehicle.getLaneID(vid)) - traci.vehicle.getLanePosition(vid) + length + d_foe[(nearest[pm], pm)]
                v = traci.vehicle.getSpeed(vid)
                if rem > 300 or v < 1.0:
                    eta.pop(vid, None)
                    continue
                speeding_up = traci.vehicle.getAcceleration(vid) > 0.2
                dt = travel_time(rem, v, self.foe_accel, max(v, traci.vehicle.getAllowedSpeed(vid))) if speeding_up else rem / v
                eta[vid] = (t + dt, nearest[pm], pm, v, rem)
        # a vehicle no longer on its approach has entered the junction and keeps the time it had when last seen, until that time is past
        for vid in [k for k, x in eta.items() if k not in seen and not (x[0] >= t - 1.0)]:
            del eta[vid]
        return eta

    def step(self, traci, t: float) -> None:
        for vid, (t0, m, plan, fid, lg) in list(self.active.items()):
            try:
                road = traci.vehicle.getRoadID(vid)
            except Exception:
                self.active.pop(vid)
                continue
            if t - t0 > 12.0 or road in self.exit_of:
                traci.vehicle.setParameter(vid, IGNORE, "")
                traci.vehicle.setSpeed(vid, -1)
                if vid in self.own_accel:
                    traci.vehicle.setAccel(vid, self.own_accel.pop(vid))
                self.active.pop(vid)
                continue
            if fid is not None:
                self._time_crossing(traci, vid, m, plan[fid], fid, lg)
        for vid, (until, turners) in list(self.passing.items()):
            if t >= until:
                self.passing.pop(vid)
                try:
                    traci.vehicle.setParameter(vid, IGNORE, "")
                except Exception:       # it has left the network
                    pass
        for vid, (row, d, kind) in list(self.watch.items()):       # when did each of the two really reach the conflict point
            try:
                lane, pos = traci.vehicle.getLaneID(vid), traci.vehicle.getLanePosition(vid)
            except Exception:
                self.watch.pop(vid)
                continue
            if (lane.startswith(":") and pos >= d) or traci.vehicle.getRoadID(vid) in self.exit_of:
                self.actual.setdefault(row, {})[kind] = t
                self.watch.pop(vid)
        state = traci.trafficlight.getRedYellowGreenState(self.tls)
        if self.follow is not None:
            self._follow_through(traci, t, state)
        for m, cfg in self.turns.items():
            if state[cfg["link"]] != "g":
                continue
            g = self.geo[m]
            lead = None
            for vid in traci.edge.getLastStepVehicleIDs(g["edge"]):
                if self.move.get(vid) != m or vid in self.active:
                    continue
                lane = traci.vehicle.getLaneID(vid)
                if lane not in g["lanes"]:
                    continue
                gap = self._len(traci, lane) - traci.vehicle.getLanePosition(vid)
                if gap < 3.0 and traci.vehicle.getSpeed(vid) < 0.5 and (lead is None or gap < lead[2]):
                    lead = (vid, lane, gap)
            if lead is None:
                continue
            vid, lane, _ = lead
            if vid not in self.driver:
                c = float(np.clip(self.rng.normal(*self.critical), 3.0, 8.0))
                lg = float(np.clip(self.lag[0] * math.exp(self.rng.normal(0.0, self.lag[1])), 0.5, c - self.ahead))
                self.driver[vid] = (c, lg)
            c, lg = self.driver[vid]
            foes = self._foes(traci, m, t, state)
            plan = {}
            own = self.type_startup.get(traci.vehicle.getTypeID(vid).split("@")[0]) if self.type_startup else None
            for fid, (e, fl, pm, fv, frem) in foes.items():
                x = g["lanes"][lane].get((fl, pm))
                if x is not None:
                    plan[fid] = (e, t + self.travel(x[0], own), fv, frem, x[0], x[1])
            if accepts([(e, arr) for e, arr, *_ in plan.values()], c, lg):
                # The turner ignores the oncoming vehicles it has planned around, and only those: any other vehicle or a pedestrian is
                # yielded to as always. (Until Nov 15 evening its right of way checks were switched off altogether.)
                traci.vehicle.setParameter(vid, IGNORE, " ".join(plan))
                # into the gap the driver accelerates harder than in a queue pulling away, and only for this manoeuvre
                self.own_accel[vid] = traci.vehicle.getAccel(vid)
                traci.vehicle.setAccel(vid, self.accel)
                ahead = [(e, k) for k, (e, arr, *_) in plan.items() if e < arr]
                fe, fid = max(ahead)                     # the oncoming vehicle the turner crosses behind
                self.active[vid] = (t, m, plan, fid, lg)
                _, arr, fv, frem, d_turn, d_foe = plan[fid]
                self.log.append([t, m, vid, round(c, 2), round(lg, 2), len(plan), fid, round(fe - t, 2), round(arr - t, 2), round(fv, 1), round(frem, 1)])
                # SUMO's oncoming vehicle brakes for a turner it sees inside the junction, even one that will cross behind it (first run
                # of the hook, Nov 15: the vehicle to be followed arrived 5.8 s late and the turner crossed in front of it). The vehicles
                # that reach the conflict point before the turner are told to ignore THIS TURNER. Telling them not to yield to any
                # vehicle in the junction made two of them run into a slower vehicle in their exit lane (what-if runs, Nov 15).
                for k, (e, a_, *_r) in plan.items():
                    if e < a_:
                        until, turners = self.passing.get(k, (0.0, set()))
                        turners = turners | {vid}
                        try:
                            traci.vehicle.setParameter(k, IGNORE, " ".join(sorted(turners)))
                            self.passing[k] = (max(until, e + 2.0), turners)
                        except Exception:
                            pass
                self.watch[vid] = (len(self.log) - 1, d_turn, "turn")
                self.watch[fid] = (len(self.log) - 1, d_foe, "foe")

    def _follow_through(self, traci, t: float, state: str) -> None:
        """The rolling turner nearest each stop line, on a permitted green: does it keep going? See `follows`."""
        for m, cfg in self.turns.items():
            if state[cfg["link"]] != "g":
                continue
            g = self.geo[m]
            lead = None
            for vid in traci.edge.getLastStepVehicleIDs(g["edge"]):
                if self.move.get(vid) != m or vid in self.active:
                    continue
                lane = traci.vehicle.getLaneID(vid)
                if lane not in g["lanes"]:
                    continue
                gap = self._len(traci, lane) - traci.vehicle.getLanePosition(vid)
                if gap <= self.follow_reach and (lead is None or gap < lead[2]):
                    lead = (vid, lane, gap, traci.vehicle.getSpeed(vid))
            if lead is None or lead[3] < self.follow_speed:
                continue                                   # nobody near the line, or the first one has stopped: the standing rule applies
            vid, lane, gap, v = lead
            if vid not in self.driver:
                c = float(np.clip(self.rng.normal(*self.critical), 3.0, 8.0))
                lg = float(np.clip(self.lag[0] * math.exp(self.rng.normal(0.0, self.lag[1])), 0.5, c - self.ahead))
                self.driver[vid] = (c, lg)
            c, lg = self.driver[vid]
            vmax = max(v, traci.vehicle.getAllowedSpeed(vid))
            acc = traci.vehicle.getAccel(vid)
            plan = {}
            for fid, (e, fl, pm, fv, frem) in self._foes(traci, m, t, state).items():
                x = g["lanes"][lane].get((fl, pm))
                if x is None:
                    continue
                if e != e:                                 # standing at a green: from rest, after its start-up delay
                    e = t + self.startup + math.sqrt(2 * max(frem, 0.1) / self.foe_accel)
                plan[fid] = (e, t + travel_time(gap + x[0], v, acc, vmax), fv, frem, x[0], x[1])
            if not plan or not follows([(e, arr) for e, arr, *_ in plan.values()], self.follow, lg):
                continue
            traci.vehicle.setParameter(vid, IGNORE, " ".join(plan))
            self.active[vid] = (t, m, plan, None, lg)
            first = min(plan.items(), key=lambda kv: kv[1][0])
            self.log.append([t, m, vid, round(c, 2), round(lg, 2), len(plan), "ahead of " + first[0], round(first[1][0] - t, 2), round(first[1][1] - t, 2),
                             round(first[1][2], 1), round(first[1][3], 1)])
            for k, (e, a_, *_r) in plan.items():           # oncoming vehicles that get there first do not brake for this turner
                if e < a_:
                    until, turners = self.passing.get(k, (0.0, set()))
                    turners = turners | {vid}
                    try:
                        traci.vehicle.setParameter(k, IGNORE, " ".join(sorted(turners)))
                        self.passing[k] = (max(until, e + 2.0), turners)
                    except Exception:
                        pass

    def _time_crossing(self, traci, vid: str, m: str, planned: tuple, fid: str, lg: float) -> None:
        """A turner that is rolling keeps watching the vehicle it crosses behind. If that vehicle comes later than expected the
        turner eases off so that it still crosses `lg` behind it. It cannot make up for a vehicle that comes earlier."""
        d_turn, d_foe = planned[4], planned[5]
        try:
            flane, fpos, fv, froad = traci.vehicle.getLaneID(fid), traci.vehicle.getLanePosition(fid), traci.vehicle.getSpeed(fid), traci.vehicle.getRoadID(fid)
        except Exception:
            froad, flane, fpos, fv = None, "", 0.0, 0.0
        if froad is None or froad in self.exit_of:
            frem = -1.0
        elif flane.startswith(":"):
            frem = d_foe - fpos
        else:
            frem = self._len(traci, flane) - fpos + d_foe + (self.geo[m]["up_edges"][froad][1] if froad in self.geo[m]["up_edges"] else 0.0)
        lane, pos, v = traci.vehicle.getLaneID(vid), traci.vehicle.getLanePosition(vid), traci.vehicle.getSpeed(vid)
        rem = d_turn - pos if lane.startswith(":") else self._len(traci, lane) - pos + d_turn
        if frem <= 0 or rem <= 0:
            traci.vehicle.setSpeed(vid, -1)
            self.active[vid] = self.active[vid][:3] + (None, lg)
            return
        f_in = frem / max(fv, 1.0)
        if travel_time(rem, v, self.accel, 12.0) < f_in + lg - 0.25:
            traci.vehicle.setSpeed(vid, max(0.5, rem / (f_in + lg)))
        else:
            traci.vehicle.setSpeed(vid, -1)

    def finish(self, out_dir: Path) -> None:
        with open(Path(out_dir) / "gap_entry_log.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["t", "movement", "veh_id", "critical_gap", "lag", "oncoming_seen", "followed", "followed_in_s", "turner_in_s", "followed_speed",
                        "followed_distance", "turner_at", "followed_at"])
            for i, r in enumerate(self.log):
                a = self.actual.get(i, {})
                w.writerow(r + [a.get("turn", ""), a.get("foe", "")])
