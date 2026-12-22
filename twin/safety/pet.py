"""Near miss post processor: post-encroachment time (PET) from SUMO position output, in BlueCity's record shape.

Site independent. Inputs are a SUMO network, the id of the junction to watch, and one run folder that holds
`fcd.xml.gz` (position output restricted to a box around the junction) and `pet_users.csv` (vehicle id, movement, class).
Nothing here names Lottsford.

Method:

1. Box. A rectangle around the junction shape plus a margin. SUMO writes positions only for road users inside it
   (`--fcd-output.filter-shapes`), every simulation step.
2. Reference point. BlueCity tracks an object as a point, so each road user is reduced to its centre: SUMO reports the
   front bumper, and the centre is half a vehicle length behind it along the heading. Pedestrians are already a point.
3. Grid. The box is cut into square cells (1 m, the size of BlueCity's heat map bins). Each trajectory is interpolated
   between simulation steps finely enough to touch every cell on its way, and the first arrival time in each cell is kept.
4. Point arrival PET. For two road users from different approaches that pass through the same cell, PET is the
   follower's arrival time minus the leader's arrival time in that cell. One event per ordered pair: the cell with the
   smallest PET. This is BlueCity's definition (time between the leading and the following object arriving at the same
   location). Users from the same approach follow each other and are not conflicts.
5. Encroachment PET (secondary). With the full footprint (length by width) rasterised on the same grid, entry and exit
   time per cell per road user give the textbook PET: the follower's entry minus the leader's exit, smallest over the
   shared cells. SUMO's SSM device reports this one. It is smaller than the point arrival PET by about the time the
   leader takes to clear the cell, and is kept so the two definitions can be compared on the same events.
6. Output. `pet_events.csv` (one row per event with both PETs), and the BlueCity shaped files `pet_heatmap.json`
   (PET <= 2 s), `pet_heatmap_1s.json` (PET <= 1 s) and `pet_rate_conflict_type_3.json` / `_1.json` (hourly counts in
   the 0 to 2, 2 to 5 and 5 to 10 s buckets, vehicle to vehicle and vulnerable road user to vehicle).

The heat map keeps crossing conflicts only (different approach and different exit), because the field feed contains no
same-exit movement pair among its vehicle to vehicle events. Merging events stay in `pet_events.csv` with kind "merging".
"""
from __future__ import annotations

import gzip
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd

BOX_ID = "pet_box"
CLASS_CODE = {"Pedestrian": 100, "Bicycle": 101, "Passenger Vehicle": 102, "Truck": 103, "Bus": 104}
# length, width in metres: SUMO's defaults for the vehicle classes the twin uses; a pedestrian is a 0.5 m point
DIMS = {"Passenger Vehicle": (5.0, 1.8), "Truck": (7.1, 2.4), "Bus": (12.0, 2.5), "Pedestrian": (0.5, 0.5), "Bicycle": (1.6, 0.65)}
RATE_BUCKETS = (2.0, 5.0, 10.0)


# ------------------------------------------------------------------ box and SUMO options
def box_shape(net, junction_id: str, margin: float = 12.0) -> list[tuple[float, float]]:
    """Rectangle around the junction shape, grown by `margin` metres (covers the crosswalks)."""
    sh = net.getNode(junction_id).getShape()
    xs, ys = [p[0] for p in sh], [p[1] for p in sh]
    x0, x1, y0, y1 = min(xs) - margin, max(xs) + margin, min(ys) - margin, max(ys) + margin
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def write_box(path: Path, shape: list[tuple[float, float]]) -> Path:
    pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in shape + shape[:1])
    path.write_text(f'<additional>\n  <poly id="{BOX_ID}" shape="{pts}" color="1,0,0" fill="false" layer="20"/>\n</additional>\n', encoding="utf-8")
    return path


def sumo_args(out_dir: Path) -> list[str]:
    """Options that make SUMO write positions inside the box only (the box polygon goes in as an additional file)."""
    return ["--fcd-output", str(out_dir / "fcd.xml.gz"), "--fcd-output.filter-shapes", BOX_ID]


