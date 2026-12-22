"""The model held against the field, and a what-if held against the model as it is.

    score(...)          every phase measure of the model's runs against the sensor's feeds of the same days, each with a
                        margin of error that was written down before the days were read (data/final_read_margins.json)
    what_if_report(...) the changed model against the model as it is on the same days and seeds, effect and 95% interval

Both read runs made by `twin.model.simulate`. Nothing here simulates.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from twin import config as C
from twin import model as M
from twin.calibration import margins as MG
from twin.calibration import signal_settings as SS
from twin.calibration import what_if as WI
from twin.demand import evaluate as ev
from twin.metrics import delay as DL
from twin.metrics import red_onset as RO
from twin.signal.programs import NEMA_DEFAULTS

WAIT = "wait of the first in line at the green, s"
NO_WAIT = "greens with no reported wait %"                           # the line was empty when the green started
WAIT_SEEN = "wait of the first in line when a wait is reported, s"     # the same reading with the greens of no reported wait left out, on both sides
SENSOR = ["green occupancy", "start of red occupancy", "split failure %", "greens occupied throughout %", "median green s", "greens per hour", "served in % of cycles"]


def use_field_zones() -> None:
    """Score a phase over the zones the sensor builds its reading from, where the site's file names them."""
    ev.PHASE_ZONES.update(M.site().get("field_zones") or {})


def measures(c: pd.DataFrame, cap: float) -> dict:
    """Day level measures of one phase from its cycle table (one row per red with the green after it)."""
    return {"start of red occupancy": c["ror5"].mean(), "green occupancy": c["gor"].mean(),
            "split failure %": 100 * ((c["gor_prev"] >= 80) & (c["ror5"] >= 80)).mean(),      # a green at least 80% occupied followed by a start of red at least 80% occupied
            "greens occupied throughout %": 100 * (c["gor"] >= RO.FULL).mean(),
            "median green s": c["green"].median(), "greens at the maximum %": 100 * (c["green"] >= cap - 0.5).mean(),
            "occupied seconds of the green, median": (c["gor"] / 100 * c["green"]).median()}


def rows_of(day: str, cyc: dict, greens: pd.DataFrame, seed: int | None = None) -> list[dict]:
    """Every phase measure of one day, from the field's records or from one run."""
    out = []
    first = C.SITE["cycle_phase"]                # the phase served in every cycle, which a cycle is counted by
    share = SS.served_share(greens, first)
    g = greens[greens["hour"].isin(M.HOURS)]
    for ph, nm in M.phase_names().items():
        vals = measures(cyc[ph], NEMA_DEFAULTS["max"][ph])
        vals["greens per hour"] = len(g[g["phase"] == ph]) / len(M.HOURS)
        if ph != first:
            vals["served in % of cycles"] = 100 * share.get(ph, 0.0)
        out += [{"day": day, "seed": seed, "phase": nm, "measure": k, "value": v} for k, v in vals.items()]
    return out


def field_rows(day: str) -> list[dict]:
    names = M.phase_names()
    fc = {ph: RO.field_cycles(C.PHASE_LABELS[ph], [day]) for ph in names}
    rows = [{**r, "source": "field"} for r in rows_of(day, fc, M.obs_greens(day))]
    for ph, nm in names.items():
        w = DL.field_delay(C.PHASE_LABELS[ph], [day])["delay"]
        rows.append({"day": day, "seed": 0, "phase": nm, "measure": WAIT, "value": w.mean(), "source": "field"})
        rows.append({"day": day, "seed": 0, "phase": nm, "measure": WAIT_SEEN, "value": w[w > 0].mean(), "source": "field"})
        rows.append({"day": day, "seed": 0, "phase": nm, "measure": NO_WAIT, "value": 100 * (w <= 0).mean(), "source": "field"})
    return rows


