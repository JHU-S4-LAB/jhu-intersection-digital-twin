"""Fit of the stop-or-go curves (twin/signal/stop_or_go.py) to the field's entry times around the start of red.

Field: BlueCity's red light feed has one record per vehicle that was inside the junction after its signal turned red,
with the entry time relative to the red (`time_enter_diff`). Entries before the red are recorded when the vehicle is
still inside at the red, which makes the record complete from about 1.5 s before the red (the junction takes 1.6 to
3.4 s to cross). So the feed gives, per movement, the number of entries per half second from 1.5 s before the red to
3 s after it.

Model: the same count from the stop line crossings of a run (`rlr_crossings.csv`) and the signal's red starts.

Fit: iterative proportional fitting. A vehicle that goes from a travel time tau to the stop line enters about tau minus
the yellow after the red starts, so the entry bin (a, b] belongs to the curve bin (a + yellow, b + yellow]. After a run,
each bin's go probability is multiplied by field entries over model entries in that bin, kept inside 0 to 1 and not
allowed to rise with tau. Below the first bin every driver goes (the field has no record there to say otherwise).

Site independent given the feed, the phase of each movement and the runs.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ENTRY_EDGES = np.arange(-1.5, 3.01, 0.5)      # entry time relative to the start of red, s
HEAVY = ("Truck", "Bus")


def group_of(cls: str, move: str) -> str:
    return f"car {move}" if cls == "Passenger Vehicle" else ("heavy" if cls in HEAVY else "")


def field_entries(cache_files: list[Path], days: list[str], hours: range = range(6, 22)) -> pd.DataFrame:
    """Entries a day per group and entry bin on the given days (index group, columns the left bin edges)."""
    d = pd.concat([pd.read_pickle(f) for f in cache_files], ignore_index=True)
    d = d[d["day"].isin(days) & d["hour"].isin(hours) & (~d["companion_green"]) & (d["time_enter_diff"].abs() > 1e-9)]
    d = d.assign(group=[group_of(c, m) for c, m in zip(d["class_name"], d["turning_movement"])])
    d = d[d["group"] != ""]
    rows = {g: np.histogram(x["time_enter_diff"], ENTRY_EDGES)[0] / len(days) for g, x in d.groupby("group")}
    return pd.DataFrame(rows, index=ENTRY_EDGES[:-1]).T


def model_entry_times(run_dir: Path, move_phase: dict[str, str], arrow_phases: tuple[str, ...] = (), companion=None, seed: int = 0,
                      hours: range = range(6, 22)) -> pd.DataFrame:
    """Every stop line crossing of a run with its time relative to the nearest start of red of its own phase.
    For a protected-permissive turn (`arrow_phases`) only the red after the arrow counts, as in the field's feed.
    `companion(run_dir, crossings)` flags turns made on the ball, which the field sets aside."""
    from twin.demand import evaluate as ev
    from twin.safety.compare import arrow_red_starts
    c = pd.read_csv(Path(run_dir) / "rlr_crossings.csv")
    c = c[c["movement"].isin(move_phase) & c["hour"].isin(hours)].copy()
    iv = ev.simulated_phase_intervals(run_dir)
    # the crossing is logged at the end of the step in which the front passed the line: spread it over the step
    t = c["t_cross"].to_numpy() - np.random.default_rng(1000 + seed).uniform(0, 0.5, len(c))
    rel = np.full(len(c), np.nan)
    for ph in set(move_phase.values()):
        red = arrow_red_starts(iv, ph) if ph in arrow_phases else np.sort(iv[(iv["phase"] == ph) & (iv["state"] == "red")]["start"].to_numpy())
        if len(red) < 2:
            continue
        m = (c["movement"].map(move_phase) == ph).to_numpy()
        j = np.clip(np.searchsorted(red, t[m]), 1, len(red) - 1)
        a, b = t[m] - red[j - 1], t[m] - red[j]
        rel[m] = np.where(np.abs(a) < np.abs(b), a, b)
    c["rel"] = rel
    c["companion_green"] = companion(run_dir, c) if companion is not None else False
    c["group"] = [group_of(k, m) for k, m in zip(c["class_type"], c["movement"])]
    return c


def model_entries(runs: list[Path], **kw) -> pd.DataFrame:
    """Entries a day per group and entry bin, mean over the runs."""
    acc = None
    for i, d in enumerate(runs):
        c = model_entry_times(d, seed=i, **kw)
        c = c[(~c["companion_green"]) & (c["group"] != "")]
        h = pd.DataFrame({g: np.histogram(x["rel"].dropna(), ENTRY_EDGES)[0] for g, x in c.groupby("group")}, index=ENTRY_EDGES[:-1]).T
        acc = h if acc is None else acc.add(h, fill_value=0)
    return acc / len(runs)


def update(curves: dict, field: pd.DataFrame, model: pd.DataFrame, yellow: float = 4.0, damp: float = 1.0) -> dict:
    """One proportional step. curves: {group: [(upper tau edge, probability), ...]} with the bins of ENTRY_EDGES + yellow
    after a first bin "everything closer", which stays at 1."""
    out = {}
    for g, curve in curves.items():
        p = np.array([q for _, q in curve], dtype=float)
        edges = [e for e, _ in curve]
        if g in field.index and g in model.index:
            f, m = field.loc[g].to_numpy(dtype=float), model.loc[g].to_numpy(dtype=float)
            for j in range(len(f)):
                k = j + 1                                  # curve bin 0 is "closer than the first entry bin"
                if k >= len(p):
                    break
                if m[j] > 0:
                    p[k] = p[k] * (f[j] / m[j]) ** damp
                elif f[j] > 0:
                    p[k] = max(p[k], 0.05) * 1.5          # no model entry where the field has some: open the bin
            p = np.minimum.accumulate(np.clip(p, 0.0, 1.0))
            p[0] = 1.0
        out[g] = [(float(e), float(q)) for e, q in zip(edges, p)]
    return out


def first_curves(groups: list[str], start: list[tuple[float, float]], yellow: float = 4.0) -> dict:
    """The same starting curve for every group, on the fit's bins: the first bin is everything closer than the first
    entry bin, then one bin per entry bin."""
    edges = [ENTRY_EDGES[0] + yellow] + [float(e) + yellow for e in ENTRY_EDGES[1:]]

    def p_at(tau):
        for e, q in start:
            if tau <= e:
                return q
        return 0.0
    return {g: [(e, 1.0 if i == 0 else p_at(e - 0.25)) for i, e in enumerate(edges)] for g in groups}


# ---- the fit as one procedure, for any site ---------------------------------------------------------------------------
# Start of every group's curve before the first round: go probability against travel time to the stop line (TTI 4027-2).
START = [(4.0, 1.0), (4.5, 0.9), (5.0, 0.5), (5.5, 0.45), (6.0, 0.25), (6.5, 0.18), (7.0, 0.1)]


def field_entries_from_feed(days: list[str], movements: list[str], hours: range = range(6, 22), companion=None) -> pd.DataFrame:
    """`field_entries` read from the red light feed of the active view, for the given movements. `companion(records)` may
    flag turns the field sets aside (made on the circular green beside an arrow); without it none are."""
    from twin import config as C
    from twin.loaders.rlr import load_rlr
    d = pd.concat([load_rlr(pid) for pid in C.PHASE_IDS], ignore_index=True)
    d["day"], d["hour"] = d["timestamp_enter_local"].str[:10], d["timestamp_enter_local"].str[11:13].astype(int)
    d = d[d["day"].isin(days) & d["hour"].isin(hours) & d["turning_movement"].isin(movements) & (d["time_enter_diff"].abs() > 1e-9)]
    if companion is not None:
        d = d[~companion(d)]
    d = d.assign(group=[group_of(c, m) for c, m in zip(d["class_name"], d["turning_movement"])])
    d = d[d["group"] != ""]
    rows = {g: np.histogram(x["time_enter_diff"], ENTRY_EDGES)[0] / len(days) for g, x in d.groupby("group")}
    return pd.DataFrame(rows, index=ENTRY_EDGES[:-1]).T


def gap(field: pd.DataFrame, model: pd.DataFrame) -> float:
    """Entries a day by which the model's profile differs from the field's, summed over groups and half seconds."""
    g = sorted(set(field.index) | set(model.index))
    return float((field.reindex(g).fillna(0) - model.reindex(g).fillna(0)).abs().to_numpy().sum())


def fit(key: str, days: list[str], seeds: list[int], rounds: int, move_phase: dict, yellow_of, run_round, fit_file: Path, out: Path) -> str:
    """The stop-or-go curves of a site, fitted to its red light feed.

    Round k runs the model with the curves `<key>_r<k>` on `days` and `seeds` (`run_round(curve key) -> run folders`),
    counts the model's entries per half second around the start of red, and multiplies each bin's go probability by
    field over model. The curves of every round are kept in `fit_file`, the profile and the gap of every round in
    `<out>.md`. `yellow_of(group)`: seconds of yellow of the group's phase. Returns the text."""
    import json
    groups = [f"car {m}" for m in move_phase] + ["heavy"]
    fe = field_entries_from_feed(days, list(move_phase))
    stored = json.loads(fit_file.read_text(encoding="utf-8")) if fit_file.exists() else {}
    curves = {}
    for g in groups:
        curves.update(first_curves([g], START, yellow=yellow_of(g)))
    lines = [f"# Stop or go at the yellow fitted to the red light feed: `{key}`", "",
             f"Days {', '.join(days)}, seeds {seeds}, hours 06 to 22. Entries a day per half second, from 1.5 s before the red starts to 3 s after it. "
             "Field: the red light feed. Model: stop line crossings against the start of red of the movement's phase.", "",
             "## Field", "", fe.round(1).to_markdown(), ""]
    gaps = []
    for k in range(rounds):
        name = f"{key}_r{k}"
        stored[name] = curves
        fit_file.write_text(json.dumps(stored, indent=1) + "\n", encoding="utf-8")
        me = model_entries(run_round(name), move_phase=move_phase)
        gaps.append((name, gap(fe, me), float(fe.to_numpy().sum()), float(me.to_numpy().sum())))
        lines += [f"## Round {k}, curves `{name}`: gap {gaps[-1][1]:.1f} entries a day (field {gaps[-1][2]:.1f}, model {gaps[-1][3]:.1f})", "", me.reindex(fe.index).round(1).to_markdown(), ""]
        Path(f"{out}.md").write_text("\n".join(lines), encoding="utf-8")
        curves = update(curves, fe, me)
    stored[f"{key}_r{rounds}"] = curves
    fit_file.write_text(json.dumps(stored, indent=1) + "\n", encoding="utf-8")
    best = min(gaps, key=lambda x: x[1])
    Path(f"{out}.json").write_text(json.dumps([{"curves": n, "gap": g_, "field": f_, "model": m_} for n, g_, f_, m_ in gaps], indent=1), encoding="utf-8")
    lines += ["## Rounds", "", "| curves | gap, entries a day | field | model |", "|---|---:|---:|---:|"] + [f"| `{n}` | {g_:.1f} | {f_:.1f} | {m_:.1f} |" for n, g_, f_, m_ in gaps]
    lines += ["", f"Smallest gap among the rounds that were run: `{best[0]}`. The curves after the last round are stored as `{key}_r{rounds}` and have not been run."]
    Path(f"{out}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "\n".join(lines)