# ------------------------------------------------------------------ model variants for the gap behaviour
def net_with_visibility(net_file: Path, out: Path, pairs: list[tuple[str, str]], visibility: float) -> tuple[Path, int]:
    """Copy of the network in which the connections from edge A to edge B (for each pair) and the internal junction
    link that continues them carry `visibility` metres. SUMO's default is 4.5 m: a vehicle on a yielding link slows as
    if it had to stop until it is that close, and only then looks at the conflicting traffic. Geometry, lanes and
    signal link indices are untouched, so every other input of a run stays valid."""
    import re
    txt = Path(net_file).read_text(encoding="utf-8")
    n = 0

    def patch(m):
        nonlocal n
        tag = m.group(0)
        frm, to = re.search(r'from="([^"]*)"', tag).group(1), re.search(r'to="([^"]*)"', tag).group(1)
        hit = (frm, to) in pairs or (frm in internal and (internal[frm], to) in pairs)
        if not hit or 'visibility=' in tag:
            return tag
        n += 1
        return tag[:-2] + f' visibility="{visibility:.1f}"/>'

    # internal edge that carries the first part of each chosen connection -> its origin edge
    internal = {}
    for m in re.finditer(r'<connection [^>]*/>', txt):
        tag = m.group(0)
        frm, to = re.search(r'from="([^"]*)"', tag).group(1), re.search(r'to="([^"]*)"', tag).group(1)
        via = re.search(r'via="([^"]*)"', tag)
        if (frm, to) in pairs and via:
            internal[via.group(1).rsplit("_", 1)[0]] = frm
    txt = re.sub(r'<connection [^>]*/>', patch, txt)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not (out.exists() and out.read_text(encoding="utf-8") == txt):      # leave an identical copy alone: parallel runs read it
        out.write_text(txt, encoding="utf-8")
    return out, n


def net_without_waiting_point(net_file: Path, out: Path, pairs: list[tuple[str, str]]) -> tuple[Path, int]:
    """Copy of the network in which the connections from edge A to edge B (for each pair) have no waiting point inside
    the junction (`contPos="0"`, SUMO documentation, Networks/PlainXML: "if set to 0, no internal junction will be built
    for this connection"). A yielding turner then waits at its stop line and crosses the junction in one move, which is
    what the field shows where turners entering after their arrow never dwell in the junction.
    Built with netconvert from the network itself plus a connection patch; a re-save without the patch
    reproduces the network line for line, so only the patched turns and their right of way rows change. Lane ids on
    the approaches, geometry and signal link indices are untouched."""
    import re
    import subprocess

    import sumolib
    txt = Path(net_file).read_text(encoding="utf-8")
    rows = []
    for m in re.finditer(r'<connection [^>]*/>', txt):
        tag = m.group(0)
        frm, to = re.search(r'from="([^"]*)"', tag).group(1), re.search(r'to="([^"]*)"', tag).group(1)
        if (frm, to) in pairs:
            fl, tl = re.search(r'fromLane="(\d+)"', tag).group(1), re.search(r'toLane="(\d+)"', tag).group(1)
            rows.append(f'    <connection from="{frm}" to="{to}" fromLane="{fl}" toLane="{tl}" contPos="0"/>')
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.exists() or out.stat().st_mtime < Path(net_file).stat().st_mtime:      # also when the network was rebuilt after the copy was made
        patch = out.with_suffix(".con.xml")
        patch.write_text("<connections>\n" + "\n".join(rows) + "\n</connections>\n", encoding="utf-8")
        r = subprocess.run([sumolib.checkBinary("netconvert"), "-s", str(net_file), "-x", str(patch), "-o", str(out)], capture_output=True, text=True)
        if r.returncode != 0 or not out.exists():
            raise RuntimeError(f"netconvert failed: {(r.stdout + r.stderr)[-800:]}")
    return out, len(rows)


