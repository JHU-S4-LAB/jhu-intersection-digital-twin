# Network audit: `lottsford.net.xml`

Main junction `cluster_3809458395_3809458396_3809458397_3809458398_#8more` (type traffic_light), 1.9 m from the BlueCity intersection zone centroid, 4 approach letters with incoming edges.

**Joined into one junction:** yes. Other TLS nodes within 60 m: none. Other nodes within 45 m: none.

TLS ids on connections: ['cluster_3809458395_3809458396_3809458397_3809458398_#8more']

## Approach edges (incoming)

| Approach | Direction | Edge | Name | Vehicle lanes | Zones say | Length m | Bearing | Lane end to zone stop bar m |
|---|---|---|---|---|---|---|---|---|
| N | SB | `1029214256#0` | Lottsford Road | 4 | 4 | 72.4 | 201.1 | 7.8 |
| E | WB | `468896135` | Medical Center Drive | 4 | 4 | 90.0 | 288.5 | 2.1 |
| S | NB | `1442266056#0` | Lottsford Road | 4 | 4 | 55.7 | 14.6 | 6.4 |
| W | EB | `1039310126#1` | Medical Center Drive | 4 | 4 | 163.4 | 109.5 | 5.6 |

### Lanes per approach edge

- `1029214256#0` (N):
  - lane 0 `1029214256#0_0` pedestrian, 72.4 m, 17.88 m/s, width 2.0 m
  - lane 1 `1029214256#0_1` vehicle, 72.4 m, 17.88 m/s, width 3.2 m
  - lane 2 `1029214256#0_2` vehicle, 72.4 m, 17.88 m/s, width 3.2 m
  - lane 3 `1029214256#0_3` vehicle, 72.4 m, 17.88 m/s, width 3.2 m
  - lane 4 `1029214256#0_4` vehicle, 72.4 m, 17.88 m/s, width 3.2 m
- `468896135` (E):
  - lane 0 `468896135_0` pedestrian, 90.0 m, 15.65 m/s, width 2.0 m
  - lane 1 `468896135_1` vehicle, 90.0 m, 15.65 m/s, width 3.2 m
  - lane 2 `468896135_2` vehicle, 90.0 m, 15.65 m/s, width 3.2 m
  - lane 3 `468896135_3` vehicle, 90.0 m, 15.65 m/s, width 3.2 m
  - lane 4 `468896135_4` vehicle, 90.0 m, 15.65 m/s, width 3.2 m
- `1442266056#0` (S):
  - lane 0 `1442266056#0_0` pedestrian, 55.7 m, 17.88 m/s, width 2.0 m
  - lane 1 `1442266056#0_1` vehicle, 55.7 m, 17.88 m/s, width 3.2 m
  - lane 2 `1442266056#0_2` vehicle, 55.7 m, 17.88 m/s, width 3.2 m
  - lane 3 `1442266056#0_3` vehicle, 55.7 m, 17.88 m/s, width 3.2 m
  - lane 4 `1442266056#0_4` vehicle, 55.7 m, 17.88 m/s, width 3.2 m
- `1039310126#1` (W):
  - lane 0 `1039310126#1_0` pedestrian, 163.4 m, 15.65 m/s, width 2.0 m
  - lane 1 `1039310126#1_1` vehicle, 163.4 m, 15.65 m/s, width 3.2 m
  - lane 2 `1039310126#1_2` vehicle, 163.4 m, 15.65 m/s, width 3.2 m
  - lane 3 `1039310126#1_3` vehicle, 163.4 m, 15.65 m/s, width 3.2 m
  - lane 4 `1039310126#1_4` vehicle, 163.4 m, 15.65 m/s, width 3.2 m

## Exit edges (outgoing)

| Leg | Edge | Name | Vehicle lanes | Length m |
|---|---|---|---|---|
| N | `695890295#1` | Lottsford Road | 3 | 75.6 |
| E | `468896140#1` | Medical Center Drive | 3 | 246.0 |
| S | `695890297#1` | Lottsford Road | 3 | 60.8 |
| W | `468896139#1` | Medical Center Drive | 3 | 163.0 |

## Movement coverage (12 turns + 4 U turns)

