"""The calibration of a site as one procedure, run from a plan file. Site independent.

    python -m twin calibrate --view <folder> --plan data/calibration_plan.json [--jobs 12]

The plan names the tuning days, the check days, the yardstick (the field's own day to day spread, `python -m twin
spread`) and the steps. Nothing is chosen by a person while it runs.

Steps, in the order of the plan:
    {"kind": "yellow", "key": name, "rounds": n}
        Stop or go at the yellow fitted to the site's red light feed (twin/calibration/stop_or_go.py). The round with the
        smallest gap in entries around the start of red is adopted.
    {"kind": "one_setting", "name": text, "target": T, "options": [change, change, ...]}
        One setting matched to the one statistic it produces. The model as it stands and each option are run on the
        tuning days. An option is adopted when its target statistic is closer to the field's than the model's as it
        stands and no counted measure that is inside 2 standard deviations goes outside. Among those the closest wins.
        (`"rule": "count"` in the plan asks only for at least as many measures inside, which lets one be traded for
        another.)
        T is {"phase": name, "measure": name} for a measure of the scorecard, or {"lag": [first, second]} for the share
        of greens of `second` that start at least one second after the green of `first` they run with.

At the end the calibrated settings are written to a model file of their own (the model file in use is not touched) and
both models, the one the plan started from and the calibrated one, are read once on the check days.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from twin import config as C
from twin import model as M
from twin import search as SE
from twin.calibration import margins as MG
from twin.calibration import stop_or_go as SG
from twin.calibration import what_if as WI

LABEL = "model"


def lag_share(greens: pd.DataFrame, first: str, second: str, hours: range = range(6, 22)) -> float:
    """% of the greens of `second` that start at least 1 s after the green of `first` they run with."""
    g = greens[(greens["start"] >= hours[0] * 3600) & (greens["start"] < (hours[-1] + 1) * 3600)]
    a = g[g["phase"].astype(str) == first].sort_values("start")
    b = g[g["phase"].astype(str) == second].sort_values("start")
    m = pd.merge_asof(b, a[["start"]].rename(columns={"start": "s1"}), left_on="start", right_on="s1", direction="backward", tolerance=60.0).dropna(subset=["s1"])
    return float(100 * ((m["start"] - m["s1"]) >= 1.0).mean()) if len(m) else float("nan")


def tag_of(spec: dict) -> str:
    return "cal_" + hashlib.sha1(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:10]


def calibrate(plan_file: Path, runner, folder_of, out: Path) -> str:
    """runner([(spec, folder), ...], days, seeds) makes the runs that are missing. folder_of(name) -> folder(day, seed)."""
    plan = json.loads(Path(plan_file).read_text(encoding="utf-8"))
    if "days_file" in plan:                                  # the days as `python -m twin days` screened and divided them
        screened = json.loads((C.SITE_ROOT / plan["days_file"]).read_text(encoding="utf-8"))
        plan = {"tuning_days": screened["tuning_days"], "check_days": screened["check_days"], **plan}
    tune, check = plan["tuning_days"], plan["check_days"]
    seeds, cseeds = plan.get("seeds", [42, 43]), plan.get("check_seeds", [42, 43, 44])
    sd = SE.read_spread(C.SITE_ROOT / plan["yardstick"])
    for meas, floor in (plan.get("sd_floor") or {}).items():       # a measure the field repeats to the tenth of a second has no spread to divide by
        sd.loc[sd["measure"] == meas, "sd"] = sd.loc[sd["measure"] == meas, "sd"].clip(lower=float(floor))
    margins = json.loads((C.SITE_ROOT / plan.get("margins", "data/final_read_margins.json")).read_text(encoding="utf-8"))["phase_measures"]
    start = M.load()["spec"]
    spec = copy.deepcopy(start)
    M.register_types()

    def folder(s: dict):
        return folder_of(tag_of(s))

    def read(s: dict, days: list, sds: list, field: pd.DataFrame) -> dict:
        v, runs, tele = SE.model_values(folder(s), days, sds, LABEL)
        if runs < len(days) * len(sds):
            raise SystemExit(f"{runs} of {len(days) * len(sds)} runs finished for {tag_of(s)}")
        allv = pd.concat([field, v])
        r = SE.one(allv, sd, margins, LABEL, 2.0)
        return {"values": allv, "inside": r["within, registered wait"], "of": r["of"], "margins": r["inside registered margins"], "table": r["table"], "teleports": tele}

    def statistic(target: dict, s: dict, days: list, sds: list, got: dict) -> tuple[float, float]:
        if "lag" in target:
            a, b = target["lag"]
            f = np.mean([lag_share(M.obs_greens(d), a, b) for d in days])
            x = np.mean([lag_share(M.sim_greens(folder(s)(d, k)), a, b) for d in days for k in sds])
            return float(f), float(x)
        m = MG.day_means(got["values"])
        return float(m.loc[(target["phase"], target["measure"]), "field"]), float(m.loc[(target["phase"], target["measure"]), LABEL])

    def inside_set(got: dict) -> set:
        t = got["table"]
        return set(map(tuple, t[t["within"]][["phase", "measure"]].values))

    # "no_loss" (the default): an option may not push outside any counted measure that is inside. "count": it may trade one for another.
    rule = plan.get("rule", "no_loss")

    def name_of(target: dict) -> str:
        return f"share of greens of phase {target['lag'][1]} that start after phase {target['lag'][0]}, %" if "lag" in target else f"{target['measure']}, {target['phase']}"

    field_t = SE.field_days(tune)
    lines = [f"# Calibration by plan: `{Path(plan_file).name}`", "",
             f"Rule of the one-setting steps: `{plan.get('rule', 'no_loss')}`. Tuning days {', '.join(tune)}, seeds {seeds}. Check days {', '.join(check)}, seeds {cseeds}. Yardstick `{plan['yardstick']}`: a counted measure is inside when the model's mean over the days is within 2 standard deviations of a field day of the field's mean.", ""]
    for i, step in enumerate(plan["steps"], 1):
        if step["kind"] == "yellow":
            def run_round(name: str) -> list:
                s = WI.merged(spec, {"sog": name})
                f = folder_of(f"yellow_{name}")
                runner([(s, f)], tune, seeds)
                return [f(d, k) for d in tune for k in seeds if M.done(f(d, k))]
            y = M.site_yellow()
            move_phase = dict(M.site()["red_running_movements"])
            SG.fit(step["key"], tune, seeds, int(step["rounds"]), move_phase, lambda g: y(move_phase[g.split()[1]]) if g.startswith("car ") else max(y(p) for p in move_phase.values()),
                   run_round, C.DATA_DIR / "stop_or_go_fit.json", Path(f"{out}_yellow"))
            gaps = json.loads(Path(f"{out}_yellow.json").read_text(encoding="utf-8"))
            best = min(gaps, key=lambda r: r["gap"])
            spec = WI.merged(spec, {"sog": best["curves"]})
            lines += [f"## Step {i}. Stop or go at the yellow, fitted to the red light feed", "",
                      "| curves | gap, entries a day | field | model |", "|---|---:|---:|---:|"] + [f"| `{r['curves']}` | {r['gap']:.1f} | {r['field']:.1f} | {r['model']:.1f} |" for r in gaps]
            lines += ["", f"Adopted: `{best['curves']}` (smallest gap). Detail: `{Path(out).name}_yellow.md`.", ""]
        elif step["kind"] == "one_setting":
            options = [WI.merged(spec, o) for o in step["options"]]
            runner([(spec, folder(spec))] + [(o, folder(o)) for o in options], tune, seeds)
            cur = read(spec, tune, seeds, field_t)
            f, x0 = statistic(step["target"], spec, tune, seeds, cur)
            rows = [("as it stands", x0, abs(x0 - f), cur["inside"], cur["of"], "")]
            pick = None
            for o, change in zip(options, step["options"]):
                got = read(o, tune, seeds, field_t)
                _, x = statistic(step["target"], o, tune, seeds, got)
                lost = sorted(inside_set(cur) - inside_set(got))
                keeps = (not lost) if rule == "no_loss" else got["inside"] >= cur["inside"]
                ok = abs(x - f) < abs(x0 - f) and keeps
                rows.append((json.dumps(change), x, abs(x - f), got["inside"], got["of"],
                             ("passes the rule" if ok else "") + ("" if not lost else (" " if ok else "") + "loses: " + "; ".join(f"{m} of {ph.split(',')[0]}" for ph, m in lost))))
                if ok and (pick is None or abs(x - f) < pick[1]):
                    pick = (o, abs(x - f), change)
            lines += [f"## Step {i}. {step['name']}", "", f"Statistic: {name_of(step['target'])}. Field: {f:.2f}.", "",
                      "| setting | model | distance to the field | measures inside 2 sd | of | |", "|---|---:|---:|---:|---:|---|"]
            lines += [f"| {a} | {b:.2f} | {c:.2f} | {d} | {e} | {g} |" for a, b, c, d, e, g in rows]
            if pick is None:
                lines += ["", "Adopted: none. No option is closer on its statistic without losing a measure.", ""]
            else:
                spec = pick[0]
                lines += ["", f"Adopted: `{json.dumps(pick[2])}`.", ""]
        else:
            raise SystemExit(f"step {i}: unknown kind {step['kind']}")
        Path(f"{out}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # the calibrated model as a file of its own
    model = json.loads(Path(M.model_path()).read_text(encoding="utf-8"))
    model["spec"] = spec
    model["run_folder"] = plan.get("run_folder", "calibrated")
    model["history_name"] = f"calibrated by plan {Path(plan_file).name}"
    target_file = C.SITE_ROOT / plan.get("write", "data/model_calibrated.json")
    target_file.write_text(json.dumps(model, indent=1) + "\n", encoding="utf-8")

    # one read on the check days, both models
    runner([(start, folder(start)), (spec, folder(spec))], check, cseeds)
    field_c = SE.field_days(check)
    a, b = read(start, check, cseeds, field_c), read(spec, check, cseeds, field_c)
    t = a["table"].merge(b["table"], on=["phase", "measure"], suffixes=(" start", " calibrated"))
    lines += ["## The check days, read once", "",
              "| | measures inside 2 sd | of | inside the margins file | teleports and collisions |", "|---|---:|---:|---:|---:|",
              f"| the model the plan started from | {a['inside']} | {a['of']} | {a['margins']} | {a['teleports']} |",
              f"| calibrated | {b['inside']} | {b['of']} | {b['margins']} | {b['teleports']} |", "",
              f"Mean distance to the field over the counted measures, in standard deviations of a field day: {a['table']['z'].abs().mean():.2f} for the model the plan started from, {b['table']['z'].abs().mean():.2f} calibrated.", "",
              t[["phase", "measure", "field start", "model start", "z start", "model calibrated", "z calibrated", "within start", "within calibrated"]]
              .rename(columns={"field start": "field", "model start": "start", "model calibrated": "calibrated"}).round(2).to_markdown(index=False), "",
              f"Calibrated settings written to `{target_file.relative_to(C.SITE_ROOT).as_posix()}`. Changes against the start: `{json.dumps({k: v for k, v in spec.items() if start.get(k) != v})}`.", ""]
    Path(f"{out}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "\n".join(lines)
