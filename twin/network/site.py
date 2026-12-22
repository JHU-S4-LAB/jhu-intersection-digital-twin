"""Site geometry from applied_config.json and the zone polygons -> data/site.json and figures/zones.png.

Outputs
    data/site.json   intersection centre, 400 m bounding box, movements with the phase serving each,
                     lane zones per approach, estimated stop bar per approach (the downstream end of the
                     lane zones, i.e. the edge closest to the intersection box), crosswalk corner zones.
    figures/zones.png   zone polygons over the Maryland six inch aerial (basemap fetched once into
                        data/imagery/ with a sidecar JSON holding its bounding box).
"""
from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pyproj import Transformer
from shapely.geometry import LineString, Point, Polygon

from twin import config as C
from twin.loaders.common import read_wrapped_json
from twin.loaders.phase_table import load_phase_table
from twin.loaders.zones import Zone, lane_zones, load_zones, zone_by_label

IMAGERY_DIR = C.DATA_DIR / "imagery"
IMAGERY_URL = (
    "https://mdgeodata.md.gov/imagery/rest/services/SixInch/SixInchImagery/ImageServer/exportImage"
)
WGS84_TO_WEBMERC = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
WEBMERC_TO_WGS84 = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
# Local metric frame for distances: UTM 18N covers Maryland.
WGS84_TO_UTM = Transformer.from_crs("EPSG:4326", "EPSG:32618", always_xy=True)
UTM_TO_WGS84 = Transformer.from_crs("EPSG:32618", "EPSG:4326", always_xy=True)

# Lane order per approach, from the median (left) to the curb (right), by zone label suffix. Of the site: read from its
# settings file. A site whose sensor has no zone per lane lists there the lanes a person read from the aerial image.
LANE_ORDER = {k: list(v) for k, v in C.SITE["lane_order"].items()}
# Length given to a stop line zone when the sensor has no lane zones and the site file names none (`assumed_zone_length_m`).
ASSUMED_ZONE_LENGTH_M = 19.0
DIRECTION_OF_APPROACH = {"W": "EB", "E": "WB", "S": "NB", "N": "SB"}


def bbox_around(lat: float, lon: float, half_side_m: float) -> dict:
    x, y = WGS84_TO_UTM.transform(lon, lat)
    west, south = UTM_TO_WGS84.transform(x - half_side_m, y - half_side_m)
    east, north = UTM_TO_WGS84.transform(x + half_side_m, y + half_side_m)
    return {"south": south, "west": west, "north": north, "east": east, "half_side_m": half_side_m}


def zone_roles(cfg: dict) -> dict:
    """Which zone is the intersection box and which is the count zone of each approach, from the roles the sensor's
    configuration gives its zones (`service`, `approach`, `road_user_types`). No label convention is assumed."""
    loops = cfg.get("loops", [])
    crossing = {l["label"] for l in loops if l["service"] == "Jaywalking"}
    boxes = [l["label"] for l in loops if l["service"] == "Intersection" and l["label"] not in crossing]
    # The letter the configuration gives a zone's approach is the installer's. The counts and the phase table name the
    # legs by their own letters, and on a site that sits diagonally the two can be a quarter turn apart. The site file
    # says how they map (`zone_letter_to_movement_letter`, checked by `check_letters`). With no entry they are the same.
    turn = C.SITE.get("zone_letter_to_movement_letter") or {}
    count = {turn.get(l["approach"], l["approach"]): l["label"] for l in loops
             if l["service"] == "Count" and "Vehicle" in l["road_user_types"] and l["approach"] in C.APPROACHES}
    return {"box": C.SITE.get("zone_names", {}).get("box") or boxes[0], "count": count}


