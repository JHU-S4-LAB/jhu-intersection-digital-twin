"""A site's model as one settings file, and one run of it.

    from twin import model as M
    m = M.load()                                       # data/model.json, the model of record
    M.simulate(m["spec"], seed=42, day="2026-10-05", out_dir=folder)

The settings file has three parts. `site` names the lanes and movements of the intersection that the code below needs
(nothing in this module holds an edge id). `base_params` are the driver and detector values every scenario starts from.
`spec` holds the settings of the model: drivers, the signal's timers and detectors, the pedestrian calls, the gap
acceptance of the permitted left turns and the stop-or-go decision at the yellow. A what-if is a change merged into
`spec` (`twin.calibration.what_if.merged`), so the base and the changed model go through the same function.

One run writes into its folder: `metrics.json` (counts, speeds, delay and stop line measures by hour),
`ring_controller_greens.csv` (every green), `rlr_crossings.csv` (every stop line crossing of the monitored movements
with its time after the red), `zone_occupancy.npz` (the sensor's zones, half second by half second) and SUMO's own logs.
"""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd

from twin import config as C
from twin.demand import build as demand
from twin.demand import evaluate as ev

MODEL_FILE = Path(os.environ["TWIN_MODEL"]) if os.environ.get("TWIN_MODEL") else C.DATA_DIR / "model.json"
HOURS = list(range(6, 22))              # the hours every signal and stop line measure is scored on
SPEED_HOURS = list(range(6, 20))        # the hours the counts and speeds are scored on
THROUGH = ["SN", "NS", "WE", "EW"]
HEAVY = ("Truck", "Bus")
LATENESS_EDGES = [0, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0]      # bins of the time after the red, s
LATENESS_MID = LATENESS_EDGES[1:]
LATENESS_CAP = 10.0
GO_YELLOW = {"jmDriveAfterYellowTime": 10, "jmDriveAfterRedTime": 0}       # passes every yellow, brakes at the red when it can
# large files of a run that every measure has already been read from
SLIM = ("lane_loops.out.xml", "vehroutes.xml", "tripinfo.xml", "demand_car.rou.xml", "demand_truck.rou.xml", "demand_bus.rou.xml", "candidates.rou.xml")
# the settings `simulate` knows. A spec with another key is refused, so that a what-if is never ignored in silence.
KNOWN = {"params", "eb_delay", "eb_tau", "vehext", "vehext_phase", "red", "ring", "sog", "sog_exclude", "net", "gap_entry", "drivers", "sumo_args",
         "arrival_groups"}

_LOADED: dict = {}


def load(path: Path | None = None) -> dict:
    """The settings file of a model, read once."""
    p = Path(path or MODEL_FILE)
    if p not in _LOADED:
        _LOADED[p] = json.loads(p.read_text(encoding="utf-8"))
    return _LOADED[p]


def site() -> dict:
    return load()["site"]


def model_path() -> Path:
    return Path(MODEL_FILE)


def site_yellow():
    """Seconds of yellow of a phase, from the site's default timers (one value, or one per phase)."""
    y = site()["signal_defaults"]["yellow"]
    return (lambda ph: float(y.get(ph, y["default"]))) if isinstance(y, dict) else (lambda ph: float(y))


def phase_names() -> dict:
    return site()["phase_names"]


def monitored_moves() -> list:
    """The movements whose entries after the red are counted, in the order of the settings file."""
    return list(site()["red_running_movements"])


def metrics_file(d: Path) -> Path:
    """`metrics.json` of a run. Runs made before this module call it `week4_metrics.json`."""
    return d / "metrics.json" if (d / "metrics.json").exists() or not (d / "week4_metrics.json").exists() else d / "week4_metrics.json"


def done(d: Path) -> bool:
    return metrics_file(d).exists()


# ------------------------------------------------------------------ vehicle types
def group_of(cls: str, move: str) -> str:
    """The stop-or-go group of a vehicle: passenger cars by movement, trucks and buses together."""
    return f"car {move}" if cls == "Passenger Vehicle" else ("heavy" if cls in HEAVY else "")


