# Drive test: `lottsford.net.xml`

One vehicle per movement, explicit two edge route, 120 s, collision.action warn, time-to-teleport 60 s.

**16 of 16 movements pass.**

| Movement | Turn | From edge | To edge | Arrived | Travel time s | Issues | Result |
|---|---|---|---|---|---|---|---|
| NE | left | `1029214256#0` | `468896140#1` | yes | 68.0 | - | PASS |
| NS | through | `1029214256#0` | `695890297#1` | yes | 54.0 | - | PASS |
| NW | right | `1029214256#0` | `468896139#1` | yes | 60.0 | - | PASS |
| EN | right | `468896135` | `695890295#1` | yes | 18.0 | - | PASS |
| ES | left | `468896135` | `695890297#1` | yes | 20.0 | - | PASS |
| EW | through | `468896135` | `468896139#1` | yes | 23.0 | - | PASS |
| SN | through | `1442266056#0` | `695890295#1` | yes | 55.0 | - | PASS |
| SE | right | `1442266056#0` | `468896140#1` | yes | 65.0 | - | PASS |
| SW | left | `1442266056#0` | `468896139#1` | yes | 64.0 | - | PASS |
| WN | left | `1039310126#1` | `695890295#1` | yes | 27.0 | - | PASS |
| WE | through | `1039310126#1` | `468896140#1` | yes | 33.0 | - | PASS |
| WS | right | `1039310126#1` | `695890297#1` | yes | 23.0 | - | PASS |
| NN | uturn | `1029214256#0` | `695890295#1` | yes | 55.0 | - | PASS |
| EE | uturn | `468896135` | `468896140#1` | yes | 31.0 | - | PASS |
| SS | uturn | `1442266056#0` | `695890297#1` | yes | 54.0 | - | PASS |
| WW | uturn | `1039310126#1` | `468896139#1` | yes | 31.0 | - | PASS |
