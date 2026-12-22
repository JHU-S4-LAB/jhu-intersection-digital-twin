# Sources: what each setting of the model rests on

For each driver or controller setting: the published value with its source, and what the simulator does with the
setting. A value marked "not confirmed" could not be read in an open source and is not used as support.

The rule that follows: a driver or controller setting is admissible only if the quantities it produces stay inside
published ranges when measured by the published method. Among admissible values the field statistic chooses. A value
that fits the field statistic and leaves the published range is reported and not used, because the statistic may carry
a measurement effect the setting would absorb.

## 1. Sources

| Key | Source | Where |
|---|---|---|
| STM1 | FHWA, Traffic Signal Timing Manual, FHWA-HOP-08-024, 2008 | ops.fhwa.dot.gov/publications/fhwahop08024 (chapters 3, 4, 5) |
| STM2 | NCHRP Report 812, Signal Timing Manual, 2nd edition, TRB 2015 | nap.nationalacademies.org/catalog/22097 |
| TAT19 | FHWA, Traffic Analysis Toolbox Volume III, 2019 update, FHWA-HOP-18-036 | ops.fhwa.dot.gov/publications/fhwahop18036 (chapters 5, 6) |
| TAT04 | FHWA, Traffic Analysis Toolbox Volume III, 2004 | ops.fhwa.dot.gov/trafficanalysistools/tat_vol3/sect5.htm |
| HPMS | FHWA, HPMS Field Manual, Appendix N (HCM 2000 cases) | fhwa.dot.gov/ohim/hpmsmanl/appn5.cfm |
| AB02 | Akcelik and Besley 2002, Queue discharge flow and speed models for signalised intersections, 15th ISTTT | sidrasolutions.com (publications, 2002) |
| AC02 | Ahn and Cassidy 2002, Identifying density-flow relations on arterial surface streets, PATH | escholarship.org/uc/item/8685r9ks |
| B92 | Bonneson 1992, Modeling queued driver behavior at signalized junctions, TRR 1365 | archived copy |
| LP02 | Li and Prevedouros 2002, Detailed observations of saturation headways and start-up lost times, TRR 1802 | archived copy |
| DAY14 | Day, Bullock et al. 2014, Performance Measures for Traffic Signal Systems: An Outcome-Oriented Approach, Purdue | doi.org/10.5703/1288284315333 |
| ATSPM | FHWA, ATSPM use cases, FHWA-HOP-20-002 | ops.fhwa.dot.gov/publications/fhwahop20002/ch4.htm |
| TK04 | Toledo and Koutsopoulos 2004, Statistical validation of traffic simulation models, TRR 1876 | toledo.net.technion.ac.il |
| JRC14 | Antoniou et al. 2014, Traffic Simulation: Case for guidelines, JRC EUR 26534 EN | publications.jrc.ec.europa.eu |
| ODOT | Oregon DOT, Protocol for VISSIM Simulation, 2011, section 6.9 | oregon.gov/odot |
| SUMO | SUMO 1.27 documentation and source (eclipse-sumo/sumo, tag v1_27_0) | sumo.dlr.de/docs |

Not confirmed, therefore not cited as support: Hollander and Liu 2008 (paywalled), Dowling et al. 2004 (paywalled),
Freije et al. 2014 (not opened), the Highway Capacity Manual itself (values are taken as quoted by FHWA documents).

## 2. Published values