def register_types() -> None:
    """Map every generated vehicle type id back to its vehicle class. Calling it twice adds nothing."""
    for base in ("car", "truck", "bus"):
        for grp in ("left", "through"):
            ev.VTYPE_TO_CLASS[f"{base}_eb_{grp}"] = ev.VTYPE_TO_CLASS[base]
    for vtype in [v for v in ev.VTYPE_TO_CLASS if "__" not in v]:
        cls = ev.VTYPE_TO_CLASS[vtype]
        for move in monitored_moves():
            ev.VTYPE_TO_CLASS.setdefault(f"{vtype}__{move}", cls)
            for k in range(len(LATENESS_MID)):
                ev.VTYPE_TO_CLASS.setdefault(f"{vtype}__{move}__k{k}", cls)


def split_approach_hook(params: dict):
    """Route hook: vehicles of the approach that runs on one phase for lefts and throughs together get their own types,
    so their following headway and start-up delay can differ by lane group (`tau_eb_left`, `tau_eb_through`,
    `startup_delay_eb`). With these at the values of every driver the types differ in name only."""
    sa = site()["split_approach"]
    if not sa:                      # the site has no approach of that kind
        return lambda out_dir, built: None

    def hook(out_dir: Path, built: dict):
        vt = out_dir / "vtypes.add.xml"
        txt = vt.read_text(encoding="utf-8")
        extra = []
        for base in ("car", "truck", "bus"):
            m = re.search(rf'<vType id="{base}" ([^/]*)/>', txt)
            attrs = re.sub(r' tau="[^"]*"', "", m.group(1))
            eb_start = float(params.get("startup_delay_eb", 0.0))
            if eb_start > 0:
                m_sd = re.search(r' startupDelay="([^"]*)"', attrs)
                own = float(m_sd.group(1)) if m_sd else 0.0
                attrs = re.sub(r' startupDelay="[^"]*"', "", attrs) + f' startupDelay="{own + eb_start:.2f}"'
            for grp in ("left", "through"):
                extra.append(f'  <vType id="{base}_eb_{grp}" {attrs} tau="{params["tau_eb_" + grp]}"/>')
        vt.write_text(txt.replace("</additional>", "\n".join(extra) + "\n</additional>"), encoding="utf-8")
        for f in built["route_files"]:
            tree = ET.parse(f)
            for v in tree.getroot().iter("vehicle"):
                r = v.find("route")
                if r is None:
                    continue
                edges = r.get("edges", "").split()
                if edges and edges[0] == sa["feeder_edge"]:
                    grp = sa["exit_group"].get(edges[-1], "through")
                    v.set("type", f'{v.get("type")}_eb_{grp}')
            tree.write(f, encoding="utf-8", xml_declaration=True)
    return hook


def stop_or_go_alternatives(kind: str, group: str) -> list:
    """The alternatives of the junction-model stop-or-go trait for one group ("car <movement>" or "heavy"), from
    data/rlr_fit.json. "week8": a share p on SUMO's default (stops at the yellow when it can brake) and the rest with a
    threshold of seconds into the red. "week8_yellow": the same shares, the share without a threshold passes every
    yellow. "all_yellow": every driver passes every yellow and nobody enters after the red starts. "fit:<key>": a list
    of [attributes, share] stored under that key."""
    if kind == "all_yellow":
        return [(GO_YELLOW, 1.0)]
    g = json.load(open(C.DATA_DIR / "rlr_fit.json"))["groups"].get(group)
    if g is None:
        return []
    if kind.startswith("fit:"):
        return [(dict(a), float(w)) for a, w in g[kind[4:]]]
    p, pi = float(g["p_C"]), g["pi_C"]
    first = GO_YELLOW if kind == "week8_yellow" else {}
    return [(first, p)] + [({"jmDriveAfterYellowTime": 10, "jmDriveAfterRedTime": f"{t:.2f}"}, (1 - p) * float(w)) for t, w in zip(LATENESS_MID, pi) if w > 0]