def check_letters(start: str, end: str) -> dict:
    """Do the approach letters of the zones name the same legs as the letters of the counts?

    Each count zone sees the vehicles of one leg (entering and leaving). The counts give, for each leg letter, the
    vehicles entering and leaving by that letter. The four legs carry different shares of the traffic, so the turn of
    the letters (none, a quarter, a half, three quarters) under which the zone shares match the count shares is the
    right one. Zone entries come from the acquisition pipeline's store for `start` to `end`, counts from the active
    evidence view (weekdays). Returns the shares, the distance of each turn and the mapping that fits best.
    """
    import pandas as pd
    from twin.loaders import pipeline_store as PS
    from twin.loaders.counts import counts_long, load_counts
    cfg = read_wrapped_json(C.APPLIED_CONFIG_JSON)["config_data"]
    by_label = {z.label: z.asset_id for z in load_zones()}
    zone_share = {}
    for l in cfg["loops"]:
        if not (l["service"] == "Count" and "Vehicle" in l["road_user_types"] and l["approach"] in C.APPROACHES):
            continue
        tot = 0.0
        for _, _, d in PS.chunks(C.SITE_ID, f"zone_timeseries:{by_label[l['label']]}", start, end):
            d = d.get("data", d) if isinstance(d, dict) and "data" in d else d
            for key in ("VEHICLE", "LARGE_VEHICLE"):
                for r in (d.get(key) or []) if isinstance(d, dict) else []:
                    v = r["value"]
                    tot += (json.loads(v) if isinstance(v, str) else v)[6]
        zone_share[l["approach"]] = tot
    long = counts_long(load_counts())
    long = long[(long["timestamp"].dt.dayofweek < 5) & long["movement"].isin(C.TURNING_MOVEMENTS)]
    by_mov = long.groupby("movement")["count"].sum()
    leg = {a: float(sum(v for m, v in by_mov.items() if a in m)) for a in C.APPROACHES}
    zs, ls = sum(zone_share.values()), sum(leg.values())
    zone_share = {k: v / zs for k, v in zone_share.items()}
    leg = {k: v / ls for k, v in leg.items()}
    order = list(C.APPROACHES)                               # N, E, S, W clockwise
    turns = {}
    for q in range(4):
        mapping = {a: order[(i + q) % 4] for i, a in enumerate(order)}
        turns[q] = {"mapping": mapping, "distance": round(sum((zone_share[a] - leg[mapping[a]]) ** 2 for a in order) ** 0.5, 4)}
    best = min(turns, key=lambda q: turns[q]["distance"])
    return {"zone_share_by_zone_letter": {k: round(v, 3) for k, v in zone_share.items()},
            "count_share_by_count_letter": {k: round(v, 3) for k, v in leg.items()},
            "turns": turns, "best_quarter_turns": best, "mapping": turns[best]["mapping"]}


def intersection_centre(zones: list[Zone], box_label: str = "Intersection") -> tuple[float, float]:
    """Centroid of the intersection box zone (lon, lat)."""
    box = zone_by_label(zones, box_label).polygon
    c = box.centroid
    return c.x, c.y