| Movement | Turn | Connected | Connections | From lanes |
|---|---|---|---|---|
| NE | left | yes | 1 | 1029214256#0#4 |
| NS | through | yes | 2 | 1029214256#0#2, 1029214256#0#3 |
| NW | right | yes | 2 | 1029214256#0#1, 1029214256#0#2 |
| EN | right | yes | 1 | 468896135#1 |
| ES | left | yes | 2 | 468896135#3, 468896135#4 |
| EW | through | yes | 3 | 468896135#1, 468896135#2, 468896135#3 |
| SN | through | yes | 3 | 1442266056#0#1, 1442266056#0#2, 1442266056#0#3 |
| SE | right | yes | 1 | 1442266056#0#1 |
| SW | left | yes | 1 | 1442266056#0#4 |
| WN | left | yes | 2 | 1039310126#1#3, 1039310126#1#4 |
| WE | through | yes | 3 | 1039310126#1#1, 1039310126#1#2, 1039310126#1#3 |
| WS | right | yes | 1 | 1039310126#1#1 |
| NN | uturn | yes | 1 | 1029214256#0#4 |
| EE | uturn | yes | 1 | 468896135#4 |
| SS | uturn | yes | 1 | 1442266056#0#4 |
| WW | uturn | yes | 1 | 1039310126#1#4 |

**16 of 16 movements connected.**

## Connections at the main junction

| From edge | Lane | To edge | Lane | Dir | Movement | TLS link |
|---|---|---|---|---|---|---|
| `468896135` | 4 | `468896140#1` | 3 | t | EE | 12 |
| `468896135` | 1 | `695890295#1` | 1 | r | EN | 6 |
| `468896135` | 3 | `695890297#1` | 2 | l | ES | 10 |
| `468896135` | 4 | `695890297#1` | 3 | l | ES | 11 |
| `468896135` | 1 | `468896139#1` | 1 | s | EW | 7 |
| `468896135` | 2 | `468896139#1` | 2 | s | EW | 8 |
| `468896135` | 3 | `468896139#1` | 3 | s | EW | 9 |
| `1029214256#0` | 4 | `468896140#1` | 3 | l | NE | 4 |
| `1029214256#0` | 4 | `695890295#1` | 3 | t | NN | 5 |
| `1029214256#0` | 2 | `695890297#1` | 2 | s | NS | 2 |
| `1029214256#0` | 3 | `695890297#1` | 3 | s | NS | 3 |
| `1029214256#0` | 1 | `468896139#1` | 1 | r | NW | 0 |
| `1029214256#0` | 2 | `468896139#1` | 2 | r | NW | 1 |
| `1442266056#0` | 1 | `468896140#1` | 1 | r | SE | 13 |
| `1442266056#0` | 1 | `695890295#1` | 1 | s | SN | 14 |
| `1442266056#0` | 2 | `695890295#1` | 2 | s | SN | 15 |
| `1442266056#0` | 3 | `695890295#1` | 3 | s | SN | 16 |
| `1442266056#0` | 4 | `695890297#1` | 3 | t | SS | 18 |
| `1442266056#0` | 4 | `468896139#1` | 3 | l | SW | 17 |
| `1039310126#1` | 1 | `468896140#1` | 1 | s | WE | 20 |
| `1039310126#1` | 2 | `468896140#1` | 2 | s | WE | 21 |
| `1039310126#1` | 3 | `468896140#1` | 3 | s | WE | 22 |
| `1039310126#1` | 3 | `695890295#1` | 2 | l | WN | 23 |
| `1039310126#1` | 4 | `695890295#1` | 3 | l | WN | 24 |
| `1039310126#1` | 1 | `695890297#1` | 1 | r | WS | 19 |
| `1039310126#1` | 4 | `468896139#1` | 3 | t | WW | 25 |

## Pedestrian crossings at the main junction

- `:cluster_3809458395_3809458396_3809458397_3809458398_#8more_c0`: 28.5 m
- `:cluster_3809458395_3809458396_3809458397_3809458398_#8more_c1`: 27.5 m
- `:cluster_3809458395_3809458396_3809458397_3809458398_#8more_c2`: 28.8 m
- `:cluster_3809458395_3809458396_3809458397_3809458398_#8more_c3`: 28.2 m

## Lane counts versus imagery

| Approach | Imagery | Network | Match |
|---|---|---|---|
| N | 4 | 4 | yes |
| E | 4 | 4 | yes |
| S | 4 | 4 | yes |
| W | 4 | 4 | yes |