def driver_traits(spec: dict):
    """spec: {"turner": {...} or None, "stop_or_go": kind or None, ...} -> traits_for(base type, movement) for
    `twin.demand.driver_types.apply`."""
    lefts = tuple(site()["permitted_lefts"])

    def traits_for(base: str, move: str) -> list:
        out = []
        t = spec.get("turner")
        if t and move in lefts:
            out.append([(t["attrs"], 1.0)])
            if t.get("share"):
                out.append([({}, 1 - t["share"]), (t["share_attrs"], t["share"])])
        mix = spec.get("startup_mix")       # [(start-up delay s, share), ...]: drivers differ in how fast they start
        if mix:
            out.append([({"startupDelay": d_}, p_) for d_, p_ in mix])
        hmix = spec.get("headway_mix")      # [(following headway s, share), ...]: drivers differ in the gap they keep
        if hmix:
            out.append([({"tau": t_}, p_) for t_, p_ in hmix])
        kind = spec.get("stop_or_go")
        if kind and move in (spec.get("stop_or_go_moves") or monitored_moves()):
            cls = ev.VTYPE_TO_CLASS.get(base) or ev.VTYPE_TO_CLASS.get(base.split("_")[0])
            alts = stop_or_go_alternatives(kind, group_of(cls, move))
            if alts:
                out.append(alts)
        return out
    return traits_for


# ------------------------------------------------------------------ the signal and the drivers that act during the run
def stop_or_go_curves(key) -> dict:
    """Go probability against travel time to the stop line when the yellow starts, per group, from
    data/stop_or_go_fit.json. key: a curve set name, or {"key": name, "scale": {group: factor}} to multiply a group's go
    probabilities beyond the first bin (drivers closer than that always go)."""
    scale = {}
    if isinstance(key, dict):
        key, scale = key["key"], key.get("scale") or {}
    curves = {g: [tuple(x) for x in c] for g, c in json.load(open(C.DATA_DIR / "stop_or_go_fit.json"))[key].items()}
    for g, f_ in scale.items():
        curves[g] = [(e, q if i == 0 else min(1.0, q * f_)) for i, (e, q) in enumerate(curves[g])]
    return curves


def stop_or_go_hook(key, seed: int, exclude: tuple = ()):
    from twin.signal.programs import junction_links
    from twin.signal.stop_or_go import StopOrGo
    register_types()
    tls, links, _ = junction_links()
    sp = demand.spec()
    moves = monitored_moves()
    return StopOrGo(tls, {i: m for i, m in links.items() if m in moves and m not in exclude}, sp["approach_edges"], sp["exit_edges"], stop_or_go_curves(key),
                    group_of, ev.VTYPE_TO_CLASS, seed)


def stop_line_detectors(d: Path, lengths: dict) -> tuple[Path, dict]:
    """Controller detectors ending at the stop line, one per lane of `lengths` ({lane id: length in m})."""
    import sumolib
    net = sumolib.net.readNet(str(C.NET_FINAL))
    lines, mapping = ["<additional>"], {}
    for k, (lane, length) in enumerate(sorted(lengths.items())):
        L = net.getLane(lane).getLength()
        ln = max(1.0, min(float(length), L - 1.0))
        lines.append(f'  <laneAreaDetector id="sld_{k}" lane="{lane}" pos="{L - ln:.1f}" length="{ln:.1f}" period="300" file="stop_line_detectors.out.xml" friendlyPos="true"/>')
        mapping[lane] = f"sld_{k}"
    lines.append("</additional>")
    f = d / "stop_line_detectors.add.xml"
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f, mapping


