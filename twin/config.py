"""Project configuration: site id, paths to the read only pipeline data, output dirs.

Everything path-like lives here so a later week never hardcodes a path.
The pipeline folder is READ ONLY. Nothing in this package may write there.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

# Repository paths
REPO_ROOT = Path(__file__).resolve().parents[1]


def _site_root() -> Path:
    """The folder of the intersection in use: its `data`, `net` and `reports`. A repository that holds one intersection
    keeps them at its root. A repository that holds several keeps each under `sites/<name>`, and TWIN_SITE (or
    `--site <name>` as the first option of a command) names the one to use, by that name or by a path."""
    name = os.environ.get("TWIN_SITE")
    if not name:
        if not (REPO_ROOT / "data").is_dir() and (REPO_ROOT / "sites").is_dir():
            sites = ", ".join(sorted(p.name for p in (REPO_ROOT / "sites").iterdir() if p.is_dir()))
            raise SystemExit(f"Name the intersection: --site <name> as the first option, or the variable TWIN_SITE. Here: {sites}.")
        return REPO_ROOT
    return REPO_ROOT / "sites" / name if (REPO_ROOT / "sites" / name).is_dir() else Path(name).resolve()


SITE_ROOT = _site_root()
DATA_DIR = SITE_ROOT / "data"

# Everything that is of one intersection is read from the settings file of its model (`site` in data/model.json, or the
# file TWIN_MODEL names). No value of a site is written in the code.
_MODEL = json.loads(Path(os.environ.get("TWIN_MODEL") or DATA_DIR / "model.json").read_text(encoding="utf-8"))
SITE = _MODEL["site"]
SITE_ID = _MODEL["site_id"]
SITE_NAME = SITE["name"]
SITE_TIMEZONE = "US/Eastern"  # count CSV wall clock carries a fixed -04:00 suffix
STUDY_START = "2026-01-01"
STUDY_END = "2026-06-30"

# Sensor position from applied_config.json (config_data.sensor); rotation 180.
SENSOR_LAT = SITE["sensor"]["lat"]
SENSOR_LON = SITE["sensor"]["lon"]
OSM_DIR = DATA_DIR / "osm"
NET_DIR = SITE_ROOT / "net"
PLAIN_DIR = NET_DIR / "plain"
REPORTS_DIR = SITE_ROOT / "reports"
FIGURES_DIR = SITE_ROOT / "figures"
DOCS_DIR = REPO_ROOT / "docs"

# A site may hold a second reading of its lanes beside the first (another model file named by TWIN_MODEL, with its own
# network, corrections, audit and geometry file names under `files`). Without those names the usual ones apply.
SITE_JSON = DATA_DIR / SITE["files"].get("site", "site.json")
CORRECTIONS_JSON = SITE_ROOT / "net" / "plain" / SITE["files"].get("corrections", "corrections.json")
NET_AUDIT_JSON = SITE_ROOT / "reports" / SITE["files"].get("audit", "net_audit_final.json")
OSM_FILE = OSM_DIR / SITE["files"]["osm"]
NET_RAW = NET_DIR / SITE["files"]["net_raw"]
NET_FINAL = NET_DIR / SITE["files"]["net"]
NET_STEM = SITE["files"]["net"].split(".")[0]          # the name the site's network files start with
DETECTORS_ADD = NET_DIR / "detectors.add.xml"

# Read only pipeline data (never modified, never imported as code). Where the acquisition pipeline's folder is on this
# machine: the environment variable TWIN_PIPELINE_ROOT, or "pipeline_root" in data/local.json (a file that is not
# shared), or a folder named pipeline_data beside this package.
_LOCAL = json.loads((DATA_DIR / "local.json").read_text(encoding="utf-8")) if (DATA_DIR / "local.json").exists() else {}
PIPELINE_ROOT = Path(os.environ.get("TWIN_PIPELINE_ROOT") or os.environ.get("LOTTSFORD_PIPELINE_ROOT") or _LOCAL.get("pipeline_root") or REPO_ROOT / "pipeline_data")
# The folder of the pipeline that holds the site's zone outlines, phase table and sensor configuration: the one the site
# file names under the pipeline folder, or the folder TWIN_EVIDENCE_DIR names when a pipeline run wrote it elsewhere.
EVIDENCE_DIR = Path(os.environ["TWIN_EVIDENCE_DIR"]) if os.environ.get("TWIN_EVIDENCE_DIR") else PIPELINE_ROOT / SITE["evidence_folder"]
# An evidence view is a folder in the same layout, written from the acquisition pipeline's store for another date
# range or site (`twin/loaders/evidence_view.py`). When TWIN_EVIDENCE_VIEW names one, the dated feeds (counts,
# speeds, per phase feeds) and every cache of them come from the view. Zone outlines stay with EVIDENCE_DIR.
EVIDENCE_VIEW = Path(os.environ["TWIN_EVIDENCE_VIEW"]) if os.environ.get("TWIN_EVIDENCE_VIEW") else None
_DATED_DIR = EVIDENCE_VIEW or EVIDENCE_DIR
_VIEW_INFO = json.loads((EVIDENCE_VIEW / "view.json").read_text(encoding="utf-8")) if EVIDENCE_VIEW and (EVIDENCE_VIEW / "view.json").exists() else {}
# The feeds label their hours with a fixed offset from UTC that depends on when they were fetched: -4 for the
# six-month folder (fetched in summer), -5 for a pull made in winter time. Not the same as local time all year.
LABEL_UTC_OFFSET_H = float(_VIEW_INFO.get("label_utc_offset_h", -4))
CACHE_DIR = (EVIDENCE_VIEW / "cache") if EVIDENCE_VIEW else DATA_DIR / "cache"
SIM_CACHE_DIR = (EVIDENCE_VIEW / "cache") if EVIDENCE_VIEW else REPORTS_DIR / "sim_out" / "cache"
RAW_API_DIR = _DATED_DIR / "raw_api"
COUNT_SPEED_DIR = _DATED_DIR / "count_speed_api"
ZONE_ASSETS_DIR = EVIDENCE_DIR / "zone_api" / "assets"
QUALITY_DIR = EVIDENCE_DIR / "quality"
ANALYSIS_DIR = PIPELINE_ROOT / SITE.get("analysis_folder", "")

PHASE_DETAILS_JSON = EVIDENCE_DIR / "raw_api" / "phase_details.json"       # static, same for every view of the site
APPLIED_CONFIG_JSON = EVIDENCE_DIR / "raw_api" / "applied_config.json"
COUNT_CSV = COUNT_SPEED_DIR / "count_api_flat.csv"
SPEED_CSV = COUNT_SPEED_DIR / "speed_api_flat.csv"
SPEED_JSON = RAW_API_DIR / "speed.json"
PET_HEATMAP_JSON = RAW_API_DIR / "pet_heatmap.json"
PET_HEATMAP_1S_JSON = RAW_API_DIR / "pet_heatmap_1s.json"
PET_RATE_VRU_JSON = RAW_API_DIR / "pet_rate_conflict_type_1.json"
PET_RATE_VEH_JSON = RAW_API_DIR / "pet_rate_conflict_type_3.json"
OCW_JSON = RAW_API_DIR / "jaywalking_ocw.json"

# Phases: BlueCity phase_id -> NEMA phase label, from phase_details.json
PHASE_IDS = {int(k): v for k, v in SITE["phase_ids"].items()}
PHASE_LABELS = {v: k for k, v in PHASE_IDS.items()}


def phase_file(kind: str, phase_id: int) -> Path:
    """Path of a per phase raw feed, e.g. phase_file('phase_interval', 1374)."""
    label = PHASE_IDS[phase_id]
    return RAW_API_DIR / f"{kind}_phase_{label}_{phase_id}.json"


# Movement algebra (positional quadrant letters, not compass; see FIELD_REFERENCE.md)
APPROACHES = ("N", "E", "S", "W")
OPPOSITE = {"N": "S", "S": "N", "E": "W", "W": "E"}
# Clockwise order N -> E -> S -> W. Heading after entering from X is OPPOSITE[X].
_CW = {"N": "E", "E": "S", "S": "W", "W": "N"}

TURNING_MOVEMENTS = [a + b for a in APPROACHES for b in APPROACHES if a != b]  # 12
U_TURNS = [a + a for a in APPROACHES]  # 4
ALL_MOVEMENTS = TURNING_MOVEMENTS + U_TURNS  # 16
CROSSING_COLUMNS = ["nrl", "nlr", "erl", "elr", "srl", "slr", "wrl", "wlr"]
VEHICLE_CLASSES = ["Passenger Vehicle", "Truck", "Bus"]
VRU_CLASSES = ["Pedestrian", "Bicycle"]

# 400 m bounding box around the intersection is computed in twin.network.site


def turn_type(movement: str) -> str:
    """Return 'through', 'left', 'right' or 'uturn' for a two letter movement code."""
    origin, dest = movement[0], movement[1]
    if origin == dest:
        return "uturn"
    heading = OPPOSITE[origin]
    if dest == heading:
        return "through"
    if _CW[heading] == dest:
        return "right"
    return "left"


def approach_direction(origin: str) -> str:
    """Traffic entering from approach X travels toward OPPOSITE[X]: 'S' -> 'NB'."""
    return OPPOSITE[origin] + "B"


def opposing_through(movement: str) -> str:
    """The through movement a left turn crosses: SW -> NS."""
    origin = movement[0]
    return OPPOSITE[origin] + origin