def model_rows(rd: Path, day: str, seed: int, label: str = "model") -> list[dict]:
    names = M.phase_names()
    sim = M.sim_greens(rd)
    occ = ev.zone_occupancy(rd)
    cyc = {ph: RO.model_cycles_from_greens(rd, ph, sim) for ph in names}
    rows = [{**r, "source": label} for r in rows_of(day, cyc, sim, seed)]
    for ph, nm in names.items():
        w = DL.model_delay(rd, ph, sim, occupancy=occ)["first"]
        rows.append({"day": day, "seed": seed, "phase": nm, "measure": WAIT, "value": w.mean(), "source": label})
        rows.append({"day": day, "seed": seed, "phase": nm, "measure": WAIT_SEEN, "value": w[w > 0].mean(), "source": label})
        rows.append({"day": day, "seed": seed, "phase": nm, "measure": NO_WAIT, "value": 100 * (w <= 0).mean(), "source": label})
    return rows


def field_speeds(view: Path, days: list[str]) -> pd.DataFrame:
    f = pd.read_csv(Path(view) / "count_speed_api" / "speed_api_flat.csv", parse_dates=["Timestamp (Local)"])
    f["day"], f["hour"] = f["Timestamp (Local)"].dt.strftime("%Y-%m-%d"), f["Timestamp (Local)"].dt.hour
    f = f[f["day"].isin(days) & f["hour"].isin(M.HOURS)]
    m = f.melt(id_vars=["day", "hour"], value_vars=[c for c in f.columns if c.endswith("(KPH)")], var_name="movement", value_name="field")
    m["movement"] = m["movement"].str.replace(" (KPH)", "", regex=False)
    return m.dropna()


def model_speeds(folder, days: list[str], seeds: list[int]) -> pd.DataFrame:
    rows = []
    for d in days:
        for s in seeds:
            f = M.metrics_file(folder(d, s))
            if f.exists():
                w = pd.read_json(f)
                w = w[(w["measure"] == "speed_kph") & w["hour"].isin(M.HOURS)]
                rows.append(w.assign(day=d, seed=s).rename(columns={"key": "movement", "value": "model"})[["day", "seed", "hour", "movement", "model"]])
    x = pd.concat(rows)
    return x.groupby(["day", "hour", "movement"])["model"].mean().reset_index()


def distance_section(v: pd.DataFrame, margins: list[dict], label: str, spread_file: Path, floors: dict | None = None) -> list[str]:
    """How far each counted measure is from the field, in standard deviations of a field day (the yardstick written
    by `python -m twin spread`): how many are within 1, 2, 3 and 4, and every measure beyond 2 with its distance."""
    sd = pd.DataFrame(json.loads(Path(spread_file).read_text(encoding="utf-8"))["spread"])
    for meas, floor in (floors or {}).items():
        sd.loc[sd["measure"] == meas, "sd"] = sd.loc[sd["measure"] == meas, "sd"].clip(lower=float(floor))
    t = MG.check_spread(v, sd, label, MG.counted(margins, v))
    if not len(t):
        return []
    z = t["z"].abs()
    bands = [("within 1", (z <= 1).sum()), ("1 to 2", ((z > 1) & (z <= 2)).sum()), ("2 to 3", ((z > 2) & (z <= 3)).sum()), ("3 to 4", ((z > 3) & (z <= 4)).sum()), ("beyond 4", (z > 4).sum())]
    out_ = t[z > 2].assign(dist=z[z > 2]).sort_values("dist", ascending=False)
    L = ["## Distance to the field, in standard deviations of a field day", "",
         f"Yardstick `{Path(spread_file).name}`" + (f", floors {floors}" if floors else "") + f". {len(t)} counted measures. "
         f"Within 2: {int((z <= 2).sum())}. Within 3: {int((z <= 3).sum())}. Mean distance {z.mean():.2f}, median {z.median():.2f}.", "",
         "| distance | measures |", "|---|---:|"] + [f"| {a} | {int(b)} |" for a, b in bands] + [""]
    if len(out_):
        L += ["Every measure beyond 2, furthest first:", "",
              out_.assign(percent=100 * out_["gap"] / out_["field"])[["phase", "measure", "field", "model", "gap", "percent", "z"]].round(2).to_markdown(index=False), ""]
    return L


