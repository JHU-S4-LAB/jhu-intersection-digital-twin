"""The commands of the twin.

    python -m twin view   --start 2026-10-05 --end 2026-10-23
        Write the sensor's feeds of a date range from the acquisition pipeline's store into a folder (an evidence view).

    python -m twin run    --view <folder> --days 2026-10-05,2026-10-06 [--seeds 42,43,44] [--jobs 6] [--trips] [--positions]
        Run the model of record (data/model.json) on days of the view. One folder per day and seed.

    python -m twin score  --view <folder> --days ... [--seeds ...] [--margins data/final_read_margins.json] [--out score]
        Hold those runs against the sensor's feeds of the same days, each measure with its margin of error.

    python -m twin whatif run    --view <folder> --days ... --name arrow_15 --title "northbound left arrow up to 15 s" \
                                 --change "{\\"ring\\": {\\"max\\": {\\"3\\": 15}}}" [--seeds ...] [--jobs 6] [--trips]
    python -m twin whatif report --view <folder> --days ... --name arrow_15
        Run the model with one stated change on the same days and seeds, and report the effect of the change with a 95%
        interval over the days. The definition is kept in data/what_if/<name>.json.

    python -m twin timers --view <folder> --days ... [--out timers]
        Read the signal's timers (minimum, maximum, pedestrian interval) from where its green lengths pile up in the
        signal records, and show how the model's greens fall around them when runs of those days exist.

    python -m twin yellow --view <folder> --days ... --seeds 42,43 --key <name> [--rounds 4]
        Fit the stop-or-go curves at the yellow to the site's red light feed, round by round (reports/scorecards/yellow_fit.md).
    python -m twin days --view <folder> --start 2026-01-05 --end 2026-02-06
        Screen the days of a range (records complete, how the signal ran, ordinary day or not) and divide the usable
        weekdays into tuning and check days (data/days.json, reports/scorecards/days.md).
    python -m twin calibrate --view <folder> --plan data/calibration_plan.json
        The whole calibration from a plan file: the steps, the adoption rule and one read on the check days. Writes the
        calibrated settings to a model file of their own and reports/scorecards/calibration.md.
    python -m twin field  --view <folder> --days ... --out fall
        Write the field's value of every phase measure on each day (reports/scorecards/<out>_field_days.csv).
    python -m twin spread --tables a.csv,b.csv --out data/day_spread.json [--note "..."]
        Write the yardstick once: the standard deviation of each phase measure over the days of those tables.

    python -m twin search run   --view <folder> --days ... [--round 1] [--only name,name] [--jobs 6]
    python -m twin search board --view <folder> --days ... [--spread data/day_spread.json] [--out search_leaderboard]
    python -m twin search check --view <folder> --days ... --seeds 42,...,51 --only <name> [--out search_seed_check]
        Run the candidates declared in data/search/candidates.json (the model with a stated change, each with the
        statistic it is meant to move) and hold them against the model as it is in units of the field's day to day spread.

    python -m twin reproduce list | <result> | all [--jobs 6] [--no-run]
        Work a key result of the site out again from the store: views, runs, both sides, numbers (twin/results.py).

In a repository that holds several intersections under `sites/`, name one first: `python -m twin --site <name> <command> ...`.
The view supplies the counts, the lane entries and the signal records of the days. Every worker runs its numerical
library on one thread, since many runs at once otherwise reserve tens of GB of memory.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
if len(sys.argv) > 2 and sys.argv[1] == "--site":       # python -m twin --site <name> <command> ...: the intersection of a repository that holds several
    os.environ["TWIN_SITE"] = sys.argv[2]
    del sys.argv[1:3]
if "--view" in sys.argv:        # the view is read when twin.config is imported, so it is set before any import of the package
    os.environ["TWIN_EVIDENCE_VIEW"] = str(Path(sys.argv[sys.argv.index("--view") + 1]).resolve())

import argparse  # noqa: E402
import json  # noqa: E402
from concurrent.futures import ProcessPoolExecutor  # noqa: E402


def slug(text: str) -> str:
    return text.replace(" ", "_").replace(",", "")


def runs_root() -> Path:
    from twin import config as C
    return C.REPORTS_DIR / "sim_out"


def run_folder() -> str:
    """`run_folder` of the model file, or nothing. A model that names one keeps its runs, its what-if runs and its
    cached scores apart from those of the model before it."""
    from twin import model as M
    return M.load().get("run_folder") or ""


def base_folder(day: str, seed: int) -> Path:
    from twin import model as M
    return runs_root() / "runs" / (run_folder() or slug(M.load()["name"])) / day / f"seed{seed}"


def changed_folder(name: str):
    sub = run_folder()
    return lambda day, seed: runs_root() / "what_if" / sub / name / day / f"seed{seed}"


def search_cache() -> Path:
    from twin import config as C
    return C.REPORTS_DIR / "scorecards" / "search_cache" / run_folder()


def _job(j):
    from twin import model as M
    spec, seed, day, out, trips, fcd = j
    M.simulate(spec, seed, day, Path(out), trips_table=trips, fcd=fcd)
    return (Path(out).parts[-3], day, seed)


def _run_all(todo: list, jobs: int) -> None:
    print(f"{len(todo)} runs", flush=True)
    if not todo:
        return
    from twin import model as M
    for key in {json.dumps(j[0].get("net"), sort_keys=True) for j in todo}:      # shared network copies are written once, before runs start side by side
        if key != "null":
            M.net_variant({"net": json.loads(key)})
    with ProcessPoolExecutor(max_workers=max(1, min(jobs, len(todo)))) as ex:
        for i, r in enumerate(ex.map(_job, todo)):
            print(f"{i + 1}/{len(todo)} {r}", flush=True)


def _todo(spec: dict, folder, a) -> list:
    from twin import model as M
    return [(spec, s, d, str(folder(d, s)), a.trips, a.positions) for d in a.days for s in a.seeds if not M.done(folder(d, s))]


def cmd_view(a) -> None:
    from twin import config as C
    from twin.loaders import evidence_view as EV
    print(EV.materialize(a.site or C.SITE_ID, a.start, a.end))


def cmd_run(a) -> None:
    from twin import model as M
    _run_all(_todo(M.load()["spec"], base_folder, a), a.jobs)


def cmd_score(a) -> None:
    from twin import config as C
    from twin import model as M
    from twin import scoring as SCO
    floors = {k: float(x) for k, x in (item.split("=") for item in (a.sd_floor or "").split(";") if item)}
    print(SCO.score(base_folder, a.days, a.seeds, Path(a.view), Path(a.margins or C.DATA_DIR / "final_read_margins.json"),
                    C.REPORTS_DIR / "scorecards" / a.out, label=M.load()["name"], spread_file=Path(a.spread) if a.spread else None, floors=floors))


def cmd_timers(a) -> None:
    from twin import config as C
    from twin import model as M
    from twin import scoring as SCO
    print(SCO.timers(a.days, Path(a.view), C.REPORTS_DIR / "scorecards" / a.out, folder=base_folder, seeds=tuple(a.seeds), label=M.load()["name"]))


def _definition(a) -> dict:
    from twin import config as C
    defs = C.DATA_DIR / "what_if"
    defs.mkdir(parents=True, exist_ok=True)
    f = defs / f"{a.name}.json"
    if a.change is not None:
        new = {"name": a.name, "title": a.title or a.name, "change": json.loads(a.change)}
        if f.exists() and json.loads(f.read_text(encoding="utf-8"))["change"] != new["change"]:
            raise SystemExit(f"{f} already holds another change under this name. Pick another name.")
        f.write_text(json.dumps(new, indent=1) + "\n", encoding="utf-8")
    if not f.exists():
        raise SystemExit(f"No what-if named {a.name}. Give --change the first time a name is used.")
    return json.loads(f.read_text(encoding="utf-8"))


def cmd_whatif(a) -> None:
    from twin import config as C
    from twin import model as M
    from twin import scoring as SCO
    from twin.calibration import what_if as WI
    d = _definition(a)
    if a.action == "run":
        base = M.load()["spec"]
        _run_all(_todo(base, base_folder, a) + _todo(WI.merged(base, d["change"]), changed_folder(d["name"]), a), a.jobs)
    else:
        print(SCO.what_if_report(d, base_folder, changed_folder(d["name"]), a.days, a.seeds, C.REPORTS_DIR / "scorecards" / f"what_if_{d['name']}"))


def cmd_field(a) -> None:
    from twin import config as C
    from twin import search as SE
    out = C.REPORTS_DIR / "scorecards" / f"{a.out}_field_days.csv"
    v = SE.field_days(a.days)
    v.to_csv(out, index=False)
    print(f"{v['day'].nunique()} days -> {out}")


def cmd_spread(a) -> None:
    from twin import search as SE
    s = SE.write_spread([Path(t) for t in a.tables.split(",")], Path(a.out), a.note)
    print(s.round(3).to_string())


def search_folder(c: dict):
    """Where a candidate's runs are. `folder` names runs that already existed, relative to the runs root."""
    if c.get("folder"):
        return lambda day, seed: runs_root() / c["folder"] / day / f"seed{seed}"
    return changed_folder(f"search_{c['name']}")