def approach_from_count_zone(z: Zone, box: Zone, lanes: list[str], zone_length_m: float) -> dict:
    """Stop bar and travel bearing of an approach whose sensor has one count zone and no zone per lane.

    The stop bar is the part of the count zone's outline that lies along the intersection box (within 3 m of it). The
    travel bearing runs from the far end of the zone to that stop bar. The lanes are the ones a person read from the
    aerial image (`lane_order` in the site file), spread evenly along the stop bar from the median to the curb.
    """
    pts = [WGS84_TO_UTM.transform(lon, lat) for lon, lat in z.geo]
    poly = Polygon(pts)
    box_poly = Polygon([WGS84_TO_UTM.transform(lon, lat) for lon, lat in box.geo])
    near = poly.exterior.intersection(box_poly.buffer(3.0))
    if near.is_empty:                                    # the zone does not reach the box: take its nearest edge
        near = poly.exterior.intersection(Point(box_poly.exterior.interpolate(box_poly.exterior.project(poly.centroid))).buffer(8.0))
    sb = near.centroid
    c = poly.centroid
    far = max(pts, key=lambda q: (q[0] - sb.x) * (c.x - sb.x) + (q[1] - sb.y) * (c.y - sb.y))
    ux, uy = sb.x - c.x, sb.y - c.y
    n = math.hypot(ux, uy)
    ux, uy = ux / n, uy / n
    bearing = (math.degrees(math.atan2(ux, uy)) + 360) % 360
    centre = box_poly.centroid
    width = max(near.length, 3.3 * len(lanes))
    # the driver's left is the median side: left of the travel direction is (-uy, ux)
    recs = []
    for i, lane in enumerate(lanes):
        off = (len(lanes) - 1) / 2 - i                   # first lane (median) furthest to the left
        w = min(3.5, width / max(len(lanes), 1))
        px, py = sb.x - uy * off * w, sb.y + ux * off * w
        lon, lat = UTM_TO_WGS84.transform(px, py)
        ulon, ulat = UTM_TO_WGS84.transform(px - ux * zone_length_m, py - uy * zone_length_m)
        recs.append({"label": f"{z.label}:{lane}", "lane": lane, "phase_label": None, "geo": [],
                     "stop_bar_lon": lon, "stop_bar_lat": lat, "upstream_lon": ulon, "upstream_lat": ulat,
                     "zone_length_m": zone_length_m, "travel_bearing_deg": round(bearing, 1),
                     "distance_to_centre_m": round(math.dist((px, py), (centre.x, centre.y)), 1),
                     "source": "lane read from the aerial image, zone length assumed"})
    sb_lon, sb_lat = UTM_TO_WGS84.transform(sb.x, sb.y)
    return {"lanes": recs, "count_zone": z.label,
            "count_zone_length_m": round((far[0] - sb.x) * -ux + (far[1] - sb.y) * -uy, 1),
            "stop_bar_centre": {"lon": sb_lon, "lat": sb_lat}, "travel_bearing_deg": round(bearing, 1),
            "stop_bar_distance_to_centre_m": round(math.dist((sb.x, sb.y), (centre.x, centre.y)), 1)}


def stop_bar_of_lane_zone(z: Zone, centre_xy: tuple[float, float]) -> dict:
    """The short edge of the lane zone nearest the intersection centre = stop bar of that lane.

    Lane zones are long thin quadrilaterals; the two short edges are the ends. Returns the midpoint of
    the near end, the midpoint of the far end, the zone length and its bearing (degrees clockwise
    from north, direction of travel), all in WGS84 / metres.
    """
    pts = [WGS84_TO_UTM.transform(lon, lat) for lon, lat in z.geo]
    n = len(pts)
    edges = [(pts[i], pts[(i + 1) % n]) for i in range(n)]
    edges.sort(key=lambda e: math.dist(*e))
    short = edges[:2]
    mids = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in short]
    mids.sort(key=lambda m: math.dist(m, centre_xy))
    near, far = mids
    length = math.dist(near, far)
    bearing = (math.degrees(math.atan2(near[0] - far[0], near[1] - far[1])) + 360) % 360
    near_ll = UTM_TO_WGS84.transform(*near)
    far_ll = UTM_TO_WGS84.transform(*far)
    return {
        "stop_bar_lon": near_ll[0],
        "stop_bar_lat": near_ll[1],
        "upstream_lon": far_ll[0],
        "upstream_lat": far_ll[1],
        "zone_length_m": round(length, 1),
        "travel_bearing_deg": round(bearing, 1),
        "distance_to_centre_m": round(math.dist(near, centre_xy), 1),
    }


