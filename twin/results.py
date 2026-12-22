"""The tests behind an intersection's key results, and the command that works them out again from the store.

    python -m twin [--site <name>] reproduce list              the results of the site, their sets of runs and their sizes
    python -m twin [--site <name>] reproduce <result>          one result
    python -m twin [--site <name>] reproduce all

    --jobs 6            runs side by side (a run takes two to three minutes and 11 to 28 MB of disk)
    --no-run            simulate nothing: work the numbers out from the runs that exist
    --runs-map f.json   {set: "folder/{day}/seed{seed}"} for sets whose runs are kept somewhere else

Everything of one intersection is in its results file, `data/key_results.json`. It has three parts.

`sets`: the sets of runs. For each: the dates of its view, its days, its seeds, the change to the model (a what-if, or
nothing), another model file where the set was run on one, whether positions or one record per vehicle are kept, and
which tables are written from it.

`results`: each key result names one of the tests below and the sets it reads.

    match               one set against the field's normal range: how many measures lie within two standard deviations of
                        a field day, signal measures and traffic measures apart, with the typical error in percent
    change              a real change of the signal: a set under the changed operation and a set under the usual one.
                        For every measure that moved in the field: did the model move the same way, and by how much
    near_miss_change    near misses of the permitted left turns before and after such a change, field and model
    red_entries         vehicles entering after the red on a set of days, field and model, by movement
    options             what-if options on the same days and seeds: near misses, entries after the red and delay, each
                        as an effect with a 95% interval over the days

`expected`: the numbers each result came to when the study was made. Every number is printed beside its expected value,
and the command ends with an error when one differs. SUMO 1.27.1 gives the same run for the same inputs, so the numbers
are expected to agree to the last digit shown.

For every set the command writes a view of its dates from the store unless the view exists, makes the runs that do not
exist, and writes the set's tables to reports/scorecards/reproduce/. No value of a site is written in this module.
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

MODEL = "model"
_KEY: dict = {}


def key() -> dict:
    """The site's results file, read once."""
    if not _KEY:
        from twin import config as C
        _KEY.update(json.loads((C.DATA_DIR / "key_results.json").read_text(encoding="utf-8")))
    return _KEY


def out_dir() -> Path:
    from twin import config as C
    return C.REPORTS_DIR / "scorecards" / "reproduce"


def sets_of(result: dict) -> list[str]:
    """The sets a result reads, in the order they are prepared."""
    names = [result[k] for k in ("set", "changed", "usual", "normal", "near_miss_base", "delay_base") if result.get(k)]
    for o in (result.get("options") or {}).values():
        names += [o[k] for k in ("near_misses", "delay") if o.get(k)]
    return list(dict.fromkeys(names))


def runs_of(st: dict) -> list[tuple[str, int]]:
    return [(d, s) for d in st["days"] for s in (st.get("seeds_of_day") or {}).get(d, st["seeds"])]


def folder_of(name: str, runs_map: dict):
    from twin import config as C
    pattern = runs_map.get(name) or str(C.REPORTS_DIR / "sim_out" / "reproduce" / name / "{day}" / "seed{seed}")
    return lambda day, seed: Path(pattern.format(day=day, seed=seed))


def r0(x: float) -> int:
    """Rounded to a whole number, a half upward (188.5 is 189 also when it is stored as 188.49999999)."""
    return int(np.floor(round(abs(float(x)), 6) + 0.5)) * (1 if x >= 0 else -1)


def plain(v):
    """A number as JSON keeps it: whole numbers without a decimal point."""
    return v if isinstance(v, str) else (int(v) if float(v) == int(float(v)) else float(v))


