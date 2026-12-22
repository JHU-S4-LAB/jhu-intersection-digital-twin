"""Read BlueCity feeds straight from the acquisition pipeline's PostgreSQL store, for any site it holds.

The pipeline (`jhu-lidar-analytics-pipeline`) saves every response of a pull as a compressed chunk in PostgreSQL
and deletes the expanded raw files once its report is built. A response lands first in the holding table
`collector_chunks`. When the run completes it is also filed in `api_chunks` (payload in `api_payload_blobs`).
This module reads both in memory, so no raw files have to be kept on disk and a run whose report step failed
is still readable. Every connection is opened read only.

    feeds(site_id)                                  what the store holds for a site: feed key, first day, last day, chunks
    records(site_id, key, start, end)               the records of one feed over a date range, duplicates removed
    phase_feed(site_id, kind, phase_id, start, end) the same for a per phase feed, e.g. kind "occupancy_ratio"

The store location is `TWIN_STORE_URL` in the environment, else the pipeline's local development cluster.
That cluster has to be running before any read.
"""
from __future__ import annotations

import json
import os
import zlib
from datetime import date
from typing import Any, Iterator

import pandas as pd

DEFAULT_URL = "postgresql://postgres@127.0.0.1:55432/bluecity"


def store_url() -> str:
    return os.environ.get("TWIN_STORE_URL", DEFAULT_URL)


def connect():
    import psycopg
    return psycopg.connect(store_url(), connect_timeout=15,
                           options="-c client_encoding=UTF8 -c default_transaction_read_only=on")


# Both places a response can be, as (site_id, key, first day, last day). `api_chunks` is filled when a run completes.
# `collector_chunks` is the holding table every response lands in first, so it also has the runs whose report failed.
_DATED = r"start_date ~ '^\d{4}-\d\d-\d\d' and end_date ~ '^\d{4}-\d\d-\d\d'"
_RANGES = f"""(select site_id, endpoint_key as k, range_start as a, range_end as b from api_chunks
               where range_start > date '2000-01-01'
               union all
               select site_id, endpoint_name, left(start_date, 10)::date, left(end_date, 10)::date from collector_chunks
               where {_DATED}) u"""


def sites() -> pd.DataFrame:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(f"""select u.site_id, max(s.site_name), min(u.a), max(u.b) from {_RANGES}
                        left join sites s using (site_id) group by 1 order by 1""")
        return pd.DataFrame(cur.fetchall(), columns=["site_id", "site_name", "first", "last"])


def feeds(site_id: str) -> pd.DataFrame:
    """One row per feed key of a site (zone feeds excluded): first and last day requested and number of chunks."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(f"""select k, min(a), max(b), count(*) from {_RANGES}
                        where site_id=%s and k not like 'zone_%%' group by 1 order by 1""", (site_id,))
        return pd.DataFrame(cur.fetchall(), columns=["feed", "first", "last", "chunks"])


def phase_keys(site_id: str, kind: str) -> dict[int, str]:
    """Feed keys of a per phase feed, by BlueCity phase id: {1367: 'occupancy_ratio_phase_1_1367', ...}."""
    f = feeds(site_id)["feed"]
    return {int(k.rsplit("_", 1)[1]): k for k in f if k.startswith(kind + "_phase_") and k.rsplit("_", 1)[1].isdigit()}


def _payload_rows(decoded: Any) -> list:
    """The record list inside one stored response. Responses are wrapped as {"ok", "status", "data": ...}."""
    d = decoded.get("data", decoded) if isinstance(decoded, dict) else decoded
    if isinstance(d, dict):
        for k in ("data", "records", "results", "items"):
            if isinstance(d.get(k), list):
                return d[k]
        return [d]
    return d if isinstance(d, list) else []


def _decode(packed: Any) -> Any:
    raw = bytes(packed)
    try:
        raw = zlib.decompress(raw)
    except zlib.error:
        pass
    return json.loads(raw.decode("utf-8"))


def chunks(site_id: str, key: str, start: str | date | None = None, end: str | date | None = None) -> Iterator[tuple[date, date, Any]]:
    """Decoded responses of one feed whose requested range overlaps [start, end].

    Responses of completed runs come first, oldest first. Then come the responses still in the holding table
    whose range no completed chunk covers, which is how a run that downloaded everything and failed later is read.
    """
    q = """select c.range_start, c.range_end, coalesce(c.payload, b.payload) from api_chunks c
           left join api_payload_blobs b using (api_payload_blob_id)
           where c.site_id=%s and c.endpoint_key=%s and c.response_status between 200 and 299"""
    held = f"""select left(start_date, 10)::date, left(end_date, 10)::date, payload from collector_chunks
               where site_id=%s and endpoint_name=%s and status between 200 and 299 and {_DATED}"""
    par: list[Any] = [site_id, key]
    if start is not None:
        q += " and c.range_end >= %s"
        held += " and left(end_date, 10) >= %s"
        par.append(str(start)[:10])
    if end is not None:
        q += " and c.range_start <= %s"
        held += " and left(start_date, 10) <= %s"
        par.append(str(end)[:10])
    done: list[tuple[date, date]] = []
    with connect() as conn, conn.cursor() as cur:
        cur.execute(q + " order by c.range_start, c.range_end, c.chunk_id", par)
        for a, b, packed in cur:
            if packed is None:
                continue
            done.append((a, b))
            yield a, b, _decode(packed)
        cur.execute(held + " order by 1, 2", par)
        for a, b, packed in cur:
            if packed is None or any(ca <= a and b <= cb for ca, cb in done):
                continue
            yield a, b, _decode(packed)


def records(site_id: str, key: str, start: str | date | None = None, end: str | date | None = None) -> list[dict]:
    """Records of one feed over a date range. Pulls made at different times overlap, so identical records are kept once."""
    seen: set[str] = set()
    out: list[dict] = []
    for _, _, decoded in chunks(site_id, key, start, end):
        for r in _payload_rows(decoded):
            s = json.dumps(r, sort_keys=True)
            if s not in seen:
                seen.add(s)
                out.append(r)
    return out


def phase_feed(site_id: str, kind: str, phase_id: int, start: str | date | None = None, end: str | date | None = None) -> pd.DataFrame:
    """A per phase feed as a table, e.g. phase_feed(site, 'occupancy_ratio', 1367, '2026-07-01', '2026-11-13')."""
    key = phase_keys(site_id, kind).get(phase_id)
    return pd.DataFrame(records(site_id, key, start, end)) if key else pd.DataFrame()


def coverage(site_id: str, kind: str, time_column: str, start: str | date | None = None, end: str | date | None = None) -> pd.DataFrame:
    """Per phase of a per phase feed: records, first day, last day and number of days that have data."""
    rows = []
    for pid, key in sorted(phase_keys(site_id, kind).items()):
        df = pd.DataFrame(records(site_id, key, start, end))
        if df.empty or time_column not in df:
            rows.append({"phase_id": pid, "records": 0, "first": None, "last": None, "days": 0})
            continue
        t = pd.to_datetime(df[time_column].astype(str).str.rstrip("Z"), format="ISO8601", errors="coerce").dropna()
        rows.append({"phase_id": pid, "records": len(df), "first": t.min().date(), "last": t.max().date(), "days": t.dt.date.nunique()})
    return pd.DataFrame(rows)