def build_site(write: bool = True) -> dict:
    cfg = read_wrapped_json(C.APPLIED_CONFIG_JSON)["config_data"]
    sensor = cfg["sensor"]
    zones = load_zones()
    roles = zone_roles(cfg)
    lon_c, lat_c = intersection_centre(zones, roles["box"])
    centre_xy = WGS84_TO_UTM.transform(lon_c, lat_c)
    pt = load_phase_table()

    approaches = {}
    for z in lane_zones(zones):
        info = z.lane_info
        d = info["direction"]
        approaches.setdefault(
            d,
            {"approach": info["approach"], "direction": d, "lanes": [], "lane_count": 0},
        )
        rec = {"label": z.label, "lane": info["lane"], "phase_label": info["phase_label"], "geo": z.geo}
        rec.update(stop_bar_of_lane_zone(z, centre_xy))
        approaches[d]["lanes"].append(rec)
    if not approaches:                                   # no zone per lane: approaches from their count zones
        for letter, label in roles["count"].items():
            d = DIRECTION_OF_APPROACH[letter]
            a = approach_from_count_zone(zone_by_label(zones, label), zone_by_label(zones, roles["box"]),
                                         LANE_ORDER.get(d, []), float(C.SITE.get("assumed_zone_length_m", ASSUMED_ZONE_LENGTH_M)))
            approaches[d] = {"approach": letter, "direction": d, "lane_count": 0, **a}
    for d, a in approaches.items():
        if not a["lanes"]:                               # before the lane reading: geometry only, enough for the overlay and the map import
            a["lane_zone_labels"] = []
            print(f"approach {d}: no lane zones and no lanes in `lane_order` of the site file yet. Read them from figures/zones.png.")
            continue
        order = {k: i for i, k in enumerate(LANE_ORDER[d])}
        a["lanes"].sort(key=lambda r: order[r["lane"]])
        a["lane_count"] = len(a["lanes"])
        sb_lon = sum(r["stop_bar_lon"] for r in a["lanes"]) / len(a["lanes"])
        sb_lat = sum(r["stop_bar_lat"] for r in a["lanes"]) / len(a["lanes"])
        a["stop_bar_centre"] = {"lon": sb_lon, "lat": sb_lat}
        a["travel_bearing_deg"] = round(
            sum(r["travel_bearing_deg"] for r in a["lanes"]) / len(a["lanes"]), 1
        )
        a["stop_bar_distance_to_centre_m"] = round(
            sum(r["distance_to_centre_m"] for r in a["lanes"]) / len(a["lanes"]), 1
        )
        a["lane_zone_labels"] = [r["label"] for r in a["lanes"]]

    loops = cfg.get("loops", [])
    by_label = {z.label: z.geo for z in zones}
    ped_labels = [l["label"] for l in loops if l["service"] == "Count" and "Vehicle" not in l["road_user_types"] and len(l["approach"]) == 2]
    jw_labels = [l["label"] for l in loops if l["service"] == "Jaywalking"]
    ped_zones = {k: by_label[k] for k in dict.fromkeys(ped_labels) if k in by_label and k not in jw_labels}
    jw_zones = {k: by_label[k] for k in dict.fromkeys(jw_labels) if k in by_label}
    other = {k: by_label[k] for k in [roles["box"], "PET", *roles["count"].values()] if k in by_label}

    site = {
        "site_id": C.SITE_ID,
        "site_name": C.SITE_NAME,
        "config_label": read_wrapped_json(C.APPLIED_CONFIG_JSON)["config_label"],
        "sensor": {"lat": sensor["latitude"], "lon": sensor["longitude"], "rotation_deg": sensor["rotation"]},
        "intersection_centre": {"lat": lat_c, "lon": lon_c, "source": "centroid of BlueCity 'Intersection' zone"},
        "zone_roles": roles,
        "bbox_400m": bbox_around(lat_c, lon_c, 200.0),
        "bbox_simulation_600m": bbox_around(lat_c, lon_c, 300.0),
        "movements": {
            m: {**v, "turn": C.turn_type(m), "direction": C.approach_direction(m[0])}
            for m, v in pt.movement_phase_map().items()
        },
        "phases": [
            {
                "phase_id": p.phase_id,
                "label": p.label,
                "approach": p.approach,
                "direction": DIRECTION_OF_APPROACH[p.approach],
                "protected": p.protected(),
                "permissive": p.permissive(),
                "regions": p.regions,
            }
            for p in pt.phases
        ],
        "approaches": approaches,
        "crosswalk_corner_zones": ped_zones,
        "jaywalking_zones": jw_zones,
        "other_zones": other,
        "notes": [
            "N/S/E/W are BlueCity positional quadrant labels, not compass bearings.",
            "Lane zone labels: LT left turn, LTS left/through shared, L1/L2 through lanes, RT right turn; "
            "C<n> is the NEMA phase. Lane order in 'lanes' is median (left) to curb (right).",
            "Stop bar per lane = the end of the BlueCity lane zone nearest the intersection centre.",
            "U turns (NN, SS, EE, WW) are not in phase_details.json and not counted; they are 'unserved'.",
        ],
    }
    if write:
        C.DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(C.SITE_JSON, "w", encoding="utf-8") as f:
            json.dump(site, f, indent=1)
    return site