def score(folder, days: list[str], seeds: list[int], view: Path, margins_file: Path, out: Path, label: str = "model",
          spread_file: Path | None = None, floors: dict | None = None) -> str:
    """folder(day, seed) -> run folder. Writes <out>.md, <out>_values.csv, <out>_geh.csv, <out>_speed.csv and returns the text."""
    use_field_zones()
    mg = json.loads(Path(margins_file).read_text(encoding="utf-8"))
    rows, geh, runs, tele = [], [], 0, 0
    for d in days:
        rows += field_rows(d)
    for d in days:
        for s in seeds:
            rd = folder(d, s)
            if not M.done(rd):
                continue
            runs += 1
            rows += model_rows(rd, d, s, label)
            w = pd.read_json(M.metrics_file(rd))
            geh.append(w[w["measure"] == "geh"].assign(day=d, seed=s))
            tele += int(ev.statistics(rd)["teleports"])
    v, g = pd.DataFrame(rows), pd.concat(geh)
    j = field_speeds(view, days).merge(model_speeds(folder, days, seeds), on=["day", "hour", "movement"])
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    v.to_csv(f"{out}_values.csv", index=False)
    g.to_csv(f"{out}_geh.csv", index=False)
    j.to_csv(f"{out}_speed.csv", index=False)

    t = MG.check(v, mg["phase_measures"], label)
    s_ = MG.summary(t)
    gm = g.groupby(["key", "hour"])["value"].mean()         # a movement hour: mean GEH over the days and seeds
    geh_share = 100 * (g["value"] < mg["geh"]["limit"]).mean()
    j = j.assign(err=j["model"] - j["field"])
    sp = j.groupby("movement").apply(lambda x: pd.Series({"field km/h": x["field"].mean(), "model km/h": x["model"].mean(), "bias km/h": x["err"].mean()}), include_groups=False)
    sp["within"] = sp["bias km/h"].abs() <= mg["speed_kph"]
    clean = t[~t["known offset"]]
    L = [f"# {label} against margins stated beforehand: {len(days)} days, 06:00 to 21:59", "",
         f"Days: {', '.join(days)}. View `{Path(view).name}`. Seeds {seeds}, {runs} runs, {tele} teleports.",
         f"Margins: `{Path(margins_file).name}` ({mg.get('status', '')})",
         "A value is the mean over the days. A model's day is the mean of its seeds. Gap: model minus field.", "",
         "## Summary", "",
         f"Phase measures within their margin: {int(clean['within'].sum())} of {len(clean)}. Readings set apart as known offsets of the measurement: {int(t['known offset'].sum())}, "
         f"of which {int(t[t['known offset']]['within'].sum())} within.", "",
         s_.round(2).to_markdown(index=False), "",
         f"Counts: GEH under {mg['geh']['limit']:g} in {geh_share:.1f}% of movement hours of every run (margin {mg['geh']['share_percent']:g}%). "
         f"Worst movement hour on average: {gm.max():.2f}.", "",
         f"Speeds (margin {mg['speed_kph']:g} km/h, the feed's definition is not documented):", "", sp.round(2).to_markdown(), "",
         "## Every phase and measure", "", t.round(2).to_markdown(index=False), ""]
    pd_ = MG.per_day(v, mg["phase_measures"], label)
    iv = MG.intervals(v, mg["phase_measures"], label)
    if len(pd_) > 1 and len(iv):
        ci = iv[~iv["known offset"]]
        n_ = ci["verdict"].value_counts()
        pd_.to_csv(f"{out}_single_days.csv", index=False)
        iv.to_csv(f"{out}_intervals.csv", index=False)
        L += ["## Single days", "",
              f"Each model day against the field of the same day: {pd_['inside'].mean():.1f} of {int(pd_['of'].max())} measures within their margin on average "
              f"({int(pd_['inside'].min())} to {int(pd_['inside'].max())} over {len(pd_)} days).", "",
              pd_.to_markdown(index=False), "",
              "## Mean gap over the days with its 95% interval", "",
              f"Inside when the whole interval is inside the margin: {int(n_.get('inside', 0))}. Outside when the whole interval is outside: {int(n_.get('outside', 0))}. "
              f"Not settled by these days: {int(n_.get('not settled', 0))}. Student's t with the day as the unit, known offsets left out of the counts.", "",
              iv.round(2).to_markdown(index=False), ""]
    if spread_file is not None:
        L += distance_section(v, mg["phase_measures"], label, spread_file, floors)
    text = "\n".join(L)
    Path(f"{out}.md").write_text(text, encoding="utf-8")
    return text


