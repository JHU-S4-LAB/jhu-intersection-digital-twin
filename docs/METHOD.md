# Method: from a BlueCity sensor to a model that can test a signal change

This document says how the model is built, what each step needs, how it is checked, and what would change at another
intersection.

File paths such as `data/model.json`, `net/` and `reports/` are inside the folder of the intersection,
`sites/<name>/`. A command takes `--site <name>` as its first option, or reads the variable `TWIN_SITE`.

## 1. The steps

| Step | What happens | Needs from the sensor | Code |
|---|---|---|---|
| 1. Network | Road layout from OpenStreetMap, lanes corrected against the sensor's lane zones and an aerial image, then an automatic audit and a drive test of every movement | lane zone outlines | `twin/network/`, [NETWORK.md](NETWORK.md) |
| 2. Traffic | Each day's vehicles are generated from the counts by movement and hour. Lane choice follows the sensor's lane entries. | counts by movement, hour and vehicle class, lane zone entries | `twin/demand/build.py`, `twin/demand/lane_use.py` |
| 3. Signal structure | Which movement runs on which phase, which phases run together, which lefts are protected or permitted | the phase table | `twin/loaders/phase_table.py`, `twin/signal/programs.py` |
| 4. Signal timers | Minimum green, maximum green and pedestrian interval are read from where green lengths pile up in the signal records | per cycle signal records | `python -m twin timers`, `twin/calibration/signal_settings.py` |
| 5. Controller | A ring and barrier controller with stop line detectors, detector delays, passage times and pedestrian calls drawn from the crossing counts | pedestrian crossing counts | `twin/signal/ring_controller.py`, `twin/model.py` |
| 6. Drivers | Queue discharge, gap acceptance on permitted lefts, and the stop or go decision at the yellow | none for the published values, entries after the red for the stop or go curves | `twin/signal/gap_entry.py`, `twin/signal/stop_or_go.py` |
| 7. Score | Model against sensor on days not used for tuning, with margins fixed beforehand | stop line occupancy, split failure, first in line wait, signal records | `python -m twin score` |
| 8. What-if | One change to the signal on the same days and seeds, effect with a 95% interval | nothing further | `python -m twin whatif` |
| 9. Near misses | Vehicle positions inside the junction are turned into near misses the way the sensor defines them | near miss map by pair of movements, for the comparison | `twin/safety/pet.py`, `twin/safety/compare.py` |

## 2. How a setting is chosen

Three rules were followed for every setting of the model.

1. **A published range comes first.** A driver or controller value is admissible only if what it produces stays inside
   published ranges when measured by the published method (for example 1,819 vehicles an hour per lane and 2.0 s of
   start-up lost time at the stop line). Among admissible values the field statistic chooses.
2. **One setting, one statistic.** Each controller setting is tied to the statistic of the signal records that responds
   to it. A timer is read from a spike in the green lengths. A passage time is read from how greens end. Every other
   measure is reported beside it, so a gain in one place cannot hide a loss in another.
3. **Days have roles.** Tuning days are read freely. Test days are read once per frozen model. The margins of error are
   written to `data/final_read_margins.json` before a test day is read.

### The calibration as one command

`python -m twin calibrate --view <view> --plan data/calibration_plan.json` runs the calibration of a site from a plan
file and chooses nothing by hand (`twin/calibration/procedure.py`). The plan holds:

| Key | Meaning |
|---|---|
| `tuning_days`, `check_days`, `seeds`, `check_seeds` | the roles of the days |
| `yardstick` | the field's own day to day spread, written once with `python -m twin field` and `python -m twin spread` |
| `sd_floor` | a least standard deviation for a measure the field repeats almost exactly |
| `steps` | in order. `yellow`: stop or go at the yellow fitted to the red light feed, the round with the smallest gap is adopted. `one_setting`: a setting, the statistic it produces and the values to try |
| `write`, `run_folder` | the model file the calibrated settings are written to, and where its runs are kept |

The rule of a `one_setting` step: an option is adopted when its own statistic is closer to the field's than the
model's as it stands and no counted measure that is inside 2 standard deviations goes outside. Among those the closest
wins. (At the second site a first run with a weaker rule, at least as many measures inside, let a longer passage time
buy a green length with an occupancy, and the check days showed it.) At the end the model the plan started from and the calibrated one are both read once on the check days.
The report (`reports/scorecards/calibration.md`) has one table per step and the check read. The model file in use is
not touched: the calibrated settings go to a file of their own, which a person promotes.

## 3. The settings file

`data/model.json` holds the whole model.

