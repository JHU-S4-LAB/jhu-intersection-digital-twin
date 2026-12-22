# Assumptions and limitations

This document lists what the model assumes, why, and where it is known to be wrong. Read it before using a number from
the model. The values are Lottsford's unless a line says otherwise. File paths are inside `sites/lottsford/`.

## 1. The data

| Fact about the data | What follows from it |
|---|---|
| BlueCity analytics are totals and averages: counts by movement and hour, one record per signal cycle, how full each stop line zone is, the wait of the first vehicle in line, vehicles that entered after the red, and a map of near misses by pair of movements | The path of a single vehicle is not in the data. Anything about how one driver behaves has to be assumed or fitted to a total |
| The same source supplies the input and the reference | A fault in the data can enter the model and its check at the same time. An independent count or travel time study would be a stronger check |
| No timing sheet of the signal was available | The signal's settings were estimated from its own records (section 2) |
| The red light records hold the vehicles that entered after the red. They do not hold the vehicles that stopped | The share of drivers who stop at the yellow cannot be read. The model works it out from its own arrivals |
| The near miss map has no time for each event | A day's near misses exist only when that day was requested alone. The model can only be compared with daily totals and averages |
| The near miss counts of June 17 to 22, 2026 are under half of the usual level, and the records hold no near miss of the northbound left turn after July 24, 2026 | Those six June days are left out. No near miss test is possible after July 24 |
| The hour labels of the feeds carry a fixed offset from UTC that depends on the date of the pull: 4 hours for a pull made in summer, 5 hours for one made in winter | A view keeps the offset of its pull. A new pull of old days made in another season can shift a day by one hour and move the numbers slightly |

## 2. What the model assumes

### Road users

Passenger vehicles, trucks and buses are simulated. Pedestrians are represented only by their calls to the signal.
Nobody walks in the model, and bicycles are not simulated.

### Traffic

| Assumption | Basis |
|---|---|
| Each day's vehicles are generated from that day's counts by movement, hour and vehicle class | BlueCity counts. This is an input, so matching counts is no evidence |
| Vehicles choose lanes in the shares BlueCity recorded at the lane zones | `data/lane_use_table.json` |
| Arrivals of an approach are not released in groups by a signal upstream | Tested on tuning days and switched off (`arrival_groups` in the settings) |
| Drivers behave the same way after a signal change as before it | Needed for any what-if. The July test shows it holds for traffic. It may not hold for near misses (section 4) |

### The signal

The controller is a ring and barrier controller written for this project (`twin/signal/ring_controller.py`).

| Setting | Value at Lottsford | How it was set |
|---|---|---|
| Minimum green, maximum green, pedestrian interval | per phase, in `data/nema_settings.json` and `data/model.json` | Read from where green lengths pile up in the signal records (`python -m twin timers`) |
| Yellow and all-red | 4.0 s yellow, 2.0 s all-red, 0.5 s after the two left arrows | Read from the signal records |
| Stop line detectors | 20 m on the main street, 32 m on the side street, 30 m in the left turn pockets | Not in the data. Fitted on tuning days inside published ranges |
| Detector delays | 10 s on right turn lanes, 12 s and 10 s in the two left turn pockets | Not in the data. Fitted on tuning days inside published ranges |
| Passage time | 1.5 to 5.0 s by phase | Not in the data. Fitted on tuning days, one statistic per setting |
| Pedestrian calls | Drawn at random from the crossing counts. Calls per counted crossing: 0.60, 0.68 and 0.25 by crosswalk in fall, 0.33 and 0.12 on the side street in January | The share of greens that start with a pedestrian interval in the signal records, measured by season |

The fixed green times of July 2026 are represented as a pedestrian interval in every cycle on the four main phases.
That reproduces the green lengths the road showed. Why the signal ran that way in July is not known to us.

### Drivers