def add_vtype_attributes(vtypes_file: Path, attrs: dict) -> int:
    """Append junction model attributes (e.g. jmTimegapMinor, impatience) to every vehicle type in the file."""
    import re
    txt = Path(vtypes_file).read_text(encoding="utf-8")
    extra = "".join(f' {k}="{v}"' for k, v in attrs.items())
    txt, n = re.subn(r'(<vType id="[^"]+"[^/>]*)/>', lambda m: m.group(1) + extra + "/>", txt)
    Path(vtypes_file).write_text(txt, encoding="utf-8")
    return n


def add_movement_attributes(vtypes_file: Path, moves: tuple[str, ...], attrs: dict) -> list[str]:
    """Give the vehicles of some movements their own attributes. Works on the type layout of the red running fit: a vTypeDistribution
    `<base>__<move>` whose first member is the shared base type and whose other members are `<base>__<move>__k<N>`.
    The base member is replaced by a copy `<base>__<move>__base` carrying the attributes, and the other members get
    them too. Returns the ids of the new copies (their class has to be registered by the caller)."""
    import re
    txt = Path(vtypes_file).read_text(encoding="utf-8")
    extra = "".join(f' {k}="{v}"' for k, v in attrs.items())
    names = "|".join(attrs)
    base = {m.group(1): m.group(2) for m in re.finditer(r'<vType id="([^"_]+(?:_[a-z_]+)?)" ([^/]*)/>', txt) if "__" not in m.group(1)}
    new_ids, lines = [], []
    for mv in moves:
        def member(m):
            body = re.sub(rf' (?:{names})="[^"]*"', "", m.group(2))
            return f'<vType id="{m.group(1)}" {body}{extra}/>'
        txt = re.sub(rf'<vType id="([^"]+__{mv}__k\d+)" ([^/]*)/>', member, txt)

        def dist(m):
            did, members = m.group(1), m.group(2).split()
            b = did.split("__")[0]
            if members and members[0] == b and b in base:
                nid = f"{b}__{mv}__base"
                body = re.sub(rf' (?:{names})="[^"]*"', "", " " + base[b]).strip()
                lines.append(f'  <vType id="{nid}" {body}{extra}/>')
                new_ids.append(nid)
                members[0] = nid
            return f'<vTypeDistribution id="{did}" vTypes="{" ".join(members)}"'
        txt = re.sub(rf'<vTypeDistribution id="([^"]+__{mv})" vTypes="([^"]*)"', dist, txt)
    if lines:       # definitions must come before the distributions that use them
        first = txt.index("<vTypeDistribution")
        start = txt.rfind("\n", 0, first) + 1
        txt = txt[:start] + "\n".join(lines) + "\n" + txt[start:]
    Path(vtypes_file).write_text(txt, encoding="utf-8")
    return new_ids


def add_movement_share(vtypes_file: Path, moves: tuple[str, ...], attrs: dict, share: float) -> list[str]:
    """A share of the drivers of some movements gets extra attributes, the others keep their type. Works on the
    layout: every member of the movement's vTypeDistribution is doubled into itself (its probability times 1 - share)
    and a copy `<id>__x` carrying `attrs` (its probability times share). A driver trait held for the whole trip, as with
    the red running types, and independent of the simulation step. Returns the ids of the copies."""
    import re
    txt = Path(vtypes_file).read_text(encoding="utf-8")
    extra = "".join(f' {k}="{v}"' for k, v in attrs.items())
    names = "|".join(attrs)
    body = {m.group(1): m.group(2) for m in re.finditer(r'<vType id="([^"]+)" ([^/]*)/>', txt)}
    new_ids, lines = [], []
    for mv in moves:
        def dist(m):
            did, members, probs = m.group(1), m.group(2).split(), [float(x) for x in m.group(3).split()]
            ids, pr = [], []
            for mid, q in zip(members, probs):
                nid = f"{mid}__x"
                lines.append(f'  <vType id="{nid}" {re.sub(rf" (?:{names})=.[^ ]*", "", " " + body[mid]).strip()}{extra}/>')
                new_ids.append(nid)
                ids += [mid, nid]; pr += [q * (1 - share), q * share]
            return f'<vTypeDistribution id="{did}" vTypes="{" ".join(ids)}" probabilities="{" ".join(f"{x:.6f}" for x in pr)}"'
        txt = re.sub(rf'<vTypeDistribution id="([^"]+__{mv})" vTypes="([^"]*)" probabilities="([^"]*)"', dist, txt)
    if lines:
        first = txt.index("<vTypeDistribution")
        start = txt.rfind("\n", 0, first) + 1
        txt = txt[:start] + "\n".join(lines) + "\n" + txt[start:]
    Path(vtypes_file).write_text(txt, encoding="utf-8")
    return new_ids


