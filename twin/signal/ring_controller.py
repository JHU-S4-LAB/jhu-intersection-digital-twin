"""A ring and barrier signal controller stepped from TraCI, independent of the site.

Why it exists. SUMO's NEMA controller (1.27.1) keeps one phase timing in every ring at all times. A field controller lets
a ring rest in red while the other ring serves a phase alone. At Lottsford about 9% of the field's cycles are of that kind
(`reports/scorecards/feed_missed_greens.md`, table 3: cycles that serve 4 without 7 or 8, 3 alone, 8 alone and so on), and
the SUMO controller produces none of them, which leaves the side phases served 5 to 9 points too often. This controller
also carries the settings a timing sheet has and SUMO's NEMA lacks: a detector delay, detectors that extend without
calling, locking calls, and simultaneous gap-out.

What it is. Phases are grouped between barriers. Inside a group every ring has its own sequence of phases, and any phase
of one ring may time with any phase of another ring of the same group. A phase is served when it has a call. A green ends
after its minimum when its passage timer runs out (gap-out) or at its maximum (max-out). A ring whose remaining phases
have no call rests in red, and it can still start a later phase of its sequence if a call arrives before the barrier.
The barrier is crossed when every ring is resting or ready to end, and all greens then end together.

Inputs (all site data, nothing of Lottsford in this file):
    tls         id of the signal
    groups      [[ring, ring, ...], ...], each ring a list of phase labels in the order they are served.
                Lottsford: [[["1", "2"]], [["3", "4"], ["7", "8"]]]
    phases      {label: Phase}
    state_of    function({label: "green" | "yellow"}) -> state string of the signal (`twin.signal.programs.state_string`)
    together    groups of phases that end together at the barrier only when all of them are gapped out in the same step
                (simultaneous gap-out). A phase of such a group keeps reading its detectors while it waits for its partner.
    ped_calls   {phase: [times in seconds]} at which a pedestrian calls the phase. The call waits until the phase next starts a
                green, calls it like a vehicle would, and that green then lasts at least the phase's `ped_time`. A call that
                arrives while its phase is green waits for the next one.
    ped_recall  phases whose pedestrian interval is served in every cycle, as a controller does when its pedestrian detection is
                set to recall. Such a phase is called in every cycle and each of its greens lasts at least its `ped_time`.
    simultaneous_gap  True: a phase that waits in green for its partner keeps reading its detectors, and the barrier is crossed only
                when all of them are gapped out in the same step. False: a phase that has gapped out stays gapped out, as a
                controller does with simultaneous gap-out switched off. It waits in green and a later vehicle on it no longer
                extends the pair.
    rest_in_red True: a ring whose last served phase is done ends it and rests in red while another ring still times.
                False: it holds that green until the barrier, as SUMO's NEMA controller does.

Detector readings come from laneAreaDetector subscriptions, the signal is set with `trafficlight.setRedYellowGreenState`.
The state takes effect in the next simulation step.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

VEHICLE_NUMBER = 0x10       # traci.constants.LAST_STEP_VEHICLE_NUMBER


@dataclass
class Detector:
    id: str
    call: bool = True        # places a call while the phase is not green
    extend: bool = True      # resets the passage timer while the phase is green
    delay: float = 0.0       # seconds of unbroken presence before it calls. The timer runs only while the phase is not green


@dataclass
class Phase:
    label: str
    min_green: float
    max_green: float
    passage: float
    yellow: float
    red: float
    detectors: list = field(default_factory=list)
    recall: bool = False     # called in every cycle (minimum recall)
    max_recall: bool = False  # called in every cycle and held to its maximum green, whatever its detectors say
    lock: bool = False       # a call placed during yellow or red stays until the phase is served
    ped_time: float = 0.0    # pedestrian interval (walk plus clearance), s: a green that starts with a pedestrian call lasts at least this long


class _Ring:
    def __init__(self, seq: list[str]):
        self.seq = seq
        self.pos = -1            # index in seq of the phase served last, -1 before any
        self.phase = None
        self.stage = "rest"      # rest, green, yellow, red, done
        self.since = 0.0
        self.last_act = 0.0
        self.cross = False       # this yellow and red lead across the barrier
        self.ped_until = 0.0     # a pedestrian interval holds this green until then
        self.gapped = False      # this green has been ready to end once (used when simultaneous gap-out is off)


class RingController:
    def __init__(self, tls: str, groups: list, phases: dict, state_of, together: list | None = None, rest_in_red: bool = True,
                 ped_calls: dict | None = None, ped_recall: list | None = None, simultaneous_gap: bool = True):
        self.tls, self.groups, self.phases, self.state_of = tls, groups, phases, state_of
        self.ped_calls = {lab: sorted(ts) for lab, ts in (ped_calls or {}).items()}      # {phase: times at which a pedestrian calls it}
        self.ped_waiting: set[str] = set()
        self.ped_recall = set(ped_recall or ())      # phases whose pedestrian interval is served in every cycle (pedestrian recall)
        self.together = [set(g) for g in (together or [])]
        self.rest_in_red = rest_in_red
        self.simultaneous_gap = simultaneous_gap
        self.g = 0
        self.rings = [_Ring(seq) for seq in groups[0]]
        self.crossing = False
        self.state = None
        self.since: dict[str, float] = {}       # detector -> time since which it has been occupied without a break
        self.locked: set[str] = set()
        self.log: list[tuple] = []              # (start of green, phase, green seconds, why it ended)

    # ------------------------------------------------------------------ hook interface (twin.demand.evaluate._steered_run)
    def prepare(self, route_files: list, out_dir: Path) -> None:
        pass

    def start(self, traci) -> None:
        for p in self.phases.values():
            for d in p.detectors:
                traci.lanearea.subscribe(d.id, [VEHICLE_NUMBER])

    def finish(self, out_dir: Path) -> None:
        import csv
        with open(Path(out_dir) / "ring_controller_greens.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["start", "phase", "green", "ended_by"])
            w.writerows(self.log)

    def step(self, traci, t: float) -> None:
        res = traci.lanearea.getAllSubscriptionResults()
        occupied = {d.id: res.get(d.id, {}).get(VEHICLE_NUMBER, 0) > 0 for p in self.phases.values() for d in p.detectors}
        state = self.advance(t, occupied)
        if state != self.state:
            traci.trafficlight.setRedYellowGreenState(self.tls, state)
            self.state = state

    # ------------------------------------------------------------------ the controller, free of TraCI (tests drive this)
    def green_phases(self) -> set:
        return {r.phase for r in self.rings if r.stage == "green"}

    def calls(self, t: float, occupied: dict) -> set:
        green = self.green_phases()
        out = set()
        for d_id, on in occupied.items():
            if not on:
                self.since.pop(d_id, None)
            else:
                self.since.setdefault(d_id, t)
        for lab, ts in self.ped_calls.items():       # a pedestrian call waits until its phase starts a green
            while ts and ts[0] <= t:
                ts.pop(0)
                self.ped_waiting.add(lab)
        for lab, p in self.phases.items():
            if lab in green:
                self.locked.discard(lab)
                for d in p.detectors:               # the delay timer does not run during the green
                    if d.delay > 0:
                        self.since.pop(d.id, None)
                continue
            live = any(d.call and occupied.get(d.id) and t - self.since.get(d.id, t) >= d.delay for d in p.detectors)
            if live and p.lock:
                self.locked.add(lab)
            if live or p.recall or p.max_recall or lab in self.locked or lab in self.ped_waiting or lab in self.ped_recall:
                out.add(lab)
        return out

    def _next(self, r: _Ring, calls: set):
        for i in range(r.pos + 1, len(r.seq)):
            if r.seq[i] in calls:
                return i
        return None

    def _start(self, r: _Ring, i: int, t: float) -> None:
        r.pos, r.phase, r.stage, r.since, r.last_act, r.cross = i, r.seq[i], "green", t, t, False
        r.ped_until, r.gapped = 0.0, False
        if r.phase in self.ped_waiting or r.phase in self.ped_recall:      # the green starts with the walk: it lasts the pedestrian interval at least
            self.ped_waiting.discard(r.phase)
            r.ped_until = t + self.phases[r.phase].ped_time

    def _end(self, r: _Ring, t: float, why: str, cross: bool) -> None:
        self.log.append((round(r.since, 2), r.phase, round(t - r.since, 2), why))
        r.stage, r.since, r.cross = "yellow", t, cross

    def advance(self, t: float, occupied: dict) -> str:
        calls = self.calls(t, occupied)
        # 1. clearance timers
        for r in self.rings:
            p = self.phases.get(r.phase)
            if r.stage == "yellow" and t - r.since >= p.yellow:
                r.stage, r.since = "red", t
            if r.stage == "red" and t - r.since >= p.red:
                r.stage, r.phase = ("done" if r.cross else "rest"), None
        # 2. across the barrier: the next group that has a call
        if self.crossing and all(r.stage == "done" for r in self.rings):
            for k in range(1, len(self.groups) + 1):
                g = (self.g + k) % len(self.groups)
                if any(lab in calls for seq in self.groups[g] for lab in seq):
                    self.g, self.rings, self.crossing = g, [_Ring(seq) for seq in self.groups[g]], False
                    break
        # 3. a resting ring starts its next called phase
        if not self.crossing:
            for r in self.rings:
                if r.stage == "rest":
                    i = self._next(r, calls)
                    if i is not None:
                        self._start(r, i, t)
        # 4. greens: passage timer, readiness, change inside the ring
        ready = {}
        for r in self.rings:
            if r.stage != "green":
                continue
            p = self.phases[r.phase]
            if any(d.extend and occupied.get(d.id) for d in p.detectors):
                r.last_act = t
            el = t - r.since
            why = "max" if el >= p.max_green else ("gap" if not p.max_recall and t - r.last_act >= p.passage else None)
            if r.ped_until and why:
                why = "ped" if t >= r.ped_until else None
            if r.gapped and not why:
                why = "gap"                                               # gapped out before and waiting for its partner
            ready[id(r)] = why if el >= p.min_green else None
            if ready[id(r)] and not self.simultaneous_gap:
                r.gapped = True
        if not self.crossing:
            busy = [r for r in self.rings if r.stage in ("green", "yellow", "red")]
            for r in self.rings:
                why = ready.get(id(r))
                if r.stage != "green" or why is None:
                    continue
                if self._next(r, calls) is not None:                      # another phase of this ring is waiting
                    self._end(r, t, why, cross=False)
                elif self.rest_in_red and len(busy) > 1 and not self._held(r):
                    self._end(r, t, why, cross=False)                     # nothing left for this ring: rest in red
            # 5. the barrier
            greens = [r for r in self.rings if r.stage == "green"]
            others = calls - {r.phase for r in greens}
            if greens and others and all(r.stage in ("green", "rest") for r in self.rings) \
                    and all(ready.get(id(r)) and self._next(r, calls) is None for r in greens):
                self.crossing = True
                for r in self.rings:
                    if r.stage == "green":
                        self._end(r, t, ready[id(r)], cross=True)
                    else:
                        r.stage = "done"
            elif not greens and all(r.stage == "rest" for r in self.rings) and calls:
                self.crossing = True                                      # nothing called here any more: leave the group
                for r in self.rings:
                    r.stage = "done"
        return self.state_of({r.phase: r.stage for r in self.rings if r.stage in ("green", "yellow")})

    def _held(self, r: _Ring) -> bool:
        """A phase that ends together with a partner waits in green while a partner is green or may still be served."""
        for grp in self.together:
            if r.phase in grp:
                for o in self.rings:
                    if o is r:
                        continue
                    if o.stage == "green" and o.phase in grp:
                        return True
                    if o.stage in ("green", "yellow", "red") and any(lab in grp for lab in o.seq[o.pos + 1:]):
                        return True
        return False