| Setting | Value | Basis |
|---|---|---|
| Acceleration, following headway, start-up delay | 1.35 m/s², 0.9 s, 0.5 s | Fitted on tuning days. Admissible only while queue discharge stays inside published ranges ([SOURCES.md](SOURCES.md)) |
| Gap a driver needs for a permitted left turn | 4.5 s on average with a spread of 0.8 s over drivers | Highway Capacity Manual value as quoted in the literature. Drawn once for each driver. It does not change with how long the driver has waited |
| Stop or go at the yellow | A go probability by travel time to the stop line, per movement (`data/stop_or_go_fit.json`) | Fitted to the red light records of nine January weekdays |
| Sight distance of the permitted left turns | 40 m, with no waiting position inside the junction | Fitted on tuning days for near misses |
| A vehicle that blocks the junction is ignored after 20 s | SUMO option `--ignore-junction-blocker 20` | Documented SUMO remedy for vehicles that block each other |

## 3. What the tests assume

| Test | Assumption |
|---|---|
| A measure "matches" | The model's average is inside BlueCity's normal range: the mean of 46 fall weekdays (September 8 to November 13, 2026, two federal holidays left out) plus or minus two standard deviations of a day (`data/day_spread_fall2026.json`) |
| Ten new days | The days were never used for tuning and were read once, after the model was frozen |
| Real signal change | The July period and the August period each have their own traffic, on the road and in the model. A measure is counted when it moved by 2 or more on the road |
| Near miss | Two vehicles pass the same point within 2 seconds of each other on crossing paths. The model counts them from vehicle positions inside the junction (`twin/safety/pet.py`) |
| Entry on red | A vehicle crosses the stop line up to 10 s after its signal turned red, between 06:00 and 22:00, on eight movements. Right turns are left out. A left turn that goes while the through signal beside it is green is a permitted turn and is left out |
| Effect of an option | The model with the change and the model without it run on the same days with the same random draws. The effect is the mean difference over the days with a 95% interval |

## 4. Known limitations

| What the model gets wrong | What is known | How it limits the conclusions |
|---|---|---|
| Near misses react too little to a signal change. After the July change the near misses of the northbound left turn went up 16% on the road and did not change in the model. For the southbound left turn the road went up 4% and the model went down 20% | The cause is not known. A possible cause is the fixed gap of 4.5 s: real drivers may accept smaller gaps after a long wait. This has not been tested | The model gives no usable near miss number for option 1. The estimate for option 2 rests mainly on the fact that an arrow-only turn removes the conflict |
| The first vehicle in line on the northbound left arrow waits 36 s in the model and 28 s on the road | On the road 15% of these arrows come on with no one waiting and count as 0. This never happens in the model. It explains 5 of the 8 seconds | Delay estimates are rough |
| Delay per vehicle comes from the model only | BlueCity does not record the delay of every vehicle, so the model's delay cannot be checked directly | The delay of an option is an estimate with no direct test |
| Vehicles entering on red are 11% too low in total and 20% too low for the northbound left turn | The share of drivers who stop cannot be read from the records (section 1) | Red light running estimates are rough |
| 9 of the 30 measures on the ten new days are outside BlueCity's normal range | The largest is the wait above. The typical error of all 30 is 5% | The model is a fair match for signal and traffic. It is not an exact one |
| Speed is not used as a test | BlueCity's speed is an hourly average by movement. The model gives 19 mph when the stop at the signal is included and 26 mph when it is not, and BlueCity gives 24 mph | No claim about speeds |
| The second intersection has a weaker check | Marlboro Pike & Brooks Dr: 12 of 23 measures match. Its test days were also used to read the signal's time limits and the yardstick, and they were read three times. Near misses and red light running were not tested there | "The steps can be repeated" is supported. "It works everywhere" is not |
| Only two intersections, and no corridor | Each intersection is modeled alone. Vehicles arrive as counted, with no signal upstream | Effects that spread to the next intersection are not modeled |

Two items of the original proposal were not done: pedestrian crossings outside the crosswalks, and a comparison with
crash records.

## 5. How to use the model

- Use it to estimate how signal and traffic measures react to a change of phases or timing at this intersection.
  That use passed a test on a real change.
- Give every prediction with its interval.
- Do not use it yet to predict how many near misses a timing change would add or remove.
- Treat delay and red light running numbers as rough estimates.
- Results are exact to the last digit only on SUMO 1.27.1 and on the same pull of the data.
- The model is updated by hand. A person pulls new days and reruns. Nothing is sent back to the signal.
