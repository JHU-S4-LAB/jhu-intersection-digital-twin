"""Download the OSM extract for the site bounding box via Overpass to the file the site names (`files.osm`).

Uses the 600 m simulation box (300 m half side) so approaches of 200 to 300 m exist for boundary
effects. Plain urllib against the public Overpass API. The response size is printed and the query is
saved beside the extract. A reply with no road in it (an error page) is refused, and when every Overpass server fails
the same box is asked of the OpenStreetMap map call.
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twin import config as C  # noqa: E402

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
OSM_MAP_CALL = "https://api.openstreetmap.org/api/0.6/map?bbox={west},{south},{east},{north}"
AGENT = {"User-Agent": "intersection-twin/1.0 (university research)"}


def build_query(bbox: dict) -> str:
    s, w, n, e = bbox["south"], bbox["west"], bbox["north"], bbox["east"]
    # Ways in the box with their nodes, plus turn restriction relations on those ways, as OSM XML for
    # netconvert. Route relations are deliberately excluded (they drag in member ways far outside).
    return f"""
[out:xml][timeout:120];
way({s},{w},{n},{e});
(._;>;);
out meta;
rel(bw)["type"="restriction"];
out meta;
"""


def main() -> int:
    site = json.load(open(C.SITE_JSON))
    bbox = site["bbox_simulation_600m"]
    query = build_query(bbox)
    C.OSM_DIR.mkdir(parents=True, exist_ok=True)
    data = None
    for ep in OVERPASS_ENDPOINTS:
        try:
            req = urllib.request.Request(
                ep,
                data=urllib.parse.urlencode({"data": query}).encode(),
                headers={**AGENT, "Content-Type": "application/x-www-form-urlencoded"},
            )
            got = urllib.request.urlopen(req, timeout=180).read()
            if b"<way" not in got:
                raise ValueError(f"reply of {len(got)} bytes holds no road")
            data = got
            print("fetched from", ep, len(data), "bytes")
            break
        except Exception as exc:  # noqa: BLE001
            print("failed", ep, exc, file=sys.stderr)
    if data is None:
        try:
            url = OSM_MAP_CALL.format(**bbox)
            got = urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=180).read()
            if b"<way" not in got:
                raise ValueError(f"reply of {len(got)} bytes holds no road")
            data = got
            print("fetched from the OpenStreetMap map call", len(data), "bytes")
        except Exception as exc:  # noqa: BLE001
            print("failed the OpenStreetMap map call", exc, file=sys.stderr)
    if data is None:
        return 1
    C.OSM_FILE.write_bytes(data)
    (C.OSM_DIR / "overpass_query.txt").write_text(query)
    print("wrote", C.OSM_FILE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