- `site`: everything that is of this intersection. Its name and the sensor's ids (`name`, `phase_ids`), the network files
  (`files`), which movement runs on which phase (`protected`, `permissive`, `right_on_red`), the rings (`phase_order`,
  `ring_groups`, `ring_together`), the default timers (`signal_defaults`), the sensor zones of each phase (`phase_zones`,
  `field_zones`), and the lanes (`lane_order`, `approach_lanes`, `left_pockets`, `permitted_lefts`). Where a site needs
  them: `zone_letter_to_movement_letter`, `lane_reading`, `assumed_zone_length_m`, `assumed_speed_mps`, `lane_mode`,
  `cycle_phase`, `phase_link_movement`, `nema_program`. No value of a site is written in the code:
  `tests/test_site_file.py` fails if a site id or an edge of the site appears there.
- `base_params`: driver and detector values every scenario starts from.
- `spec`: the settings of this model.

| Key in `spec` | Meaning |
|---|---|
| `params` | every driver: `accel` (m/s2), `tau` (following headway, s), `startup_delay` (s) |
| `vehext_phase` | passage time per phase, s |
| `red` | all-red after each phase, s |
| `ring.max`, `ring.min` | maximum and minimum green per phase, s |
| `ring.detectors` | stop line detector length in m: main street, side street, left turn pocket |
| `ring.right_delay`, `ring.left_delay` | seconds of presence before a right-only lane or a left pocket calls its phase |
| `ring.ped_service` | pedestrian interval per phase, which crosswalks call it, calls per counted crossing |
| `ring.protected_only` | phases whose left turn may go on its arrow only |
| `ring.simultaneous_gap`, `ring.rest_in_red`, `ring.max_recall` | controller rules |
| `gap_entry` | permitted left turns: critical gap and lag as mean and spread over drivers, s |
| `arrival_groups` | off in this model. Arrivals of an approach released in groups, as a signal upstream releases them: cycle, release window, share, per approach |
| `sog` | stop or go curves at the yellow, by movement (`data/stop_or_go_fit.json`) |
| `drivers` | driver types of the left turns |
| `net` | sight distance and waiting position of the permitted lefts |

A what-if is a JSON change merged into `spec`. Examples:

```
{"ring": {"max": {"3": 15}}}                                   northbound left arrow up to 15 s
{"ring": {"protected_only": ["3"], "max": {"3": 20}}}          northbound left on its arrow only
{"vehext_phase": {"2": 3.0}}                                   westbound passage time 3.0 s
```

A change with a key the run function does not know is refused.

## 4. What the score means

For each phase the report gives six measures, field against model: median green, share of cycles served, green
occupancy, start of red occupancy, split failure, and the wait of the first vehicle in line. A value is the mean over
the days, and a model's day is the mean of its seeds. Each measure has a margin. Readings with a known measurement
offset are counted apart and named in the margins file.