# ------------------------------------------------------------------ one set: runs and tables (in a process of its own)
def set_tables(name: str, jobs: int, no_run: bool, runs_map: dict) -> None:
    """Runs of one set and its tables. The set's view is named by TWIN_EVIDENCE_VIEW and its model file by TWIN_MODEL."""
    from twin import cli
    from twin import model as M
    from twin import scoring as SCO
    from twin import search as SE
    from twin.calibration import what_if as WI
    from twin.safety import compare as CMP
    st = key()["sets"][name]
    spec = WI.merged(M.load()["spec"], st.get("change") or {})
    folder = folder_of(name, runs_map)
    runs = runs_of(st)
    if not no_run:
        cli._run_all([(spec, s, d, str(folder(d, s)), bool(st.get("trips")), bool(st.get("positions"))) for d, s in runs if not M.done(folder(d, s))], jobs)
    have = [(d, s) for d, s in runs if M.done(folder(d, s))]
    print(f"{name}: {len(have)} of {len(runs)} runs", flush=True)
    out = out_dir()
    out.mkdir(parents=True, exist_ok=True)
    if "measures" in st["tables"]:
        days = st.get("measure_days") or st["days"]
        model, _, _ = SE.model_values(folder, days, st["seeds"], MODEL)
        pd.concat([SE.field_days(days), model]).to_csv(out / f"{name}_values.csv", index=False)
    if "near_misses" in st["tables"]:           # every run that saved positions and has its near miss file
        rows = [CMP.run_pairs(folder(d, s), 2.0, st.get("cut_s")).assign(day=d, seed=s) for d, s in runs if (folder(d, s) / "pet" / "pet_events.csv").exists()]
        pd.concat(rows).to_csv(out / f"{name}_near_misses.csv", index=False)
    if "red_entries" in st["tables"]:
        site = M.site()
        arrow_only = [mv for mv, ph in site["red_running_movements"].items() if ph in set(spec.get("ring", {}).get("protected_only") or [])]
        rows = [M.red_entries(folder(d, s), d, s, tuple(arrow_only)).groupby("movement").size().rename("n").reset_index().assign(day=d, seed=s) for d, s in have]
        pd.concat(rows).to_csv(out / f"{name}_red_entries.csv", index=False)
        if st.get("field_red_entries"):
            from twin.loaders import rlr as RLR
            f = RLR.after_red(st["days"], {site["red_running_movements"][mv]: ph for mv, ph in site["companion_phase"].items()})
            f = f[f["hour"].isin(M.HOURS) & f["movement"].isin(M.monitored_moves())]
            f.groupby(["day", "movement"]).size().rename("n").reset_index().to_csv(out / f"{name}_red_entries_field.csv", index=False)
    if "what_if" in st["tables"]:
        SCO.use_field_zones()
        pd.DataFrame([r for d, s in have for r in SCO.what_if_values(folder(d, s), d, s)]).to_csv(out / f"{name}_whatif_values.csv", index=False)


def prepare(name: str, a) -> None:
    """The view and the tables of one set, each in a process that reads the set's own view and model file."""
    from twin import config as C
    from twin.loaders import evidence_view as EV
    st = key()["sets"][name]
    view = EV.view_dir(C.SITE_ID, *st["view"])
    me = [sys.executable, "-m", "twin.results"]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(C.REPO_ROOT), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)}
    if not (view / "view.json").exists():
        print(f"view {view.name}", flush=True)
        subprocess.run(me + ["_view", *st["view"]], check=True, env=env, cwd=str(C.REPO_ROOT))
    env["TWIN_EVIDENCE_VIEW"] = str(view)
    if st.get("model"):             # a set that was run on another model file of the site
        env["TWIN_MODEL"] = str(C.SITE_ROOT / st["model"])
    cmd = me + ["_set", name, "--jobs", str(a.jobs)] + (["--no-run"] if a.no_run else []) + (["--runs-map", a.runs_map] if a.runs_map else [])
    subprocess.run(cmd, check=True, env=env, cwd=str(C.REPO_ROOT))


# ------------------------------------------------------------------ the tests
def day_means(name: str) -> pd.DataFrame:
    """Mean over the days of every phase and measure, one column per source. A model's day is the mean of its seeds."""
    v = pd.read_csv(out_dir() / f"{name}_values.csv")
    return v.groupby(["source", "phase", "measure", "day"])["value"].mean().groupby(["source", "phase", "measure"]).mean().unstack("source")