def fetch_basemap(site: dict, half_side_m: float = 130.0, size_px: int = 1800) -> tuple[Path, dict]:
    """Fetch (once) a six inch aerial around the centre; returns the PNG path and its Web Mercator extent."""
    IMAGERY_DIR.mkdir(parents=True, exist_ok=True)
    png = IMAGERY_DIR / f"md_sixinch_{C.NET_STEM}.png"
    meta = IMAGERY_DIR / f"md_sixinch_{C.NET_STEM}.json"
    if png.exists() and meta.exists():
        return png, json.load(open(meta))
    lat, lon = site["intersection_centre"]["lat"], site["intersection_centre"]["lon"]
    x, y = WGS84_TO_WEBMERC.transform(lon, lat)
    # Web Mercator metres are scaled by 1/cos(lat); compensate so the crop is half_side_m on the ground.
    k = 1.0 / math.cos(math.radians(lat))
    ext = {"xmin": x - half_side_m * k, "xmax": x + half_side_m * k, "ymin": y - half_side_m * k, "ymax": y + half_side_m * k}
    url = IMAGERY_URL + "?" + urllib.parse.urlencode(
        {
            "bbox": f"{ext['xmin']},{ext['ymin']},{ext['xmax']},{ext['ymax']}",
            "bboxSR": 3857,
            "imageSR": 3857,
            "size": f"{size_px},{size_px}",
            "format": "png",
            "f": "image",
        }
    )
    data = urllib.request.urlopen(url, timeout=120).read()
    png.write_bytes(data)
    ext["crs"] = "EPSG:3857"
    ext["source"] = "MD iMap SixInch imagery ImageServer exportImage"
    ext["url"] = url
    json.dump(ext, open(meta, "w"), indent=1)
    return png, ext