def cmd_search(a) -> None:
    from twin import config as C
    from twin import model as M
    from twin import search as SE
    from twin.calibration import what_if as WI
    cands = SE.candidates(C.DATA_DIR / "search" / "candidates.json")
    if a.round is not None:
        cands = [c for c in cands if c.get("round") == a.round]
    if a.only:
        cands = [c for c in cands if c["name"] in a.only.split(",")]
    if a.action == "run":
        base = M.load()["spec"]
        todo = _todo(base, base_folder, a)
        for c in cands:
            todo += _todo(WI.merged(base, c["change"]), search_folder(c), a)
        _run_all(todo, a.jobs)
    elif a.action == "pool":
        if len(cands) != 1 or not a.tags:
            raise SystemExit("name one candidate with --only and the cache tags with --tags")
        print(SE.pooled_check(cands[0]["name"], a.tags.split(","), Path(a.spread or C.DATA_DIR / "day_spread.json"),
                              Path(a.margins or C.DATA_DIR / "final_read_margins.json"), C.REPORTS_DIR / "scorecards" / a.out,
                              search_cache(), rule=a.rule))
    elif a.action == "check":
        if len(cands) != 1:
            raise SystemExit("name one candidate with --only")
        print(SE.seeds_check(cands[0], base_folder, search_folder, a.days, a.seeds, Path(a.spread or C.DATA_DIR / "day_spread.json"),
                             Path(a.margins or C.DATA_DIR / "final_read_margins.json"), C.REPORTS_DIR / "scorecards" / a.out,
                             search_cache()))
    else:
        print(SE.board(cands, base_folder, search_folder, a.days, a.seeds, Path(a.spread or C.DATA_DIR / "day_spread.json"),
                       Path(a.margins or C.DATA_DIR / "final_read_margins.json"), C.REPORTS_DIR / "scorecards" / a.out,
                       search_cache()))


