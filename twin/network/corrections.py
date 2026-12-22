"""Apply net/plain/corrections.json to the OSM baseline plain XML -> net/plain/lottsford.{nod,edg,con,tll,typ}.xml.

The baseline (net/plain/osm_baseline.*) is what `netconvert -s net/lottsford_raw.net.xml --plain-output-prefix`
writes; it is committed so the corrected files can be diffed against it. This script is deterministic: run it
again after editing corrections.json and rebuild with twin.network.build.rebuild_from_plain.

Usage: python -m twin.network.corrections [--prefix net/plain/osm_baseline] [--out net/plain/lottsford]
"""
from __future__ import annotations

import argparse
import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from twin import config as C


def _indent(elem: ET.Element, level: int = 0) -> None:
    ET.indent(elem, space="    ")


def patch_edges(src: Path, dst: Path, spec: dict) -> list[str]:
    tree = ET.parse(src)
    root = tree.getroot()
    log = []
    overrides = spec["edge_overrides"]
    delete = set(spec.get("delete_edges", []))
    keep = set(spec.get("keep_edges", []))
    seen = set()
    n_trim = 0
    for edge in list(root.findall("edge")):
        eid = edge.get("id")
        if keep and eid not in keep:
            root.remove(edge)
            n_trim += 1
            continue
        if eid in delete:
            root.remove(edge)
            log.append(f"edge {eid}: deleted")
            continue
        if eid in overrides:
            seen.add(eid)
            ov = overrides[eid]
            for k, v in ov.items():
                if k.startswith("_"):
                    continue
                old = edge.get(k)
                edge.set(k, str(v))
                log.append(f"edge {eid}: {k} {old} -> {v}")
            # drop any explicit <lane> children so netconvert recomputes lane shapes for the new count
            for lane in list(edge.findall("lane")):
                edge.remove(lane)
    for other in list(root):  # roundabouts and other elements that reference dropped edges
        if keep and other.tag not in ("edge", "location"):
            root.remove(other)
    if keep:
        log.append(f"trimmed {n_trim} edges outside the intersection; kept {len(keep)}")
    missing = set(overrides) - seen
    if missing:
        raise KeyError(f"edge overrides for unknown edges: {sorted(missing)}")
    _indent(root)
    tree.write(dst, encoding="UTF-8", xml_declaration=True)
    return log


def patch_connections(src: Path, dst: Path, spec: dict) -> list[str]:
    tree = ET.parse(src)
    root = tree.getroot()
    log = []
    drop_from = set(spec["delete_connections_from"])
    deleted_edges = set(spec.get("delete_edges", []))
    keep = set(spec.get("keep_edges", []))
    sidewalk_edges = {e for e, ov in spec["edge_overrides"].items() if "sidewalkWidth" in ov}
    n_del = 0
    for conn in list(root.findall("connection")):
        # Baseline lane indices on edges that gain a sidewalk are off by one, so every baseline connection
        # into or out of such an edge is dropped and netconvert recomputes it.
        touches_sidewalk_edge = conn.get("from") in sidewalk_edges or conn.get("to") in sidewalk_edges
        outside = bool(keep) and (conn.get("from") not in keep or conn.get("to") not in keep)
        if outside or (conn.get("from") in drop_from or conn.get("from") in deleted_edges
                or conn.get("to") in deleted_edges or touches_sidewalk_edge):
            root.remove(conn)
            n_del += 1
    log.append(f"deleted {n_del} baseline connections from {sorted(drop_from)}")
    # existing crossings at the main junction are removed too (there were none in the baseline)
    node = spec["main_junction"]
    for el in list(root):
        if el.tag in ("crossing", "walkingArea", "prohibition") or (keep and el.tag not in ("connection",)):
            if el.tag != "connection":
                root.remove(el)
    approach = spec["approach_edges"]
    exit_ = spec["exit_edges"]
    overrides = spec["edge_overrides"]

    def lane_offset(edge_id: str) -> int:
        """netconvert inserts the sidewalk as lane 0, so vehicle lane indices shift by one on those edges."""
        return 1 if "sidewalkWidth" in overrides.get(edge_id, {}) else 0

    n_add = 0
    for letter, la in spec["lane_assignment"].items():
        if letter.startswith("_"):
            continue
        from_edge = approach[letter]
        for lane_idx, movs in la["lanes"].items():
            for movement, to_lane in movs:
                to_edge = exit_[movement[1]]
                el = ET.SubElement(root, "connection")
                el.set("from", from_edge)
                el.set("to", to_edge)
                el.set("fromLane", str(int(lane_idx) + lane_offset(from_edge)))
                el.set("toLane", str(int(to_lane) + lane_offset(to_edge)))
                if movement[0] == movement[1]:
                    el.set("uncontrolled", "false")
                n_add += 1
                log.append(f"connection {movement}: {from_edge}_{el.get('fromLane')} -> {to_edge}_{el.get('toLane')}")
    log.append(f"added {n_add} connections at {node}")
    for fr, to, fl, tl in spec.get("extra_connections", {}).get("list", []):
        el = ET.SubElement(root, "connection")
        el.set("from", fr)
        el.set("to", to)
        el.set("fromLane", str(fl))
        el.set("toLane", str(tl))
        log.append(f"extra connection {fr}_{fl} -> {to}_{tl}")
    for leg, cr in spec["crossings"].items():
        if leg.startswith("_"):
            continue
        el = ET.SubElement(root, "crossing")
        el.set("node", node)
        el.set("edges", " ".join(cr["edges"]))
        el.set("priority", "1")
        el.set("width", str(cr["width"]))
        log.append(f"crossing {leg}: {cr['edges']}")
    _indent(root)
    tree.write(dst, encoding="UTF-8", xml_declaration=True)
    return log


