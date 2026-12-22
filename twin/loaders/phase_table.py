"""Loader for phase_details.json: the six controller phases and the movements they serve.

Schema: data = list of 6 objects
    phase_id          BlueCity id (1367, 1375, 1374, 1369, 1368, 1373)
    sensor            site id
    approach          'N' | 'E' | 'S' | 'W'  (positional quadrant, not compass)
    active            bool
    phase_label       NEMA phase number as string ('1','2','3','4','7','8')
    regions           detection zone ids covered
    allowed_movements list of {turningMovement, trafficLightStatus}
    phase_type        0

Reading rule (pipeline FIELD_REFERENCE.md section 5): a movement listed only with 'green' is protected;
one that also appears with 'red' is permissive (right turn on red or shared green).
Lottsford:  1 (W approach)  WN, WE green; WS green+red   -> EB left and through, right on red
            2 (E approach)  ES, EW green; EN green+red   -> WB left and through, right on red
            3 (S approach)  SW green                     -> NB protected left (206,789 of 237,520 RLR flags)
            4 (N approach)  NS green; NW green+red       -> SB through, right on red
            7 (N approach)  NE green                     -> SB protected left
            8 (S approach)  SN green; SE green+red       -> NB through, right on red
The lefts on the E/W street (WN, ES) sit inside the through phases 1 and 2, so the phase table alone
cannot say whether they are protected or permissive. That is decided from the per cycle intervals
and the signal heads whether these are permissive lefts on a green ball.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from twin import config as C
from twin.loaders.common import read_wrapped_json


@dataclass
class Phase:
    phase_id: int
    label: str
    approach: str
    active: bool
    regions: list[int]
    movements: dict[str, set[str]] = field(default_factory=dict)  # movement -> {'green','red'}

    def protected(self) -> list[str]:
        return sorted(m for m, s in self.movements.items() if s == {"green"})

    def permissive(self) -> list[str]:
        return sorted(m for m, s in self.movements.items() if "red" in s)


@dataclass
class PhaseTable:
    phases: list[Phase]

    def by_label(self, label: str) -> Phase:
        return next(p for p in self.phases if p.label == str(label))

    def by_id(self, phase_id: int) -> Phase:
        return next(p for p in self.phases if p.phase_id == phase_id)

    def phase_serving(self, movement: str) -> Phase | None:
        for p in self.phases:
            if movement in p.movements:
                return p
        return None

    def movement_phase_map(self) -> dict[str, dict]:
        """movement -> {phase_id, phase_label, approach, status: protected | permissive | unserved}."""
        out = {}
        for m in C.ALL_MOVEMENTS:
            p = self.phase_serving(m)
            if p is None:
                out[m] = {"phase_id": None, "phase_label": None, "approach": m[0], "status": "unserved"}
            else:
                st = "permissive" if m in p.permissive() else "protected"
                out[m] = {"phase_id": p.phase_id, "phase_label": p.label, "approach": p.approach, "status": st}
        return out


def load_phase_table(path: Path | None = None) -> PhaseTable:
    data = read_wrapped_json(path or C.PHASE_DETAILS_JSON)
    phases = []
    for rec in data:
        p = Phase(
            phase_id=int(rec["phase_id"]),
            label=str(rec["phase_label"]),
            approach=rec["approach"],
            active=bool(rec["active"]),
            regions=list(rec.get("regions", [])),
        )
        for am in rec["allowed_movements"]:
            p.movements.setdefault(am["turningMovement"], set()).add(am["trafficLightStatus"])
        phases.append(p)
    phases.sort(key=lambda p: int(p.label))
    return PhaseTable(phases)