def cmd_yellow(a) -> None:
    """Fit the stop-or-go curves of this site to its red light feed (twin/calibration/stop_or_go.py)."""
    from twin import config as C
    from twin import model as M
    from twin.calibration import stop_or_go as SG
    from twin.calibration import what_if as WI
    from twin.signal import programs as PR
    M.register_types()
    move_phase = dict(M.site()["red_running_movements"])
    y = PR.NEMA_DEFAULTS["yellow"]
    yellow_of_phase = (lambda ph: y.get(ph, y["default"])) if isinstance(y, dict) else (lambda ph: y)
    main_y = max(yellow_of_phase(ph) for ph in move_phase.values())

    def yellow_of(group: str) -> float:
        return float(yellow_of_phase(move_phase[group.split()[1]])) if group.startswith("car ") else float(main_y)

    def run_round(name: str) -> list:
        folder = changed_folder(f"yellow_{name}")
        _run_all(_todo(WI.merged(M.load()["spec"], {"sog": name}), folder, a), a.jobs)
        return [folder(d, s) for d in a.days for s in a.seeds if M.done(folder(d, s))]

    print(SG.fit(a.key, a.days, a.seeds, a.rounds, move_phase, yellow_of, run_round, C.DATA_DIR / "stop_or_go_fit.json", C.REPORTS_DIR / "scorecards" / a.out))


def cmd_days(a) -> None:
    from twin import config as C
    from twin.calibration import days as DY
    print(DY.report(a.start, a.end, C.DATA_DIR / f"{a.out}.json", C.REPORTS_DIR / "scorecards" / f"{a.out}.md"))


