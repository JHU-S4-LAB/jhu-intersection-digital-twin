"""Nothing of one intersection is written in the package: it is read from the `site` block of the model's settings file."""
import json
import re
from pathlib import Path

from twin import config as C
from twin.demand import evaluate as ev
from twin.demand import lane_use as LU
from twin.signal import programs as PR

PKG = Path(C.__file__).resolve().parent


def test_the_code_reads_its_site_values_from_the_settings_file():
    site = json.loads((C.DATA_DIR / "model.json").read_text(encoding="utf-8"))["site"]
    assert C.SITE_NAME == site["name"] and C.PHASE_IDS == {int(k): v for k, v in site["phase_ids"].items()}
    assert PR.PROTECTED == site["protected"] and PR.PERMISSIVE == site["permissive"] and PR.RIGHT_ON_RED == set(site["right_on_red"])
    assert PR.NEMA_DEFAULTS == site["signal_defaults"] and PR.NEMA_ORDER == site["phase_order"]
    assert PR.RING_GROUPS == site["ring_groups"] and PR.RING_TOGETHER == site["ring_together"]
    assert ev.PHASE_ZONES == site["phase_zones"] and LU.LANE_ORDER == site["lane_order"]


def test_no_site_id_or_edge_of_the_site_is_written_in_the_code():
    model = json.loads((C.DATA_DIR / "model.json").read_text(encoding="utf-8"))
    edges = {v[0] for v in model["site"]["approach_lanes"].values()}
    words = [re.escape(model["site_id"]), re.escape(model["site_id"].lower().replace("-", "_"))] + [re.escape(e.split("#")[0]) for e in edges]
    hits = []
    for f in PKG.rglob("*.py"):
        code = "\n".join(line.split("#")[0] for line in f.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith(('"', "'")))
        hits += [f"{f.name}: {m.group(0)}" for m in re.finditer("|".join(words), code)]
    assert not hits, hits
