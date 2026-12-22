# Network: building a SUMO network for a BlueCity intersection

File paths such as `data/model.json`, `net/` and `reports/` are inside the folder of the intersection,
`sites/<name>/`. A command takes `--site <name>` as its first option, or reads the variable `TWIN_SITE`.

A procedure that does not depend on the site, written from the Lottsford build. It takes a BlueCity evidence folder,
OpenStreetMap and one aerial image, and produces a SUMO network whose lanes, stop bars and movements match what
BlueCity measures. There is one manual step (reading lane roles from imagery) and one file written per site
(`corrections.json`). Everything else is scripted. Pass or fail is decided by an automatic audit.

## Inputs

| Input | Where it comes from | What it contributes |
|---|---|---|
| `applied_config.json`, zone assets (`*.json.gz`) | BlueCity evidence folder | sensor position, one polygon per lane ending at the stop bar, labelled `<dir>-<role>-C<phase>`, the intersection box, crosswalk corner zones |
| `phase_details.json` | BlueCity evidence folder | the 12 movement codes, the controller phase serving each, protected or permissive |
| OpenStreetMap | Overpass, 600 m box | road skeleton, names, posted speeds where tagged, some `turn:lanes` |
| Aerial imagery | state or county image service (Maryland: MD iMap six inch) | turn arrows, crosswalk positions, exit lane counts. This is the independent check. |
| Lane reading | a person, 20 minutes with the zone overlay | lane roles per approach where the zones and OSM are silent or disagree |

## Steps

0. **Letter check (automatic).** The sensor's configuration gives each zone an approach letter, and the counts and the
   phase table name the legs by letters of their own. On an intersection that sits diagonally the two can be a quarter
   turn apart (found at Marlboro Pike and Brooks Drive). `python -m twin.network.site --check-letters <start> <end>`
   compares each leg's share of the traffic in the count zones with its share in the counts under the four possible
   turns and names the one that fits. A turn other than zero goes into the site file
   (`zone_letter_to_movement_letter`). Everything after this step uses the letters of the counts.
1. **Site geometry (automatic).** Parse the zone assets. Which zone is the intersection box and which is the count zone
   of each approach is read from the role the configuration gives each zone, so no label convention is assumed.
   *Where the sensor has no zone per lane:* the stop bar of an approach is the edge of its count zone along the box, the
   travel bearing runs from the zone to that edge, and the lanes are the ones a person read from the aerial image
   (`lane_order` in the site file), with an assumed stop line zone length (`assumed_zone_length_m`). The count of
   detection regions per phase in the phase table is a check on the lane count read.
   *Where it has lane zones:* Lane zones are the polygons matching
   `^(EB|WB|NB|SB)-(LT|LTS|L1|L2|RT)-C\d$`. The count per approach is the lane count. The short edge of each lane zone
   nearest the centroid of the `Intersection` zone is the stop bar. The mean bearing of the zones is the approach's
   travel bearing. Directions map to BlueCity approach letters (EB is the W approach, and so on). Writes `site.json`.
   *Module:* `twin.network.site`. *Check:* four approaches, plausible lane counts, bearings about 90 degrees apart.
2. **Imagery overlay (automatic).** Fetch a 250 m aerial around the centre and plot every zone on it with lane labels.
   *Output:* `figures/zones.png`. This picture is the input to step 5.
3. **OSM import (automatic).** Overpass: ways in the box with nodes, plus turn restriction relations only (route
   relations drag in far away members). netconvert with `--junctions.join --tls.guess-signals --tls.join
   --osm.turn-lanes --osm.sidewalks --osm.crossings --geometry.remove --ramps.guess`. Divided roads come in as two
   one way roads crossing at four signal nodes, and `--junctions.join` merges them.
   *Output:* `net/<site>_raw.net.xml`.
3b. **Join the pieces (automatic, only where the map needs it).** Where every driveway and footpath cuts the road, the
   map gives an approach as a dozen edges a few metres long, too short for a stop line zone or a queue.
   `python -m twin.network.build simplify` follows each leg straight on from the intersection (250 m in, 120 m out),
   keeps only those edges, gives each leg the lanes read for it and an assumed speed where the map has none
   (`assumed_speed_mps` in the site file), and lets netconvert join the pieces. *Output:* `net/<site>_merged.net.xml`,
   which then takes the place of the raw network in the steps below.
4. **Raw audit (automatic).** `twin.network.audit` finds the signalized junction nearest the zone centroid, labels each
   incoming and outgoing edge with an approach letter by bearing, reports vehicle lanes per approach against the zone
   count, checks all 16 movement codes for a connection, lists crossings, and measures lane end to zone stop bar.
   Expect failures here. The table says what to correct.
