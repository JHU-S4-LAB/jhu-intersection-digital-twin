"""Loader for the BlueCity zone polygons (zone_api/assets/*.json.gz) and applied_config.json loops.

Each asset file: {relation, asset_id, asset: {data: {label, type, ...}}, attributes: {data: [{key, value}]},
                  timeseries_selected_native_series}
Attributes of interest:
    geo_vertices   [[lat, lon], ...]   polygon in WGS84 (latitude first)
    configuration  {name, type, vertices: [{x, y}], min_height, max_height, metadata}   sensor local metres
Zone labels at Lottsford (35 assets):
    Per lane presence zones (stop bar zones, about 18 m long, about 3.3 m apart):
        EB-LT-C1, EB-LTS-C1, EB-L1-C1, EB-L2-C1 (+ EB-L1-C1-copy)   W approach, phase 1
        WB-LT-C2, WB-L1-C2, WB-L2-C2, WB-RT-C2                    E approach, phase 2
        NB-LT-C3, NB-L1-C8, NB-L2-C8, NB-RT-C8                    S approach, phases 3 / 8
        SB-LT-C7, SB-L1-C4, SB-L2-C4, SB-RT-C4                    N approach, phases 7 / 4
    Approach count zones: EB-/WB-/NB-/SB-Vehicle Counts (long polygons covering the whole approach)
    Pedestrian count zones: EBL/EBR/NBL/NBR/WBL/WBR/SBL/SBR-PedCount (crosswalk corners)
    Jaywalking zones: EB-JW, NB-JW, WB-JW, SB-JW
    Intersection (the box) and PET (the whole conflict area)
Zones overlap (count zones contain lane zones); zone totals must never be summed across zones.
The lane zone label encodes the lane: LT = left turn, LTS = left/through shared (EB only),
L1/L2 = through lanes, RT = right turn; C<n> = controller channel = NEMA phase.
applied_config.json 'loops' carry the same polygons in sensor local coordinates with the sign of y
flipped relative to the asset 'configuration.vertices'.
"""
from __future__ import annotations

import gzip
import json
import re
from dataclasses import dataclass
from pathlib import Path

from shapely.geometry import Polygon

from twin import config as C

LANE_ZONE_RE = re.compile(r"^(EB|WB|NB|SB)-(LT|LTS|L1|L2|RT)-C(\d)(-copy)?$")
DIRECTION_TO_APPROACH = {"EB": "W", "WB": "E", "NB": "S", "SB": "N"}


@dataclass
class Zone:
    asset_id: str
    label: str
    zone_type: str
    geo: list[tuple[float, float]]  # (lon, lat)
    local: list[tuple[float, float]]  # sensor local (x, y) metres as stored in the asset configuration

    @property
    def polygon(self) -> Polygon:
        return Polygon(self.geo)

    @property
    def is_lane_zone(self) -> bool:
        return LANE_ZONE_RE.match(self.label) is not None and not self.label.endswith("-copy")

    @property
    def lane_info(self) -> dict | None:
        m = LANE_ZONE_RE.match(self.label)
        if not m:
            return None
        direction, lane, channel, _ = m.groups()
        return {
            "direction": direction,
            "approach": DIRECTION_TO_APPROACH[direction],
            "lane": lane,
            "phase_label": channel,
        }


def load_zones(assets_dir: Path | None = None) -> list[Zone]:
    assets_dir = assets_dir or C.ZONE_ASSETS_DIR
    zones = []
    for path in sorted(assets_dir.glob("*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            d = json.load(f)
        asset = d["asset"]["data"]
        attrs = {a["key"]: a["value"] for a in d["attributes"]["data"]}
        geo = [(float(lon), float(lat)) for lat, lon in attrs.get("geo_vertices", [])]
        cfg = attrs.get("configuration", {}) or {}
        local = [(float(v["x"]), float(v["y"])) for v in cfg.get("vertices", [])]
        zones.append(Zone(d["asset_id"], asset["label"], asset.get("type", ""), geo, local))
    return zones


def lane_zones(zones: list[Zone]) -> list[Zone]:
    return [z for z in zones if z.is_lane_zone]


def zone_by_label(zones: list[Zone], label: str) -> Zone:
    return next(z for z in zones if z.label == label)
