# Reproducing the key results

One command works out every key result of an intersection again, from the acquisition pipeline's store to the numbers:

```
python -m twin --site lottsford reproduce list          what each result needs
python -m twin --site lottsford reproduce new_days      one result
python -m twin --site lottsford reproduce all           all five
python -m twin --site marlboro  reproduce all           the second intersection
```

For each result the command writes a view of the dates from the store, runs the model, builds BlueCity's side and the
model's side, and prints every number beside the expected one. It ends with an error when a number differs.
`python scripts/reproduce.py --site <name> ...` is the same command.

The tests are in `twin/results.py` and are the same for every intersection. What belongs to one intersection is in its
`sites/<name>/data/key_results.json`: the sets of runs (days, seeds, change to the model), which test reads which set,
and the expected numbers.

## 1. Before you start

1. Set up Python, SUMO 1.27.1 and the environment variables as in the [README](../README.md).
2. Use the lab's JHU lidar analytics pipeline and its credentials to pull the data into the pipeline's store for these
   date ranges.

| Site | Dates (2026) | Used for |
|---|---|---|
| Lottsford, `OBC-AG-SA-C034936` | January 12 to 16 | vehicles entering on red |
| | April 23 to June 30 | BlueCity's near misses with the normal signal |
| | May 4 to June 12 | the model's near misses with the normal signal, and the two options |
| | July 13 to 26 | near misses and traffic under the fixed green times |
| | August 10 to 13 | traffic after the signal went back to normal |
| | October 5 to 23 | delay under the two options |
| | November 30 to December 11 | the ten new days |
| Marlboro Pike, `OBC-AG-SA-C015733` | January 5 to February 6 | check days and the change of plan |

The near miss map has no time for each event, so the way it is requested matters. The store used here holds a
response for every two days from April 23 to May 26, a response for every single day from May 27 to June 30 (those
days give the weekday and weekend averages), and one response each for the weeks of July 13 to 19 and July 20 to 26.
Every day of April 23 to June 30 must be in the store exactly once.

3. Have about 6 GB of free disk for all results of Lottsford and 0.5 GB for Marlboro Pike. A run takes two to three
   minutes and 11 MB, or 27 MB when it saves vehicle positions.

## 2. The results

| Site | Result | Test | Research question | Runs | Time with `--jobs 6` |
|---|---|---|---|---|---|
| Lottsford | `new_days` | `match` | 1. Signal and traffic on ten new weekdays | 100 | about 50 min |
| | `signal_change` | `change` | 2. Reaction to a real signal change | 48 | about 30 min |
| | `near_misses` | `near_miss_change` | 3. Near misses before and after that change | 72 (36 shared with `signal_change`) | about 45 min |
| | `red_light` | `red_entries` | 3. Vehicles entering on red | 15 | about 10 min |
| | `options` | `options` | 4. The two options for the northbound left turn | 160 (36 shared with `near_misses`) | about 90 min |
| Marlboro Pike | `check_days` | `match` | 1. Signal and traffic on four check weekdays | 12 | about 5 min |
| | `signal_change` | `change` | 2. Reaction to a real signal change | 12 | about 5 min |
| | `signal_change_earlier_model` | `change` | 2. The same on the version before the last one | 12 | about 5 min |

A run that exists is not made again, so a result that stopped halfway continues where it was.

Options of the command:

- `--jobs 6`: runs side by side, one processor core each.
- `--no-run`: simulate nothing and work the numbers out from the runs that exist.
- `--runs-map file.json`: use runs kept in another folder, `{"set name": "folder/{day}/seed{seed}"}`.

## 3. The numbers to expect

They are stored in each site's `data/key_results.json` under `expected`, and the command compares against them.

### Lottsford

| Result | Number | Expected |
|---|---|---|
| `new_days` | measures inside BlueCity's normal range | 21 of 30 |
| | signal measures inside, typical error | 9 of 11, 2% |
| | traffic measures inside, typical error | 12 of 19, 12% |
| | typical error of all 30 | 5% |
| `signal_change` | measures that moved on the road | 21 |
| | of them the model moved the same way | 21 |
| | of them the model's change is between half and double | 20 |
| | first car's wait on the northbound left arrow, change on the road and in the model | +18 s and +21 s |
| `near_misses` | BlueCity near misses a day, all, with the northbound left, and against oncoming traffic | 258, 196, 190 |
| | northbound left behind an oncoming vehicle, normal signal, BlueCity and model a weekday | 176 and 189 |
| | the same after the change, BlueCity and model | +15.9% and +0.2% |
| | southbound left after the change, BlueCity and model | +4.2% and -20.2% |
| | every pair in the first week of the change, BlueCity and model | +17.8% and +1.2% |
| `red_light` | vehicles entering on red a day, BlueCity and model | 237.4 and 212.1 (-10.7%) |
| | northbound left, BlueCity and model | 42.4 and 33.8 (-20.3%) |
| `options` | option 1, near misses | -17.0% (-20.4 to -13.6) |
| | option 2, near misses | -73.8% (-79.4 to -68.2) |
| | option 2, vehicles entering on red | -9.9% |
| | option 2, delay per vehicle on the northbound left arrow and for the whole intersection | +11.5 s and +2.1 s |
| | option 1, the same two delays | -2.9 s and +0.1 s |