def ring_controller(d: Path, opts: dict, sig: dict, day: str | None = None, seed: int = 42):
    """The ring and barrier controller (twin/signal/ring_controller.py) for this site: one stop line detector per approach
    lane, a phase per lane from the movements the lane serves, timing from data/nema_settings.json and `opts`.

    opts: {"detectors": {"main": m, "side": m, "left": m}, "right_delay": s, "left_delay": s (or {phase: s}),
    "rest_in_red": bool, "max": {phase: s}, "min": {phase: s}, "max_recall": [phase], "protected_only": [phase],
    "permitted_yellow": bool, "simultaneous_gap": bool, "ped_service": {...}, "lock": [phase]}. The delays are detector delays:
    seconds of unbroken presence before a right-only lane, or a left turn pocket, calls its phase. "lock": phases whose call is
    stored once placed (locking detector memory): the phase is served even when the vehicle has left. Returns (detector file, hook)."""
    from twin.signal import programs as PR
    from twin.signal.ring_controller import Detector, Phase, RingController
    st_ = site()
    audit = json.load(open(C.NET_AUDIT_JSON))
    tls, links, n_links = PR.junction_links()
    lane_moves: dict[str, set] = {}
    for c in audit["connections"]:
        lane_moves.setdefault(f"{c['from_edge']}_{c['from_lane']}", set()).add(c["movement"])
    main = {st_["approach_lanes"][a_][0] for a_ in st_["main_street_approaches"]}
    pockets = {f"{e_}_{i_}" for e_, i_ in st_["left_pockets"].values()}
    L = opts["detectors"]
    f, mapping = stop_line_detectors(d, {lane: L["left"] if lane in pockets else (L["main"] if lane.rsplit("_", 1)[0] in main else L["side"]) for lane in lane_moves})
    p = {**PR.NEMA_DEFAULTS, **sig}
    p["max"] = {**PR.NEMA_DEFAULTS["max"], **(sig.get("max") or {}), **(opts.get("max") or {})}      # opts["max"]: maximum greens of a plan
    max_recall = set(opts.get("max_recall") or ())                                                       # phases held to their maximum in every cycle
    p["min"] = {**p["min"], **(opts.get("min") or {})}                                                    # opts["min"]: minimum greens of a plan
    passage = p["vehext"] if isinstance(p["vehext"], dict) else {ph: float(p["vehext"]) for ph in PR.NEMA_ORDER}
    red = (lambda ph: p["red"].get(ph, p["red"].get("default", PR.NEMA_DEFAULTS["red"]))) if isinstance(p["red"], dict) else (lambda ph: p["red"])
    dets = {ph: [] for ph in PR.NEMA_ORDER}
    for lane, moves in sorted(lane_moves.items()):
        right_only = moves <= PR.RIGHT_ON_RED          # drivers turn on red: the lane calls its phase only after the delay
        # a lane calls the phases that serve its movements: the protected one, and for a turn with no arrow the one it is permitted in
        for ph in sorted({PR.PROTECTED[m] for m in moves if m in PR.PROTECTED} | {PR.PERMISSIVE[m] for m in moves if m not in PR.PROTECTED and m in PR.PERMISSIVE}):
            ld = opts.get("left_delay") or 0.0
            ld = float(ld.get(ph, 0.0)) if isinstance(ld, dict) else float(ld)       # a pocket's delay may differ by arrow
            delay = float(opts.get("right_delay") or 0.0) if right_only else (ld if lane in pockets else 0.0)
            dets[ph].append(Detector(mapping[lane], delay=delay))
    recall = set(str(p["min_recall"]).split(","))
    # opts["ped_service"]: {"time": {phase: pedestrian interval s}, "legs": {phase: [legs whose crosswalk calls it]},
    # "per_crossing": calls per counted crossing (one number or one per leg), "recall": [phases served in every cycle]}.
    # Read from the signal records: a green that starts with a pedestrian call lasts the interval, and the number of such
    # greens is a fixed share of the crossings counted on the leg. Calls are drawn hour by hour from the day's counts.
    ps_ = opts.get("ped_service") or {}
    ped_time = {str(k_): float(v_) for k_, v_ in (ps_.get("time") or {}).items()}
    ped_calls = {}
    if ps_ and day is not None:
        from twin.demand import pedestrians as PD
        hc = PD.hourly_counts(C.COUNT_CSV, day)
        rng = np.random.default_rng(7919 * seed + 13)
        for ph_, legs_ in (ps_.get("legs") or {}).items():
            ts = []
            pc_ = ps_.get("per_crossing", 0.6)
            for (h_, leg_), n_ in hc[hc["leg"].isin(legs_)].groupby(["hour", "leg"])["count"].sum().items():
                rate_ = float(pc_.get(leg_, 0.0)) if isinstance(pc_, dict) else float(pc_)
                ts += list(3600 * h_ + rng.uniform(0, 3600, rng.poisson(rate_ * n_)))
            ped_calls[str(ph_)] = sorted(float(x_) for x_ in ts)
    yellow = (lambda ph: p["yellow"].get(ph, p["yellow"]["default"])) if isinstance(p["yellow"], dict) else (lambda ph: p["yellow"])      # one yellow for all phases, or one per phase
    phases = {ph: Phase(ph, float(p["min"][ph]), float(p["max"][ph]), float(passage[ph]), float(yellow(ph)), float(red(ph)), dets[ph], recall=ph in recall,
                        max_recall=ph in max_recall, ped_time=ped_time.get(ph, 0.0), lock=ph in set(opts.get("lock") or ())) for ph in PR.NEMA_ORDER}
    ped_walk = {int(k_): str(v_) for k_, v_ in (sig.get("ped_walk") or {}).items()}       # {crosswalk index: phase whose green shows its walk}
    n_veh = max(links) + 1

    # opts["protected_only"]: phases whose movements lose their permitted period (a left turn that may go on its arrow only).
    only = {i_ for i_, m_ in links.items() if PR.PROTECTED.get(m_) in set(opts.get("protected_only") or ())}
    # opts["permitted_yellow"]: on a protected-permitted left the circular green stays lit while the arrow shows yellow, when
    # the through phase beside it is green. The turn is then still permitted during the arrow's yellow.
    perm_y = {i_: (PR.PROTECTED[m_], PR.PERMISSIVE[m_]) for i_, m_ in links.items() if m_ in PR.PERMISSIVE and m_ in PR.PROTECTED} if opts.get("permitted_yellow") else {}

    def state_of(ps: dict) -> str:
        st = PR.state_string(ps, links, n_links)
        if perm_y:
            st = "".join(("g" if (i_ in perm_y and ps.get(perm_y[i_][0]) == "yellow" and ps.get(perm_y[i_][1]) == "green") else ch) for i_, ch in enumerate(st))
        if only:
            st = "".join(({"green": "G", "yellow": "y"}.get(ps.get(PR.PROTECTED[links[i_]]), "r") if i_ in only else ch) for i_, ch in enumerate(st))
        if ped_walk:
            st = "".join("G" if (i_ >= n_veh and ps.get(ped_walk.get(i_ - n_veh)) == "green") else ch for i_, ch in enumerate(st))
        return st

    hook = RingController(tls, PR.RING_GROUPS, phases, state_of, together=PR.RING_TOGETHER, rest_in_red=opts.get("rest_in_red", True), ped_calls=ped_calls,
                          simultaneous_gap=opts.get("simultaneous_gap", True),
                          ped_recall=[str(x_) for x_ in (ps_.get("recall") or [])])
    return f, hook


