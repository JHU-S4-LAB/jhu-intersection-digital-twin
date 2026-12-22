# The two intersections, and how to add a third

One code base (`twin/`) serves every intersection. Everything that belongs to one intersection is in its folder under
`sites/`. A command names the intersection first:

```
python -m twin --site lottsford reproduce list
python -m twin --site marlboro run --view <view> --days 2026-01-20
```

`set TWIN_SITE=marlboro` does the same for a whole session.

## 1. What a site folder holds

| Path inside `sites/<name>/` | What it is | Who writes it |
|---|---|---|
| `data/model.json` | the model of record: site description, driver values, signal settings | a person (site description), then the calibration |
| `data/site.json`, `data/osm/` | the site's geometry and its map extract | `python -m twin.network.site`, `scripts/fetch_osm.py` |
| `net/` | the SUMO network and the corrections it was built from | `python -m twin.network.build`, a person for the corrections |
| `reports/net_audit_*.json`, `reports/drive_test.*` | the audit of the network and the drive test of every movement | `python -m twin.network.audit`, `scripts/drive_test.py` |
| `data/days.json` | which days are usable and what each is for | `python -m twin days` |
| `data/day_spread_*.json` | the yardstick: the day to day spread of every measure | `python -m twin field`, `python -m twin spread` |
| `data/calibration_plan*.json` | the calibration: days, steps, the options of each step | a person, before the runs |
| `data/key_results.json` | the key results: sets of runs, tests, expected numbers | a person, then `python -m twin reproduce` |
| `data/evidence_views/`, `reports/sim_out/`, `reports/scorecards/` | BlueCity data of the days, runs and result tables | the commands. Never uploaded |

## 2. The same steps at both sites

| Step | Command | Lottsford | Marlboro Pike |
|---|---|---|---|
| Days: which are usable, which are for tuning and which for testing | `python -m twin days` | Roles were fixed by hand during the semester, before this command existed (`data/validation_register.json`). Run afterwards on the ten test days, the rule accepts all ten. Run on July 13 to 24, it finds the fixed green times and keeps the six weekdays the July test used | By the rule: four tuning days, four check days, and the weekends under each plan |
| Yardstick: BlueCity's normal range | `python -m twin field`, `python -m twin spread` | 46 fall weekdays | 8 weekdays of January |
| Calibration | `python -m twin calibrate` | Done step by step over the semester, by the rules of [METHOD.md](METHOD.md), section 2 | One run of the command from `data/calibration_plan_no_loss.json` |
| Test on days not used for tuning | `python -m twin reproduce`, test `match` | ten new weekdays | four check weekdays |
| Test on a real change of the signal | test `change` | fixed green times in July against the normal signal in August | a weekend with both side street phases in every cycle against a normal weekend |
| Near misses, red light running, options | tests `near_miss_change`, `red_entries`, `options` | done | not done |

## 3. Results side by side

A measure matches when the model's average is inside BlueCity's normal range (two standard deviations of a day).

| | Lottsford Rd & Medical Center Dr | Marlboro Pike & Brooks Dr |
|---|---|---|
| Measures that match on test days | 21 of 30 | 12 of 23 |
| Typical error | 5% | 10% |
| Signal measures that match | 9 of 11 | 3 of 7 |
| Traffic measures that match | 12 of 19 | 9 of 16 |
| Real signal change: measures that moved on the road | 21 | 14 |
| Of them the model moved the same way | 21 | 14 |
| Of them the model's change is between half and double | 20 | 12 |
| How strong the test days are | never used for tuning, read once | also used to read the signal's time limits and the yardstick, read three times |

The signal change at Marlboro Pike uses the same test as at Lottsford, on the model of record. The two measures
outside half to double are the split failure and the start of red occupancy of Marlboro Pike from the northwest, which
rose by 5 points on the road and by 1.3 and 1.6 points in the model. On the version of the model before the last one
the same test gives 14, 14 and 11. An earlier count of those runs took 16 occupancy, split failure and wait measures: 13
changed clearly on the road and the model followed 12.

## 4. Marlboro Pike & Brooks Dr

BlueCity site `OBC-AG-SA-C015733`. Its lane zones are one count zone per approach, so lane use cannot be read and
drivers choose their own lanes in the model.

- `data/model.json` is the model of record: the calibrated settings, with the residential approach read as a left turn
  lane and a shared through and right lane. That reading was chosen by rule among three.
- `data/model_first_pass.json` is the model before any fitting at this site. Its driver values are Lottsford's. Its
  signal structure and timers are read from this site's records.
- `data/model_calibrated_no_loss.json` is the calibrated model before the reading of that approach was changed.
- Building the model took about one hour of work by hand: the site description, the lanes of each approach, the
  network corrections and the signal structure. The rest is automatic.
- Data used: January 5 to February 6, 2026.

## 5. Adding an intersection

1. Pull the site's data with the lab's JHU lidar analytics pipeline.
2. Make `sites/<name>/data/model.json` from a copy of another site's file. Replace the `site` part: the site id, the
   phase ids, the folder the pipeline wrote, which movement runs on which phase. Keep the driver values.
3. Build and check the network: [NETWORK.md](NETWORK.md).
4. `python -m twin --site <name> view`, then `days`, then `timers`.
5. Run and score the first pass with the other site's driver values. This is the transfer test.
6. Write the yardstick and a calibration plan, then `python -m twin --site <name> calibrate`.
7. Write `data/key_results.json` for the site: the sets of days and which test reads them. Then
   `python -m twin --site <name> reproduce all` gives the site's results and stores nothing by itself. Copy the numbers
   into `expected` once they are final.

The time each step took at Marlboro Pike is in [METHOD.md](METHOD.md), section 5.