def match(res: dict, name: str) -> dict:
    """One set against the field's normal range (the yardstick: the standard deviation of a field day per measure)."""
    from twin import config as C
    from twin import search as SE
    k = key()
    v = pd.read_csv(out_dir() / f"{res['set']}_values.csv")
    sd = SE.read_spread(C.SITE_ROOT / k["yardstick"])
    for meas, floor in (k.get("sd_floor") or {}).items():      # a least standard deviation for a measure the field repeats almost exactly
        sd.loc[sd["measure"] == meas, "sd"] = sd.loc[sd["measure"] == meas, "sd"].clip(lower=float(floor))
    margins = json.loads((C.SITE_ROOT / k["margins"]).read_text(encoding="utf-8"))["phase_measures"]
    t = SE.one(v, sd, margins, MODEL, 2.0)["table"]
    t.assign(percent=100 * t["gap"] / t["field"]).round(3).to_csv(out_dir() / f"{name}.csv", index=False)
    sig = t["measure"].isin(k["signal_measures"])
    pct = (100 * t["gap"] / t["field"]).abs()
    idx = pd.MultiIndex.from_frame(t[["phase", "measure"]])
    day = lambda x: x.groupby(["phase", "measure", "day"])["value"].mean().unstack().loc[idx]  # noqa: E731
    f, m, s = day(v[v["source"] == "field"]), day(v[v["source"] == MODEL]), t["sd"].values[:, None]
    two = np.mean([((f[a] - f[b]).abs().values[:, None] / s <= 2).sum() for a, b in itertools.combinations(f.columns, 2)])
    own = np.mean([((m[a] - f[a]).abs().values[:, None] / s <= 2).sum() for a in f.columns])
    return {"measures inside BlueCity's normal range": f"{int(t['within'].sum())} of {len(t)}",
            "signal measures inside": f"{int(t[sig]['within'].sum())} of {int(sig.sum())}", "signal measures, typical error %": r0(pct[sig].median()),
            "traffic measures inside": f"{int(t[~sig]['within'].sum())} of {int((~sig).sum())}", "traffic measures, typical error %": r0(pct[~sig].median()),
            "all measures, typical error %": r0(pct.median()),
            "measures on which two real days match each other": r0(two), "measures on which the model matches a real day": r0(own)}


def change(res: dict, name: str) -> dict:
    """A real change of the signal. A measure counts when it moved in the field by `moved_by` or more, in its own unit."""
    from twin import scoring as SCO
    k = key()
    a, b = day_means(res["changed"]), day_means(res["usual"])
    t = pd.DataFrame({"road": a["field"] - b["field"], "model": a[MODEL] - b[MODEL]}).dropna()
    t.round(3).to_csv(out_dir() / f"{name}.csv")
    r = t[t.index.get_level_values("measure").isin(k["response_measures"]) & (t["road"].abs() >= float(k.get("moved_by", 2)))]
    x = r["model"] / r["road"]
    w = t.xs(SCO.WAIT, level="measure")
    out = {"measures that moved on the road": len(r), "model moved the same way": f"{int((x > 0).sum())} of {len(r)}",
           "model's change between half and double the road's": int(x.between(0.5, 2).sum()), "model's change within a quarter of the road's": int(x.between(0.75, 1.25).sum()),
           "typical size of the model's change, % of the road's": r0(100 * x.median())}
    for ph in w.index:
        out[f"wait of the first car, {ph}: road change s / model change s"] = f"{r0(w.loc[ph, 'road']):+d} / {r0(w.loc[ph, 'model']):+d}"
    return out


def field_pieces(res: dict) -> pd.DataFrame:
    """The field's near misses between two vehicles, per stored response, from the store. Written once."""
    f = out_dir() / "field_near_miss_pieces.csv"
    if not f.exists():
        from twin import config as C
        from twin.loaders import pet as PET
        out_dir().mkdir(parents=True, exist_ok=True)
        PET.store_pieces(C.SITE_ID, res["window"][0], res["field_until"]).to_csv(f, index=False)
    w = pd.read_csv(f)
    return w[(w["c1"] >= 102) & (w["c2"] >= 102)]          # vehicle classes on both sides


