"""Which days of a date range can be used, and for what. Site independent.

    python -m twin days --view <folder> --start 2026-01-05 --end 2026-02-06 [--out days]

For every day of the range, from the counts and the signal records of the view:
    complete    counts in every hour from 06 to 22 and greens of every phase in every one of those hours
    operation   how the signal ran: which phases repeat one green length (at least 90% of their greens within 0.5 s of the
                most frequent one). `actuated` when none does, `fixed` with the list of those that do, `mixed` when a phase
                repeats one length in one four hour block of the day and runs free in another
    kind        weekday, weekend or federal holiday
    ordinary    vehicles and cycles of the day within 25% of the median of the complete days of the same kind and operation
    after an event   within seven days after a day that was not ordinary. Counts come back before the road does (after a
                storm, a Saturday with fewer vehicles showed far more stop line occupancy under the same signal plan)

Days that are complete, ordinary and not mixed are usable. The usable weekdays of the operation with the most of them
are divided in date order: the earlier half for tuning, the later half for the check, so the check is later in time than
everything a setting was chosen on. Every other usable day is listed by kind and operation (a second operation is a
change of plan the model can be asked to reproduce). Writes `data/<out>.json` and `reports/scorecards/<out>.md`. The
calibration plan may name that file (`days_file`) in place of listing its days.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from twin import config as C

HOURS = range(6, 22)
AFTER_EVENT_DAYS = 7


def at_mode(x: pd.Series) -> float:
    """Share of a phase's greens within 0.5 s of its most frequent length (nan with fewer than 10 greens)."""
    x = x.dropna()
    if len(x) < 10:
        return float("nan")
    mode = (x * 2).round().mode().iloc[0] / 2
    return float(((x - mode).abs() <= 0.5).mean())


def fixed_phases(g: pd.DataFrame, phases: list, share: float = 0.9) -> list:
    """Phases that repeat one green length: at least `share` of their greens within 0.5 s of the most frequent length."""
    return [ph for ph in phases if at_mode(g[g["phase"] == ph]["green"]) >= share]


def switched(g: pd.DataFrame, phases: list) -> bool:
    """A phase that repeats one length in one four hour block of the day (90% or more) and runs free in another (60% or
    less): the signal changed its operation during the day."""
    for ph in phases:
        x = g[g["phase"] == ph]
        v = [at_mode(x[(x["hour"] >= a) & (x["hour"] < a + 4)]["green"]) for a in range(HOURS[0], HOURS[-1] + 1, 4)]
        v = [q for q in v if q == q]
        if v and max(v) >= 0.9 and min(v) <= 0.6:
            return True
    return False