5. **Lane reading (manual).** With `zones.png` and the audit table: for each approach, from median to curb, assign each
   lane its movements (left, through, right, U turn, shared). Read exit lane counts per leg and which legs have marked
   crosswalks. Cross check three ways: zone labels (LT, LTS, L1, L2, RT), OSM `turn:lanes`, painted arrows. When they
   disagree, imagery wins.
6. **Corrections as data (a person writes, a script applies).** Export the raw net to plain XML
   (`netconvert -s raw --plain-output-prefix osm_baseline`) and commit it untouched. Write `corrections.json`:
   approach and exit edge ids (from the audit), `edge_overrides` (numLanes, speed, sidewalkWidth), `delete_edges` (OSM
   footway stubs entering the junction), `delete_connections_from` (the approaches), `lane_assignment` (lane index 0 is
   the curb lane, mapped to [movement, exit lane]), `crossings` (per leg), `drop_tllogic_for` (the junction).
   `twin.network.corrections` patches the baseline into `net/plain/<site>.*.xml`. Rebuild with netconvert from those
   files. Two things the script already handles: sidewalks shift vehicle lane indices by one, and OSM crosswalk
   footways leave 0.2 m stubs that make netconvert discard crossings.
7. **Verify (automatic).** Audit again until: one junction, 16 of 16 movements, lanes per approach equal to the zones,
   crossings on every leg with a crosswalk, lane ends within a few metres of the zone stop bars, exit lane counts as
   read. Drive test: one vehicle per movement on an explicit two edge route, with no teleport, collision or routing
   error. Generate stop bar detectors named `<dir>_<zone>_<approach>` over the last zone length of every approach lane.
8. **Trim to the intersection.** List the approach, feeder and exit edges in `keep_edges`. The corrections script drops
   every other edge, node, connection and signal from the OSM extract. Routes end at the exit edge. Check the feeder to
   approach lane connections after trimming.

## Pass criteria

All 16 movement codes connected. Vehicle lane count per approach equal to the BlueCity lane zone count and the imagery.
Exit lane counts equal to the imagery. One signalized junction. A crossing on every leg with a marked crosswalk. Drive
test 16 of 16. Detectors on every approach lane.

## What to change for a new site

- Nothing in the code. Everything of a site is in `site` of `data/model.json`: site id and phase ids, the evidence
  folder, approach lanes and left turn pockets (from the audit), and where the sensor has no lane zones the lanes read
  from the image, the letter mapping and the assumed speeds.
- Imagery service URL if outside Maryland (`twin.network.site.IMAGERY_URL`).
- `corrections.json`: everything in it belongs to the site. Edge ids come from the raw audit.
- If BlueCity used other zone label conventions, adjust `LANE_ZONE_RE` in `twin.loaders.zones` and `LANE_ORDER` in
  `twin.network.site`.

## Known limits

- Feeder to approach connections are written by hand in `corrections.json` (`extra_connections`) where the approach
  edge carries a sidewalk. The drive test starts on the approach edge and does not catch a missing one. The first run
  does.
- A copy of the network with other link settings (`net/variants`) is rewritten when the network is rebuilt after it.

- Zones exist for approaches only, so exit lane counts are not audited automatically. Read them from imagery (the
  Lottsford south leg exit was wrong in OSM and slipped past the first audit).
- Three legged or unusual sites need the approach letter logic checked.
- Posted speed limits come from OSM tags where present. Otherwise assume a value and flag it until the agency confirms.
- The placeholder traffic light is a stand-in until the controller is written.
- OSM changes over time. Commit the extract and the baseline plain XML so the build can be repeated without
  refetching.

## Commands used for Lottsford

```
python -m twin.network.site
netconvert --osm-files data/osm/lottsford.osm -o net/lottsford_raw.net.xml --geometry.remove --ramps.guess --junctions.join --tls.guess-signals --tls.discard-simple --tls.join --osm.turn-lanes --osm.sidewalks --osm.crossings --output.street-names true
netconvert -s net/lottsford_raw.net.xml --plain-output-prefix net/plain/osm_baseline
python -m twin.network.corrections
python -m twin.network.audit net/lottsford.net.xml reports/net_audit_final.md --json reports/net_audit_final.json
python scripts/drive_test.py --net net/lottsford.net.xml
```

`python scripts/fetch_osm.py` refetches the OSM extract. The committed extract keeps the build repeatable.
