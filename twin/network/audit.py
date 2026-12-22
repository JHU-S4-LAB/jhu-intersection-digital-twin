"""Network audit with sumolib: approaches, lanes, connections, movement coverage, junction join, crossings.

Usage:  python -m twin.network.audit NET.net.xml OUT.md [--site data/site.json]

The main junction is found as the traffic light controlled junction nearest the intersection centre in
site.json. Approach edges are the incoming edges of that junction; each is mapped to a BlueCity approach
letter (N/E/S/W) by the bearing of its last segment against the lane zone bearings in site.json.
Movement coverage: for each of the 16 codes (12 turns + 4 U turns) the audit says whether at least one
connection exists from an approach edge of the origin letter to an outgoing edge of the exit letter.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

from twin import config as C


def _import_sumolib():
    sumo_home = os.environ.get("SUMO_HOME")
    if sumo_home and os.path.join(sumo_home, "tools") not in sys.path:
        sys.path.append(os.path.join(sumo_home, "tools"))
    import sumolib  # noqa: WPS433

    return sumolib


def bearing_deg(p0, p1) -> float:
    """Bearing of p0 -> p1 in degrees clockwise from north, for x east / y north coordinates."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    return (math.degrees(math.atan2(dx, dy)) + 360) % 360


def ang_diff(a: float, b: float) -> float:
    d = abs(a - b) % 360
    return min(d, 360 - d)


def approach_letter_for_edge(edge, approach_bearings: dict[str, float], incoming: bool) -> str:
    """Match an edge to N/E/S/W by its travel bearing near the junction.

    incoming=True: compare the bearing of the last segment with the approach travel bearings.
    incoming=False: an exit edge toward leg X travels opposite to X's approach bearing.
    """
    shape = edge.getShape()
    if incoming:
        b = bearing_deg(shape[-2], shape[-1])
    else:
        b = (bearing_deg(shape[0], shape[1]) + 180) % 360
    best = min(approach_bearings, key=lambda k: ang_diff(b, approach_bearings[k]))
    return best


def find_main_junction(net, centre_xy, sumolib):
    tls_nodes = [n for n in net.getNodes() if n.getType() in ("traffic_light", "traffic_light_right_on_red")]
    if not tls_nodes:
        tls_nodes = list(net.getNodes())
    return min(tls_nodes, key=lambda n: math.dist(n.getCoord(), centre_xy))