def near_miss_change(res: dict, name: str) -> dict:
    """Near misses of the named pairs before and after a real change of the signal. The field's feed carries no event
    time: a day's count exists only where the day was requested alone, and the changed period is read from the
    responses that cover it."""
    from scipy import stats
    w = field_pieces(res)
    turn = res["turn_name"]
    normal = w[(w["b"] <= res["window"][1]) & ~w["a"].isin(res["faulty_days"])]
    n_days = (pd.Timestamp(res["window"][1]) - pd.Timestamp(res["window"][0])).days + 1 - len(res["faulty_days"])
    out = {"BlueCity near misses a day, all": r0(normal["n"].sum() / n_days),
           f"of them with the {turn} turn": r0(normal[normal["pair"].str.contains(res["turn"])]["n"].sum() / n_days),
           f"of them the {turn} against oncoming traffic": r0(normal[normal["pair"].isin(res["both_orders"])]["n"].sum() / n_days)}
    single = normal[normal["a"] == normal["b"]]
    dow = pd.to_datetime(single["a"]).dt.dayofweek
    sp, fx = pd.read_csv(out_dir() / f"{res['normal']}_near_misses.csv"), pd.read_csv(out_dir() / f"{res['changed']}_near_misses.csv")

    def model(t: pd.DataFrame, days: list, pair: str) -> pd.DataFrame:
        """Per day of `days`: near misses of the pair over the day and before the cut, mean over the seeds."""
        q = t[t["day"].isin(days)]
        runs = q[["day", "seed"]].drop_duplicates()
        q = (q if pair == "all" else q[q["pair"] == pair]).groupby(["day", "seed"])[["n", "early"]].sum()
        return q.reindex(pd.MultiIndex.from_frame(runs), fill_value=0).groupby("day").mean()

    wk, cw = res["changed_weekdays"], res["changed_week"]
    rows = []
    for p in [*res["pairs"], "all"]:
        sel = single if p == "all" else single[single["pair"] == p]
        fd, fe = sel[dow.loc[sel.index] < 5].groupby("a")["n"].sum(), sel[dow.loc[sel.index] >= 5].groupby("a")["n"].sum()
        raw = w if p == "all" else w[w["pair"] == p]
        a, b, c = model(sp, res["weekdays"], p), model(sp, res["weekend"], p), model(fx, sorted(fx["day"].unique()), p)
        if p != "all":          # the weekdays of the changed period: whole days plus the part of the last day before the signal went back
            eq = len(pd.date_range(*wk["whole_days"])) + a["early"].sum() / a["n"].sum()
            f1, m1 = raw[raw["a"] == wk["piece"]]["n"].sum(), c.loc[wk["whole_days"][0]:wk["whole_days"][1], "n"].sum() + c.loc[wk["part_day"], "early"]
            fr, mr = f1 / (fd.mean() * eq), m1 / (a["n"].mean() * eq)
            h = stats.t.ppf(0.975, len(fd) - 1) * fr * np.sqrt((fd.std() / fd.mean()) ** 2 * (1 / len(fd) + 1 / eq))
            rows.append({"comparison": "weekdays of the changed period", "pair": res["pairs"][p], "BlueCity normal, a weekday": fd.mean(), "BlueCity changed, a weekday": f1 / eq,
                         "BlueCity change %": 100 * (fr - 1), "low %": 100 * (fr - h - 1), "high %": 100 * (fr + h - 1),
                         "model normal, a weekday": a["n"].mean(), "model changed, a weekday": m1 / eq, "model change %": 100 * (mr - 1)})
        f3, m3 = raw[raw["a"] == cw[0]]["n"].sum(), c.loc[cw[0]:cw[1], "n"].sum()          # the whole first week, weekend included
        fb, mb = 5 * fd.mean() + 2 * fe.mean(), 5 * a["n"].mean() + 2 * b["n"].mean()
        h3 = stats.t.ppf(0.975, len(fd) - 1) * f3 / fb * (fd.std() / fd.mean()) * np.sqrt(1 / (len(fd) + len(fe)) + 1 / 7)
        rows.append({"comparison": "first week of the changed period", "pair": res["pairs"].get(p, "every pair"), "BlueCity normal, a weekday": fb / 7, "BlueCity changed, a weekday": f3 / 7,
                     "BlueCity change %": 100 * (f3 / fb - 1), "low %": 100 * (f3 / fb - h3 - 1), "high %": 100 * (f3 / fb + h3 - 1),
                     "model normal, a weekday": mb / 7, "model changed, a weekday": m3 / 7, "model change %": 100 * (m3 / mb - 1)})
    t = pd.DataFrame(rows)
    t.round(2).to_csv(out_dir() / f"{name}.csv", index=False)
    for _, r in t.iterrows():
        if r["comparison"].startswith("weekdays"):
            out[f"{r['pair']}, normal signal: BlueCity a weekday / model a weekday"] = f"{r0(r['BlueCity normal, a weekday'])} / {r0(r['model normal, a weekday'])}"
        out[f"{r['pair']}, {r['comparison']}: BlueCity change % / model change %"] = f"{r['BlueCity change %']:+.1f} / {r['model change %']:+.1f}"
    return out


