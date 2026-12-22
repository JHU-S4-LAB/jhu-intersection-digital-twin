"""Write an evidence view: a folder in the layout of the pipeline's evidence folder, filled from its store.

The loaders, the demand builder and the scoring scripts were written against one folder of raw feeds
(`twin.config.EVIDENCE_DIR`). A view gives them the same files for another date range or another site without a
second copy of the code: only the days asked for are written, gzipped, and every file can be rebuilt from the store.

    python -m twin.loaders.evidence_view --start 2026-10-05 --end 2026-10-23
    set TWIN_EVIDENCE_VIEW=<the folder printed>          then run any script as usual

Written: raw_api/<kind>_phase_<label>_<id>.json.gz for the per phase feeds, count_speed_api/count_api_flat.csv,
count_speed_api/speed_api_flat.csv and view.json (site, range, offset of the hour labels). Zone outlines, phase
details and the applied configuration are static and stay with `EVIDENCE_DIR`.
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

import pandas as pd

from twin import config as C
from twin.loaders import counts as K
from twin.loaders import pipeline_store as S

# per phase feeds and the field that holds each record's local time
PHASE_FEEDS = {"phase_interval": "cycle_start", "split_failure": "cycle_start", "occupancy_ratio": "phase_start_local",
               "simple_delay": "phase_start_local", "rlr": "timestamp_enter_local"}


def view_dir(site_id: str, start: str, end: str) -> Path:
    return C.DATA_DIR / "evidence_views" / f"{site_id}_{start}_to_{end}"


def _phase_records(site_id: str, kind: str, phase_id: int, start: str, end: str) -> list[dict]:
    key = S.phase_keys(site_id, kind).get(phase_id)
    rows = S.records(site_id, key, start, end) if key else []
    batch = f"{kind}_phase_batch"                 # some feeds are stored as one response for all phases
    if batch in set(S.feeds(site_id)["feed"]):
        seen = {json.dumps(r, sort_keys=True) for r in rows}
        for r in S.records(site_id, batch, start, end):
            if r.get("phase_id", r.get("phase")) == phase_id and json.dumps(r, sort_keys=True) not in seen:
                rows.append(r)
    return rows


def materialize(site_id: str, start: str, end: str, phases: dict[int, str] | None = None, dest: Path | None = None) -> Path:
    phases = phases or C.PHASE_IDS
    dest = dest or view_dir(site_id, start, end)
    (dest / "raw_api").mkdir(parents=True, exist_ok=True)
    (dest / "count_speed_api").mkdir(parents=True, exist_ok=True)
    info = {"site_id": site_id, "start": start, "end": end, "records": {}}
    for kind, tcol in PHASE_FEEDS.items():
        for pid, label in phases.items():
            rows = [r for r in _phase_records(site_id, kind, pid, start, end) if start <= str(r.get(tcol, ""))[:10] <= end]
            rows.sort(key=lambda r: str(r.get(tcol, "")))
            with gzip.open(dest / "raw_api" / f"{kind}_phase_{label}_{pid}.json.gz", "wt", encoding="utf-8") as f:
                json.dump({"ok": True, "status": 200, "data": rows}, f)
            info["records"][f"{kind}_{label}"] = len(rows)
    cnt = K.store_counts(site_id, start, end)
    offsets = sorted(set(cnt["utc_offset_h"].dropna()))
    if len(offsets) != 1:
        raise ValueError(f"the count labels of {start} to {end} carry more than one offset ({offsets}); choose a range fetched in one pull")
    info["label_utc_offset_h"] = offsets[0]
    sign = "-" if offsets[0] < 0 else "+"
    out = cnt.drop(columns=["hour", "date", "utc_offset_h"]).copy()
    for c in K.MOVEMENT_COLUMNS + [x for x in C.CROSSING_COLUMNS]:
        if c not in out:
            out[c] = 0.0
    out["timestamp"] = out["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S") + f"{sign}{abs(int(offsets[0])):02d}:00"
    out.to_csv(dest / "count_speed_api" / "count_api_flat.csv", index=False)
    info["records"]["count_hours"] = int(cnt["timestamp"].nunique())
    sp = {}
    for block in S.records(site_id, "speed", start, end):
        for stamp, v in (block.get("values") or {}).items():
            sp[stamp[:19]] = v
    sp = pd.DataFrame.from_dict(sp, orient="index").sort_index()
    sp = sp[(sp.index.str[:10] >= start) & (sp.index.str[:10] <= end)]
    sp.columns = [f"{c} (KPH)" for c in sp.columns]
    sp.index.name = "Timestamp (Local)"
    sp[sorted(sp.columns)].to_csv(dest / "count_speed_api" / "speed_api_flat.csv")
    info["records"]["speed_hours"] = len(sp)
    (dest / "view.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    return dest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=C.SITE_ID)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    a = ap.parse_args()
    d = materialize(a.site, a.start, a.end)
    print(d)
    print(json.dumps(json.loads((d / "view.json").read_text(encoding="utf-8")), indent=1))