# ------------------------------------------------------------------ what-if
def what_if_values(rd: Path, day: str, seed: int) -> list[dict]:
    """Every measure of one run as rows of day, seed, group, measure, value."""
    names = M.phase_names()
    out = []
    sim = M.sim_greens(rd)
    occ = ev.zone_occupancy(rd)
    cyc = {ph: RO.model_cycles_from_greens(rd, ph, sim) for ph in names}
    for r in rows_of(day, cyc, sim, seed):
        if r["measure"] in SENSOR:
            out.append({"group": r["phase"], "measure": r["measure"], "value": r["value"]})
    for ph, nm in names.items():
        out.append({"group": nm, "measure": WAIT, "value": DL.model_delay(rd, ph, sim, occupancy=occ)["first"].mean()})
    full = pd.read_json(M.metrics_file(rd))
    m = full[full["hour"].isin(M.HOURS)]
    w = m[m["measure"] == "vehicles"].set_index(["key", "hour"])["value"]
    tot_v, tot_loss = 0.0, 0.0
    for meas, lab in (("time_loss_s", "delay per vehicle, s"), ("waiting_s", "time standing per vehicle, s")):
        x = m[m["measure"] == meas].set_index(["key", "hour"])["value"]
        for ph, nm in names.items():
            v, n = x.xs(ph, level="key"), w.xs(ph, level="key").reindex(x.xs(ph, level="key").index)
            out.append({"group": nm, "measure": lab, "value": float((v * n).sum() / n.sum())})
            if meas == "time_loss_s":
                tot_v, tot_loss = tot_v + n.sum(), tot_loss + (v * n).sum()
                out.append({"group": nm, "measure": "vehicles 06 to 21", "value": float(n.sum())})
    out.append({"group": "whole intersection", "measure": "delay per vehicle, s", "value": float(tot_loss / tot_v)})
    out.append({"group": "whole intersection", "measure": "vehicle hours of delay 06 to 21", "value": float(tot_loss / 3600)})
    out.append({"group": "whole intersection", "measure": "emergency braking events", "value": float(full.loc[full["measure"] == "ebrake", "value"].sum())})
    out.append({"group": "whole intersection", "measure": "teleports", "value": float(ev.statistics(rd)["teleports"])})
    c = pd.read_csv(rd / "rlr_crossings.csv")
    c = c[c["hour"].isin(M.HOURS)].copy()
    c["lateness"] = c["lateness"] - np.random.default_rng(1000 + seed).uniform(0, 0.5, len(c))       # a crossing is logged at the end of its step
    c["companion_green"] = M.companion_green(rd, c)
    ar = M.after_red(c)
    for mv in M.monitored_moves():
        out.append({"group": f"movement {mv}", "measure": "entries after the red, % of vehicles", "value": 100 * (ar["movement"] == mv).sum() / max(1, (c["movement"] == mv).sum())})
    out.append({"group": "whole intersection", "measure": "entries after the red per day", "value": float(len(ar))})
    f = rd / "trips.csv.gz"
    if f.exists():          # the spread over drivers, where the run kept one row per vehicle
        out += delay_spread(pd.read_csv(f))
    return [{"day": day, "seed": seed, **r} for r in out]