def red_entries(res: dict, name: str) -> dict:
    """Vehicles entering after the red on the days of one set, the field's records against the model, by movement."""
    st = key()["sets"][res["set"]]
    f = pd.read_csv(out_dir() / f"{res['set']}_red_entries_field.csv").groupby("movement")["n"].sum() / len(st["days"])
    m = pd.read_csv(out_dir() / f"{res['set']}_red_entries.csv")
    m = m.groupby("movement")["n"].sum() / m[["day", "seed"]].drop_duplicates().shape[0]
    t = pd.DataFrame({"BlueCity, a day": f, "model, a day": m}).fillna(0)
    t.round(2).to_csv(out_dir() / f"{name}.csv")
    us, turn = res["turn"], res["turn_name"]
    return {"vehicles entering on red a day, BlueCity": round(float(f.sum()), 1), "vehicles entering on red a day, model": round(float(m.sum()), 1),
            "model against BlueCity %": round(100 * (m.sum() / f.sum() - 1), 1),
            f"{turn}, BlueCity / model": f"{f[us]:.1f} / {m[us]:.1f}", f"{turn}, model against BlueCity %": round(100 * (m[us] / f[us] - 1), 1)}


def options(res: dict, name: str) -> dict:
    """What-if options against the model as it is, on the same days and seeds."""
    from scipy import stats

    from twin.calibration import what_if as WI
    groups = {"every pair": lambda p: p == p, res["pair_name"]: lambda p: p == res["pair"]}
    out, rows = {}, []
    base_nm, base_red = pd.read_csv(out_dir() / f"{res['near_miss_base']}_near_misses.csv"), pd.read_csv(out_dir() / f"{res['near_miss_base']}_red_entries.csv")
    base_wi = pd.read_csv(out_dir() / f"{res['delay_base']}_whatif_values.csv")

    def effect(b: pd.Series, c: pd.Series) -> tuple:
        """Mean over the days of changed minus base, with a 95% interval over the days, all in % of the base."""
        e = c - b
        h = stats.t.ppf(0.975, len(e) - 1) * e.std() / len(e) ** 0.5
        return 100 * e.mean() / b.mean(), 100 * (e.mean() - h) / b.mean(), 100 * (e.mean() + h) / b.mean()

    for label, o in res["options"].items():
        ch = pd.read_csv(out_dir() / f"{o['near_misses']}_near_misses.csv")
        pairs = ch[["day", "seed"]].drop_duplicates()
        for g, sel in groups.items():           # every run with the option beside the run of the same day and seed without it
            tot = lambda t: t[sel(t["pair"])].groupby(["day", "seed"])["n"].sum().reindex(pd.MultiIndex.from_frame(pairs), fill_value=0).groupby("day").mean()  # noqa: E731
            e, lo, hi = effect(tot(base_nm), tot(ch))
            rows.append({"option": label, "measure": f"near misses, {g}", "pairs of runs": len(pairs), "effect %": e, "low %": lo, "high %": hi})
            if g == "every pair":
                out[f"{label}, near misses, {len(pairs)} pairs of runs: effect % (95% interval)"] = f"{e:+.1f} ({lo:+.1f} to {hi:+.1f})"
        red = pd.read_csv(out_dir() / f"{o['near_misses']}_red_entries.csv")
        tot = lambda t: t[t["seed"].isin(res["red_entry_seeds"])].groupby("day")["n"].sum()  # noqa: E731
        e, lo, hi = effect(tot(base_red).reindex(tot(red).index), tot(red))          # the days that have the option
        rows.append({"option": label, "measure": "vehicles entering on red, every movement", "pairs of runs": len(tot(red)), "effect %": e, "low %": lo, "high %": hi})
        out[f"{label}, vehicles entering on red: effect % (95% interval)"] = f"{e:+.1f} ({lo:+.1f} to {hi:+.1f})"
        d = WI.effect(base_wi, pd.read_csv(out_dir() / f"{o['delay']}_whatif_values.csv"))
        d = d[d["measure"] == "delay per vehicle, s"].set_index("group")
        for g in (res["delay_group"], "whole intersection"):
            rows.append({"option": label, "measure": f"delay per vehicle, {g}, s", "pairs of runs": int(d.loc[g, "days"]), "effect": d.loc[g, "effect"], "low": d.loc[g, "low"], "high": d.loc[g, "high"]})
            out[f"{label}, delay per vehicle, {g}: effect s"] = f"{d.loc[g, 'effect']:+.1f}"
    pd.DataFrame(rows).round(3).to_csv(out_dir() / f"{name}.csv", index=False)
    return out


