"""Measurement points: stop bar lane area detectors per approach lane + edge data for approach and exit edges.

Writes net/detectors.add.xml. Detector ids use the BlueCity codes so simulation output can be joined to
the count table without a lookup: e2 detectors are named `<direction>_<zone>_<approach>` (e.g. `EB_LT_W`,
lane zone label + approach letter) and the movements a lane serves are listed in the element's params.
The detector covers the last `length_m` metres of the lane, matching the BlueCity lane zone length
(about 18 m ending at the stop bar), so simulated and observed measurement points coincide.

Usage: python -m twin.network.detectors --net net/lottsford.net.xml --audit reports/net_audit_final.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from xml.sax.saxutils import quoteattr

from twin import config as C

DIRECTION_OF = {"W": "EB", "E": "WB", "S": "NB", "N": "SB"}


def lane_zone_labels_for_approach(site: dict, letter: str) -> list[str]:
    d = DIRECTION_OF[letter]
    return [ln["lane"] for ln in site["approaches"][d]["lanes"]]


def lane_zone_length(site: dict, letter: str) -> float:
    d = DIRECTION_OF[letter]
    ls = [ln["zone_length_m"] for ln in site["approaches"][d]["lanes"]]
    return round(sum(ls) / len(ls), 1)


def movements_for_lane(connections: list[dict], edge: str, lane_index: int) -> list[str]:
    return sorted({c["movement"] for c in connections if c["from_edge"] == edge and c["from_lane"] == lane_index})


def build(site: dict, audit: dict, out: Path, freq: int = 3600, edge_freq: int = 3600) -> Path:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<additional>"]
    lines.append("  <!-- Stop bar lane area detectors, one per approach vehicle lane; ids carry the BlueCity lane zone label and approach letter. -->")
    conns = audit["connections"]
    all_edges = []
    for letter in ("N", "E", "S", "W"):
        recs = audit["incoming"].get(letter, [])
        if not recs:
            continue
        rec = recs[0]
        all_edges.append(rec["edge"])
        labels = lane_zone_labels_for_approach(site, letter)  # median (left) to curb (right)
        length = lane_zone_length(site, letter)
        veh_lanes = [ln for ln in rec["lanes"] if ln["allows_passenger"]]
        # SUMO lane index 0 is the rightmost (curb) lane; BlueCity labels run median to curb.
        veh_lanes_sorted = sorted(veh_lanes, key=lambda l: l["index"], reverse=True)  # median first
        for label, ln in zip(labels, veh_lanes_sorted):
            det_id = f"{DIRECTION_OF[letter]}_{label}_{letter}"
            movs = movements_for_lane(conns, rec["edge"], ln["index"])
            # pos only: the detector then runs to the lane end (an explicit endPos rounded past the lane length is an error)
            pos = max(0.0, ln["length_m"] - length - 0.1)
            lines.append(
                f'  <laneAreaDetector id="{det_id}" lane="{ln["id"]}" pos="{pos:.1f}" '
                f'period="{freq}" file="detectors_e2.out.xml" friendlyPos="true">'
            )
            lines.append(f"    <param key=\"approach\" value=\"{letter}\"/>")
            lines.append(f"    <param key=\"zone\" value=\"{DIRECTION_OF[letter]}-{label}\"/>")
            lines.append(f"    <param key=\"movements\" value={quoteattr(' '.join(movs))}/>")
            lines.append("  </laneAreaDetector>")
        if len(labels) != len(veh_lanes_sorted):
            lines.append(f"  <!-- WARNING approach {letter}: {len(labels)} zones but {len(veh_lanes_sorted)} vehicle lanes -->")
    for letter in ("N", "E", "S", "W"):
        for rec in audit["outgoing"].get(letter, []):
            all_edges.append(rec["edge"])
    lines.append("  <!-- Edge based traffic measures on every approach and exit edge (hourly). -->")
    lines.append(
        f'  <edgeData id="approach_exit_edges" file="edgedata.out.xml" period="{edge_freq}" edges={quoteattr(" ".join(all_edges))} excludeEmpty="false"/>'
    )
    lines.append("</additional>")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=str(C.SITE_JSON))
    ap.add_argument("--audit", default=str(C.NET_AUDIT_JSON))
    ap.add_argument("--out", default=str(C.DETECTORS_ADD))
    args = ap.parse_args(argv)
    site = json.load(open(args.site))
    audit = json.load(open(args.audit))
    out = build(site, audit, Path(args.out))
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
