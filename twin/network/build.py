"""netconvert wrappers: raw OSM import and the corrected rebuild from net/plain/.

The command lines are also listed in docs/network.md, so the network can be rebuilt without this module. Requires SUMO_HOME or netconvert on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from twin import config as C

NETCONVERT_OSM_FLAGS = [
    "--geometry.remove",
    "--ramps.guess",
    "--junctions.join",
    "--tls.guess-signals",
    "--tls.discard-simple",
    "--tls.join",
    "--osm.turn-lanes",
    "--osm.sidewalks",
    "--osm.crossings",
]


def netconvert_exe() -> str:
    exe = shutil.which("netconvert")
    if exe:
        return exe
    sumo_home = os.environ.get("SUMO_HOME")
    if sumo_home:
        cand = Path(sumo_home) / "bin" / ("netconvert.exe" if os.name == "nt" else "netconvert")
        if cand.exists():
            return str(cand)
    raise FileNotFoundError("netconvert not found: set SUMO_HOME or add it to PATH")


def run(cmd: list[str], log_path: Path | None = None) -> subprocess.CompletedProcess:
    print(" ".join(cmd))
    cp = subprocess.run(cmd, capture_output=True, text=True)
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("$ " + " ".join(cmd) + "\n\n" + cp.stdout + "\n" + cp.stderr, encoding="utf-8")
    if cp.returncode != 0:
        print(cp.stderr)
        raise RuntimeError(f"netconvert failed ({cp.returncode})")
    return cp


def import_osm(osm: Path | None = None, out: Path | None = None, extra: list[str] | None = None) -> Path:
    osm = osm or C.OSM_FILE
    out = out or C.NET_RAW
    cmd = [netconvert_exe(), "--osm-files", str(osm), "-o", str(out), *NETCONVERT_OSM_FLAGS, *(extra or [])]
    run(cmd, C.REPORTS_DIR / "netconvert_warnings.txt")
    return out


def export_plain(net: Path, prefix: Path, geo: bool = True) -> None:
    """Dump a network to plain XML (nod/edg/con/tll) so corrections can start from it. With `geo` false the files keep
    the network's own metres and its projection, which is what a rebuild from them needs."""
    run([netconvert_exe(), "-s", str(net), "--plain-output-prefix", str(prefix), *(["--proj.plain-geo"] if geo else [])])


def rebuild_from_plain(prefix: Path | None = None, out: Path | None = None, extra: list[str] | None = None) -> Path:
    prefix = prefix or (C.PLAIN_DIR / C.NET_STEM)
    out = out or C.NET_FINAL
    cmd = [
        netconvert_exe(),
        "--node-files", f"{prefix}.nod.xml",
        "--edge-files", f"{prefix}.edg.xml",
        "--connection-files", f"{prefix}.con.xml",
        "--tllogic-files", f"{prefix}.tll.xml",
        "-o", str(out),
        "--no-turnarounds", "false",
        "--crossings.guess", "false",
        *(extra or []),
    ]
    run(cmd, C.REPORTS_DIR / "netconvert_rebuild.txt")
    return out


# ---- a map in many short pieces -------------------------------------------------------------------------------------
# Where every driveway and footpath cuts the road, the map gives an approach as a dozen edges a few metres long, and the
# stop line zone, the detectors and the feeder lanes no longer fit on one edge. `simplify` keeps only the legs of the
# intersection and joins the pieces of each leg into one edge, before the corrections are written.