def movement_types_plain(vtypes_file: Path, route_files: list, moves: tuple[str, ...], attrs: dict, approach_edges: dict, exit_edges: dict,
                         share: float = 0.0, share_attrs: dict | None = None) -> dict:
    """Give the vehicles of some movements their own attributes when the types are plain (no per movement
    distributions): each vehicle of a listed movement gets a copy `<type>__<move>__mv` of its type carrying `attrs`.
    With `share` above 0 that share of them also carries `share_attrs` (a second copy `...__mv__x`, drawn through a
    vTypeDistribution `<type>__<move>__d`). Returns {new type id: the type it was copied from} so the caller can register
    the class of the copies."""
    import re
    import xml.etree.ElementTree as ET
    txt = Path(vtypes_file).read_text(encoding="utf-8")
    base = {m.group(1): m.group(2) for m in re.finditer(r'<vType id="([^"]+)" ([^/]*)/>', txt)}
    names = "|".join(attrs)
    extra = "".join(f' {k}="{v}"' for k, v in attrs.items())
    appr = {v: k for k, v in approach_edges.items()}
    exits = {v: k for k, v in exit_edges.items()}
    made = {}
    for f in route_files:
        tree = ET.parse(f)
        for v in tree.getroot().iter("vehicle"):
            r = v.find("route")
            if r is None:
                continue
            edges = r.get("edges", "").split()
            o = next((i for i, e in enumerate(edges) if e in appr), None)
            if o is None or o + 1 >= len(edges) or edges[o + 1] not in exits:
                continue
            move = appr[edges[o]] + exits[edges[o + 1]]
            t = v.get("type")
            if move in moves and t in base:
                nid = f"{t}__{move}__mv"
                made[nid] = t
                v.set("type", f"{t}__{move}__d" if share > 0 else nid)
        tree.write(f, encoding="utf-8", xml_declaration=True)
    lines = [f'  <vType id="{nid}" {re.sub(rf" (?:{names})=.[^ ]*", "", " " + base[t]).strip()}{extra}/>' for nid, t in made.items()]
    if share > 0:
        x = "".join(f' {k}="{v}"' for k, v in (share_attrs or {}).items())
        for nid, t in list(made.items()):
            lines.append(f'  <vType id="{nid}__x" {re.sub(rf" (?:{names})=.[^ ]*", "", " " + base[t]).strip()}{extra}{x}/>')
            lines.append(f'  <vTypeDistribution id="{nid[:-4]}__d" vTypes="{nid} {nid}__x" probabilities="{1 - share:.6f} {share:.6f}"/>')
            made[f"{nid}__x"] = t
    Path(vtypes_file).write_text(txt.replace("</additional>", "\n".join(lines) + "\n</additional>"), encoding="utf-8")
    return made