TESTS = {"match": match, "change": change, "near_miss_change": near_miss_change, "red_entries": red_entries, "options": options}


def show(name: str, got: dict) -> int:
    exp = key().get("expected", {}).get(name) or {}
    got = {k: plain(v) for k, v in got.items()}
    same = lambda e, v: e == v if isinstance(e, str) or isinstance(v, str) else abs(float(e) - float(v)) < 1e-9  # noqa: E731
    rows = [{"number": k, "reproduced": v, "expected": exp.get(k, ""), "same": "" if k not in exp else ("yes" if same(exp[k], v) else "NO")} for k, v in got.items()]
    t = pd.DataFrame(rows)
    out_dir().mkdir(parents=True, exist_ok=True)
    (out_dir() / f"{name}.md").write_text(f"# {name}\n\n" + t.astype(str).to_markdown(index=False) + "\n", encoding="utf-8")
    (out_dir() / f"{name}.json").write_text(json.dumps(got, indent=1) + "\n", encoding="utf-8")
    print(f"\n== {name}\n" + t.astype(str).to_string(index=False), flush=True)
    return int((t["same"] == "NO").sum()) + sum(k not in got for k in exp)


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) > 1 and argv[0] == "--site":       # the intersection of a repository that holds several
        os.environ["TWIN_SITE"] = argv[1]
        argv = argv[2:]
    for v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(v, "1")
    ap = argparse.ArgumentParser(prog="python -m twin reproduce", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("result", help="a result of the site's file, or: all, list")
    ap.add_argument("args", nargs="*")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--no-run", action="store_true")
    ap.add_argument("--runs-map", default=None)
    a = ap.parse_args(argv)
    if a.result == "_view":
        from twin import config as C
        from twin.loaders import evidence_view as EV
        print(EV.materialize(C.SITE_ID, a.args[0], a.args[1]))
        return
    if a.result == "_set":
        set_tables(a.args[0], a.jobs, a.no_run, json.loads(Path(a.runs_map).read_text(encoding="utf-8")) if a.runs_map else {})
        return
    k = key()
    if a.result == "list":
        for name, res in k["results"].items():
            sets = sets_of(res)
            print(f"{name} ({res['test']}): {sum(len(runs_of(k['sets'][s])) for s in sets)} runs. {res.get('question', '')}")
            for s in sets:
                st = k["sets"][s]
                print(f"    {s}: {len(runs_of(st))} runs, view {st['view'][0]} to {st['view'][1]}. {st['what']}")
        return
    if a.result != "all" and a.result not in k["results"]:
        raise SystemExit(f"No result named {a.result}. This site has: {', '.join(k['results'])}.")
    todo = list(k["results"]) if a.result == "all" else [a.result]
    done, bad = set(), 0
    for name in todo:
        res = k["results"][name]
        for s in sets_of(res):
            if s not in done:
                prepare(s, a)
                done.add(s)
        bad += show(name, TESTS[res["test"]](res, name))
    stored = sum(len(k.get("expected", {}).get(name) or {}) for name in todo)
    print(f"\n{bad} numbers differ from the expected ones" if bad else ("\nevery number agrees with the expected one" if stored else "\nno expected numbers are stored for this yet"))
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