Option 1's near miss number is reproduced here for the record. It is not used as a prediction, because the model did
not pass the near miss test after a real signal change ([assumptions_and_limitations.md](assumptions_and_limitations.md)).

Two sets carry a change that is easy to miss:

- `january` uses the pedestrian call rate measured in January, which is lower than the fall rate of the model file.
- `fixed_times` puts the pedestrian interval into every cycle of the four main phases. That is how the fixed green
  times of July are represented.

### Marlboro Pike

| Result | Number | Expected |
|---|---|---|
| `check_days` | measures inside BlueCity's normal range | 12 of 23 |
| | signal measures inside, typical error | 3 of 7, 2% |
| | traffic measures inside, typical error | 9 of 16, 21% |
| | typical error of all 23 | 10% |
| `signal_change` | measures that moved on the road | 14 |
| | of them the model moved the same way | 14 |
| | of them the model's change is between half and double | 12 |
| `signal_change_earlier_model` | the same three numbers | 14, 14 and 11 |

`signal_change` is on the model of record and was run for the first time on December 19, 2026.
`signal_change_earlier_model` is the test as it was run before, on the version of the model before the last one
(`data/model_calibrated_no_loss.json`).

Tables behind each number are written to the site's `reports/scorecards/reproduce/`.

## 4. How the reproduction was tested

Tested on December 19, 2026, from a fresh copy of this repository with no earlier result in it.

| Test | What was done | Outcome |
|---|---|---|
| Lottsford, same runs | One day of each of the eight kinds of run (ten new days, fixed times, normal August, spring, option 1, option 2, January, October with option 2) was simulated again with this code. Two of them were also run from a freshly written view | Every green, every stop line crossing and every near miss is identical to the run the talk's numbers came from |
| Lottsford, same numbers | Views of all six date ranges were written fresh from the store, and BlueCity's near miss map was read from the store. `reproduce all --no-run` then worked out every result with this code from the 323 runs the talk's numbers came from | All 42 numbers agree |
| Lottsford, from nothing | `reproduce red_light` was run with no runs present: view, 15 simulations, both sides, numbers | All five numbers agree |
| Lottsford, days | `days` was run on the ten new days and on July 13 to 24 | It accepts all ten new weekdays. In July it finds the fixed green times and keeps the six weekdays with complete records, the days the July test used |
| Marlboro Pike, from nothing | `reproduce all` was run with no view and no runs present: view, 36 simulations, numbers | All 26 numbers were produced. Four of the runs were compared with the runs kept in the site's working folder and are identical. `check_days` and `signal_change_earlier_model` give the numbers those kept runs give |

What was not done: all 323 runs of Lottsford were not simulated again in one pass, because the machine had 5 GB of
free disk. The first two tests together cover the same ground: the code makes the same runs, and it gets the same
numbers from them.

## 5. When a number differs

- **SUMO version.** Runs are identical only on SUMO 1.27.1.
- **A new pull of old days.** The hour labels of the feeds depend on the season of the pull (see the assumptions
  document). A view from a pull made in another season can shift a day by one hour.
- **The near miss map.** Check that each day of the window is in the store once.
- **Fewer runs.** The command reports how many runs of a set exist. `spring_option_2` has 22 runs by design.

## 6. The yardstick and the models themselves

A site's yardstick (`data/day_spread_*.json`) is BlueCity's normal range. It is written once with
`python -m twin field` and `python -m twin spread`, before the model is tested. Lottsford's comes from 46 fall
weekdays (September 8 to November 13, 2026), Marlboro Pike's from 8 January weekdays.

The calibration that led to Lottsford's `data/model.json` ran over many weeks by the rules of
[method.md](method.md), section 2, and is not repeated by this command. At Marlboro Pike the calibration is one
command: `python -m twin --site marlboro calibrate --view <view> --plan sites/marlboro/data/calibration_plan_no_loss.json`.
It writes its result to a model file of its own and does not touch the model of record.