def delay_spread(trips: pd.DataFrame, long_wait: float = 120.0) -> list[dict]:
    """The spread of delay over the drivers of one run, per phase and for the whole intersection: median, 85th and 95th
    percentile, the longest, and the share of drivers who lost more than `long_wait` seconds (about one cycle)."""
    names = M.phase_names()
    t = trips[trips["hour"].isin(M.HOURS)]
    groups = [(nm, t[t["phase"].astype(str) == ph]) for ph, nm in names.items()] + [("whole intersection", t)]
    out = []
    for nm, g in groups:
        x = g["time_loss"].to_numpy()
        if not len(x):
            continue
        out += [{"group": nm, "measure": "delay of the median driver, s", "value": float(np.percentile(x, 50))},
                {"group": nm, "measure": "delay of the 85th percentile driver, s", "value": float(np.percentile(x, 85))},
                {"group": nm, "measure": "delay of the 95th percentile driver, s", "value": float(np.percentile(x, 95))},
                {"group": nm, "measure": "longest delay, s", "value": float(x.max())},
                {"group": nm, "measure": f"drivers delayed more than {long_wait:.0f} s, %", "value": float(100 * (x > long_wait).mean())}]
    return out


SPREAD = ["delay of the median driver, s", "delay of the 85th percentile driver, s", "delay of the 95th percentile driver, s", "longest delay, s", "drivers delayed more than 120 s, %"]


def _table(e: pd.DataFrame, measure: str) -> list[str]:
    x = e[e["measure"] == measure].copy()
    if x.empty:
        return []
    x["95% interval"] = [f"{lo:+.1f} to {hi:+.1f}" for lo, hi in zip(x["low"], x["high"])]
    x["agreement"] = [f"{k} of {n} days" for k, n in zip(x["days in agreement"], x["days"])]
    x["reading"] = ["clear" if c else "inside the noise" for c in x["clear"]]
    x = x.rename(columns={"group": "", "base": "as it is", "changed": "with the change"})
    return [f"### {measure}", "", x[["", "as it is", "with the change", "effect", "95% interval", "effect %", "agreement", "reading"]].round(1).to_markdown(index=False), ""]


def what_if_report(definition: dict, base_folder, changed_folder, days: list[str], seeds: list[int], out: Path) -> str:
    """definition: {"name", "title", "change"}. base_folder(day, seed), changed_folder(day, seed) -> run folders.
    Writes <out>.md and <out>.csv and returns the text."""
    use_field_zones()
    tabs, missing = {}, []
    for kind, folder in (("base", base_folder), ("changed", changed_folder)):
        rows = []
        for day in days:
            for s in seeds:
                rd = folder(day, s)
                if M.done(rd):
                    rows += what_if_values(rd, day, s)
                else:
                    missing.append(str(rd))
        tabs[kind] = pd.DataFrame(rows)
    e = WI.effect(tabs["base"], tabs["changed"])
    tele = {k: int(v[v["measure"] == "teleports"]["value"].sum()) for k, v in tabs.items()}
    runs = {k: v[["day", "seed"]].drop_duplicates().shape[0] for k, v in tabs.items()}
    L = [f"# What if: {definition.get('title') or definition['name']}", "",
         f"Change: `{json.dumps(definition['change'])}` on `{M.load()['name']}`.",
         f"Days: {', '.join(days)}. Seeds {seeds}. Runs: {runs['base']} as it is, {runs['changed']} with the change. Teleports: {tele['base']} and {tele['changed']}.",
         "Both models see the same traffic and the same random draws. Effect: with the change minus as it is, mean over the days. The interval is 95% over the days.",
         "A row reads `clear` when its interval does not contain zero, and `inside the noise` otherwise.", ""]
    if missing:
        L += [f"MISSING RUNS: {len(missing)}. First: `{missing[0]}`", ""]
    L += ["## 1. Delay, from the trips of the model", "",
          "Delay per vehicle is the time a vehicle lost against driving through unhindered. The sensor cannot measure it. The sensor's own delay is in section 3.", ""]
    for meas in ("delay per vehicle, s", "time standing per vehicle, s", "vehicle hours of delay 06 to 21"):
        L += _table(e, meas)
    spread = [x for meas in SPREAD for x in _table(e, meas)]
    if spread:
        L += ["## 2. The spread over drivers", "",
              "A mean hides the drivers who wait longest. These rows are read from one record per vehicle: the median driver, the 85th and 95th percentile,",
              "the longest delay of the day and the share of drivers who lost more than two minutes.", ""] + spread
    L += ["## 3. What the sensor would report", ""]
    for meas in [WAIT] + SENSOR:
        L += _table(e, meas)
    L += ["## 4. Entries after the red", ""] + _table(e, "entries after the red per day") + _table(e, "entries after the red, % of vehicles") + _table(e, "emergency braking events")
    L += ["Emergency braking is a diagnostic of the simulation and has no field counterpart. It is shown to catch a change that makes the simulation behave",
          "violently. It is not a prediction of braking on the road.", ""]
    text = "\n".join(L)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    Path(f"{out}.md").write_text(text, encoding="utf-8")
    e.to_csv(f"{out}.csv", index=False)
    return text