def audit(net_path: Path, site_path: Path) -> dict:
    sumolib = _import_sumolib()
    net = sumolib.net.readNet(str(net_path), withInternal=True, withPedestrianConnections=True)
    site = json.load(open(site_path))
    lon, lat = site["intersection_centre"]["lon"], site["intersection_centre"]["lat"]
    centre_xy = net.convertLonLat2XY(lon, lat)
    approach_bearings = {a["approach"]: a["travel_bearing_deg"] for a in site["approaches"].values()}

    main = find_main_junction(net, centre_xy, sumolib)
    # Are there other TLS junctions within 60 m (the median split left unjoined)?
    nearby_tls = [
        n.getID()
        for n in net.getNodes()
        if n.getID() != main.getID()
        and n.getType().startswith("traffic_light")
        and math.dist(n.getCoord(), centre_xy) < 60
    ]
    nearby_nodes = [
        (n.getID(), n.getType(), round(math.dist(n.getCoord(), centre_xy), 1))
        for n in net.getNodes()
        if n.getID() != main.getID() and math.dist(n.getCoord(), centre_xy) < 45
    ]

    stop_bars = {a["approach"]: net.convertLonLat2XY(a["stop_bar_centre"]["lon"], a["stop_bar_centre"]["lat"])
                 for a in site["approaches"].values()}
    incoming = {}
    for e in main.getIncoming():
        if e.getID().startswith(":"):
            continue
        letter = approach_letter_for_edge(e, approach_bearings, incoming=True)
        lanes = []
        for ln in e.getLanes():
            lanes.append(
                {
                    "id": ln.getID(),
                    "index": ln.getIndex(),
                    "length_m": round(ln.getLength(), 1),
                    "speed_mps": ln.getSpeed(),
                    "width_m": ln.getWidth(),
                    "allows_passenger": ln.allows("passenger"),
                    "allows_pedestrian": ln.allows("pedestrian"),
                }
            )
        veh_lanes = [l for l in lanes if l["allows_passenger"]]
        incoming.setdefault(letter, []).append(
            {
                "edge": e.getID(),
                "name": e.getName(),
                "type": e.getType(),
                "length_m": round(e.getLength(), 1),
                "lanes": lanes,
                "vehicle_lane_count": len(veh_lanes),
                "bearing_deg": round(bearing_deg(e.getShape()[-2], e.getShape()[-1]), 1),
                "lane_end_to_zone_stop_bar_m": round(math.dist(e.getShape()[-1], stop_bars[letter]), 1),
                "is_vehicle_edge": bool(veh_lanes),
            }
        )
    outgoing = {}
    for e in main.getOutgoing():
        if e.getID().startswith(":"):
            continue
        letter = approach_letter_for_edge(e, approach_bearings, incoming=False)
        outgoing.setdefault(letter, []).append(
            {
                "edge": e.getID(),
                "name": e.getName(),
                "vehicle_lane_count": sum(1 for ln in e.getLanes() if ln.allows("passenger")),
                "length_m": round(e.getLength(), 1),
            }
        )

    edge_letter_in = {rec["edge"]: k for k, v in incoming.items() for rec in v}
    edge_letter_out = {rec["edge"]: k for k, v in outgoing.items() for rec in v}
    connections = []
    for conn in main.getConnections():
        fe, te = conn.getFrom(), conn.getTo()
        if fe.getID().startswith(":") or te.getID().startswith(":"):
            continue
        if not conn.getFromLane().allows("passenger"):
            continue
        origin = edge_letter_in.get(fe.getID(), "?")
        exit_ = edge_letter_out.get(te.getID(), "?")
        connections.append(
            {
                "from_edge": fe.getID(),
                "from_lane": conn.getFromLane().getIndex(),
                "to_edge": te.getID(),
                "to_lane": conn.getToLane().getIndex(),
                "direction": conn.getDirection(),
                "tls": conn.getTLSID(),
                "link_index": conn.getTLLinkIndex(),
                "movement": origin + exit_,
            }
        )
    movement_cov = {}
    for m in C.ALL_MOVEMENTS:
        conns = [c for c in connections if c["movement"] == m]
        movement_cov[m] = {
            "connected": bool(conns),
            "n_connections": len(conns),
            "from_lanes": sorted({(c["from_edge"], c["from_lane"]) for c in conns}),
            "turn": C.turn_type(m),
        }

    crossings = []
    for e in net.getEdges(withInternal=True):
        if e.getFunction() == "crossing" and e.getFromNode().getID() == main.getID():
            crossings.append({"id": e.getID(), "length_m": round(e.getLength(), 1), "lanes": len(e.getLanes())})
    # sumolib exposes crossings via the node's crossings when parsed; fall back to id pattern
    if not crossings:
        for e in net.getEdges(withInternal=True):
            if e.getID().startswith(":" + main.getID() + "_c"):
                crossings.append({"id": e.getID(), "length_m": round(e.getLength(), 1), "lanes": len(e.getLanes())})

    tls_ids = sorted({c["tls"] for c in connections if c["tls"]})
    return {
        "net": str(net_path),
        "main_junction": {
            "id": main.getID(),
            "type": main.getType(),
            "xy": [round(v, 1) for v in main.getCoord()],
            "distance_to_zone_centre_m": round(math.dist(main.getCoord(), centre_xy), 1),
            "n_incoming": len(incoming),
        },
        "joined": len(nearby_tls) == 0
        and all(sum(1 for r in v if r["is_vehicle_edge"]) == 1 for v in incoming.values()),
        "other_tls_within_60m": nearby_tls,
        "other_nodes_within_45m": nearby_nodes,
        "tls_ids": tls_ids,
        "incoming": incoming,
        "outgoing": outgoing,
        "connections": connections,
        "movement_coverage": movement_cov,
        "crossings": crossings,
        "expected_lanes_from_zones": {k: v["lane_count"] for k, v in site["approaches"].items()},
    }