def table(start: str, end: str) -> pd.DataFrame:
    from pandas.tseries.holiday import USFederalHolidayCalendar

    from twin import model as M
    from twin.loaders.counts import load_counts
    c = load_counts()
    c = c[c["class_type"].isin(C.VEHICLE_CLASSES) & c["hour"].isin(list(HOURS))]
    mv = [m.lower() for m in C.TURNING_MOVEMENTS]
    holidays = set(USFederalHolidayCalendar().holidays(start=start, end=end).strftime("%Y-%m-%d"))
    phases = list(C.PHASE_IDS.values())
    rows = []
    for d in pd.date_range(start, end).strftime("%Y-%m-%d"):
        cd = c[c["date"] == d]
        r = {"day": d, "kind": "holiday" if d in holidays else ("weekend" if pd.Timestamp(d).dayofweek >= 5 else "weekday"),
             "count hours": int(cd["hour"].nunique()), "vehicles": float(cd[mv].sum().sum())}
        try:
            g = M.obs_greens(d)
            g = g[g["hour"].isin(list(HOURS))]
        except Exception:                                   # no signal records of this day in the view
            g = pd.DataFrame(columns=["phase", "start", "green", "hour"])
        g = g.assign(green=pd.to_numeric(g["green"], errors="coerce").astype(float))      # a day with no record still gets its row
        n = g.groupby(["hour", "phase"]).size().unstack("phase").reindex(index=list(HOURS), columns=phases).fillna(0)
        full = (n > 0).all(axis=1)
        r["signal hours"] = int(full.sum())
        r["cycles"] = float(n.max(axis=1).sum())
        whole = fixed_phases(g, phases)
        r["phases at one green length"] = ", ".join(whole) or "none"
        r["operation"] = "none" if not full.any() else ("mixed" if switched(g, phases) else ("actuated" if not whole else "fixed " + ", ".join(whole)))
        r["complete"] = bool(r["count hours"] == len(HOURS) and r["signal hours"] == len(HOURS))
        rows.append(r)
    t = pd.DataFrame(rows)
    t["ordinary"] = False
    ok = t[t["complete"] & ~t["operation"].isin(["none", "mixed"])]
    for (_kind, _op), g in ok.groupby(["kind", "operation"]):
        dev = pd.concat([(g[k] / g[k].median() - 1).abs() for k in ("vehicles", "cycles")], axis=1).max(axis=1)
        t.loc[g.index, "ordinary"] = dev <= 0.25
        t.loc[g.index, "furthest from the median %"] = (100 * dev).round(1)
    # the week after a day that was far from ordinary (a storm, a closure) is kept apart: traffic counts come back before the road does
    odd = pd.to_datetime(t[t["complete"] & ~t["operation"].isin(["none", "mixed"]) & ~t["ordinary"]]["day"])
    when = pd.to_datetime(t["day"])
    t["after an event"] = [bool(((d - odd).dt.days.between(1, AFTER_EVENT_DAYS)).any()) for d in when]
    t["usable"] = t["complete"] & t["ordinary"] & ~t["after an event"] & ~t["operation"].isin(["none", "mixed"])
    return t


def divide(t: pd.DataFrame) -> dict:
    u = t[t["usable"]]
    wd = u[u["kind"] == "weekday"]
    if wd.empty:
        raise SystemExit("no usable weekday in the range")
    main = wd["operation"].value_counts().idxmax()
    days = sorted(wd[wd["operation"] == main]["day"])
    half = (len(days) + 1) // 2
    other = {}
    for (kind, op), g in u.groupby(["kind", "operation"]):
        if not (kind == "weekday" and op == main):
            other[f"{kind}, {op}"] = sorted(g["day"])
    return {"operation": main, "tuning_days": days[:half], "check_days": days[half:], "other_usable_days": other,
            "left_out": {r["day"]: ("counts or signal records missing" if not r["complete"] else ("signal ran two ways" if r["operation"] == "mixed" else ("not an ordinary day" if not r["ordinary"] else "within a week after a day that was not ordinary")))
                         for _, r in t[~t["usable"]].iterrows()}}


def report(start: str, end: str, out_json: Path, out_md: Path) -> str:
    t = table(start, end)
    d = divide(t)
    d["range"], d["site_id"] = [start, end], C.SITE_ID
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(d, indent=1) + "\n", encoding="utf-8")
    lines = [f"# Days of {start} to {end}: which can be used, and for what", "",
             f"Site `{C.SITE_ID}`. Hours 06 to 22. Rules in `twin/calibration/days.py`.", "",
             f"The signal's usual operation on usable weekdays: **{d['operation']}**.", "",
             f"- Tuning days ({len(d['tuning_days'])}): {', '.join(d['tuning_days'])}",
             f"- Check days ({len(d['check_days'])}): {', '.join(d['check_days']) or 'none'}"]
    lines += [f"- Other usable days, {k} ({len(v)}): {', '.join(v)}" for k, v in d["other_usable_days"].items()]
    lines += [f"- Left out ({len(d['left_out'])}): " + "; ".join(f"{k} ({v})" for k, v in d["left_out"].items()), "",
              t.drop(columns=["usable"]).assign(usable=t["usable"]).to_markdown(index=False), ""]
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines), encoding="utf-8")
    return "\n".join(lines)