# ------------------------------------------------------------------ reading
def read_fcd(path: Path) -> pd.DataFrame:
    """Position output -> one row per road user per step: t, id, kind (vehicle/person), x, y (front), angle, speed, vtype."""
    t_, id_, kind_, x_, y_, a_, s_, ty_ = [], [], [], [], [], [], [], []
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rb") as fh:
        t = 0.0
        for event, el in ET.iterparse(fh, events=("start", "end")):
            if event == "start":
                if el.tag == "timestep":
                    t = float(el.get("time"))
                continue
            if el.tag in ("vehicle", "person"):
                t_.append(t); id_.append(el.get("id")); kind_.append(el.tag)
                x_.append(float(el.get("x"))); y_.append(float(el.get("y")))
                a_.append(float(el.get("angle"))); s_.append(float(el.get("speed"))); ty_.append(el.get("type") or "")
            elif el.tag == "timestep":
                el.clear()
    return pd.DataFrame({"t": t_, "id": id_, "kind": kind_, "x": x_, "y": y_, "angle": a_, "speed": s_, "vtype": ty_})


def attach_users(fcd: pd.DataFrame, users: pd.DataFrame) -> pd.DataFrame:
    """Add movement, class, approach, exit and an integer id. `users`: veh_id, movement, class_type. Persons become
    class Pedestrian with movement N/A and approach P. Vehicles without a movement (never crossed the stop bar) drop out."""
    u = users.drop_duplicates("veh_id").set_index("veh_id")
    f = fcd.copy()
    veh = f["kind"] == "vehicle"
    f["movement"] = np.where(veh, f["id"].map(u["movement"]), "N/A")
    f["class_type"] = np.where(veh, f["id"].map(u["class_type"]), "Pedestrian")
    f = f[f["movement"].notna() & f["class_type"].isin(DIMS)].copy()
    f["approach"] = np.where(f["kind"] == "vehicle", f["movement"].str[0], "P")
    f["exit"] = np.where(f["kind"] == "vehicle", f["movement"].str[1], "P")
    f["uid"] = pd.factorize(f["id"])[0]
    return f


# ------------------------------------------------------------------ trajectories on the grid
def _densify(f: pd.DataFrame, spacing: float, step_max: float) -> pd.DataFrame:
    """Centre point of every road user, interpolated between steps so consecutive samples are at most `spacing` apart."""
    f = f.sort_values(["uid", "t"]).reset_index(drop=True)
    L = f["class_type"].map(lambda c: DIMS[c][0]).to_numpy()
    rad = np.deg2rad(f["angle"].to_numpy())
    back = np.where(f["kind"].to_numpy() == "vehicle", L / 2.0, 0.0)
    xc = f["x"].to_numpy() - back * np.sin(rad)          # SUMO angle: 0 = north, clockwise, so heading = (sin, cos)
    yc = f["y"].to_numpy() - back * np.cos(rad)
    t, uid = f["t"].to_numpy(), f["uid"].to_numpy()
    nxt = np.arange(len(f)) + 1
    ok = (nxt < len(f))
    nxt = np.minimum(nxt, len(f) - 1)
    ok &= (uid[nxt] == uid) & ((t[nxt] - t) <= step_max)
    dist = np.hypot(xc[nxt] - xc, yc[nxt] - yc)
    reps = np.where(ok, np.maximum(1, np.ceil(dist / spacing)).astype(int), 1)
    idx = np.repeat(np.arange(len(f)), reps)
    k = np.arange(len(idx)) - np.repeat(np.cumsum(reps) - reps, reps)
    frac = np.where(ok[idx], k / reps[idx], 0.0)
    j = nxt[idx]
    out = pd.DataFrame({
        "uid": uid[idx],
        "t": t[idx] + frac * (t[j] - t[idx]),
        "x": xc[idx] + frac * (xc[j] - xc[idx]),
        "y": yc[idx] + frac * (yc[j] - yc[idx]),
        "angle": f["angle"].to_numpy()[idx],
        "speed": f["speed"].to_numpy()[idx] + frac * (f["speed"].to_numpy()[j] - f["speed"].to_numpy()[idx]),
    })
    return out


def _cells(x: np.ndarray, y: np.ndarray, origin: tuple[float, float], cell: float, ny: int) -> np.ndarray:
    return (np.floor((x - origin[0]) / cell).astype(np.int64)) * ny + np.floor((y - origin[1]) / cell).astype(np.int64)