def to_markdown(a: dict, imagery_lanes: dict | None = None) -> str:
    L = []
    L.append(f"# Network audit: `{Path(a['net']).name}`\n")
    mj = a["main_junction"]
    L.append(
        f"Main junction `{mj['id']}` (type {mj['type']}), {mj['distance_to_zone_centre_m']} m from the "
        f"BlueCity intersection zone centroid, {mj['n_incoming']} approach letters with incoming edges."
    )
    L.append(f"\n**Joined into one junction:** {'yes' if a['joined'] else 'NO'}. Other TLS nodes within 60 m: "
             f"{a['other_tls_within_60m'] or 'none'}. Other nodes within 45 m: {a['other_nodes_within_45m'] or 'none'}.")
    L.append(f"\nTLS ids on connections: {a['tls_ids']}\n")
    L.append("## Approach edges (incoming)\n")
    L.append("| Approach | Direction | Edge | Name | Vehicle lanes | Zones say | Length m | Bearing | Lane end to zone stop bar m |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    dir_of = {"W": "EB", "E": "WB", "S": "NB", "N": "SB"}
    for letter in ("N", "E", "S", "W"):
        for rec in a["incoming"].get(letter, []):
            exp = a["expected_lanes_from_zones"].get(dir_of[letter], "?")
            L.append(
                f"| {letter} | {dir_of[letter]} | `{rec['edge']}` | {rec['name']} | {rec['vehicle_lane_count']} | {exp} | "
                f"{rec['length_m']} | {rec['bearing_deg']} | {rec['lane_end_to_zone_stop_bar_m']} |"
            )
        if letter not in a["incoming"]:
            L.append(f"| {letter} | {dir_of[letter]} | (none) | | 0 | {a['expected_lanes_from_zones'].get(dir_of[letter], '?')} | | | |")
    L.append("\n### Lanes per approach edge\n")
    for letter in ("N", "E", "S", "W"):
        for rec in a["incoming"].get(letter, []):
            L.append(f"- `{rec['edge']}` ({letter}):")
            for ln in rec["lanes"]:
                perm = "vehicle" if ln["allows_passenger"] else ("pedestrian" if ln["allows_pedestrian"] else "other")
                L.append(f"  - lane {ln['index']} `{ln['id']}` {perm}, {ln['length_m']} m, {ln['speed_mps']} m/s, width {ln['width_m']} m")
    L.append("\n## Exit edges (outgoing)\n")
    L.append("| Leg | Edge | Name | Vehicle lanes | Length m |")
    L.append("|---|---|---|---|---|")
    for letter in ("N", "E", "S", "W"):
        for rec in a["outgoing"].get(letter, []):
            L.append(f"| {letter} | `{rec['edge']}` | {rec['name']} | {rec['vehicle_lane_count']} | {rec['length_m']} |")
    L.append("\n## Movement coverage (12 turns + 4 U turns)\n")
    L.append("| Movement | Turn | Connected | Connections | From lanes |")
    L.append("|---|---|---|---|---|")
    n_ok = 0
    for m, v in a["movement_coverage"].items():
        n_ok += v["connected"]
        fl = ", ".join(f"{e}#{i}" for e, i in v["from_lanes"]) or "-"
        L.append(f"| {m} | {v['turn']} | {'yes' if v['connected'] else 'NO'} | {v['n_connections']} | {fl} |")
    L.append(f"\n**{n_ok} of 16 movements connected.**\n")
    L.append("## Connections at the main junction\n")
    L.append("| From edge | Lane | To edge | Lane | Dir | Movement | TLS link |")
    L.append("|---|---|---|---|---|---|---|")
    for c in sorted(a["connections"], key=lambda c: (c["movement"], c["from_edge"], c["from_lane"])):
        L.append(f"| `{c['from_edge']}` | {c['from_lane']} | `{c['to_edge']}` | {c['to_lane']} | {c['direction']} | {c['movement']} | {c['link_index']} |")
    L.append("\n## Pedestrian crossings at the main junction\n")
    if a["crossings"]:
        for cr in a["crossings"]:
            L.append(f"- `{cr['id']}`: {cr['length_m']} m")
    else:
        L.append("- none")
    if imagery_lanes:
        L.append("\n## Lane counts versus imagery\n")
        L.append("| Approach | Imagery | Network | Match |")
        L.append("|---|---|---|---|")
        for letter, n_img in imagery_lanes.items():
            n_net = max([r["vehicle_lane_count"] for r in a["incoming"].get(letter, [])] or [0])
            L.append(f"| {letter} | {n_img} | {n_net} | {'yes' if n_img == n_net else 'NO'} |")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("net")
    ap.add_argument("out")
    ap.add_argument("--site", default=str(C.SITE_JSON))
    ap.add_argument("--json", default=None, help="also write the raw audit dict here")
    ap.add_argument("--imagery-lanes", default=None, help='JSON like {"N":4,"E":4,"S":4,"W":4}')
    args = ap.parse_args(argv)
    a = audit(Path(args.net), Path(args.site))
    img = json.loads(args.imagery_lanes) if args.imagery_lanes else None
    Path(args.out).write_text(to_markdown(a, img), encoding="utf-8")
    if args.json:
        Path(args.json).write_text(json.dumps(a, indent=1), encoding="utf-8")
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