# ------------------------------------------------------------------ what one run is read into
def sim_greens(run_dir: Path) -> pd.DataFrame:
    """Every green of a run: phase, start, green, the yellow after it, hour."""
    iv = ev.simulated_phase_intervals(run_dir)
    g = iv[iv["state"] == "green"].copy()
    y = iv[iv["state"] == "yellow"][["phase", "start", "duration"]].rename(columns={"start": "ystart", "duration": "yellow"})
    g = pd.merge_asof(g.sort_values("end"), y.sort_values("ystart"), left_on="end", right_on="ystart", by="phase",
                      direction="forward", tolerance=1.0)
    g["hour"] = (g["start"] // 3600).astype(int)
    return g.rename(columns={"duration": "green"})[["phase", "start", "green", "yellow", "hour"]]


def obs_greens(day: str) -> pd.DataFrame:
    """Every green of a day in the signal records, in the layout of `sim_greens`."""
    from twin.loaders.phase_intervals import load_phase_intervals
    t0 = pd.Timestamp(day)
    rows = []
    for pid, lab in C.PHASE_IDS.items():
        df = load_phase_intervals(pid)
        df = df[(df["cycle_start"] >= t0) & (df["cycle_start"] < t0 + pd.Timedelta(days=1))]
        gs = (df["cycle_start"] - t0).dt.total_seconds() + df["red_duration_sec"]
        for s, g, y in zip(gs, df["green_duration_sec"], df["yellow_duration_sec"]):
            rows.append((lab, float(s), float(g), float(y)))
    out = pd.DataFrame(rows, columns=["phase", "start", "green", "yellow"])
    out["hour"] = (out["start"] // 3600).astype(int)
    return out


def crossings(d: Path) -> pd.DataFrame:
    """Every stop line crossing on the monitored movements with its time after the red started (NaN when not in red)."""
    register_types()
    moves = monitored_moves()
    phase_of = site()["red_running_movements"]
    cnt = ev.simulated_counts(d)
    cnt = cnt[cnt["movement"].isin(moves)].copy()
    iv = ev.simulated_phase_intervals(d)
    red = iv[iv["state"] == "red"]
    lat = np.full(len(cnt), np.nan)
    for ph, g in red.groupby("phase"):
        st, en = g["start"].values, g["end"].values
        m = (cnt["movement"].map(phase_of) == ph).values
        t = cnt.loc[m, "t_cross"].values
        j = np.searchsorted(st, t, side="right") - 1
        ok = (j >= 0)
        late = np.full(len(t), np.nan)
        late[ok] = t[ok] - st[j[ok]]
        inside = ok & (t < en[np.clip(j, 0, len(en) - 1)])
        late[~inside] = np.nan
        lat[m] = late
    cnt["lateness"] = lat
    return cnt


def companion_green(d: Path, t: pd.DataFrame) -> np.ndarray:
    """The field's rule applied to the model: a protected left crossing while the through phase of its approach shows green
    or yellow is a permitted turn, and is set aside from the entries after the red."""
    iv = ev.simulated_phase_intervals(d)
    flag = np.zeros(len(t), dtype=bool)
    for move, ph in site()["companion_phase"].items():
        g = iv[(iv["phase"] == ph) & (iv["state"].isin(["green", "yellow"]))].sort_values("start")
        st, en = g["start"].values, g["end"].values
        m = (t["movement"] == move).values
        tc = t.loc[m, "t_cross"].values
        j = np.searchsorted(st, tc, side="right") - 1
        ok = j >= 0
        inside = np.zeros(len(tc), dtype=bool)
        inside[ok] = tc[ok] < en[j[ok]]
        flag[m] = inside
    return flag


def after_red(t: pd.DataFrame) -> pd.DataFrame:
    return t[(t["lateness"] > 0) & (t["lateness"] <= LATENESS_CAP) & (~t["companion_green"])]


def red_entries(d: Path, day: str, seed: int, no_permitted: tuple = ()) -> pd.DataFrame:
    """Entries after the red of one run, as the red light feed would count them: one row per vehicle that crossed its
    stop line up to 10 s after its signal turned red, in the scored hours. The run logs a crossing at the end of the
    half second step in which it happened, so the time after the red is moved back by a draw between 0 and 0.5 s (a
    fixed draw per day and seed). `no_permitted`: movements whose left turn has no permitted period in this run, so a
    crossing beside a green through signal still counts."""
    t = pd.read_csv(Path(d) / "rlr_crossings.csv")
    t["lateness"] = t["lateness"] - np.random.default_rng(1000 + seed + 7 * int(day[-2:])).uniform(0, 0.5, len(t))
    t["companion_green"] = companion_green(Path(d), t)
    t.loc[t["movement"].isin(no_permitted), "companion_green"] = False
    a = after_red(t)
    return a[a["hour"].isin(HOURS)]


def measure(d: Path, day: str) -> pd.DataFrame:
    """Long table of one run: measure, key (movement or phase), hour, value."""
    from twin.signal.programs import PROTECTED
    rows = []
    cnt = ev.simulated_counts(d)
    cmp = ev.count_comparison(cnt, demand.day_counts(day))
    for _, r in cmp[cmp["hour"].isin(SPEED_HOURS)].iterrows():
        rows.append(("geh", r["movement"], int(r["hour"]), r["geh"]))
    ti = ev.tripinfo(d).merge(cnt[["veh_id", "movement", "hour"]], on="veh_id")
    ti = ti[ti["duration"] > 0]
    ti["v"] = ti["route_length"] / ti["duration"] * 3.6
    for (m, h), v in ti[ti["movement"].isin(THROUGH)].groupby(["movement", "hour"])["v"].mean().items():
        rows.append(("speed_kph", m, int(h), v))
    ti["phase"] = ti["movement"].map(PROTECTED)
    for (ph, h), g in ti.groupby(["phase", "hour"]):
        rows.append(("waiting_s", ph, int(h), g["waiting"].mean()))
        rows.append(("time_loss_s", ph, int(h), g["time_loss"].mean()))
        rows.append(("vehicles", ph, int(h), float(len(g))))       # so that delay per vehicle can be weighted and summed
    greens = sim_greens(d)
    sf = ev.zone_split_failure(d, greens)
    for (ph, h), g in sf.groupby(["phase", "hour"]):
        rows.append(("gor_pct", ph, int(h), g["gor"].mean()))
        rows.append(("ror5_pct", ph, int(h), g["ror5"].mean()))
        rows.append(("split_failure_pct", ph, int(h), 100 * g["split_failure"].mean()))
        rows.append(("greens_per_hour", ph, int(h), float(len(g))))
    st = ev.statistics(d)
    rows.append(("teleports", "all", -1, float(st["teleports"])))
    rows.append(("not_inserted", "all", -1, float(st["waiting_to_insert_at_end"])))
    rows.append(("ebrake", "all", -1, float((d / "sumo.log").read_text(encoding="utf-8", errors="replace").count("emergency braking"))))
    return pd.DataFrame(rows, columns=["measure", "key", "hour", "value"])


def trips(d: Path, day: str) -> pd.DataFrame:
    """Every vehicle of a run with its movement, hour, phase, time lost and time standing. Needs the trip file, which a
    run keeps only when asked (`simulate(..., keep=("tripinfo.xml",))`). Written by `simulate` as trips.csv.gz."""
    from twin.signal.programs import PROTECTED
    cnt = ev.simulated_counts(d)
    ti = ev.tripinfo(d).merge(cnt[["veh_id", "movement", "hour", "class_type"]], on="veh_id")
    ti = ti[ti["duration"] > 0].copy()
    ti["speed_kph"] = ti["route_length"] / ti["duration"] * 3.6
    ti["phase"] = ti["movement"].map(PROTECTED)
    return ti[["veh_id", "class_type", "movement", "phase", "hour", "duration", "time_loss", "waiting", "speed_kph"]]


# ------------------------------------------------------------------ one run
def net_variant(spec: dict) -> Path | None:
    """The copy of the network a spec asks for under `net`: the permitted lefts without a waiting point inside the
    junction (`nij`) and with a given sight distance in m (`vis`). Same geometry and link indices as the model's network.
    The copy is written once into net/variants. Call this once before starting runs side by side, so that two runs do
    not write the same file at the same time."""
    if "net" not in spec:
        return None
    from twin.safety import pet as P
    sp = demand.spec()
    pairs = [(sp["approach_edges"][m_[0]], sp["exit_edges"][m_[1]]) for m_ in site()["permitted_lefts"]]
    net_file, tag = C.NET_FINAL, ""
    (C.NET_DIR / "variants").mkdir(parents=True, exist_ok=True)
    if spec["net"].get("nij"):
        net_file, _ = P.net_without_waiting_point(net_file, C.NET_DIR / "variants" / f"{C.NET_STEM}_nij.net.xml", pairs)
        tag = "_nij"
    if spec["net"].get("vis"):
        net_file, _ = P.net_with_visibility(net_file, C.NET_DIR / "variants" / f"{C.NET_STEM}{tag}_vis{spec['net']['vis']:.0f}.net.xml", pairs, spec["net"]["vis"])
    return net_file


def simulate(spec: dict, seed: int, day: str, out_dir: Path, step: float = 0.5, fcd: bool = False, trips_table: bool = False) -> Path:
    """One day of the model given as `spec`, into `out_dir`. Nothing is run when the folder already holds its metrics.

    fcd: also save positions inside the junction box and write the near misses of the run (twin/safety/pet.py).
    trips_table: also write trips.csv.gz, one row per vehicle with its delay, before the trip file is removed."""
    unknown = set(spec) - KNOWN
    if unknown:
        raise ValueError(f"settings this run function does not know: {sorted(unknown)}")
    d = Path(out_dir)
    if done(d):
        return d
    from twin.signal.programs import NEMA_ORDER, junction_links
    st_ = site()
    params = dict(load()["base_params"])
    if "eb_delay" in spec:
        params["startup_delay_eb"] = spec["eb_delay"]
    params.update(spec.get("params") or {})
    register_types()
    d.mkdir(parents=True, exist_ok=True)
    variant = {k: params[k] for k in ("tau", "startup_delay", "accel", "min_gap", "speed_mean", "startup_delay_heavy")}
    if params.get("accel_profile"):     # acceleration falling with speed, (alpha, beta), see twin/demand/build.py
        variant["accel_profile"] = params["accel_profile"]
    sig = {**json.load(open(C.DATA_DIR / "nema_settings.json")), "vehext": spec.get("vehext", params["vehext"]), "detector_length": params["detector_length"]}
    extra, step_hooks = [], []
    if "red" in spec:               # all-red after each phase, {phase: seconds, "default": seconds}
        sig["red"] = spec["red"]
    if "vehext_phase" in spec:      # passage time per phase
        sig["vehext"] = {ph: float(spec["vehext_phase"].get(ph, params["vehext"])) for ph in NEMA_ORDER}
    if "eb_tau" in spec:            # following headways on the split approach
        params["tau_eb_left"], params["tau_eb_through"] = spec["eb_tau"]["left"], spec["eb_tau"]["through"]
    if "ring" in spec:              # the ring and barrier controller in place of SUMO's NEMA program
        f6, ring_hook = ring_controller(d, spec["ring"], sig, day=day, seed=seed)
        extra = extra + [f6]
        step_hooks.insert(0, ring_hook)
    if "sog" in spec:               # stop or go at the yellow from travel time to the stop line
        step_hooks.append(stop_or_go_hook(spec["sog"], seed, tuple(spec.get("sog_exclude") or ())))
    net_file = net_variant(spec)
    if "gap_entry" in spec:         # permitted left turners accept or refuse each gap (twin/signal/gap_entry.py)
        from twin.signal.gap_entry import GapEntry
        tls_g, links_g, _ = junction_links()
        first_g = {m: i for i, m in sorted(links_g.items(), reverse=True)}
        sp_g = demand.spec()
        turns_g = {m_: {"link": first_g[m_], "priority": {o_: first_g[o_] for o_ in over_}} for m_, over_ in st_["permitted_lefts"].items()}
        ge = spec["gap_entry"]
        step_hooks.append(GapEntry(tls_g, net_file or C.NET_FINAL, turns_g, sp_g["approach_edges"], sp_g["exit_edges"], seed,
                                   critical=tuple(ge.get("critical", (4.5, 0.8))), lag=tuple(ge.get("lag", (1.5, 0.35))),
                                   accel=float(ge.get("accel", 2.06)), startup=float(params.get("startup_delay", 0.5)), step=step,
                                   foe_accel=float(params.get("accel", 1.35)), follow=(None if ge.get("follow") is None else float(ge["follow"])),
                                   ahead=float(ge.get("ahead", 2.0))))
    hook = split_approach_hook(params)
    if "drivers" in spec:           # one builder for every driver trait (twin/demand/driver_types.py)
        from twin.demand import driver_types as DT
        first_hook = hook
        traits_for = driver_traits(spec["drivers"])

        def hook(out, built):
            first_hook(out, built)
            sp_ = demand.spec()
            for nid, t in DT.apply(out / "vtypes.add.xml", built["route_files"], sp_["approach_edges"], sp_["exit_edges"], traits_for).items():
                ev.VTYPE_TO_CLASS.setdefault(nid, ev.VTYPE_TO_CLASS.get(t) or ev.VTYPE_TO_CLASS.get(t.split("_")[0]))
    if "arrival_groups" in spec:    # arrivals of an approach released in groups (twin/demand/arrival_groups.py)
        from twin.demand import arrival_groups as AG
        inner_hook = hook

        def hook(out, built):
            inner_hook(out, built)
            AG.regroup(built["route_files"], demand.spec()["approach_edges"], spec["arrival_groups"], seed)
    extra_args = None
    if fcd:                         # positions inside the junction box, for the near miss post processor
        import sumolib
        from twin.safety import pet as P
        net_ = sumolib.net.readNet(str(C.NET_FINAL), withInternal=True)
        jid_ = json.load(open(C.NET_AUDIT_JSON))["main_junction"]["id"]
        extra = extra + [P.write_box(d / "pet_box.add.xml", P.box_shape(net_, jid_))]
        extra_args = P.sumo_args(d)
    if spec.get("sumo_args"):       # further SUMO options of the model, e.g. ["--ignore-junction-blocker", "20"]
        extra_args = list(extra_args or []) + [str(x) for x in spec["sumo_args"]]
    ev.run_day(day, d, "nema", seed=seed, variant=variant, signal_params=sig, route_hook=hook, extra_additionals=extra, step=step, net_file=net_file,
               extra_args=extra_args, step_hooks=step_hooks or None, lane_mode=st_.get("lane_mode", "steer"))
    if fcd:
        ev.simulated_counts(d)[["veh_id", "movement", "class_type"]].to_csv(d / "pet_users.csv", index=False)
        P.process(d, net_, jid_, day)
    crossings(d).to_csv(d / "rlr_crossings.csv", index=False)
    if trips_table:
        trips(d, day).to_csv(d / "trips.csv.gz", index=False)
    measure(d, day).to_json(d / "metrics.json", orient="records")
    for f in SLIM:
        (d / f).unlink(missing_ok=True)
    return d