def cmd_calibrate(a) -> None:
    """The whole calibration of a site from its plan file (twin/calibration/procedure.py)."""
    from twin import config as C
    from twin import model as M
    from twin.calibration import procedure as PRO

    def runner(pairs: list, days: list, seeds: list) -> None:
        todo = [(spec, s, d, str(folder(d, s)), False, False) for spec, folder in pairs for d in days for s in seeds if not M.done(folder(d, s))]
        _run_all(todo, a.jobs)

    print(PRO.calibrate(Path(a.plan), runner, changed_folder, C.REPORTS_DIR / "scorecards" / a.out))


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "reproduce":
        from twin import results
        results.main(sys.argv[2:])
        return
    days = lambda s: s.split(",")                       # noqa: E731
    seeds = lambda s: [int(x) for x in s.split(",")]    # noqa: E731
    ap = argparse.ArgumentParser(prog="python -m twin", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("view")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--site", default=None)
    p.set_defaults(fn=cmd_view)

    def common(p):
        p.add_argument("--view", required=True)
        p.add_argument("--days", required=True, type=days)
        p.add_argument("--seeds", default="42,43,44", type=seeds)
        p.add_argument("--jobs", type=int, default=6)
        p.add_argument("--trips", action="store_true", help="keep one row per vehicle (trips.csv.gz), for the spread of delay over drivers")
        p.add_argument("--positions", action="store_true", help="save positions inside the junction and write the near misses of each run")

    p = sub.add_parser("run")
    common(p)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("score")
    common(p)
    p.add_argument("--margins", default=None)
    p.add_argument("--spread", default=None, help="the yardstick of `python -m twin spread`: adds how far every measure is from the field in standard deviations of a field day")
    p.add_argument("--sd-floor", default=None, help="least standard deviation of a measure, e.g. \"median green s=0.25\"")
    p.add_argument("--out", default="score")
    p.set_defaults(fn=cmd_score)

    p = sub.add_parser("timers")
    common(p)
    p.add_argument("--out", default="timers")
    p.set_defaults(fn=cmd_timers)

    p = sub.add_parser("whatif")
    p.add_argument("action", choices=["run", "report"])
    common(p)
    p.add_argument("--name", required=True, help="short name of the what-if, used for its files")
    p.add_argument("--title", default=None)
    p.add_argument("--change", default=None, help="JSON of the settings the change replaces. Needed the first time a name is used")
    p.set_defaults(fn=cmd_whatif)

    p = sub.add_parser("yellow")
    common(p)
    p.add_argument("--key", required=True, help="name of the curve set, stored round by round in data/stop_or_go_fit.json")
    p.add_argument("--rounds", type=int, default=4)
    p.add_argument("--out", default="yellow_fit")
    p.set_defaults(fn=cmd_yellow)

    p = sub.add_parser("days")
    p.add_argument("--view", required=True)
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--out", default="days")
    p.set_defaults(fn=cmd_days)

    p = sub.add_parser("calibrate")
    p.add_argument("--view", required=True)
    p.add_argument("--plan", required=True, help="the calibration plan: days, yardstick, steps (twin/calibration/procedure.py)")
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--out", default="calibration")
    p.set_defaults(fn=cmd_calibrate)

    p = sub.add_parser("field")
    p.add_argument("--view", required=True)
    p.add_argument("--days", required=True, type=days)
    p.add_argument("--out", default="field")
    p.set_defaults(fn=cmd_field)

    p = sub.add_parser("spread")
    p.add_argument("--tables", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--note", default="")
    p.set_defaults(fn=cmd_spread)

    p = sub.add_parser("search")
    p.add_argument("action", choices=["run", "board", "check", "pool"])
    common(p)
    p.add_argument("--round", type=int, default=None)
    p.add_argument("--only", default=None)
    p.add_argument("--spread", default=None)
    p.add_argument("--margins", default=None)
    p.add_argument("--tags", default=None, help="pool: cache tags of the views already scored with board, separated by commas")
    p.add_argument("--rule", default="harm", choices=["harm", "final"], help="pool: harm is the check on days already read, final is the rule of the final read")
    p.add_argument("--out", default="search_leaderboard")
    p.set_defaults(fn=cmd_search)

    a = ap.parse_args()
    a.fn(a)
