# Network audit: `marlboro.net.xml`

Main junction `cluster_50546261_50546284` (type traffic_light), 2.6 m from the BlueCity intersection zone centroid, 4 approach letters with incoming edges.

**Joined into one junction:** yes. Other TLS nodes within 60 m: none. Other nodes within 45 m: none.

TLS ids on connections: ['cluster_50546261_50546284']

## Approach edges (incoming)

| Approach | Direction | Edge | Name | Vehicle lanes | Zones say | Length m | Bearing | Lane end to zone stop bar m |
|---|---|---|---|---|---|---|---|---|
| N | SB | `-696261026#9` | Marlboro Pike | 3 | 3 | 212.3 | 145.1 | 6.0 |
| E | WB | `696261025#0` | Brooks Drive | 3 | 3 | 105.0 | 233.4 | 13.3 |
| S | NB | `-1395744961#1` | Marlboro Pike | 2 | 2 | 187.8 | 317.8 | 5.7 |
| W | EB | `1519862193` | Brooks Drive | 3 | 3 | 333.5 | 48.9 | 9.5 |

### Lanes per approach edge

- `-696261026#9` (N):
  - lane 0 `-696261026#9_0` pedestrian, 212.3 m, 13.41 m/s, width 2.0 m
  - lane 1 `-696261026#9_1` vehicle, 212.3 m, 13.41 m/s, width 3.2 m
  - lane 2 `-696261026#9_2` vehicle, 212.3 m, 13.41 m/s, width 3.2 m
  - lane 3 `-696261026#9_3` vehicle, 212.3 m, 13.41 m/s, width 3.2 m
- `696261025#0` (E):
  - lane 0 `696261025#0_0` pedestrian, 105.0 m, 11.18 m/s, width 2.0 m
  - lane 1 `696261025#0_1` vehicle, 105.0 m, 11.18 m/s, width 3.2 m
  - lane 2 `696261025#0_2` vehicle, 105.0 m, 11.18 m/s, width 3.2 m
  - lane 3 `696261025#0_3` vehicle, 105.0 m, 11.18 m/s, width 3.2 m
- `-1395744961#1` (S):
  - lane 0 `-1395744961#1_0` pedestrian, 187.8 m, 13.41 m/s, width 2.0 m
  - lane 1 `-1395744961#1_1` vehicle, 187.8 m, 13.41 m/s, width 3.2 m
  - lane 2 `-1395744961#1_2` vehicle, 187.8 m, 13.41 m/s, width 3.2 m
- `1519862193` (W):
  - lane 0 `1519862193_0` pedestrian, 333.5 m, 13.41 m/s, width 2.0 m
  - lane 1 `1519862193_1` vehicle, 333.5 m, 13.41 m/s, width 3.2 m
  - lane 2 `1519862193_2` vehicle, 333.5 m, 13.41 m/s, width 3.2 m
  - lane 3 `1519862193_3` vehicle, 333.5 m, 13.41 m/s, width 3.2 m

## Exit edges (outgoing)

| Leg | Edge | Name | Vehicle lanes | Length m |
|---|---|---|---|---|
| N | `696261026#0` | Marlboro Pike | 2 | 208.2 |
| E | `696261024#0` | Brooks Drive | 1 | 119.0 |
| S | `699114326#0` | Marlboro Pike | 2 | 187.5 |
| W | `277782610#0` | Brooks Drive | 2 | 160.0 |

## Movement coverage (12 turns + 4 U turns)

| Movement | Turn | Connected | Connections | From lanes |
|---|---|---|---|---|
| NE | left | yes | 1 | -696261026#9#3 |
| NS | through | yes | 2 | -696261026#9#2, -696261026#9#3 |
| NW | right | yes | 1 | -696261026#9#1 |
| EN | right | yes | 1 | 696261025#0#1 |
| ES | left | yes | 1 | 696261025#0#3 |
| EW | through | yes | 1 | 696261025#0#2 |
| SN | through | yes | 2 | -1395744961#1#1, -1395744961#1#2 |
| SE | right | yes | 1 | -1395744961#1#1 |
| SW | left | yes | 1 | -1395744961#1#2 |
| WN | left | yes | 2 | 1519862193#2, 1519862193#3 |
| WE | through | yes | 1 | 1519862193#1 |
| WS | right | yes | 1 | 1519862193#1 |
| NN | uturn | yes | 1 | -696261026#9#3 |
| EE | uturn | yes | 1 | 696261025#0#3 |
| SS | uturn | yes | 1 | -1395744961#1#2 |
| WW | uturn | yes | 1 | 1519862193#3 |

**16 of 16 movements connected.**

## Connections at the main junction

| From edge | Lane | To edge | Lane | Dir | Movement | TLS link |
|---|---|---|---|---|---|---|
| `696261025#0` | 3 | `696261024#0` | 1 | t | EE | 3 |
| `696261025#0` | 1 | `696261026#0` | 1 | r | EN | 0 |
| `696261025#0` | 3 | `699114326#0` | 2 | l | ES | 2 |
| `696261025#0` | 2 | `277782610#0` | 1 | s | EW | 1 |
| `-696261026#9` | 3 | `696261024#0` | 1 | l | NE | 17 |
| `-696261026#9` | 3 | `696261026#0` | 2 | t | NN | 18 |
| `-696261026#9` | 2 | `699114326#0` | 1 | s | NS | 15 |
| `-696261026#9` | 3 | `699114326#0` | 2 | s | NS | 16 |
| `-696261026#9` | 1 | `277782610#0` | 1 | r | NW | 14 |
| `-1395744961#1` | 1 | `696261024#0` | 1 | r | SE | 4 |
| `-1395744961#1` | 1 | `696261026#0` | 1 | s | SN | 5 |
| `-1395744961#1` | 2 | `696261026#0` | 2 | s | SN | 6 |
| `-1395744961#1` | 2 | `699114326#0` | 2 | t | SS | 8 |
| `-1395744961#1` | 2 | `277782610#0` | 2 | l | SW | 7 |
| `1519862193` | 1 | `696261024#0` | 1 | s | WE | 10 |
| `1519862193` | 2 | `696261026#0` | 1 | l | WN | 11 |
| `1519862193` | 3 | `696261026#0` | 2 | l | WN | 12 |
| `1519862193` | 1 | `699114326#0` | 1 | r | WS | 9 |
| `1519862193` | 3 | `277782610#0` | 2 | t | WW | 13 |

## Pedestrian crossings at the main junction

- `:cluster_50546261_50546284_c0`: 25.1 m
- `:cluster_50546261_50546284_c1`: 12.8 m
- `:cluster_50546261_50546284_c2`: 26.9 m
- `:cluster_50546261_50546284_c3`: 16.0 m
