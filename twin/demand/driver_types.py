"""Driver traits per movement, written as SUMO vehicle type distributions.

A trait is a list of alternatives, each an attribute set with a share: [({attributes}, share), ...]. A movement can carry
several independent traits (for example how a left turner treats a vehicle already in the junction, and what the driver
does at a yellow). For every (base vehicle type, movement) that occurs in the demand this module writes one copy of the
base type per combination of alternatives and one `vTypeDistribution` over the copies, with the product of the shares
as probabilities, and points the movement's vehicles at the distribution. SUMO then draws one copy per vehicle.

Site independent: the movement of a vehicle is read from its route as approach leg plus exit leg.
"""
from __future__ import annotations

import itertools
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable

Trait = list[tuple[dict, float]]


def movement_of(edges: list[str], appr: dict[str, str], exits: dict[str, str]) -> str | None:
    o = next((i for i, e in enumerate(edges) if e in appr), None)
    if o is None or o + 1 >= len(edges) or edges[o + 1] not in exits:
        return None
    return appr[edges[o]] + exits[edges[o + 1]]


def _with(attr_string: str, attrs: dict) -> str:
    """The base type's attribute string with `attrs` set (an attribute already present is replaced)."""
    out = attr_string
    for k, v in attrs.items():
        out = re.sub(rf'\s*\b{k}="[^"]*"', "", out)
        out = f'{out.strip()} {k}="{v}"'
    return out.strip()


def apply(vtypes_file: Path, route_files: list, approach_edges: dict, exit_edges: dict,
          traits_for: Callable[[str, str], list[Trait]]) -> dict[str, str]:
    """Rewrite the type file and the route files. `traits_for(base type id, movement)` returns the traits of that
    movement's drivers (an empty list leaves the vehicles on their base type). Returns {new id: base type id} for
    every copy and distribution written, so the caller can register the vehicle class of the new ids."""
    vt = Path(vtypes_file)
    txt = vt.read_text(encoding="utf-8")
    base = {m.group(1): m.group(2) for m in re.finditer(r'<vType id="([^"]+)" ([^/]*)/>', txt)}
    appr = {v: k for k, v in approach_edges.items()}
    exits = {v: k for k, v in exit_edges.items()}
    made: dict[tuple[str, str], str | None] = {}
    new_ids: dict[str, str] = {}
    lines: list[str] = []

    def dist_for(t: str, move: str) -> str | None:
        key = (t, move)
        if key in made:
            return made[key]
        traits = [tr for tr in traits_for(t, move) if tr]
        if t not in base or not traits:
            made[key] = None
            return None
        ids, probs = [], []
        for k, combo in enumerate(itertools.product(*traits)):
            p = 1.0
            attrs: dict = {}
            for a, share in combo:
                p *= float(share)
                attrs.update(a)
            if p <= 0:
                continue
            cid = f"{t}__{move}__c{k}"
            lines.append(f'  <vType id="{cid}" {_with(base[t], attrs)}/>')
            ids.append(cid)
            probs.append(p)
            new_ids[cid] = t
        did = f"{t}__{move}"
        tot = sum(probs)
        lines.append(f'  <vTypeDistribution id="{did}" vTypes="{" ".join(ids)}" probabilities="{" ".join(f"{q / tot:.6f}" for q in probs)}"/>')
        new_ids[did] = t
        made[key] = did
        return did

    for f in route_files:
        tree = ET.parse(f)
        changed = False
        for v in tree.getroot().iter("vehicle"):
            r = v.find("route")
            if r is None:
                continue
            move = movement_of(r.get("edges", "").split(), appr, exits)
            if move is None:
                continue
            did = dist_for(v.get("type"), move)
            if did:
                v.set("type", did)
                changed = True
        if changed:
            tree.write(f, encoding="utf-8", xml_declaration=True)
    if lines:
        vt.write_text(txt.replace("</additional>", "\n".join(lines) + "\n</additional>"), encoding="utf-8")
    return new_ids