def chains(net_file: Path, audit: dict, reach_in_m: float = 250.0, reach_out_m: float = 120.0) -> dict:
    """For each leg, the edges leading to the intersection (far end first) and the edges leaving it, found by following
    the road straight on (the neighbour with the smallest change of bearing, never more than 50 degrees)."""
    import math
    import sys
    sys.path.append(os.path.join(os.environ.get("SUMO_HOME", ""), "tools"))
    import sumolib
    net = sumolib.net.readNet(str(net_file), withInternal=False)
    main = audit["main_junction"]["id"]

    def cars(e):
        return any(ln.allows("passenger") for ln in e.getLanes())

    def bearing(e, at_end: bool):
        s = e.getShape()
        (x0, y0), (x1, y1) = (s[-2], s[-1]) if at_end else (s[0], s[1])
        return math.degrees(math.atan2(x1 - x0, y1 - y0))

    def turn(a, b):
        return abs((b - a + 180) % 360 - 180)

    out = {}
    for letter in C.APPROACHES:
        leg = {"in": [], "out": []}
        if audit["incoming"].get(letter):
            cur = net.getEdge(audit["incoming"][letter][0]["edge"])
            leg["in"], tot = [cur.getID()], cur.getLength()
            while tot < reach_in_m:
                cand = [e for e in cur.getFromNode().getIncoming() if cars(e) and e.getFromNode().getID() != main
                        and e.getFromNode() != cur.getToNode() and turn(bearing(e, True), bearing(cur, False)) <= 50]
                if not cand:
                    break
                cur = min(cand, key=lambda e: turn(bearing(e, True), bearing(cur, False)))
                leg["in"].insert(0, cur.getID())
                tot += cur.getLength()
            leg["in_length_m"] = round(tot)
        for rec in audit["outgoing"].get(letter, [])[:1]:
            cur = net.getEdge(rec["edge"])
            leg["out"], tot = [cur.getID()], cur.getLength()
            while tot < reach_out_m:
                cand = [e for e in cur.getToNode().getOutgoing() if cars(e) and e.getToNode().getID() != main
                        and e.getToNode() != cur.getFromNode() and turn(bearing(cur, True), bearing(e, False)) <= 50]
                if not cand:
                    break
                cur = min(cand, key=lambda e: turn(bearing(cur, True), bearing(e, False)))
                leg["out"].append(cur.getID())
                tot += cur.getLength()
            leg["out_length_m"] = round(tot)
        out[letter] = leg
    return out


def simplify(raw: Path, audit: dict, lanes_in: dict, lanes_out: dict, speed: dict, out: Path, work: Path) -> dict:
    """Keep the legs of the intersection, give every piece of a leg the lanes read for it, and let netconvert join the
    pieces. `lanes_in` and `lanes_out`: vehicle lanes per leg letter. `speed`: metres per second per leg letter.
    Writes the joined network to `out` and returns the chains that were joined."""
    import json
    from twin.network import corrections
    ch = chains(raw, audit)
    work.mkdir(parents=True, exist_ok=True)
    export_plain(raw, work / "raw", geo=False)
    over = {}
    for letter, leg in ch.items():
        for e in leg["in"]:
            over[e] = {"numLanes": lanes_in[letter], "speed": speed[letter], "priority": 5, "type": "leg"}
        for e in leg["out"]:
            over[e] = {"numLanes": lanes_out[letter], "speed": speed[letter], "priority": 5, "type": "leg"}
    spec = {"main_junction": audit["main_junction"]["id"], "approach_edges": {}, "exit_edges": {}, "edge_overrides": over,
            "delete_connections_from": sorted(over), "lane_assignment": {}, "crossings": {},
            "drop_tllogic_for": [audit["main_junction"]["id"]], "keep_edges": sorted(over)}
    (work / "simplify_spec.json").write_text(json.dumps(spec, indent=1), encoding="utf-8")
    corrections.apply(work / "raw", work / "kept", work / "simplify_spec.json")
    # the type name is only there so that pieces compare equal: netconvert must not look it up
    for suffix in ("edg",):
        f = work / f"kept.{suffix}.xml"
        f.write_text(f.read_text(encoding="utf-8").replace(' type="leg"', ""), encoding="utf-8")
    rebuild_from_plain(work / "kept", out, extra=["--geometry.remove", "--geometry.remove.width-tolerance", "10"])
    return ch


if __name__ == "__main__":
    import json
    import sys
    if sys.argv[1:2] == ["simplify"]:                    # python -m twin.network.build simplify
        audit = json.load(open(C.REPORTS_DIR / "net_audit_raw.json"))
        site = json.load(open(C.SITE_JSON))
        letter_of = {a["direction"]: a["approach"] for a in site["approaches"].values()}
        lanes_in = {letter_of[d]: len(v) for d, v in C.SITE["lane_order"].items()}
        lanes_out = dict(C.SITE["lane_reading"]["exits"])
        speed = dict(C.SITE["assumed_speed_mps"])
        merged = C.NET_DIR / f"{C.NET_STEM}_merged.net.xml"
        ch = simplify(C.NET_RAW, audit, lanes_in, lanes_out, speed, merged, C.NET_DIR / "simplify")
        (C.REPORTS_DIR / "net_chains.json").write_text(json.dumps(ch, indent=1), encoding="utf-8")
        for letter, leg in ch.items():
            print(letter, "in", len(leg["in"]), "pieces", leg.get("in_length_m"), "m,", "out", len(leg["out"]), "pieces", leg.get("out_length_m"), "m")
        print("wrote", merged)
