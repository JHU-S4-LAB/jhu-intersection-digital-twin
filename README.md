# Intersection Twin: Testing Signal Changes in a SUMO Model Built from BlueCity Analytics

Code and results for a method that builds a digital twin of a signalized intersection, a traffic simulation built
from BlueCity analytics. The method checks the model against days it was not tuned on and uses it to test a change to
the signal before the change is made on the road.

The method was developed at **Lottsford Rd & Medical Center Dr** (Largo, Maryland) and repeated at
**Marlboro Pike & Brooks Dr** (Capitol Heights, Maryland). One code base serves both. Everything that belongs to one
intersection is in its own folder.

Oscar Munoz, S4 Lab, Johns Hopkins University, fall 2026.

## Contents

1. [Research questions](#1-research-questions)
2. [Repository structure](#2-repository-structure)
3. [Method in brief](#3-method-in-brief)
4. [Results](#4-results)
5. [Installation](#5-installation)
6. [Data](#6-data)
7. [Usage](#7-usage)
8. [Reproducing the results](#8-reproducing-the-results)
9. [Documents](#9-documents)
10. [Citation and credits](#10-citation-and-credits)

## 1. Research questions

1. Can a model built from BlueCity data reproduce an intersection's signal and traffic?
2. Does the model react to a real signal change the way the road did?
3. Does it also reproduce near misses and red light running?
4. What would each option for a left turn do to safety and delay?

## 2. Repository structure

```
twin/                     the method, as a Python package
  loaders/                one reader per BlueCity feed, and the view builder
  network/                network from OpenStreetMap, corrections, audit
  demand/                 traffic from counts, lane use, driver types, pedestrian calls
  signal/                 ring and barrier controller, gap acceptance, stop or go at the yellow
  metrics/, safety/       stop line measures, delay, near misses
  calibration/            day screening, yardstick, calibration procedure, what-if effect
  model.py                one run of a model from its settings file
  scoring.py              model against BlueCity
  results.py              the tests behind the key results, and the command that reproduces them
  cli.py                  the commands
sites/
  lottsford/              first intersection: data/ (settings), net/ (network), reports/ (network audit)
  marlboro/               second intersection, same layout
scripts/                  reproduce.py, fetch_osm.py, drive_test.py
tests/                    unit tests
docs/                     method, reproduction, sites, assumptions and limitations, next steps, sources
```

No BlueCity data, no credentials and no simulation output are in the repository. The files under `sites/*/data/` hold
settings and summary statistics only.

## 3. Method in brief

```
BlueCity store --> view of some days --> run the model --> score against BlueCity --> what-if
```

| Step | Command | What it does |
|---|---|---|
| Data | `view` | copies the feeds of a date range from the pipeline's store into a folder |
| Days | `days` | screens every day (records complete, how the signal ran, ordinary traffic) and divides the usable days into tuning days and test days. Days under another signal operation are listed apart, as a real change the model can be tested on |
| Yardstick | `field`, `spread` | BlueCity's normal range: the day to day spread of every measure |
| Calibration | `timers`, `calibrate` | reads the signal's timers from its records, then fits the settings the data does not hold, one statistic per setting, on tuning days only |
| Run | `run` | simulates a day in SUMO: the day's counted traffic, the signal controller, drivers who differ from one another |
| Score | `score` | the model against BlueCity on the same days |
| What-if | `whatif` | the same days with one change to the signal, effect with a 95% interval |
| Key results | `reproduce` | the tests of record, from the store to the numbers |

**What goes in:** vehicle counts by movement and hour, lane use, pedestrian crossing counts, the signal's timers read
from its own records, the road layout from OpenStreetMap, and driver settings from published studies.

**What the model is checked on, and never given:** how long each green lasts, how often each phase is served, how full
the stop line zones are, split failures, the wait of the first vehicle in line, entries after the red, and near
misses. Counts match by construction and carry no weight as evidence.

The tests are the same code at every intersection (`twin/results.py`). A site's file `data/key_results.json` only says
which days each test reads.

| Test | Question | What it reports |
|---|---|---|
| `match` | 1 | how many measures are inside BlueCity's normal range on test days, and the typical error |
| `change` | 2 | for every measure that moved on the road after a real signal change: did the model move the same way, and by how much |
| `near_miss_change` | 3 | near misses of a left turn before and after that change, road and model |
| `red_entries` | 3 | vehicles entering on red, road and model |
| `options` | 4 | each option against the signal as it is: near misses, entries on red, delay |

Full description: [docs/METHOD.md](docs/METHOD.md).

## 4. Results

A measure matches when the model's average is inside BlueCity's normal range: the mean of the reference days plus or
minus two standard deviations of a day.

### Signal and traffic, both intersections

| | Lottsford | Marlboro Pike |
|---|---|---|
| Test days | ten new weekdays, Nov 30 to Dec 11, 2026 | four check weekdays, Jan 20 to 23, 2026 |
| Measures that match (question 1) | 21 of 30 | 12 of 23 |
| Typical error | 5% | 10% |
| Real signal change | fixed green times, July 2026 | side street phases in every cycle, a January weekend |
| Measures that moved on the road (question 2) | 21 | 14 |
| Of them the model moved the same way | 21 | 14 |
| Of them the model's change is between half and double | 20 | 12 |

The check at Marlboro Pike is weaker than the one at Lottsford: its test days were also used to read the signal's time
limits and BlueCity's normal range. Two intersections show that the steps can be repeated. They do not show that the method works everywhere.

### Safety and the two options, Lottsford

The northbound left turn has a green arrow of up to 10 s and may also turn on the green ball. Option 1 lengthens the
arrow to 15 s. Option 2 lets the turn go on its arrow only.

| Question | Test | Result | Verdict |
|---|---|---|---|
| 3 | Near misses of the northbound left turn, normal signal | 189 a day in the model, 176 in BlueCity | Good |
| 3 | The same near misses after the July change | up 16% on the road, no change in the model | Not yet |
| 3 | Vehicles entering on red, January 12 to 16 | 212 a day in the model, 237 in BlueCity (11% low). Northbound left: 34 and 42 (20% low) | Not sure |
| 4 | Option 2 | It removes the conflict behind 190 of the 258 near misses a day. The model estimates 74% fewer (68 to 79), about 12 more seconds of delay for the left turn and 2 for the average vehicle | Estimate |
| 4 | Option 1 | Likely fewer near misses, amount not known. The model gives 17% fewer, but it did not pass the near miss test above, so this number is not used | Not known |

The model can estimate how traffic reacts to a signal change. It still has issues with near misses. Vehicle paths
from the lab's edge server could help address them, because driver behavior would be measured and no longer assumed.

Assumptions and limits: [docs/ASSUMPTIONS_AND_LIMITATIONS.md](docs/ASSUMPTIONS_AND_LIMITATIONS.md).
Open tasks: [docs/NEXT_STEPS.md](docs/NEXT_STEPS.md).

## 5. Installation

- Python 3.12
- SUMO 1.27.1, with `SUMO_HOME` set (results are reproducible to the last digit on this version)
- The lab's JHU lidar analytics pipeline (`jhu-lidar-analytics-pipeline`) with its PostgreSQL store. This repository
  only reads from it.

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt sumolib==1.27.1 traci==1.27.1
python -m pytest -q
```

The tests need no BlueCity data. Two of them read the pipeline's folder and are skipped when it is not there.

## 6. Data

No BlueCity data and no credentials are stored in this repository. The data comes from the lab's JHU lidar analytics
system.

1. Get access to the lab's JHU lidar analytics pipeline and its BlueCity credentials from the lab. The credentials
   stay in the pipeline's own `.env` file. This repository never reads them.
2. Run the pipeline for the site and the date range you need. It files the feeds in its PostgreSQL store.
3. Tell this code where the pipeline folder and its store are:

```
set TWIN_PIPELINE_ROOT=C:\path\to\jhu-lidar-analytics-pipeline
set TWIN_STORE_URL=postgresql://postgres@127.0.0.1:55432/bluecity
```

4. `python -m twin --site lottsford view --start <day> --end <day>` then writes those days from the store into the
   site's `data/evidence_views/`.

The zone outlines, the phase table and the applied configuration of a site are read from the folder a pipeline run
wrote for it. Its name under the pipeline folder is `site.evidence_folder` in the site's `data/model.json`. If your run
wrote it somewhere else, name it with `set TWIN_EVIDENCE_DIR=C:\path\to\that\folder`.

The date ranges behind each result are listed in [docs/REPRODUCE.md](docs/REPRODUCE.md).

## 7. Usage

Name the intersection first, with `--site <name>` or with `set TWIN_SITE=<name>`.

```
python -m twin --site lottsford view   --start 2026-10-05 --end 2026-10-08
python -m twin --site lottsford days   --view <view> --start 2026-10-05 --end 2026-10-08
python -m twin --site lottsford run    --view <view> --days 2026-10-05,2026-10-06
python -m twin --site lottsford score  --view <view> --days 2026-10-05,2026-10-06
```

`<view>` is the folder the first command prints. One day takes two to three minutes. Each day runs with three random
seeds unless `--seeds` says otherwise. Runs go to the site's `reports/sim_out/`, reports to its `reports/scorecards/`.

A what-if is one change to the model's settings, written as JSON:

```
python -m twin --site lottsford whatif run    --view <view> --days 2026-10-05,2026-10-06 --name arrow_15 --title "northbound left arrow up to 15 s" --change "{\"ring\": {\"max\": {\"3\": 15}}}"
python -m twin --site lottsford whatif report --view <view> --days 2026-10-05,2026-10-06 --name arrow_15
```

The report gives, for every phase: delay per vehicle, the measures BlueCity reports, and entries after the red, each
as it is and with the change, with a 95% interval over the days. `--trips` adds the spread over drivers.
`--positions` saves vehicle positions inside the junction and writes the near misses of each run.

To look at a network without any BlueCity data, open `sites/lottsford/net/lottsford_view.sumocfg` in `sumo-gui`. It
shows the lanes, the detectors and 16 test vehicles, one from every approach to every exit.

Every command is listed by `python -m twin --help`. Settings a what-if can change are in
[docs/METHOD.md](docs/METHOD.md), section 3.

## 8. Reproducing the results

```
python -m twin --site lottsford reproduce list
python -m twin --site lottsford reproduce new_days
python -m twin --site lottsford reproduce all
python -m twin --site marlboro  reproduce all
```

Each command builds the views it needs from the store, runs the model, works the numbers out again and prints every
number beside the expected one. It ends with an error when a number differs. `python scripts/reproduce.py` does the
same. Steps, run times and how the reproduction was tested: [docs/REPRODUCE.md](docs/REPRODUCE.md).

## 9. Documents

| Document | Content |
|---|---|
| [docs/METHOD.md](docs/METHOD.md) | the steps, how a setting is chosen, the settings file, what the score means, how days are chosen |
| [docs/SITES.md](docs/SITES.md) | the two intersections side by side, what a site folder holds, how to add an intersection |
| [docs/REPRODUCE.md](docs/REPRODUCE.md) | how to reproduce each key result, the numbers to expect, how the reproduction was tested |
| [docs/ASSUMPTIONS_AND_LIMITATIONS.md](docs/ASSUMPTIONS_AND_LIMITATIONS.md) | what the model assumes and where it is known to be wrong |
| [docs/NEXT_STEPS.md](docs/NEXT_STEPS.md) | outstanding tasks and proposed next steps |
| [docs/NETWORK.md](docs/NETWORK.md) | the network procedure |
| [docs/SOURCES.md](docs/SOURCES.md) | the published value and source behind each driver and controller setting, and the statistical standards used |

## 10. Citation and credits

To cite this work, use [CITATION.cff](CITATION.cff).

Map data under `sites/*/data/osm/` and `sites/*/net/` is from OpenStreetMap contributors, under the Open Database
License. BlueCity data belongs to its owner and is not part of this repository. The traffic simulator is Eclipse SUMO.
The published values the settings rest on are listed in [docs/SOURCES.md](docs/SOURCES.md).
