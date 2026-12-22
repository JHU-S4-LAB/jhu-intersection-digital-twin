"""Run one simulated day and measure it the way BlueCity measures the real one.

Counts: a vehicle is counted for its movement in the hour it LEAVES the approach edge (crosses the stop bar),
read from SUMO's vehroute output with exit times. Lane entries: stop bar lane area detectors, 5 minute periods.

Lane steering (`lane_mode="steer"`, the default): every vehicle draws its stop bar lane from the lane use table
(twin.demand.lane_use) for its movement and period of day. It is inserted in the feeder lane that leads to that
lane and, on each edge of its approach, told through TraCI to move to and stay in the lane that leads there.
The road geometry is the real one; only the choice of lane is taken from measurement.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd

from twin import config as C
from twin.demand import build as demand
from twin.demand import lane_use
from twin.metrics.geh import geh
from twin.network import detectors
from twin.signal import programs

VTYPE_TO_CLASS = {v: k for k, v in demand.CLASS_TO_VTYPE.items()}
SIM_END = 87300


def sumo_exe() -> str:
    exe = shutil.which("sumo")
    if exe:
        return exe
    return str(Path(os.environ["SUMO_HOME"]) / "bin" / "sumo.exe")


def lane_plans(net_path: Path) -> dict[tuple[str, int], dict[str, int]]:
    """(approach letter, stop bar lane position 0 = median .. 3 = curb) -> {edge id: lane index to be in}.

    Walks the feeder chain backwards from the target lane on the approach edge along the lane to lane
    connections of the network, so the plan follows the real geometry.
    """
    import sumolib

    net = sumolib.net.readNet(str(net_path))
    spec = demand.spec()
    plans = {}
    for letter, appr_id in spec["approach_edges"].items():
        chain = spec["route_chains"]["upstream"][letter] + [appr_id]
        appr = net.getEdge(appr_id)
        veh = sorted([l.getIndex() for l in appr.getLanes() if l.allows("passenger")], reverse=True)  # median first
        for pos, target in enumerate(veh):
            plan = {appr_id: target}
            want = target
            for up_id, down_id in zip(reversed(chain[:-1]), reversed(chain[1:])):
                up, down = net.getEdge(up_id), net.getEdge(down_id)
                feeders = sorted({c.getFromLane().getIndex() for c in up.getConnections(down) if c.getToLane().getIndex() == want})
                if not feeders:  # no lane leads straight there: take the nearest connected lane
                    conns = [(abs(c.getToLane().getIndex() - want), c.getFromLane().getIndex()) for c in up.getConnections(down)]
                    feeders = [min(conns)[1]]
                want = feeders[len(feeders) // 2]
                plan[up_id] = want
            plans[(letter, pos)] = plan
    return plans


def assign_lanes(route_files: list[Path], seed: int, plans: dict) -> dict[str, dict[str, int]]:
    """Draw a stop bar lane per vehicle from the lane use table; set departLane; return vehicle id -> plan."""
    table = lane_use.load_table()
    spec = demand.spec()
    appr = {v: k for k, v in spec["approach_edges"].items()}
    exits = {v: k for k, v in spec["exit_edges"].items()}
    rng = np.random.default_rng(seed)
    out = {}
    for f in route_files:
        tree = ET.parse(f)
        for v in tree.getroot().iter("vehicle"):
            edges = v.find("route").get("edges").split()
            o = next(i for i, e in enumerate(edges) if e in appr)
            mov = appr[edges[o]] + exits[edges[o + 1]]
            d = lane_use.DIRECTION_OF[mov[0]]
            period = lane_use.period_of(int(float(v.get("depart")) // 3600) % 24)
            shares = table["periods"][period][d][mov]
            p = np.array([shares[lane] for lane in lane_use.LANE_ORDER[d]], dtype=float)
            pos = int(rng.choice(len(p), p=p / p.sum()))
            plan = plans[(mov[0], pos)]
            v.set("departLane", str(plan[edges[0]]))
            out[v.get("id")] = plan
        tree.write(f, encoding="UTF-8", xml_declaration=True)
    return out


def _steered_run(cmd: list[str], veh_plan: dict[str, dict[str, int]], plans: dict, tod: list | None = None, tls_id: str | None = None,
                 out_dir: Path | None = None, step: float = 0.5, step_hooks: list | None = None) -> None:
    # tod: optional time of day plan for a NEMA controller, [(start_seconds, {phase label: max green}), ...] applied in order.
    # out_dir: when given, per step presence on every stop bar lane area detector (the BlueCity lane zones) is saved to
    # zone_occupancy.npz, for per cycle occupancy and split failure the way BlueCity computes them.
    # step_hooks: objects with start(traci), step(traci, time) and finish(out_dir), called around every simulation step
    # (twin/signal/stop_or_go.py: the stop-or-go choice at the yellow, coupled gap-out of two phases).
    import traci
    import traci.constants as tc

    edges = sorted({e for plan in plans.values() for e in plan})
    traci.start(cmd, label=f"twin{os.getpid()}_{time.time_ns()}")
    schedule = sorted(tod or [], key=lambda x: x[0])
    n_steps = int(SIM_END / step) + 2
    try:
        for e in edges:
            traci.edge.subscribe(e, [tc.LAST_STEP_VEHICLE_ID_LIST])
        zones = sorted(traci.lanearea.getIDList()) if out_dir is not None else []
        for z in zones:
            traci.lanearea.subscribe(z, [tc.LAST_STEP_VEHICLE_NUMBER])
        occ = {z: np.zeros(n_steps, dtype=np.uint8) for z in zones}
        commanded = set()
        for h in step_hooks or []:
            h.start(traci)
        while traci.simulation.getTime() < SIM_END:
            traci.simulationStep()
            for h in step_hooks or []:
                h.step(traci, traci.simulation.getTime())
            if zones:
                k = int(round(traci.simulation.getTime() / step))
                if k < n_steps:
                    for z, res in traci.lanearea.getAllSubscriptionResults().items():
                        occ[z][k] = res[tc.LAST_STEP_VEHICLE_NUMBER]
            if schedule and traci.simulation.getTime() >= schedule[0][0]:
                _, maxes = schedule.pop(0)
                greens = [str(float(maxes.get(str(ph), 0))) for ph in range(1, 9)]
                traci.trafficlight.setNemaMaxGreens(tls_id, " ".join(greens))
            for e, res in traci.edge.getAllSubscriptionResults().items():
                for vid in res[tc.LAST_STEP_VEHICLE_ID_LIST]:
                    key = (vid, e)
                    if key in commanded:
                        continue
                    commanded.add(key)
                    plan = veh_plan.get(vid)
                    if plan is not None and e in plan:
                        traci.vehicle.changeLane(vid, plan[e], 3600.0)
    finally:
        traci.close()
    if out_dir is not None and zones:
        np.savez_compressed(out_dir / "zone_occupancy.npz", step=step, **occ)
    for h in step_hooks or []:
        h.finish(out_dir)


def run_day(day: str, out_dir: Path, signal_mode: str, seed: int = 42, table: pd.DataFrame | None = None,
            variant: str = "prior", step: float = 0.5, lane_mode: str | None = "steer", gui: bool = False, profile: str = "telemetry", begin: int = 0,
            signal_params: dict | None = None, route_hook=None, extra_additionals: list | None = None, extra_args: list | None = None, net_file: Path | None = None,
            step_hooks: list | None = None) -> dict:
    # route_hook(out_dir, built): optional edit of the generated demand (route and vtype files) before the run,
    # for experiments such as approach specific driver types or platooned arrivals.
    # extra_additionals: further SUMO additional files (e.g. a variable speed sign standing in for a downstream restraint).
    # extra_args: further SUMO command line options (e.g. position output for the near miss post processor).
    # net_file: a copy of the network with identical geometry and link indices (e.g. other link visibility); default the model's network.
    out_dir.mkdir(parents=True, exist_ok=True)
    if isinstance(variant, dict):  # calibration parameters -> vehicle types (lane hold applied inside)
        variant = demand.vtype_set(variant, hold=(lane_mode == "steer"))
    elif lane_mode == "steer" and not variant.endswith("_hold"):
        variant = variant + "_hold"  # steered vehicles keep their lane: no discretionary lane changes
    built = demand.build_day(day, out_dir, seed=seed, table=table, variant=variant, profile=profile)
    if route_hook is not None:
        route_hook(out_dir, built)
    for h in step_hooks or []:      # controllers that act during the run read the final demand first
        h.prepare(built["route_files"], out_dir)
    sig_info = programs.write_program(out_dir / "signal.add.xml", day, signal_mode, signal_params)
    site = json.load(open(C.SITE_JSON))
    audit = json.load(open(C.NET_AUDIT_JSON))
    detectors.build(site, audit, out_dir / "detectors.add.xml", freq=300, edge_freq=3600)
    lane_use.write_lane_loops(out_dir / "lane_loops.add.xml", audit)
    tls_id = audit["main_junction"]["id"]
    tls_xml = "<additional><timedEvent type=" + chr(34) + "SaveTLSSwitchStates" + chr(34) + " source=" + chr(34) + tls_id + chr(34) + " dest=" + chr(34) + "tls_states.xml" + chr(34) + "/></additional>"
    (out_dir / "tls_out.add.xml").write_text(tls_xml, encoding="utf-8")  # every signal switch, for simulated phase intervals
    cmd = [
        sumo_exe(), "-n", str(net_file or C.NET_FINAL),
        "-r", ",".join(str(p) for p in built["route_files"]),
        "-a", ",".join([str(out_dir / f) for f in ("vtypes.add.xml", "signal.add.xml", "detectors.add.xml", "lane_loops.add.xml", "tls_out.add.xml")]
                       + [str(p) for p in (extra_additionals or [])]),
        "--begin", str(begin), "--end", str(SIM_END), "--step-length", str(step), "--seed", str(seed),
        "--vehroute-output", str(out_dir / "vehroutes.xml"), "--vehroute-output.exit-times", "true",
        "--vehroute-output.write-unfinished", "true",
        "--statistic-output", str(out_dir / "statistics.xml"),
        "--tripinfo-output", str(out_dir / "tripinfo.xml"), "--tripinfo-output.write-unfinished", "true",
        "--time-to-teleport", "300", "--no-step-log", "true",
        "--log", str(out_dir / "sumo.log"),
    ]
    cmd += [str(a) for a in (extra_args or [])]
    if gui:  # watch the run: same simulation in sumo-gui, zoomed on the intersection
        cmd[0] = str(Path(cmd[0]).with_name("sumo-gui.exe"))
        cmd += ["--start", "true", "--delay", "30", "--gui-settings-file", str(C.NET_DIR / "view" / "gui.settings.xml")]
    (out_dir / "sumo_cmd.txt").write_text(" ".join(cmd) + "\n", encoding="utf-8")
    t0 = time.time()
    if lane_mode in ("steer", "free"):
        # "free": the site has no lane by lane counts to fit a lane use table on, so drivers choose their lanes themselves.
        plans = lane_plans(C.NET_FINAL) if lane_mode == "steer" else {}
        veh_plan = assign_lanes(built["route_files"], seed, plans) if lane_mode == "steer" else {}
        tod = None
        if signal_mode == "nema" and signal_params and signal_params.get("tod"):
            from twin.signal.programs import NEMA_DEFAULTS
            base = {**NEMA_DEFAULTS["max"], **signal_params.get("max", {})}
            tod = [(t, {**base, **m}) for t, m in signal_params["tod"]]
        _steered_run(cmd, veh_plan, plans, tod=tod, tls_id=tls_id, out_dir=out_dir, step=step, step_hooks=step_hooks)
    else:
        cp = subprocess.run(cmd, capture_output=True, text=True, cwd=str(out_dir))
        if cp.returncode != 0:
            raise RuntimeError(f"sumo failed: {(cp.stderr or cp.stdout)[-800:]}")
    wall = time.time() - t0
    info = {"day": day, "signal": sig_info, "seed": seed, "variant": variant if isinstance(variant, str) else "params", "lane_mode": lane_mode, "arrival_profile": built.get("profile"),
            "wall_seconds": round(wall, 1), "input_totals": built["totals"], "out_dir": str(out_dir)}
    json.dump(info, open(out_dir / "run_info.json", "w"), indent=1)
    return info


def simulated_counts(out_dir: Path) -> pd.DataFrame:
    """One row per vehicle that crossed the stop bar: movement, class_type, hour of crossing, vehicle id."""
    spec = demand.spec()
    appr = {v: k for k, v in spec["approach_edges"].items()}
    exits = {v: k for k, v in spec["exit_edges"].items()}
    rows = []
    for _, el in ET.iterparse(out_dir / "vehroutes.xml", events=("end",)):
        if el.tag != "vehicle":
            continue
        route = el.find("route")
        if route is not None:
            edges = route.get("edges").split()
            times = (route.get("exitTimes") or "").split()
            o = next((i for i, e in enumerate(edges) if e in appr), None)
            if o is not None and o + 1 < len(edges) and edges[o + 1] in exits and o < len(times):
                t = float(times[o])
                if t >= 0:
                    rows.append((appr[edges[o]] + exits[edges[o + 1]], VTYPE_TO_CLASS.get(el.get("type").split("@")[0], "?"),
                                 int(t // 3600), t, float(el.get("depart")), el.get("id")))
        el.clear()
    return pd.DataFrame(rows, columns=["movement", "class_type", "hour", "t_cross", "depart", "veh_id"])


def statistics(out_dir: Path) -> dict:
    root = ET.parse(out_dir / "statistics.xml").getroot()
    v, t = root.find("vehicles"), root.find("teleports")
    return {"loaded": int(v.get("loaded")), "inserted": int(v.get("inserted")), "running_at_end": int(v.get("running")),
            "waiting_to_insert_at_end": int(v.get("waiting")), "teleports": int(t.get("total")),
            "teleports_jam": int(t.get("jam")), "teleports_yield": int(t.get("yield")),
            "teleports_wrong_lane": int(t.get("wrongLane"))}


def count_comparison(sim: pd.DataFrame, table: pd.DataFrame) -> pd.DataFrame:
    """Per movement and hour: counted (input) and simulated volume (all vehicle classes), GEH and RNSE."""
    obs = table.groupby(["hour", "movement"])["count"].sum().unstack("movement").reindex(
        index=range(24), columns=C.TURNING_MOVEMENTS).fillna(0)
    s = sim[sim["hour"] < 24].groupby(["hour", "movement"]).size().unstack("movement").reindex(
        index=range(24), columns=C.TURNING_MOVEMENTS).fillna(0)
    rows = []
    for h in range(24):
        for m in C.TURNING_MOVEMENTS:
            o, x = float(obs.at[h, m]), float(s.at[h, m])
            rows.append({"hour": h, "movement": m, "counted": o, "simulated": x, "geh": float(geh(x, o)),
                         "rnse": float(abs(x - o) / np.sqrt(o)) if o > 0 else (0.0 if x == 0 else np.inf)})
    return pd.DataFrame(rows)


def class_shares(sim: pd.DataFrame, table: pd.DataFrame, hours=range(6, 20)) -> pd.DataFrame:
    o = table[table["hour"].isin(list(hours))].groupby("class_type")["count"].sum()
    s = sim[sim["hour"].isin(list(hours))].groupby("class_type").size()
    out = pd.DataFrame({"counted_share": 100 * o / o.sum(), "simulated_share": 100 * s / s.sum()}).fillna(0)
    out["diff_points"] = out["simulated_share"] - out["counted_share"]
    return out


def detector_entries(out_dir: Path) -> pd.DataFrame:
    """5 minute entries per stop bar detector: t (seconds), zone ('NB-LT'), direction, lane, entries."""
    rows = []
    for _, el in ET.iterparse(out_dir / "detectors_e2.out.xml", events=("end",)):
        if el.tag == "interval":
            d, lane, _ = el.get("id").split("_")
            rows.append((float(el.get("begin")), f"{d}-{lane}", d, lane, float(el.get("nVehEntered"))))
            el.clear()
    return pd.DataFrame(rows, columns=["t", "zone", "direction", "lane", "entries"])


def sim_lane_shares(det: pd.DataFrame, hours=range(6, 20)) -> pd.DataFrame:
    d = det[(det["t"] // 3600).isin(list(hours))]
    tot = d.groupby(["direction", "lane"])["entries"].sum().rename("entries").reset_index()
    tot["share"] = tot["entries"] / tot.groupby("direction")["entries"].transform("sum")
    return tot


# representative link per NEMA phase: the movement whose protected green ('G') exists only in that phase
PHASE_LINK_MOVEMENT = dict(C.SITE["phase_link_movement"])        # of the site, from its settings file


def simulated_phase_intervals(out_dir: Path) -> pd.DataFrame:
    # One row per colour interval per phase from tls_states.xml: phase, state (green/yellow/red), start, end, duration (s).
    from twin.signal.programs import junction_links
    _, links, _ = junction_links()
    idx = {ph: next(i for i, m in links.items() if m == mv) for ph, mv in PHASE_LINK_MOVEMENT.items()}
    cur = {ph: None for ph in idx}
    t_cur = {ph: 0.0 for ph in idx}
    rows = []
    last_t = 0.0
    for _, el in ET.iterparse(out_dir / "tls_states.xml", events=("end",)):
        if el.tag != "tlsState":
            continue
        t, st = float(el.get("time")), el.get("state")
        last_t = t
        for ph, i in idx.items():
            c = st[i]
            colour = "green" if c == "G" else ("yellow" if c == "y" else "red")
            if colour != cur[ph]:
                if cur[ph] is not None:
                    rows.append((ph, cur[ph], t_cur[ph], t, t - t_cur[ph]))
                cur[ph], t_cur[ph] = colour, t
        el.clear()
    for ph in idx:
        if cur[ph] is not None:
            rows.append((ph, cur[ph], t_cur[ph], last_t, last_t - t_cur[ph]))
    return pd.DataFrame(rows, columns=["phase", "state", "start", "end", "duration"])


def tripinfo(out_dir: Path) -> pd.DataFrame:
    # One row per vehicle: id, depart, arrival, duration, waiting time, time loss, route length (from tripinfo.xml).
    rows = []
    for _, el in ET.iterparse(out_dir / "tripinfo.xml", events=("end",)):
        if el.tag == "tripinfo":
            rows.append((el.get("id"), float(el.get("depart")), float(el.get("arrival")), float(el.get("duration")),
                         float(el.get("waitingTime")), float(el.get("timeLoss")), float(el.get("routeLength")), (el.get("vType") or "").split("@")[0]))
            el.clear()
    return pd.DataFrame(rows, columns=["veh_id", "depart", "arrival", "duration", "waiting", "time_loss", "route_length", "vtype"])


def stop_bar_crossings(out_dir: Path) -> pd.DataFrame:
    # One row per vehicle entering a stop bar loop: loop id (e.g. NB_L1), time, vehicle id, speed (m/s).
    rows = []
    for _, el in ET.iterparse(out_dir / "lane_loops.out.xml", events=("end",)):
        if el.tag == "instantOut":
            if el.get("state") == "enter":
                rows.append((el.get("id"), float(el.get("time")), el.get("vehID"), float(el.get("speed"))))
            el.clear()
    return pd.DataFrame(rows, columns=["loop", "t", "veh_id", "speed"])


def loop_occupancy(out_dir: Path, step: float = 0.5) -> dict[str, "np.ndarray"]:
    # Per stop bar loop: boolean array over the day at `step` resolution, True while a vehicle is on the loop.
    n = int(SIM_END / step) + 1
    occ = {}
    for _, el in ET.iterparse(out_dir / "lane_loops.out.xml", events=("end",)):
        if el.tag == "instantOut":
            k = int(round(float(el.get("time")) / step))
            a = occ.setdefault(el.get("id"), np.zeros(n, dtype=bool))
            if 0 <= k < n:
                a[k] = True
            el.clear()
    return occ


# BlueCity lane zones (stop bar lane area detectors) that belong to each NEMA phase, by detector id prefix
PHASE_ZONES = {k: list(v) for k, v in C.SITE["phase_zones"].items()}        # of the site, from its settings file


def zone_occupancy(out_dir: Path) -> tuple[dict[str, np.ndarray], float]:
    # {detector id: vehicles on the zone per step (uint8)}, step length in seconds
    z = np.load(out_dir / "zone_occupancy.npz")
    step = float(z["step"])
    return {k: z[k] for k in z.files if k != "step"}, step


def zone_split_failure(out_dir: Path, greens: pd.DataFrame, yellow_default: float = 4.0) -> pd.DataFrame:
    # Per green interval of each phase, BlueCity's measures over that phase's 18 m lane zones: gor = share of the green
    # with a vehicle present on any zone of the phase, ror5 = same over the first 5 s of the following red, and
    # split_failure = both >= 80%. `greens` has phase, start, green, yellow, hour (as scripts/week3_controller.sim_greens).
    occ, step = zone_occupancy(out_dir)
    rows = []
    for ph, prefixes in PHASE_ZONES.items():
        arrs = [v > 0 for k, v in occ.items() if any(k.startswith(p) for p in prefixes)]
        if not arrs:
            continue
        present = np.logical_or.reduce(arrs)
        for _, g in greens[greens["phase"] == ph].iterrows():
            a, b = int(g["start"] / step), int((g["start"] + g["green"]) / step)
            yd = g["yellow"] if pd.notna(g.get("yellow", np.nan)) else yellow_default
            r0 = int((g["start"] + g["green"] + yd) / step)
            r1 = r0 + int(5 / step)
            if b <= a or r1 > len(present):
                continue
            gor = 100 * present[a:b].mean()
            ror5 = 100 * present[r0:r1].mean()
            rows.append({"phase": ph, "start": g["start"], "hour": int(g["hour"]), "green": g["green"], "gor": gor, "ror5": ror5,
                         "split_failure": bool(gor >= 80 and ror5 >= 80)})
    return pd.DataFrame(rows)