def plot_zones(site: dict, out: Path | None = None, label_lanes: bool = True) -> Path:
    out = out or (C.FIGURES_DIR / "zones.png")
    C.FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    zones = load_zones()
    png, ext = fetch_basemap(site)
    img = plt.imread(png)
    fig, ax = plt.subplots(figsize=(12, 12), dpi=150)
    ax.imshow(img, extent=(ext["xmin"], ext["xmax"], ext["ymin"], ext["ymax"]))

    def merc(geo):
        return [WGS84_TO_WEBMERC.transform(lon, lat) for lon, lat in geo]

    colors = {"lane": "yellow", "ped": "cyan", "jw": "magenta", "count": "white", "box": "red"}
    for z in zones:
        if not z.geo:
            continue
        xy = merc(z.geo) + [merc(z.geo)[0]]
        xs, ys = zip(*xy)
        if z.is_lane_zone:
            ax.plot(xs, ys, color=colors["lane"], lw=1.2)
            if label_lanes:
                cx, cy = Polygon(merc(z.geo)).centroid.coords[0]
                ax.text(cx, cy, z.label.split("-")[1], color="yellow", fontsize=6, ha="center", va="center",
                        bbox=dict(facecolor="black", alpha=0.4, pad=0.5, lw=0))
        elif z.label in site["crosswalk_corner_zones"]:
            ax.plot(xs, ys, color=colors["ped"], lw=0.8, ls="--")
        elif z.label in site["jaywalking_zones"]:
            ax.plot(xs, ys, color=colors["jw"], lw=0.8, ls=":")
        elif z.label == site["zone_roles"]["box"]:
            ax.plot(xs, ys, color=colors["box"], lw=1.5)
        elif z.label in site["zone_roles"]["count"].values():
            ax.plot(xs, ys, color=colors["count"], lw=0.6, alpha=0.7)
            if not any(q.is_lane_zone for q in zones):
                cx, cy = Polygon(merc(z.geo)).centroid.coords[0]
                ax.text(cx, cy, z.label, color="white", fontsize=7, ha="center", va="center",
                        bbox=dict(facecolor="black", alpha=0.4, pad=0.5, lw=0))
    for d, a in site["approaches"].items():                 # lanes read by a person, where the sensor has no lane zones
        for r in a["lanes"]:
            if r["geo"]:
                continue
            x0, y0 = WGS84_TO_WEBMERC.transform(r["upstream_lon"], r["upstream_lat"])
            x1, y1 = WGS84_TO_WEBMERC.transform(r["stop_bar_lon"], r["stop_bar_lat"])
            ax.plot([x0, x1], [y0, y1], color=colors["lane"], lw=1.0)
            ax.text((x0 + x1) / 2, (y0 + y1) / 2, r["lane"], color="yellow", fontsize=6, ha="center", va="center",
                    bbox=dict(facecolor="black", alpha=0.4, pad=0.5, lw=0))
    for d, a in site["approaches"].items():
        sx, sy = WGS84_TO_WEBMERC.transform(a["stop_bar_centre"]["lon"], a["stop_bar_centre"]["lat"])
        ax.plot(sx, sy, "o", color="red", ms=4)
        ax.text(sx, sy, f" {d} stop bar", color="red", fontsize=7)
    sx, sy = WGS84_TO_WEBMERC.transform(site["sensor"]["lon"], site["sensor"]["lat"])
    ax.plot(sx, sy, "^", color="lime", ms=8)
    ax.text(sx, sy, " sensor", color="lime", fontsize=7)
    ax.set_xlim(ext["xmin"], ext["xmax"])
    ax.set_ylim(ext["ymin"], ext["ymax"])
    ax.set_axis_off()
    ax.set_title(
        "BlueCity zones over MD six inch imagery: lane zones (yellow), crosswalk corners (cyan), "
        "jaywalking (magenta), intersection box (red)",
        fontsize=9,
    )
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)
    return out


if __name__ == "__main__":
    import sys
    if "--check-letters" in sys.argv:                    # python -m twin.network.site --check-letters 2026-04-13 2026-04-17
        i = sys.argv.index("--check-letters")
        res = check_letters(sys.argv[i + 1], sys.argv[i + 2])
        print(json.dumps(res, indent=1))
        said = C.SITE.get("zone_letter_to_movement_letter") or {a: a for a in C.APPROACHES}
        print("site file agrees" if said == res["mapping"] else f"SITE FILE DISAGREES: it says {said}")
        raise SystemExit(0 if said == res["mapping"] else 1)
    s = build_site()
    p = plot_zones(s)
    print("wrote", C.SITE_JSON, "and", p)
    for d, a in s["approaches"].items():
        print(d, a["approach"], a["lane_count"], a["lane_zone_labels"], "bearing", a["travel_bearing_deg"],
              "stop bar", round(a["stop_bar_centre"]["lat"], 6), round(a["stop_bar_centre"]["lon"], 6),
              "dist to centre m", a["stop_bar_distance_to_centre_m"])