# ------------------------------------------------------------------ the signal's timers, read from its records
def _shares(g: np.ndarray, spikes: list[float]) -> dict:
    """Share of greens at each spike (within half a second) and in the stretches between them, in %."""
    out, lo = {}, 0.0
    for s in spikes:
        out[f"{lo:g} to {s - 0.5:g} s"] = 100 * ((g >= lo) & (g < s - 0.5)).mean()
        out[f"at {s:g} s"] = 100 * ((g >= s - 0.5) & (g <= s + 0.5)).mean()
        lo = s + 0.5
    out[f"above {lo:g} s"] = 100 * (g > lo).mean()
    return out


def timers(days: list[str], view: Path, out: Path, folder=None, seeds: tuple = (), label: str = "model") -> str:
    """A controller ends a green by a timer (minimum, maximum, pedestrian interval) or by a gap in traffic. A gap can end a
    green at any length. A timer ends it at one exact length, so the timers of a phase show as half second bins that hold
    many more greens than their neighbours (`twin.calibration.signal_settings.timer_spikes`). This lists them per phase
    from the signal records of `days`, and, with `folder(day, seed)`, how the model's greens fall around them."""
    fld = pd.concat([M.obs_greens(d) for d in days])
    fld = fld[fld["hour"].isin(M.HOURS)]
    L = [f"# The signal's timers from its green lengths, {len(days)} days, 06:00 to 21:59", "",
         f"Days: {', '.join(days)}. View `{Path(view).name}`. A spike: a half second bin with at least 1% of the phase's greens and three times the mean of its four neighbours.", ""]
    for ph, nm in M.phase_names().items():
        g = fld[fld["phase"] == ph]["green"].to_numpy(float)
        sp = SS.timer_spikes(g)
        cols = {"field": _shares(g, [s for s, _ in sp])}
        gs = []
        for d in days if folder else []:
            for s in seeds:
                rd = folder(d, s)
                if M.done(rd):
                    x = M.sim_greens(rd)
                    gs.append(x[(x["phase"] == ph) & x["hour"].isin(M.HOURS)]["green"].to_numpy(float))
        if gs:
            cols[label] = _shares(np.concatenate(gs), [s for s, _ in sp])
        t = pd.DataFrame(cols)
        t.loc["sum of absolute gaps to the field"] = [0.0] + [float((t[c] - t["field"]).abs().sum()) for c in t.columns[1:]]
        L += [f"## {nm[0].upper() + nm[1:]}", "", "Spikes of the field (s, % of greens): " + (", ".join(f"{s:g} s ({p:.1f}%)" for s, p in sp) or "none") + ".", "", t.round(1).to_markdown(), ""]
    text = "\n".join(L)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    Path(f"{out}.md").write_text(text, encoding="utf-8")
    return text