def patch_tll(src: Path, dst: Path, spec: dict) -> list[str]:
    """Drop the stored program of the main junction and of any other signal whose controlled connections touch
    an edge that gained a sidewalk (their lane indices are stale); netconvert then builds default programs."""
    tree = ET.parse(src)
    root = tree.getroot()
    log = []
    drop = set(spec["drop_tllogic_for"])
    sidewalk_edges = {e for e, ov in spec["edge_overrides"].items() if "sidewalkWidth" in ov}
    for conn in root.findall("connection"):
        if conn.get("from") in sidewalk_edges or conn.get("to") in sidewalk_edges:
            drop.add(conn.get("tl"))
    if spec.get("keep_edges"):  # only the main junction is signalised in the trimmed model
        drop |= {tl.get("id") for tl in root.findall("tlLogic")} | {c.get("tl") for c in root.findall("connection")}
    for tl in list(root.findall("tlLogic")):
        if tl.get("id") in drop:
            root.remove(tl)
            log.append(f"dropped tlLogic {tl.get('id')} (netconvert builds a default program)")
    for conn in list(root.findall("connection")):
        if conn.get("tl") in drop:
            root.remove(conn)
    _indent(root)
    tree.write(dst, encoding="UTF-8", xml_declaration=True)
    return log


def patch_nodes(src: Path, edg: Path, dst: Path, spec: dict) -> list[str]:
    """Keep only the nodes the remaining edges use; every node except the main junction becomes a plain
    priority node (the neighbouring signals are outside the model)."""
    tree = ET.parse(src)
    root = tree.getroot()
    keep = set(spec.get("keep_edges", []))
    if not keep:
        tree.write(dst, encoding="UTF-8", xml_declaration=True)
        return []
    used = set()
    for e in ET.parse(edg).getroot().findall("edge"):
        used.add(e.get("from"))
        used.add(e.get("to"))
    n = 0
    for node in list(root):
        if node.tag == "location":
            continue
        if node.tag != "node" or node.get("id") not in used:
            root.remove(node)
            n += 1
            continue
        if node.get("id") != spec["main_junction"] and node.get("type") not in ("dead_end",):
            node.set("type", "priority")
            for attr in ("tl", "tlType", "tlLayout"):
                if attr in node.attrib:
                    del node.attrib[attr]
    _indent(root)
    tree.write(dst, encoding="UTF-8", xml_declaration=True)
    return [f"trimmed {n} nodes; {len(used)} kept"]


def apply(prefix: Path, out: Path, spec_path: Path) -> list[str]:
    spec = json.load(open(spec_path))
    log = []
    shutil.copyfile(f"{prefix}.typ.xml", f"{out}.typ.xml")
    log += patch_edges(Path(f"{prefix}.edg.xml"), Path(f"{out}.edg.xml"), spec)
    log += patch_nodes(Path(f"{prefix}.nod.xml"), Path(f"{out}.edg.xml"), Path(f"{out}.nod.xml"), spec)
    log += patch_connections(Path(f"{prefix}.con.xml"), Path(f"{out}.con.xml"), spec)
    log += patch_tll(Path(f"{prefix}.tll.xml"), Path(f"{out}.tll.xml"), spec)
    return log


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix", default=str(C.PLAIN_DIR / "osm_baseline"))
    ap.add_argument("--out", default=str(C.PLAIN_DIR / C.NET_STEM))
    ap.add_argument("--spec", default=str(C.CORRECTIONS_JSON))
    args = ap.parse_args(argv)
    log = apply(Path(args.prefix), Path(args.out), Path(args.spec))
    (C.REPORTS_DIR / "corrections_applied.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    print("\n".join(log))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