def _angle_diff(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.abs((a - b + 180.0) % 360.0 - 180.0)


def _pairs(visits: pd.DataFrame, appr: np.ndarray, is_ped: np.ndarray, max_pet: float) -> pd.DataFrame:
    """All (leader, follower, cell) with the follower arriving within max_pet after the leader, different approaches."""
    v = visits.sort_values(["cell", "t"])
    cell, t, uid, ang, spd = (v[c].to_numpy() for c in ("cell", "t", "uid", "angle", "speed"))
    starts = np.flatnonzero(np.r_[True, cell[1:] != cell[:-1]])
    ends = np.r_[starts[1:], len(cell)]
    out = []
    for s, e in zip(starts, ends):
        if e - s < 2:
            continue
        tt, uu = t[s:e], uid[s:e]
        hi = np.searchsorted(tt, tt + max_pet, side="right")
        i = np.arange(e - s)
        cnt = hi - (i + 1)
        if cnt.sum() == 0:
            continue
        li = np.repeat(i, cnt)
        fj = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt) + li + 1
        ul, uf = uu[li], uu[fj]
        keep = (appr[ul] != appr[uf]) & ~(is_ped[ul] & is_ped[uf]) & (tt[fj] > tt[li])
        if not keep.any():
            continue
        li, fj = li[keep], fj[keep]
        out.append(pd.DataFrame({"leader": uu[li], "follower": uu[fj], "cell": cell[s], "pet": tt[fj] - tt[li], "t": tt[fj],
                                 "angle": _angle_diff(ang[s:e][fj], ang[s:e][li]), "speed_follower": spd[s:e][fj], "speed_leader": spd[s:e][li]}))
    if not out:
        return pd.DataFrame(columns=["leader", "follower", "cell", "pet", "t", "angle", "speed_follower", "speed_leader"])
    p = pd.concat(out, ignore_index=True)
    return p.sort_values("pet").drop_duplicates(["leader", "follower"], keep="first").reset_index(drop=True)


def _footprints(dense: pd.DataFrame, cls: np.ndarray, uids: np.ndarray, origin, cell: float, ny: int, chunk: int = 1500) -> pd.DataFrame:
    """Entry and exit time per cell per road user, footprint = length x width rectangle around the centre."""
    d = dense[dense["uid"].isin(uids)]
    parts = []
    for c in np.unique(cls[uids]):
        L, W = DIMS[c]
        du = np.linspace(-L / 2, L / 2, max(2, int(round(L / 0.5)) + 1))
        dw = np.linspace(-W / 2, W / 2, max(2, int(round(W / 0.5)) + 1))
        gu, gw = (g.ravel() for g in np.meshgrid(du, dw))
        ids = uids[cls[uids] == c]
        for k in range(0, len(ids), chunk):
            dd = d[d["uid"].isin(ids[k:k + chunk])]
            if dd.empty:
                continue
            rad = np.deg2rad(dd["angle"].to_numpy())[:, None]
            x = dd["x"].to_numpy()[:, None] + gu * np.sin(rad) + gw * np.cos(rad)
            y = dd["y"].to_numpy()[:, None] + gu * np.cos(rad) - gw * np.sin(rad)
            fp = pd.DataFrame({"uid": np.repeat(dd["uid"].to_numpy(), len(gu)), "cell": _cells(x.ravel(), y.ravel(), origin, cell, ny),
                               "t": np.repeat(dd["t"].to_numpy(), len(gu))})
            parts.append(fp.groupby(["uid", "cell"])["t"].agg(entry="min", exit="max").reset_index())
    if not parts:
        return pd.DataFrame(columns=["uid", "cell", "entry", "exit"])
    return pd.concat(parts, ignore_index=True)