With more than one day the report adds two readings that do not rest on the mean alone. Single days: each model day
against the field of the same day, and how many measures are inside on a typical day. Intervals: the mean gap over the
days with its 95% interval (Student's t, the day as the unit), read as inside the margin, outside it, or not settled
by these days.

A what-if effect is the mean over the days of (with the change minus as it is). Both models see the same traffic and
the same random draws, so the days are the replications. The interval is Student's t on the day differences. A row is
`clear` when its interval does not contain zero.

Means hide the drivers who wait longest. With `--trips` the what-if report adds the median, 85th and 95th percentile
driver, the longest delay, and the share of drivers delayed more than two minutes.

### How far, as well as how many

A count of measures inside the band hides how close the others are. `python -m twin score --spread <yardstick>` adds
the distance of every counted measure from the field in standard deviations of a field day: how many are within 1, 2,
3 and 4, the mean and median distance, and every measure beyond 2 with its gap. At the first site, ten unseen
weekdays: 13, 21, 27 and 29 of 30 within 1, 2, 3 and 4, and one beyond (the wait of the first in line on the
northbound left arrow, 6.9). At the second site, four check days after calibration: 8, 12, 19 and 22 of 23.

### Which days

`python -m twin days --view <view> --start <day> --end <day>` screens a date range and divides it by rule
(`twin/calibration/days.py`): a day needs counts and greens of every phase in every hour, the signal must have run one
way all day (which phases repeat one green length), the day must be within 25% of the median traffic and cycles of
its kind, and it must not fall in the week after a day that was not. The usable weekdays of the signal's usual
operation are divided in date order, the earlier half for tuning and the later half for the check. Days of another
operation are listed apart: they are a change of plan the model can be asked to reproduce.

### The tests of record

The key results of an intersection come from five tests in `twin/results.py`. They hold no value of a site.

| Test | What it reads | What it reports |
|---|---|---|
| `match` | runs of test days and BlueCity's records of the same days | measures within two standard deviations of a field day, signal and traffic apart, typical error in percent |
| `change` | a set of days under a changed signal operation and a set under the usual one | for every measure that moved by 2 or more on the road: same direction, between half and double, typical size |
| `near_miss_change` | runs with positions before and after the change, and the near miss map | near misses of each left turn pair, level and change, road and model |
| `red_entries` | runs of a set of days and the red light records | vehicles entering after the red by movement, road and model |
| `options` | runs with each option beside runs without it, same days and seeds | effect on near misses, entries after the red and delay, with a 95% interval over the days |

A site's `data/key_results.json` names the sets of runs (days, seeds, the change to the model) and which test reads
which set. `python -m twin reproduce <result>` does the rest. The days of a `change` test come from the day screening
above: it lists the days of another signal operation apart. At Lottsford it finds the fixed green times of July 2026
and keeps the six weekdays with complete records. At Marlboro Pike it finds the weekends under each plan.

## 5. Another intersection

What carries over unchanged: every module in `twin/`, the commands, the scoring, the margins method, the published
driver values. Nothing of a site is written in the code.

The method was repeated at a second intersection, Marlboro Pike and Brooks Drive, whose sensor has one count zone per
approach and no zone per lane. The table gives what was written there and the time it took.

| Item | Where | How | Time at the second site |
|---|---|---|---|
| Site id, phase ids, sensor position, pipeline folder | `site` in `data/model.json`, `data/local.json` | a person, from the phase table | 10 min |
| The days of data | `python -m twin view` | automatic | 17 s |
| Which leg each letter names | `python -m twin.network.site --check-letters` | automatic | 10 s |
| Site geometry, map extract, raw network, audit | `twin.network.site`, `scripts/fetch_osm.py`, netconvert, `twin.network.audit` | automatic | 15 s |
| Lanes of each approach | `lane_order` in the site file | a person, from the aerial image, the map's turn lane tags and the number of detection regions per phase | 20 min |
| Joining a map that comes in short pieces | `python -m twin.network.build simplify` | automatic | 2 s |
| Network corrections (lane to movement table, crosswalks, feeder connections) | `net/plain/corrections.json` | a person, from the audit | 10 min |
| Rebuild, audit, drive test, detectors | five commands | automatic | 6 s |
| Timers | `python -m twin timers` | automatic | 3 s |
| Signal structure, clearance times, lead interval, pedestrian service | `site` in `data/model.json` | a person, from the timers table and the signal records | 20 min |
| A simulated day | `python -m twin run` | automatic | 100 s |
| Detector delays, passage times, stop or go at the yellow | fitted on tuning days | `python -m twin calibrate` with the site's plan file (section 2) | run once, automatic |

What a site must have: counts by movement, the phase table, per cycle signal records, and stop line occupancy per
phase. A site with approach zones only (no lane zones) gives a coarser model: lane use cannot be read, so drivers
choose their own lanes, arrivals are spread evenly within the hour, and occupancy is compared over an assumed stop
line zone.

The first test at a second site is a transfer test: keep the driver settings of the first site, read only the
network and the signal settings from the new site, and score. At Marlboro Pike that gave 13 of 23 measures within the
first site's margins on eight weekdays: green lengths 4 of 4, share of cycles served 3 of 3, green occupancy 3 of 4,
start of red occupancy 1 of 4, split failure 1 of 4, wait of the first in line 1 of 4.

## 6. Limits

The full list, with the assumptions behind the model, is in
[ASSUMPTIONS_AND_LIMITATIONS.md](ASSUMPTIONS_AND_LIMITATIONS.md). The main ones:

- One sensor is the input and the reference. An independent count or travel time study would be the stronger check.
- The margins were set by judgment before the test days were read. Scored against the field's own day to day spread
  the same read is 21 of 30 within two standard deviations.
- The sensor's speed feed is an hourly average per movement. The model's through speeds are 5 to 8 km/h below it on
  three approaches and individual fast or slow drivers cannot be compared.
- Pedestrians are represented by their calls to the signal. No pedestrian walks in the model of record, and crossings
  outside crosswalks are not modeled.
- Near misses are compared with an average day. The sensor's near miss export has no event times.
- The model is updated by hand: a person pulls new days and reruns. Nothing is sent back to the signal.
