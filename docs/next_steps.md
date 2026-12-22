# Outstanding tasks and next steps

State of the work in December 2026. The model can estimate how traffic reacts to a signal change. It still has issues
with near misses, which data from the lab's edge server could help address.

## 1. Outstanding tasks

These are concrete and need no new data.

| Task | Why it is open | Where to start |
|---|---|---|
| Rerun every key result from a clean checkout | All 323 runs were not repeated in one pass for lack of disk space. What was tested is in [reproduce.md](reproduce.md), section 4 | `python -m twin --site lottsford reproduce all` needs about 6 GB and 3 hours |
| Find out why 15% of the northbound left arrows come on with no one waiting | It explains 5 of the 8 seconds by which the model's first vehicle waits too long. It never happens in the model | Compare the arrow's greens with the wait records of the same cycles |
| Split failures on the eastbound approach | The model almost never produces them (0.04% of greens against 0.9%) | Queue discharge and lane use on that approach |
| Give the second intersection a full test | Its test days were also used to read the signal's time limits and the yardstick. Near misses, red light running and options were not tested there | New days for Marlboro Pike, then the tests `near_miss_change` and `red_entries` with a results file of its own ([sites.md](sites.md)) |
| Use the days that were never read | They are a clean test for the next version of the model: August 14, August 17 to September 4, November 6, November 27 and the weekdays from December 14, 2026 | `python -m twin view`, then `run` and `score`, once |
| Make the update automatic | A person pulls new days and reruns today | A scheduled pull by the pipeline, followed by `view`, `run` and `score` |
| Two items of the proposal | Pedestrian crossings outside the crosswalks and a comparison with crash records were not done | New work |

## 2. Next steps for the research

In order of priority. Each one is a proposal. Nobody has agreed to provide the data yet.

| Priority | Open question | Next experiment | Data needed |
|---|---|---|---|
| 1 | Do drivers accept smaller gaps after a long wait? | Measure the gaps that drivers take and refuse, correct the simulated drivers, and repeat the July near miss test | Vehicle paths from the edge server |
| 2 | How does the real signal decide when to end a green? | Run the model's controller on the real detector calls and compare green by green | Detector calls and pedestrian signals from the edge server |
| 3 | How many drivers stop when the light turns yellow? | Measure the share that stops by distance from the stop line, and replace the assumed share | Vehicle paths with the state of the signal on the same clock |
| 4 | Does the method hold at more intersections and for changes other than signal timing? | Repeat the steps at more sites, and test a change other than signal timing | BlueCity analytics of those intersections |

### What the edge server demo already showed

A six minute demo recording from another intersection (US 1 at Belair Rd, ten positions a second) was tried once.

- 201 of 204 vehicle paths stayed whole through the intersection. That is what priority 1 and priority 3 need.
- The model's controller, run on that recording, reproduced 8 of 8 side street and left turn greens within about
  1 second. The settings were read from the same six minutes, so this is a first check and no proof.
- The recording has no detector calls and no pedestrian signals. Priority 2 needs both.

About two weeks of such data at one intersection, with the state of the signal on the same clock, is our estimate of
what is enough to adjust the simulated drivers. The edge server connects this work to the rest of the lab's project.
Its data addresses the two main drawbacks of the current model: driver behavior is assumed, and the signal's settings
are estimated.

## 3. For whoever continues

- Start with [reproduce.md](reproduce.md) and reproduce one result before changing anything.
- A site's `data/model.json` is its model of record. Keep it as it is and write a changed model to a file of its own
  (`TWIN_MODEL` names the file a command uses). At Lottsford `data/model_candidate8.json` is the model before it.
- Decide the role of every day before it is read: tuning or test. A test day is read once for each frozen model.
- A new intersection gets its own folder under `sites/` with its own `data/model.json`, network and
  `data/key_results.json` ([sites.md](sites.md), section 5). No value of a site belongs in the code.
  `tests/test_site_file.py` checks this.