| Quantity | Published value | Source |
|---|---|---|
| Start-up lost time per phase | about 2 s: "commonly assumed to be approximately 2 seconds". HCM 2000 typical range 1.0 to 2.0 s as reported by LP02, with larger measured values (B92: 3.67 s for a typical through movement) | STM1 section 3.3.1, LP02, B92 |
| Queue positions that carry it | the first four: "After approximately the fourth vehicle in the queue, the flow rate tends to stabilize". B92 finds the minimum headway only from the eighth position | STM1 section 3.3.1, STM2 glossary, B92 |
| Base saturation flow | "typically assumed to be 1,900 passenger cars per hour per lane" (a headway of 1.89 s by arithmetic). Measured through headways 1.90 and 1.92 s | STM1 section 3.3.2, HPMS, LP02 |
| Protected left turn | factor 0.95 on the base ("Protected Phasing, Exclusive LT ... fLT=0.95"), i.e. about 1,805 pc/h/lane. Measured headways 2.04 and 2.01 s (1,765 and 1,791 pc/h/lane) | HPMS, LP02 |
| Start response time per queued vehicle | through sites 1.17 s on average, 0.94 to 1.40 s by site, wave speed 17.5 to 26.7 km/h. Two Oakland intersections: 1.13 to 1.55 s. Older values 1.0 to 1.3 s, B92's own regression 1.57 s | AB02 table 2, AC02 table 1, B92 |
| Passage time with presence detection at the stop line | for a maximum allowable headway of 3.0 s: 2.2 to 2.6 s with a 6 ft zone, 1.6 to 2.2 s with 25 ft, 1.0 to 1.9 s with 45 ft, 0.4 to 1.5 s with 65 ft, 0.1 to 1.4 s with 75 ft (25 to 45 mph). One second more with gap reduction | STM1 table 5-10, STM2 exhibit 6-12 |
| Minimum green | through 7 to 15 s on a major arterial at 40 mph or less, 4 to 10 s on a minor arterial. "Left Turn Any 2 to 5" | STM1 table 5-3, STM2 exhibit 6-4 |
| Detector delay on a right-turn lane with turns on red | "The delay setting should range from 8 to 12 seconds". Also 7 to 15 s. "The delay timer is only active when its assigned phase is not green." | STM1 sections 5.6.1 and 4.8.5, STM2 exhibit 6-24 and section 6.2.1 |
| Simultaneous gap-out | "Simultaneous gap defines how a barrier is crossed when a conflicting call is present." When enabled the concurrent phases must reach their end together and an expired passage timer can restart. STM1 recommends it with advance detection, STM2 mostly for high-speed rural through phases | STM1 section 5.4.3, STM2 section 6.1.4 |
| Dual entry | "used to call vehicle phases that can time concurrently even if only one" has a call. Without it the other ring serves no phase | STM1 section 5.4.4, STM2 section 6.1.7 |
| Green and red occupancy, split failure | GOR: detector on-time over the green. ROR5: on-time in the first five seconds of red. A split failure is likely "When GOR and ROR5 are both high (typically 80 percent or higher)" | DAY14 sections 5.8 and 5.9, ATSPM |
| Permitted left turn gap acceptance | critical gap 4.5 s and follow-up time 2.5 s (HCM 2010 as quoted by Hale et al. 2016). Field 5.1 s in Dallas, literature 3.8 to 5.8 s (Fambro et al. 1991) | secondary sources |

## 3. What the simulator does with the settings (SUMO 1.27, documentation and source)

- `startupDelay`: "The extra delay time before starting to drive after having had to stop." The source applies it to
  every vehicle that waited more than 2 s (`--startup-wait-threshold`), each queued vehicle in turn, on internal lanes
  and at permitted links too. So it is a per vehicle start response and it changes the saturation headway.
  Whole simulation steps of the delay hold the vehicle, the remainder scales the first step's speed: with a step of
  0.5 s, 1.25 s moves off in the same step as 1.0 s.
- `tau`: "The driver's desired (minimum) time headway", net (leader's back to follower's front). Below the step length
  "collisions may occur".
- Vehicles blocking each other inside a junction: no documented cause for a mutual block. Documented remedy:
  `--ignore-junction-blocker`, "Ignore vehicles which block the junction after they have been standing for SECONDS".
  A developer recommends it on the user list (Feb 17, 2022). `jmIgnoreJunctionFoeProb` is documented as a cause of
  collisions at intersections.
- NEMA controller: one stop line detector per incoming lane, a call is a vehicle on the detector in the current step,
  no detector delay exists. A ring without a call is kept in its current phase or sent to its default phase on the
  barrier, so one phase per ring is always served. The field's controller serves one ring alone in several patterns
  which this controller cannot reproduce. That is why the model uses its own ring and barrier controller
  (`twin/signal/ring_controller.py`).

## 4. Statistical standards used

| Standard | What it says | Source |
| --- | --- | --- |
| Calibrate against the variation of field days | representative day, bands of 1.96 and 1 standard deviations per interval, four criteria: "95% of simulated outputs fall within the ~2 Sigma Band", two thirds within 1 sigma, bounded absolute error, bias at most a third of that bound | TAT19 chapter 5 |
| Representative day | a real day, the one that "minimizes the difference between the individual day and the average values" | TAT19 chapter 5 |
| Counts | "GEH Statistic < 5 for Individual Link Flows" in more than 85% of cases | TAT04 table 4 |
| Sequence | capacity first, then demand and routes, then system performance. "The global parameters are calibrated first." | TAT04 section 5.2, TAT19 chapter 5 |
| Parameter limits | "limits are necessary to avoid solutions that violate the laws of physics" | TAT04 section 5.3.4 |
| Independent data | calibration and validation are "two independent phases conducted with independent data samples" | JRC14, TK04 |
| Tests | two-sample t, Mann-Whitney, two-sample Kolmogorov-Smirnov, confidence intervals preferred, Bonferroni or Holm for joint tests | TK04 |
| Replications | start with four seeds, then N = (t s / (e mean))^2. Oregon: at least 10 runs | TAT19 chapter 6, ODOT |

With 8 days the smallest two-sided p of a Wilcoxon signed-rank or sign test is 2/2^8 = 0.0078. The day is the unit:
the seeds of a day are averaged first.