def events(fcd_users: pd.DataFrame, shape: list[tuple[float, float]], cell: float = 1.0, max_pet: float = 10.0, step: float = 0.5,
           encroachment: bool = True) -> tuple[pd.DataFrame, dict]:
    """PET events from positions. Returns (events, info). `fcd_users` comes from attach_users()."""
    f = fcd_users
    origin = (min(p[0] for p in shape), min(p[1] for p in shape))
    ny = int(math.ceil((max(p[1] for p in shape) - origin[1]) / cell)) + 40     # head room for footprints past the edge
    origin = (origin[0] - 20 * cell, origin[1] - 20 * cell)
    meta = f.drop_duplicates("uid").set_index("uid").sort_index()
    appr, cls = meta["approach"].to_numpy(), meta["class_type"].to_numpy()
    is_ped = (cls == "Pedestrian") | (cls == "Bicycle")
    dense = _densify(f, spacing=cell / 2.0, step_max=1.5 * step)
    dense["cell"] = _cells(dense["x"].to_numpy(), dense["y"].to_numpy(), origin, cell, ny)
    visits = dense.sort_values("t").drop_duplicates(["uid", "cell"], keep="first")
    ev = _pairs(visits, appr, is_ped, max_pet)
    info = {"road_users": int(len(meta)), "cells_visited": int(visits["cell"].nunique()), "cell_m": cell, "max_pet_s": max_pet,
            "grid_origin": origin, "grid_ny": ny}
    if ev.empty:
        return ev, info
    if encroachment:
        involved = np.unique(np.r_[ev["leader"].to_numpy(), ev["follower"].to_numpy()])
        fp = _footprints(dense, cls, involved, origin, cell, ny)
        enc = []
        for k in range(0, len(ev), 4000):
            e = ev.iloc[k:k + 4000][["leader", "follower"]]
            m = e.merge(fp.rename(columns={"uid": "leader", "entry": "l_entry", "exit": "l_exit"}), on="leader")
            m = m.merge(fp.rename(columns={"uid": "follower", "entry": "f_entry", "exit": "f_exit"}), on=["follower", "cell"])
            m["pet_encroachment"] = m["f_entry"] - m["l_exit"]
            enc.append(m.groupby(["leader", "follower"])["pet_encroachment"].min().reset_index())
        ev = ev.merge(pd.concat(enc, ignore_index=True), on=["leader", "follower"], how="left")
    cx = origin[0] + (ev["cell"] // ny + 0.5) * cell
    cy = origin[1] + (ev["cell"] % ny + 0.5) * cell
    ev["x"], ev["y"] = cx, cy
    for side in ("leader", "follower"):
        ev[f"movement_{side}"] = meta["movement"].reindex(ev[side]).to_numpy()
        ev[f"class_{side}"] = meta["class_type"].reindex(ev[side]).to_numpy()
        ev[f"id_{side}"] = meta["id"].reindex(ev[side]).to_numpy()
    vru = ev["class_leader"].isin(["Pedestrian", "Bicycle"]) | ev["class_follower"].isin(["Pedestrian", "Bicycle"])
    same_exit = meta["exit"].reindex(ev["leader"]).to_numpy() == meta["exit"].reindex(ev["follower"]).to_numpy()
    ev["kind"] = np.where(vru, "vru", np.where(same_exit, "merging", "crossing"))
    return ev, info


# ------------------------------------------------------------------ BlueCity record shape
def add_lonlat(ev: pd.DataFrame, net) -> pd.DataFrame:
    ll = [net.convertXY2LonLat(x, y) for x, y in zip(ev["x"], ev["y"])]
    ev = ev.copy()
    ev["lon"], ev["lat"] = [p[0] for p in ll], [p[1] for p in ll]
    return ev


def heatmap_records(ev: pd.DataFrame, threshold: float, kinds: tuple[str, ...] = ("crossing", "vru")) -> list[dict]:
    """BlueCity's heat map body: one record per class pair, `turningMovements` keyed "follower movement,leader movement",
    each value a list of [lon, lat, mean PET, count, [follower ids], [follower speeds km/h]] per 1e-5 degree bin."""
    e = ev[(ev["pet"] <= threshold) & ev["kind"].isin(kinds)].copy()
    e["lon5"], e["lat5"] = e["lon"].round(5), e["lat"].round(5)
    recs = []
    for (cf, cl), g in e.groupby(["class_follower", "class_leader"]):
        tm = {}
        for (mf, ml), h in g.groupby(["movement_follower", "movement_leader"]):
            cells = []
            for (lon, lat), b in h.groupby(["lon5", "lat5"]):
                cells.append([float(lon), float(lat), float(b["pet"].mean()), int(len(b)), [int(i) for i in b["follower"]],
                              [round(float(s) * 3.6, 2) for s in b["speed_follower"]]])
            tm[f"{mf},{ml}"] = cells
        recs.append({"classType": CLASS_CODE[cf], "shadowType": CLASS_CODE[cl], "turningMovements": tm})
    return recs


def rate_records(ev: pd.DataFrame, day: str, vru: bool, kinds: tuple[str, ...] = ("crossing", "vru")) -> list[list[dict]]:
    """BlueCity's hourly rate body: [[{time, value: [n 0 to 2 s, n 2 to 5 s, n 5 to 10 s]}, ...]] for one simulated day."""
    e = ev[ev["kind"].isin(kinds) & ((ev["kind"] == "vru") == vru)]
    hour = (e["t"] // 3600).astype(int)
    out = []
    for h in range(24):
        p = e.loc[hour == h, "pet"]
        lo, vals = 0.0, []
        for hi in RATE_BUCKETS:
            vals.append(int(((p > lo) & (p <= hi)).sum()))
            lo = hi
        out.append({"time": f"{day}T{h:02d}:00:00", "value": vals})
    return [out]


def wrap(body, name: str, run: str) -> dict:
    """The envelope the pipeline's readers expect around every raw feed."""
    return {"ok": True, "status": 200, "url": f"sumo-twin://{run}/{name}", "contentType": "application/json", "data": body}


def write_outputs(ev: pd.DataFrame, out: Path, day: str, run: str) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    ev.drop(columns=["leader", "follower"]).to_csv(out / "pet_events.csv", index=False)
    files = {"pet_heatmap.json": wrap(heatmap_records(ev, 2.0), "pet_heatmap_le_2s", run),
             "pet_heatmap_1s.json": wrap(heatmap_records(ev, 1.0), "pet_heatmap_le_1s", run),
             "pet_rate_conflict_type_3.json": wrap(rate_records(ev, day, vru=False), "pet_rate_conflict_type_3", run),
             "pet_rate_conflict_type_1.json": wrap(rate_records(ev, day, vru=True), "pet_rate_conflict_type_1", run)}
    for name, doc in files.items():
        json.dump(doc, open(out / name, "w", encoding="utf-8"))
    return {k: str(out / k) for k in files}


def process(run_dir: Path, net, junction_id: str, day: str, margin: float = 12.0, cell: float = 1.0, max_pet: float = 10.0,
            step: float = 0.5) -> tuple[pd.DataFrame, dict]:
    """Whole post processing step for one run folder. Returns (events, info) and writes run_dir/pet/."""
    shape = box_shape(net, junction_id, margin)
    fcd = read_fcd(run_dir / "fcd.xml.gz")
    users = pd.read_csv(run_dir / "pet_users.csv")
    f = attach_users(fcd, users)
    ev, info = events(f, shape, cell=cell, max_pet=max_pet, step=step)
    info.update({"fcd_rows": int(len(fcd)), "vehicles_in_box": int(fcd.loc[fcd["kind"] == "vehicle", "id"].nunique()),
                 "persons_in_box": int(fcd.loc[fcd["kind"] == "person", "id"].nunique()), "day": day})
    if not ev.empty:
        ev = add_lonlat(ev, net)
        info["files"] = write_outputs(ev, run_dir / "pet", day, run_dir.name)
    json.dump(info, open(run_dir / "pet_info.json", "w"), indent=1, default=str)
    return ev, info
