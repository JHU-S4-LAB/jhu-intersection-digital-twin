"""Per lane zone telemetry: vehicles entering each BlueCity lane zone every 5 minutes.

Source: zone_api/assets/*.json.gz -> timeseries_selected_native_series.data.{VEHICLE, LARGE_VEHICLE}; each point
is {ts (UTC ms), value: "[...15 numbers...]"}; index 6 = objects entering the zone in the 5 minute interval
(decoded 2026-10-01; the meaning of the other fields is not documented).
Timestamps are converted to the label clock of the evidence in use (`twin.config.LABEL_UTC_OFFSET_H`, UTC-4 for
the six-month folder) so they line up with the count file. With an evidence view the table is built from the store.
Zone totals exceed movement counts by 10 to 25% (lane changers are counted twice): compare lane SHARES only.
Zone polygons were re-saved on 2026-03-26; lane zones before that date may have had different outlines.
"""
from __future__ import annotations

import gzip
import json
import pickle

import pandas as pd

from twin import config as C
from twin.loaders.zones import LANE_ZONE_RE

CACHE = C.SIM_CACHE_DIR / "lane_zone_entries.pkl"


def load_lane_entries(refresh: bool = False) -> pd.DataFrame:
    """Columns: t (label clock, 5 min bins), zone (e.g. 'NB-LT'), direction, lane, entries (vehicles + large)."""
    if CACHE.exists() and not refresh:
        return pickle.load(open(CACHE, "rb"))
    if C.EVIDENCE_VIEW is not None:              # another date range or site: the same table from the pipeline's store
        out = _entries_from_store(C._VIEW_INFO["site_id"], C._VIEW_INFO["start"], C._VIEW_INFO["end"])
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        pickle.dump(out, open(CACHE, "wb"))
        return out
    frames = []
    for path in sorted(C.ZONE_ASSETS_DIR.glob("*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            d = json.load(f)
        label = d["asset"]["data"]["label"]
        m = LANE_ZONE_RE.match(label)
        if not m or label.endswith("-copy"):
            continue
        direction, lane = m.group(1), m.group(2)
        data = d["timeseries_selected_native_series"]["data"]
        tot = None
        for key in ("VEHICLE", "LARGE_VEHICLE"):
            rows = data.get(key) or []
            s = pd.Series(
                [json.loads(r["value"])[6] for r in rows],
                index=pd.to_datetime([r["ts"] for r in rows], unit="ms") + pd.Timedelta(hours=C.LABEL_UTC_OFFSET_H),
                dtype=float,
            )
            s = s[~s.index.duplicated()]
            tot = s if tot is None else tot.add(s, fill_value=0)
        frames.append(pd.DataFrame({"t": tot.index, "zone": f"{direction}-{lane}", "direction": direction,
                                    "lane": lane, "entries": tot.values}))
    out = pd.concat(frames, ignore_index=True)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    pickle.dump(out, open(CACHE, "wb"))
    return out


def _entries_from_store(site_id: str, start: str, end: str) -> pd.DataFrame:
    """The lane entries table of `load_lane_entries` for a date range, from the zone series in the pipeline's store."""
    from twin.loaders import pipeline_store as S
    labels = {}
    with S.connect() as conn, conn.cursor() as cur:
        cur.execute("""select k, payload from (select endpoint_key k, coalesce(c.payload, b.payload) payload from api_chunks c
                       left join api_payload_blobs b using (api_payload_blob_id) where c.site_id=%s and c.endpoint_key like 'zone_metadata:attributes:%%'
                       union all select endpoint_name, payload from collector_chunks where site_id=%s and endpoint_name like 'zone_metadata:attributes:%%') u""",
                    (site_id, site_id))
        for k, packed in cur.fetchall():
            d = S._decode(packed)
            for a in (d.get("data", d) if isinstance(d, dict) else d):
                if a.get("key") == "name":
                    labels[k.split(":")[-1]] = a["value"]
    frames = []
    for asset, label in sorted(labels.items(), key=lambda kv: kv[1]):
        m = LANE_ZONE_RE.match(label)
        if not m or label.endswith("-copy"):
            continue
        tot = None
        vals: dict[str, dict] = {"VEHICLE": {}, "LARGE_VEHICLE": {}}
        for _, _, d in S.chunks(site_id, f"zone_timeseries:{asset}", start, end):
            d = d.get("data", d) if isinstance(d, dict) and "data" in d else d
            for key in vals:
                for r in (d.get(key) or []) if isinstance(d, dict) else []:
                    v = r["value"]
                    vals[key][r["ts"]] = (json.loads(v) if isinstance(v, str) else v)[6]
        for key in vals:
            s = pd.Series(vals[key], dtype=float)
            s.index = pd.to_datetime(s.index, unit="ms") + pd.Timedelta(hours=C.LABEL_UTC_OFFSET_H)
            tot = s if tot is None else tot.add(s, fill_value=0)
        tot = tot[(tot.index >= pd.Timestamp(start)) & (tot.index < pd.Timestamp(end) + pd.Timedelta(days=1))].sort_index()
        frames.append(pd.DataFrame({"t": tot.index, "zone": f"{m.group(1)}-{m.group(2)}", "direction": m.group(1),
                                    "lane": m.group(2), "entries": tot.values}))
    if not frames:                  # the sensor of this site has no zone per lane: no entries, and arrivals are spread evenly in the hour
        return pd.DataFrame({"t": pd.to_datetime([]), "zone": [], "direction": [], "lane": [], "entries": []})
    return pd.concat(frames, ignore_index=True)


def lane_shares(entries: pd.DataFrame, day: str, hours: range = range(6, 20)) -> pd.DataFrame:
    """Share of each approach's lane zone entries per lane for one day and hour window."""
    d = entries[(entries["t"].dt.strftime("%Y-%m-%d") == day) & entries["t"].dt.hour.isin(list(hours))]
    tot = d.groupby(["direction", "lane"])["entries"].sum().rename("entries").reset_index()
    tot["share"] = tot["entries"] / tot.groupby("direction")["entries"].transform("sum")
    return tot
