"""Candidates held against the model as it is, in units of the field's own day to day spread.

    field_days(days)        the field's value of every phase measure on each day (one row per day, phase, measure)
    write_spread(...)       the standard deviation of those values over the days, written once as the yardstick
    board(...)              every declared candidate on the same days and seeds as the model as it is: how many counted
                            measures lie within k standard deviations, how far its own target statistic moved, and on
                            how many days it is closer than the model as it is
    seeds_check(...)        one candidate against the model as it is on more seeds: is its gain larger than what a
                            change of seed alone produces

A candidate is the model's settings with a stated change (`data/search/candidates.json`), declared with the statistic
it is meant to move before it is run. Nothing here simulates. Site independent.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from twin import model as M
from twin import scoring as SCO
from twin.calibration import margins as MG
from twin.demand import evaluate as ev

BASE = "model as it is"


def field_days(days: list[str]) -> pd.DataFrame:
    """Field rows of the days the view holds. A day whose feeds cannot be read is left out and named."""
    SCO.use_field_zones()
    rows, missing = [], []
    for d in days:
        try:
            r = SCO.field_rows(d)
        except Exception as e:                                  # a day outside the view or with a feed missing
            missing.append(f"{d} ({type(e).__name__})")
            continue
        rows += r
    if missing:
        print("left out:", ", ".join(missing), flush=True)
    v = pd.DataFrame(rows)
    return v.dropna(subset=["value"]) if len(v) else v


def write_spread(tables: list[Path], out: Path, note: str = "") -> pd.DataFrame:
    """The yardstick: sd over the days of every phase measure, from field day tables. Refuses to replace a file."""
    out = Path(out)
    if out.exists():
        raise SystemExit(f"{out} exists. The yardstick is written once.")
    f = pd.concat([pd.read_csv(t) for t in tables])
    f = f[f["source"] == "field"].drop_duplicates(["day", "phase", "measure"])
    s = MG.spread(f)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"note": note, "days": sorted(f["day"].unique()), "spread": s.round(6).to_dict("records")}, indent=1) + "\n", encoding="utf-8")
    return s


def read_spread(path: Path) -> pd.DataFrame:
    return pd.DataFrame(json.loads(Path(path).read_text(encoding="utf-8"))["spread"])


def candidates(path: Path) -> list[dict]:
    """Declared candidates: name, round, change, target {phase, measure}, toward ("up" or "down"), why."""
    c = json.loads(Path(path).read_text(encoding="utf-8"))["candidates"]
    names = [x["name"] for x in c]
    if len(names) != len(set(names)):
        raise SystemExit("two candidates share a name")
    return c


def _cached(path: Path, make) -> pd.DataFrame:
    if path.exists():
        return pd.read_csv(path)
    v = make()
    path.parent.mkdir(parents=True, exist_ok=True)
    v.to_csv(path, index=False)
    return v


def model_values(folder, days: list[str], seeds: list[int], label: str) -> tuple[pd.DataFrame, int, int]:
    """Model rows of every finished run, how many runs, and teleports plus collisions."""
    SCO.use_field_zones()
    rows, runs, tele = [], 0, 0
    for d in days:
        for s in seeds:
            rd = folder(d, s)
            if M.done(rd):
                rows += SCO.model_rows(rd, d, s, label)
                runs += 1
                tele += int(ev.statistics(rd)["teleports"]) + collisions(rd)
    return pd.DataFrame(rows), runs, tele


def collisions(rd: Path) -> int:
    import xml.etree.ElementTree as ET
    s = ET.parse(Path(rd) / "statistics.xml").getroot().find("safety")
    return int(s.get("collisions", 0)) if s is not None else 0


def one(values: pd.DataFrame, sd: pd.DataFrame, margins: list[dict], label: str, k: float) -> dict:
    """Both counts of one model: with the registered wait and with the wait on greens where a wait is reported."""
    reg = MG.counted(margins, values)
    rep = MG.counted(margins, values, swap={SCO.WAIT: SCO.WAIT_SEEN})
    a, b = MG.check_spread(values, sd, label, reg, k), MG.check_spread(values, sd, label, rep, k)
    t = MG.check(values, margins, label)
    return {"table": a, "table repaired wait": b, "pairs": reg,
            "within, registered wait": int(a["within"].sum()), "within, repaired wait": int(b["within"].sum()), "of": len(b),
            "mean |z|": float(a["z"].abs().clip(upper=10).mean()),
            "inside registered margins": int(t[~t["known offset"]]["within"].sum())}


def board(cands: list[dict], base_folder, changed_folder, days: list[str], seeds: list[int], spread_file: Path, margins_file: Path,
          out: Path, cache: Path, k: float = 2.0) -> str:
    sd = read_spread(spread_file)
    margins = json.loads(Path(margins_file).read_text(encoding="utf-8"))["phase_measures"]
    tag = f"{days[0]}_{days[-1]}_{len(days)}d_{'-'.join(map(str, seeds))}_v2"       # v2: with the share of greens with no reported wait
    field = _cached(cache / f"field_{tag}.csv", lambda: field_days(days))
    need = len(days) * len(seeds)

    def scored(folder, label, name):
        f = cache / f"{name}_{tag}.csv"
        if f.exists():
            return pd.read_csv(f), need
        v, runs, tele = model_values(folder, days, seeds, label)
        v = v.assign(teleports=tele) if len(v) else v
        if runs == need:                                        # only a complete set of runs is kept
            f.parent.mkdir(parents=True, exist_ok=True)
            v.to_csv(f, index=False)
        return v, runs

    bv, bruns = scored(base_folder, BASE, "base")
    if bruns < need:
        raise SystemExit(f"the model as it is has {bruns} of {need} runs on these days")
    base = one(pd.concat([field, bv]), sd, margins, BASE, k)
    bday = MG.daily_distance(pd.concat([field, bv]), sd, BASE, base["pairs"])
    bz = base["table"].set_index(["phase", "measure"])["z"]
    rows = [{"candidate": BASE, "round": "", "change": "", "inside 2 sd, registered wait": base["within, registered wait"],
             "inside 2 sd, repaired wait": base["within, repaired wait"], "of": base["of"], "mean abs z": base["mean |z|"],
             "days closer than the model as it is": "", "inside registered margins": base["inside registered margins"], "teleports and collisions": int(bv["teleports"].iloc[0]) if "teleports" in bv else 0,
             "target": "", "target z before": float("nan"), "target z after": float("nan"), "target moved toward the field": ""}]
    detail = {BASE: base["table"]}
    for c in cands:
        v, runs = scored(changed_folder(c), c["name"], c["name"])
        if runs < need:
            rows.append({"candidate": c["name"], "round": c.get("round", ""), "change": json.dumps(c["change"]), "target": f"not run ({runs} of {need})"})
            continue
        r = one(pd.concat([field, v]), sd, margins, c["name"], k)
        cday = MG.daily_distance(pd.concat([field, v]), sd, c["name"], r["pairs"])
        z = r["table"].set_index(["phase", "measure"])["z"]
        tg = (c["target"]["phase"], c["target"]["measure"])
        zb = bz.get(tg, float("nan"))
        za = z.get(tg, float("nan"))
        if pd.isna(zb):                                         # a target outside the counted measures: read from the values
            m = MG.day_means(pd.concat([field, bv, v]))
            s = sd.set_index(["phase", "measure"])["sd"]
            if tg in m.index and tg in s.index:
                zb, za = (m.loc[tg, BASE] - m.loc[tg, "field"]) / s[tg], (m.loc[tg, c["name"]] - m.loc[tg, "field"]) / s[tg]
        mm = MG.day_means(pd.concat([field, bv, v]))
        raw = [float(mm.loc[tg, k_]) if tg in mm.index else float("nan") for k_ in ("field", BASE, c["name"])]
        if pd.isna(zb) and not pd.isna(raw[0]):                 # a target outside the yardstick: judged in its own unit
            zb, za = raw[1] - raw[0], raw[2] - raw[0]
        rows.append({"candidate": c["name"], "round": c.get("round", ""), "change": json.dumps(c["change"]),
                     "target, field": raw[0], "target, model as it is": raw[1], "target, candidate": raw[2],
                     "inside 2 sd, registered wait": r["within, registered wait"], "inside 2 sd, repaired wait": r["within, repaired wait"], "of": r["of"],
                     "mean abs z": r["mean |z|"], "days closer than the model as it is": f"{int((cday < bday.reindex(cday.index)).sum())} of {len(cday)}",
                     "inside registered margins": r["inside registered margins"], "teleports and collisions": int(v["teleports"].iloc[0]) if "teleports" in v else 0,
                     "target": f"{tg[0]}, {tg[1]}", "target z before": zb, "target z after": za,
                     "target moved toward the field": "yes" if abs(za) < abs(zb) and (za - zb) * (1 if c.get("toward", "up") == "up" else -1) > 0 else "no"})
        detail[c["name"]] = r["table"]
    t = pd.DataFrame(rows)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    t.to_csv(f"{out}.csv", index=False)
    wide = pd.concat({n: d.set_index(["phase", "measure"])["z"] for n, d in detail.items()}, axis=1)
    wide.insert(0, "field", detail[BASE].set_index(["phase", "measure"])["field"])
    wide.insert(1, "sd of a day", detail[BASE].set_index(["phase", "measure"])["sd"])
    wide.round(2).to_csv(f"{out}_z.csv")
    L = [f"# Search leaderboard: {len(days)} days, seeds {seeds}", "",
         f"Days: {', '.join(days)}. Yardstick `{Path(spread_file).name}`, a measure is inside when its gap is at most {k:g} standard deviations of a field day.",
         "Counted measures as in the margins file. Mean abs z, the days closer and the z table use the registered wait. Repaired wait (a sensitivity): the wait on greens where a wait is reported, both sides.", "",
         t.round(2).to_markdown(index=False), "",
         "## z of every counted measure (model minus field, in standard deviations of a field day)", "",
         wide.round(2).reset_index().to_markdown(index=False), ""]
    text = "\n".join(L)
    Path(f"{out}.md").write_text(text, encoding="utf-8")
    return text


def seeds_check(cand: dict, base_folder, changed_folder, days: list[str], seeds: list[int], spread_file: Path, margins_file: Path,
                out: Path, cache: Path, k: float = 2.0, days_needed: int = 7) -> str:
    """Is the gain of one candidate larger than seed noise? Three conditions, all on the same days and seeds:

    1. its mean absolute z over all seeds is lower than the model's by more than twice the standard deviation of that
       statistic over the single seeds of the model as it is
    2. its count of measures inside k standard deviations is not lower
    3. it is closer than the model as it is on at least `days_needed` of the days"""
    sd = read_spread(spread_file)
    margins = json.loads(Path(margins_file).read_text(encoding="utf-8"))["phase_measures"]
    tag = f"{days[0]}_{days[-1]}_{len(days)}d_{'-'.join(map(str, seeds))}_v2"
    field = _cached(cache / f"field_{tag}.csv", lambda: field_days(days))
    need = len(days) * len(seeds)

    def values(folder, label, name):
        f = cache / f"{name}_{tag}.csv"
        if f.exists():
            return pd.read_csv(f)
        v, runs, tele = model_values(folder, days, seeds, label)
        if runs < need:
            raise SystemExit(f"{label} has {runs} of {need} runs on these days and seeds")
        v = v.assign(teleports=tele)
        f.parent.mkdir(parents=True, exist_ok=True)
        v.to_csv(f, index=False)
        return v

    name = cand["name"]
    both = {BASE: values(base_folder, BASE, "base"), name: values(changed_folder(cand), name, name)}
    rows, full = [], {}
    for label, v in both.items():
        for s in ["all"] + list(seeds):
            r = one(pd.concat([field, v if s == "all" else v[v["seed"] == s]]), sd, margins, label, k)
            if s == "all":
                full[label] = r
            rows.append({"model": label, "seeds": s, "mean abs z": r["mean |z|"], f"inside {k:g} sd": r["within, registered wait"],
                         "of": r["of"], "inside registered margins": r["inside registered margins"]})
    t = pd.DataFrame(rows)
    single = t[t["seeds"] != "all"]
    noise = float(single[single["model"] == BASE]["mean abs z"].std(ddof=1))
    gain = full[BASE]["mean |z|"] - full[name]["mean |z|"]
    bday = MG.daily_distance(pd.concat([field, both[BASE]]), sd, BASE, full[BASE]["pairs"])
    cday = MG.daily_distance(pd.concat([field, both[name]]), sd, name, full[name]["pairs"])
    closer = int((cday < bday.reindex(cday.index)).sum())
    from scipy import stats
    p_days = float(stats.wilcoxon(cday, bday.reindex(cday.index), alternative="less").pvalue)     # one-sided: the candidate is closer
    tele = {label: int(v["teleports"].iloc[0]) for label, v in both.items()}
    ok = {"gain larger than twice the seed noise": gain > 2 * noise,
          "count not lower": full[name]["within, registered wait"] >= full[BASE]["within, registered wait"],
          f"closer on at least {days_needed} of {len(cday)} days": closer >= days_needed,
          "no teleport or collision": tele[name] == 0}
    wide = pd.concat({label: r["table"].set_index(["phase", "measure"])["z"] for label, r in full.items()}, axis=1)
    wide.insert(0, "field", full[BASE]["table"].set_index(["phase", "measure"])["field"])
    wide.insert(1, "sd of a day", full[BASE]["table"].set_index(["phase", "measure"])["sd"])
    days_t = pd.DataFrame({BASE: bday, name: cday}).round(3)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    t.to_csv(f"{out}.csv", index=False)
    wide.round(2).to_csv(f"{out}_z.csv")
    L = [f"# Seed check of `{name}`: {len(days)} days, seeds {seeds}", "",
         f"Change: `{json.dumps(cand['change'])}`. Days: {', '.join(days)}. Yardstick `{Path(spread_file).name}`, registered wait.", "",
         f"- mean absolute z over all seeds: model as it is {full[BASE]['mean |z|']:.3f}, candidate {full[name]['mean |z|']:.3f}, gain {gain:.3f}",
         f"- standard deviation of that statistic over the single seeds of the model as it is: {noise:.3f} (twice: {2 * noise:.3f})",
         f"- inside {k:g} sd: model as it is {full[BASE]['within, registered wait']}, candidate {full[name]['within, registered wait']}, of {full[name]['of']}",
         f"- inside the registered margins: model as it is {full[BASE]['inside registered margins']}, candidate {full[name]['inside registered margins']}",
         f"- days on which the candidate is closer: {closer} of {len(cday)}",
         f"- one-sided signed-rank test over the days that the candidate's daily mean absolute z is lower: p = {p_days:.4f}",
         f"- teleports and collisions: model as it is {tele[BASE]}, candidate {tele[name]}", ""]
    L += [f"- {q}: {'yes' if a else 'no'}" for q, a in ok.items()]
    L += ["", f"**{'Passes' if all(ok.values()) else 'Fails'}.**", "", "## By seed", "", t.round(3).to_markdown(index=False), "",
          "## Mean absolute z by day (all seeds)", "", days_t.reset_index().to_markdown(index=False), "",
          "## z of every counted measure (all seeds)", "", wide.round(2).reset_index().to_markdown(index=False), ""]
    text = "\n".join(L)
    Path(f"{out}.md").write_text(text, encoding="utf-8")
    return text


def pooled_check(name: str, tags: list[str], spread_file: Path, margins_file: Path, out: Path, cache: Path, k: float = 2.0,
                 margins_needed: int = 26, alpha: float = 0.05, rule: str = "harm") -> str:
    """One candidate against the model as it is over days that lie in several views. Each view is scored first with
    `board`, which leaves the values of the field, the model and the candidate in the cache under a tag
    (<first day>_<last day>_<n>d_<seeds>_v2). Here the cached values of the tags are put together and scored as one
    set of days: both counts, the mean absolute z, and the paired test over the days.
    `rule`: "harm" is the check on days already read (registered margins and the paired test). "final" is the rule of
    the final read (docs/SEARCH_RULES.md, dated note 1, item 8): the candidate replaces the model as it is only if its
    daily mean absolute z is lower on the one-sided signed-rank test over the days and its count inside k standard
    deviations is not lower."""
    from scipy import stats
    sd = read_spread(spread_file)
    margins = json.loads(Path(margins_file).read_text(encoding="utf-8"))["phase_measures"]
    parts = {w: [pd.read_csv(cache / f"{w}_{t}.csv") for t in tags] for w in ("field", "base", name)}
    field = pd.concat(parts["field"])
    full, vals, tele = {}, {}, {}
    for label, w in ((BASE, "base"), (name, name)):
        vals[label] = pd.concat(parts[w])
        tele[label] = int(sum(int(x["teleports"].iloc[0]) for x in parts[w] if "teleports" in x))
        full[label] = one(pd.concat([field, vals[label]]), sd, margins, label, k)
    bday = MG.daily_distance(pd.concat([field, vals[BASE]]), sd, BASE, full[BASE]["pairs"])
    cday = MG.daily_distance(pd.concat([field, vals[name]]), sd, name, full[name]["pairs"])
    bday = bday.reindex(cday.index)
    closer = int((cday < bday).sum())
    p_days = float(stats.wilcoxon(cday, bday, alternative="less").pvalue)
    ok = {f"inside the registered margins on at least {margins_needed} of {full[name]['of']}": full[name]["inside registered margins"] >= margins_needed,
          f"closer on the paired test over the days (one-sided signed-rank, p below {alpha:g})": p_days < alpha,
          "no teleport or collision": tele[name] == 0}
    if rule == "final":
        ok = {f"daily mean absolute z lower on the one-sided signed-rank test over the days (p below {alpha:g})": p_days < alpha,
              f"count inside {k:g} sd not lower than the model as it is": full[name]["within, registered wait"] >= full[BASE]["within, registered wait"]}
    wide = pd.concat({label: r["table"].set_index(["phase", "measure"])["z"] for label, r in full.items()}, axis=1)
    wide.insert(0, "field", full[BASE]["table"].set_index(["phase", "measure"])["field"])
    wide.insert(1, "sd of a day", full[BASE]["table"].set_index(["phase", "measure"])["sd"])
    days_t = pd.DataFrame({BASE: bday, name: cday}).round(3)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    wide.round(2).to_csv(f"{out}_z.csv")
    days_t.to_csv(f"{out}_days.csv")
    L = [f"# `{name}` against the model as it is over {len(cday)} days in {len(tags)} views", "",
         f"Cached values: {', '.join(tags)}. Yardstick `{Path(spread_file).name}`, registered wait.", "",
         f"- inside the registered margins: model as it is {full[BASE]['inside registered margins']}, candidate {full[name]['inside registered margins']}, of {full[name]['of']}",
         f"- inside {k:g} sd: model as it is {full[BASE]['within, registered wait']}, candidate {full[name]['within, registered wait']}",
         f"- mean absolute z: model as it is {full[BASE]['mean |z|']:.3f}, candidate {full[name]['mean |z|']:.3f}",
         f"- days on which the candidate is closer: {closer} of {len(cday)}",
         f"- one-sided signed-rank test over the days that the candidate's daily mean absolute z is lower: p = {p_days:.5f}" if p_days >= 1e-5 else f"- one-sided signed-rank test over the days that the candidate's daily mean absolute z is lower: p below 0.00001 ({p_days:.1e})",
         f"- teleports and collisions: model as it is {tele[BASE]}, candidate {tele[name]}", ""]
    L += [f"- {q}: {'yes' if a else 'no'}" for q, a in ok.items()]
    L += ["", f"**{'Passes' if all(ok.values()) else 'Fails'}.**", "", "## Mean absolute z by day", "", days_t.reset_index().to_markdown(index=False), "",
          "## z of every counted measure", "", wide.round(2).reset_index().to_markdown(index=False), ""]
    text = "\n".join(L)
    Path(f"{out}.md").write_text(text, encoding="utf-8")
    return text
