"""Drive test: one vehicle per movement (16 incl. U turns), explicit route, 120 s each, no errors allowed.

Usage: python scripts/drive_test.py [--net net/lottsford.net.xml] [--audit reports/net_audit_final.json]
                                    [--out reports/drive_test.md]

The approach and exit edge per BlueCity letter come from the audit JSON written by twin.network.audit.
Each movement is simulated on its own (fresh sumo run) so a failure is attributable. Pass = the vehicle
arrives, no teleport, no collision, no routing error or warning about the route in the sumo log.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twin import config as C  # noqa: E402


def sumo_exe() -> str:
    exe = shutil.which("sumo")
    if exe:
        return exe
    sh = os.environ.get("SUMO_HOME")
    if sh:
        cand = Path(sh) / "bin" / "sumo.exe"
        if cand.exists():
            return str(cand)
    raise FileNotFoundError("sumo not found")


def run_one(net: Path, movement: str, from_edge: str, to_edge: str, workdir: Path, duration: int = 120) -> dict:
    workdir.mkdir(parents=True, exist_ok=True)
    rou = workdir / f"drive_{movement}.rou.xml"
    rou.write_text(
        f"""<routes>
  <vType id="car" vClass="passenger" length="4.5" maxSpeed="20"/>
  <vehicle id="v_{movement}" type="car" depart="0" departLane="best" departSpeed="0">
    <route edges="{from_edge} {to_edge}"/>
  </vehicle>
</routes>
""",
        encoding="utf-8",
    )
    trip = workdir / f"drive_{movement}.tripinfo.xml"
    log = workdir / f"drive_{movement}.log"
    cmd = [
        sumo_exe(), "-n", str(net), "-r", str(rou), "--tripinfo-output", str(trip),
        "--begin", "0", "--end", str(duration), "--no-step-log", "true", "--duration-log.disable", "true",
        "--collision.action", "warn", "--time-to-teleport", "60", "--ignore-route-errors", "false",
        "--message-log", str(log), "--verbose", "true", "--seed", "1",
    ]
    cp = subprocess.run(cmd, capture_output=True, text=True)
    text = (cp.stdout or "") + (cp.stderr or "") + (log.read_text(encoding="utf-8", errors="replace") if log.exists() else "")
    arrived = False
    duration_s = None
    if trip.exists():
        root = ET.parse(trip).getroot()
        ti = root.find("tripinfo")
        if ti is not None:
            arrived = True
            duration_s = float(ti.get("duration"))
    issues = []
    for pat, name in [(r"[Tt]eleport", "teleport"), (r"[Cc]ollision", "collision"), (r"[Ee]rror", "error"),
                      (r"no connection|not connected|route.*invalid|Invalid route", "routing")]:
        if re.search(pat, text):
            issues.append(name)
    return {
        "movement": movement, "from_edge": from_edge, "to_edge": to_edge, "returncode": cp.returncode,
        "arrived": arrived, "duration_s": duration_s, "issues": sorted(set(issues)),
        "pass": cp.returncode == 0 and arrived and not issues,
        "log_excerpt": "\n".join(l for l in text.splitlines() if re.search(r"Warning|Error", l))[:800],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--net", default=str(C.NET_FINAL))
    ap.add_argument("--audit", default=str(C.NET_AUDIT_JSON))
    ap.add_argument("--out", default=str(C.REPORTS_DIR / "drive_test.md"))
    ap.add_argument("--workdir", default=str(C.REPORTS_DIR / "sim_out" / "drive_test"))
    args = ap.parse_args(argv)
    audit = json.load(open(args.audit))
    in_edges = {k: v[0]["edge"] for k, v in audit["incoming"].items()}
    out_edges = {k: v[0]["edge"] for k, v in audit["outgoing"].items()}
    results = []
    for m in C.ALL_MOVEMENTS:
        o, d = m[0], m[1]
        if o not in in_edges or d not in out_edges:
            results.append({"movement": m, "pass": False, "issues": ["no edge for letter"], "from_edge": in_edges.get(o), "to_edge": out_edges.get(d), "arrived": False, "duration_s": None, "log_excerpt": ""})
            continue
        results.append(run_one(Path(args.net), m, in_edges[o], out_edges[d], Path(args.workdir)))
        print(m, "PASS" if results[-1]["pass"] else "FAIL", results[-1].get("issues"))
    n_pass = sum(r["pass"] for r in results)
    lines = [f"# Drive test: `{Path(args.net).name}`\n",
             f"One vehicle per movement, explicit two edge route, 120 s, collision.action warn, time-to-teleport 60 s.\n",
             f"**{n_pass} of {len(results)} movements pass.**\n",
             "| Movement | Turn | From edge | To edge | Arrived | Travel time s | Issues | Result |",
             "|---|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['movement']} | {C.turn_type(r['movement'])} | `{r['from_edge']}` | `{r['to_edge']}` | "
                     f"{'yes' if r['arrived'] else 'no'} | {r['duration_s'] if r['duration_s'] is not None else '-'} | "
                     f"{', '.join(r['issues']) or '-'} | {'PASS' if r['pass'] else 'FAIL'} |")
    fails = [r for r in results if not r["pass"] and r.get("log_excerpt")]
    if fails:
        lines.append("\n## Log excerpts for failures\n")
        for r in fails:
            lines.append(f"### {r['movement']}\n```\n{r['log_excerpt']}\n```")
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    json.dump(results, open(Path(args.out).with_suffix(".json"), "w"), indent=1)
    print("wrote", args.out)
    return 0 if n_pass == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
