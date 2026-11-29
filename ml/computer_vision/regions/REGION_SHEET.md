# Region sheet - the seven proposed regions were CONFIRMED by the owner on 19 November 2026

(See "Confirmations" at the end. The text below keeps the drafting record.)

An agent drew these regions on 15 November 2026 from daytime frames of one day
(08:51 and 11:21 to 11:56 Singapore time). No night frame, no rain frame and no
second day existed. Only the owner confirms a region, after the checks below,
with `python -m app.cvtools.regions confirm` (it needs an interactive console and
the names of the pool frames you looked at). The machine-readable copy is
`regions.json` in this folder; confirmations are logged in `region_log.jsonl`.

Coordinates are normalised: x 0 = left edge, 1 = right edge; y 0 = top, 1 = bottom.
The lane axis goes from a0 (upstream end, green dot in an overlay) to a1
(downstream end, red dot). Draw the overlays with
`python -m app.cvtools.regions overlay --camera <id>`.

Two drafts are NOT proposed for loading (`proposed_for_insertion: false`, no
checkpoint): `2701_causeway_to_johor` and `4703_bridge_to_johor`. They show traffic
that has already passed the Singapore checkpoint (ml_plan section 2, "Whose queue
is it?"), and no region may be assigned to JB_CIQ or SECOND_LINK.

## Summary

| Region | Camera | Checkpoint | Direction | Confidence | Proposed |
|---|---|---|---|---|---|
| 2701_causeway_to_woodlands | 2701 | WOODLANDS | MY_TO_SG | clear | yes |
| 2701_causeway_to_johor | 2701 | none | SG_TO_MY | clear | no |
| 2702_ground_road_to_causeway | 2702 | WOODLANDS | SG_TO_MY | likely | yes |
| 2702_flyover_to_causeway | 2702 | WOODLANDS | SG_TO_MY | likely | no (replaced) |
| 2702_flyover_to_causeway_v2 | 2702 | WOODLANDS | SG_TO_MY | likely | yes (redraw) |
| 2704_bke_to_checkpoint | 2704 | WOODLANDS | SG_TO_MY | clear | no (replaced) |
| 2704_bke_to_checkpoint_v2 | 2704 | WOODLANDS | SG_TO_MY | clear | yes (redraw) |
| 4703_bridge_from_johor | 4703 | TUAS | MY_TO_SG | likely | yes |
| 4703_bridge_to_johor | 4703 | none | SG_TO_MY | likely | no |
| 4712_aye_to_checkpoint | 4712 | TUAS | SG_TO_MY | likely | yes |
| 4713_approach_to_checkpoint | 4713 | TUAS | SG_TO_MY | likely | no (replaced) |
| 4713_approach_to_checkpoint_v2 | 4713 | TUAS | SG_TO_MY | likely | yes (redraw) |

The three `_v2` entries were redrawn on 16 November 2026 (see "Redraws of 16
November 2026" below). Their first drafts stay in the file for the record with
`proposed_for_insertion: false`; loading the file replaces them in a database
where they are active.

If every proposed draft were confirmed: WOODLANDS MY_TO_SG 1 region, WOODLANDS
SG_TO_MY 3, TUAS MY_TO_SG 1, TUAS SG_TO_MY 2. (All still DRAFTS.)

## What the drafts were made from (added by the documentation step, from the agent's notes)

- Frames: 8 per camera, all 1920 x 1080, read only from `backend/storage/images`,
  captured 00:51:26Z, 03:21:12Z, 03:26:12Z, 03:35:53Z, 03:41:13Z, 03:46:13Z,
  03:51:33Z and 03:56:33Z on Sunday 15 November 2026 (08:51 and 11:21 to 11:56
  Singapore time; nothing in between). All 8 were looked at on a contact sheet;
  the 08:51 and 11:51 frames in full size with zoomed crops (2x to 6x); for 4703
  also 11:26. Frames after 03:56Z were not looked at.
- Not seen: no night frame, no rain frame (at 08:51 the road looked wet on 4703
  and 4713, and 2701 and 2702 were hazy), only one day.
- No map was opened. "Map position" means only the distance and bearing from the
  seeded checkpoint point, computed from `database/seed.sql` and not checked
  against a map:

| Camera | Seeded checkpoint | Distance | Bearing from the point |
|---|---|---|---|
| 2701 | WOODLANDS | about 358 m | 71 deg |
| 2702 | WOODLANDS | about 57 m | 210 deg |
| 2704 | WOODLANDS | about 1.83 km | 178 deg (south) |
| 4703 | TUAS | about 91 m | 291 deg |
| 4712 | TUAS | about 1.20 km | 131 deg |
| 4713 | TUAS | about 130 m | 130 deg |

- Checks made by script: every polygon has 4 to 12 points, no polygon crosses
  itself, every point lies in 0..1, and regions of one camera share 0 pixels at
  1920 x 1080. Each camera was redrawn at least twice (v1 to v3, v4 for 4713).
- Left-hand traffic (Singapore and Malaysia) was used only as a consistency
  check, never alone.
- All six cameras carry burned-in place labels (the documents name only 2701 and
  2702): 2704 WOODLANDS CHECKPOINT and WOODLANDS AVE 3, 4703 JOHOR, 4712 JOHOR and
  CITY, 4713 AYE and JOHOR. They name places, not lanes.

What each camera shows, and what was deliberately NOT drafted:

- 2701: the Causeway over water from bottom-left (Singapore) to top-right (Johor);
  two carriageways, the railway and three water pipes on the right. A sign gantry,
  fence and barrier hide cars at the near end; beyond x about 0.93 vehicles merge.
- 2702: a large building and a complex junction. Not drafted: the left road under
  the "BKE / City" gantry (arrows away from the camera: traffic leaving into
  Singapore) and the middle road (arrows away, towards a signalised junction; not a
  checkpoint queue).
- 2704: an expressway seen from a flyover. Not drafted: the right carriageway
  behind trees (fronts face the camera: traffic leaving the checkpoint) and
  Woodlands Ave 3 (a local road).
- 4703: the Second Link bridge to the top-left. Not drafted, direction UNCLEAR: the
  wide ramp from the bottom-left (past a sentry booth marked "08") and the curved
  lane with a "SLOW" sign. At 03:26Z three people in high-visibility vests stood on
  the near carriageway.
- 4712: a wide expressway seen from above, very little traffic, no queue seen. Not
  drafted: the CITY carriageway behind trees (traffic leaving towards the city).
- 4713: a tall tree, an open area, an overpass railing across the bottom third.
  Not drafted: the left flyover towards the AYE (not a checkpoint queue; vehicle
  orientation not read with certainty) and, direction UNCLEAR, the far-right road
  (x above about 0.9) with buses and a lorry.

The overlay pictures the agent used are scratch files and are not in the project
(pictures may show number plates). Draw them again with the overlay command.

## 2701_causeway_to_woodlands

- Camera: 2701
- Checkpoint: WOODLANDS
- Direction: MY_TO_SG
- Confidence: clear
- Proposed for loading: yes
- Frames looked at (UTC): 20261115T005126Z, 20261115T035133Z

Evidence:

- Vehicle fronts (windscreens, headlights) face the camera in zoomed crops of 00:51Z and 03:51Z, for example a red coach and a blue coach; so traffic moves toward the bottom-left of the frame.
- Burned-in label WOODLANDS has its arrow pointing to the bottom-left; JOHOR points to the top-right. Traffic moving bottom-left therefore moves toward Woodlands.
- Singapore and Malaysia drive on the left. For a camera looking toward Johor, traffic coming toward the camera must use the right-hand carriageway in the picture. This is the right-hand carriageway (next to the railway and the water pipes).
- The carriageway is on the Causeway over water, so these vehicles have not yet reached the Woodlands Checkpoint: the queue belongs to WOODLANDS.

Doubts:

- Far end cut at x = 0.927: beyond it vehicles are about 20 px wide and merge.
- Near end cut at y = 0.91: below it a sign gantry and a fence hide the cars.
- The lane next to the railway is partly hidden by the rail fence at the near end.
- At 03:56Z coaches queued in the leftmost lane of this carriageway; because they are tall, their image reaches over the SG_TO_MY region. A detection should be placed in a region by a ground point (for example the bottom centre of its box), not by box overlap.
- Inside this carriageway a low railing separates a narrow lane next to the railway (motorcycles seen there at 03:41Z); it is kept in the same region.

## 2701_causeway_to_johor

- Camera: 2701
- Checkpoint: none (not proposed)
- Direction: SG_TO_MY
- Confidence: clear
- Proposed for loading: no
- Frames looked at (UTC): 20261115T005126Z, 20261115T035133Z

Evidence:

- Vehicle backs (rear window, tail lights) face the camera, for example a white SUV in the 03:51Z zoom; so traffic moves toward the top-right, toward the JOHOR label.
- Left-hand traffic: vehicles going away from a camera that looks toward Johor use the left-hand carriageway in the picture. This is it (the waterside one).

Doubts:

- WHOSE QUEUE: this carriageway is on the Causeway itself. Vehicles here have already left the Woodlands Checkpoint and are heading for the Malaysian complex (JB CIQ). Under ml_plan section 2 it must NOT be assigned to WOODLANDS, and no region may be assigned to JB_CIQ yet. Not proposed for insertion; this is the case section 2 says must be raised as a change to architecture.md.
- checkpoint_code is left null on purpose.

## 2702_ground_road_to_causeway

- Camera: 2702
- Checkpoint: WOODLANDS
- Direction: SG_TO_MY
- Confidence: likely
- Proposed for loading: yes
- Frames looked at (UTC): 20261115T005126Z, 20261115T035133Z

Evidence:

- Burned-in label CAUSEWAY has its arrow pointing down-right onto this road.
- Painted lane arrows on this road point toward the bottom of the frame (toward the camera); on the road just left of it (behind the dividing wall) the arrows point away.
- Painted words on this road appear upside down from the camera, so they are written for drivers coming toward the camera (the word itself could not be read).
- Official caption: View from Woodlands Checkpoint (Towards BKE). The camera stands about 57 m from the seeded WOODLANDS point and looks away from the checkpoint, so traffic coming toward the camera is heading into the checkpoint.

Doubts:

- Only one or two vehicles were on this road in the frames seen; their fronts or backs could not be read with certainty, so the direction rests on markings and the label.
- The departure booths themselves are not visible; that this road is upstream of them is inferred from the caption and the camera position.
- A lamp post and sign posts cross the near end of the region.

## 2702_flyover_to_causeway

- Camera: 2702
- Checkpoint: WOODLANDS
- Direction: SG_TO_MY
- Confidence: likely
- Proposed for loading: yes
- Frames looked at (UTC): 20261115T005126Z, 20261115T035133Z

Evidence:

- At 00:51Z a queue of cars and vans stood on this flyover; in the zoom their windscreens face down-right, toward the camera.
- A painted arrow on the deck near the bottom right points down-right (toward the camera).
- The flyover runs from the road that comes from the BKE (top of frame) down to the bottom-right, the same side the CAUSEWAY label points to.

Doubts:

- No burned-in label is on the flyover itself; the CAUSEWAY label stands between the ground road and the flyover.
- The upper part of the flyover (x below 0.6) also held queued cars at 00:51Z but is hidden behind the parapet and far away; it is left out.
- Whether the flyover is a separate lane for one vehicle type (for example motorcycles or buses) is not known.

## 2704_bke_to_checkpoint

- Camera: 2704
- Checkpoint: WOODLANDS
- Direction: SG_TO_MY
- Confidence: clear
- Proposed for loading: yes
- Frames looked at (UTC): 20261115T005126Z, 20261115T035133Z

Evidence:

- Burned-in label WOODLANDS CHECKPOINT with its arrow pointing up along this carriageway.
- Official caption: View from Woodlands Flyover (Towards Checkpoint).
- Vehicle backs face the camera: a white SUV at 00:51Z (rear window, tail lights, number plate) and motorcycles at 03:51Z (rear box, tail light).
- Direction signs over the road face the camera (one reads ...Checkpoint with an up arrow), so they are read by drivers moving away from the camera.
- The carriageway to the right, behind trees, carries vehicles whose fronts face the camera (a dark saloon, 00:51Z), i.e. the opposite direction.

Doubts:

- About 1.8 km south of the seeded WOODLANDS point: only a long departure queue reaches this far.
- The hard shoulder left of the solid white line is left out.
- Far end cut at y = 0.315, where cars are about 25 px wide.

## 4703_bridge_from_johor

- Camera: 4703
- Checkpoint: TUAS
- Direction: MY_TO_SG
- Confidence: likely
- Proposed for loading: yes
- Frames looked at (UTC): 20261115T005126Z, 20261115T032612Z, 20261115T035133Z
- No official text states the direction for this camera.

Evidence:

- NO OFFICIAL TEXT STATES THE DIRECTION for this camera (LTA description: Tuas Second Link; caption: View from Second Link at Tuas).
- The frame carries a burned-in label JOHOR whose arrow points at the bridge on the left; it names a place, not a lane direction.
- Vehicle fronts face the camera on this (far) carriageway at 03:51Z: a red car, a white car, a grey car and a coach, all moving toward the right of the frame.
- Left-hand traffic: for a camera looking along the bridge toward Johor, traffic coming toward the camera uses the far carriageway in this view, which is this one.
- The carriageway ends (right of x = 0.55) in a row of yellow-black bollards and small kiosks, which looks like a control point on the Singapore side.

Doubts:

- Direction rests on vehicle fronts and left-hand traffic only; no official text.
- Whether the bollard and kiosk row is part of the Tuas Checkpoint or an earlier check is not known.
- The same carriageway continues right of the kiosks (x 0.68 to 1.0, y 0.28 to 0.55) with cars and coaches heading right; it is not drafted (lamp posts and the near railing hide part of it). The owner may want a second region there.
- Top-left of the region is near the LTA logo and the far end of the bridge; cars there are about 40 px wide.

## 4703_bridge_to_johor

- Camera: 4703
- Checkpoint: none (not proposed)
- Direction: SG_TO_MY
- Confidence: likely
- Proposed for loading: no
- Frames looked at (UTC): 20261115T005126Z, 20261115T032612Z, 20261115T035133Z
- No official text states the direction for this camera.

Evidence:

- NO OFFICIAL TEXT STATES THE DIRECTION for this camera.
- Vehicle backs face the camera on this (near) carriageway: a dark SUV at 00:51Z and a white SUV at 03:51Z (rear window, tail lights, number plate); so traffic moves up-left, toward the JOHOR label.
- Left-hand traffic: vehicles going away from a camera that looks toward Johor use the near carriageway in this view.

Doubts:

- WHOSE QUEUE: this carriageway is on the Second Link bridge. Vehicles here appear to have passed the Singapore checkpoint and are heading for the Malaysian complex. Under ml_plan section 2 it must not be assigned to TUAS and no region may be assigned to SECOND_LINK yet. Not proposed for insertion; raise it as a change to architecture.md if the owner agrees.
- checkpoint_code is left null on purpose.
- Orange cones divide this carriageway (works or lane control); cones are not vehicles but may confuse the detector.

## 4712_aye_to_checkpoint

- Camera: 4712
- Checkpoint: TUAS
- Direction: SG_TO_MY
- Confidence: likely
- Proposed for loading: yes
- Frames looked at (UTC): 20261115T005126Z, 20261115T035133Z
- No official text states the direction for this camera.

Evidence:

- NO OFFICIAL TEXT STATES THE DIRECTION for this camera (LTA description: AYE(Tuas) - Tuas Ave 8 Exit; caption: View from After Tuas West Road).
- The frame carries burned-in labels: JOHOR with its arrow pointing up along this (left) carriageway, and CITY with its arrow pointing down-right on the other one. They name places, not lanes, but each arrow lies along one carriageway.
- A blue sign facing the camera reads 'To Tuas Checkpoint', with cars and motorcycles to the right and lorries, buses and passenger vans to the left.
- Large painted arrows on this carriageway point away from the camera.
- Vehicle backs: a lorry at 03:56Z shows its rear (rear marking, cab at the far end). On the CITY carriageway two cars at 03:56Z and a motorcycle at 00:51Z face toward the bottom-right, the opposite way.

Doubts:

- About 1.2 km from the seeded TUAS point: only a long departure queue reaches this far.
- Left-turn arrows in the far left lanes: some vehicles may leave for a local road (the description mentions Tuas Ave 8 Exit) instead of the checkpoint.
- Very few vehicles in the frames seen; no queue was observed.
- The region covers about 45% of the frame; most of it is near road where cars are large.

## 4713_approach_to_checkpoint

- Camera: 4713
- Checkpoint: TUAS
- Direction: SG_TO_MY
- Confidence: likely
- Proposed for loading: yes
- Frames looked at (UTC): 20261115T005126Z, 20261115T035133Z
- No official text states the direction for this camera.

Evidence:

- NO OFFICIAL TEXT STATES THE DIRECTION for this camera (LTA description and caption: Tuas Checkpoint / View from Tuas Checkpoint).
- The frame carries burned-in labels: JOHOR with its arrow pointing down-right at this road, and AYE with its arrow pointing right toward the flyover on the left.
- Vehicle fronts face the camera on this road: cars (grilles, headlights) and motorcycles in the separate lane on the right, so traffic moves down toward the camera, the way the JOHOR arrow points.
- Painted words AHEAD and HUMP read upside down from the camera, so they are written for drivers coming toward the camera.
- From 03:21Z to 03:56Z a long queue of cars stood here, ending at a small booth with barrier arms at the right edge of the frame.

Doubts:

- Direction rests on the label, vehicle fronts and markings; no official text.
- The burned-in JOHOR label covers part of the region (about x 0.76 to 0.83, y 0.28 to 0.32); vehicles under it cannot be detected.
- Whether the booth at the right edge is the Tuas Checkpoint departure control or an earlier check is not known; either way the queue is upstream of Singapore control.
- The 00:51Z frame has strong low-sun glare and a wet road.
- The road far right (x above 0.9) with buses and a lorry is a separate road; its direction is unclear and it is not drafted.

## Agent review of 16 November 2026 (advice only; nothing confirmed or loaded)

Frames: six pool frames per camera, `20261115_12` (Sunday noon), `20261115_16`
(tagged rain 2.1 mm), `20261115_21` (night), `20261116_02` (night),
`20261116_07` (Monday morning peak) and `20261116_18` (Monday evening peak,
tagged rain 1.1 mm). Overlays are in `ml/data/interim/region_overlays/`
(Git-ignored). Each camera had one reviewer and one independent skeptic. No map
was opened (checklist point 5 is still open for every camera).

| Region | Direction | Fit | Advice |
|---|---|---|---|
| 2701_causeway_to_woodlands | supported in all six frames (fronts by day, headlights at night, WOODLANDS arrow) | fits by day; in rain at 18:00 vehicles merge from x about 0.82 | confirm after the map check; optional shorter night/rain copy |
| 2701_causeway_to_johor | supported (backs, tail lights) | n/a | stays not proposed (whose queue) |
| 2702_ground_road_to_causeway | supported (fronts at 16:00, headlights at 02:00 and 21:00) | fits | confirm after the map check (booths are not in view) |
| 2702_flyover_to_causeway | supported | left edge runs through the middle of the car lane | redrawn as `_v2` |
| 2704_bke_to_checkpoint | supported (backs, tail lights) | left edge 15 to 25 px inside the solid edge line at the far end | redrawn as `_v2` |
| 4703_bridge_from_johor | supported | fits | confirm after the map check; it misses two arrival-queue areas (see below) |
| 4703_bridge_to_johor | supported for the lanes left of the cones | a cone-separated contraflow lane carries ARRIVALS at 16:00 and 07:00 | stays not proposed |
| 4712_aye_to_checkpoint | supported (backs, tail lights, signs) | fits | confirm after the map check; fix the evidence text (the "painted arrows" are gore chevrons pointing toward the camera) |
| 4713_approach_to_checkpoint | supported (fronts, headlights, upside-down paint); the JOHOR arrow is a weak cue | far end crosses the JOHOR label and the night glare strip; right edge leaves out the motorcycle lane; near edge about 5 px short | redrawn as `_v2` |

Findings that apply to several cameras:

- No camera moved: the largest shift between the six frames was about 5 px (4703).
- The rain tag is modelled: `20261115_16` (2.1 mm) shows a dry road on every
  camera; only `20261116_18` shows a wet road. Use 18:00 Monday for point 3.
- At peaks the queue runs past both ends of 2701, 2702, 4712 and 4713, so the
  count reaches a ceiling ("at or above capacity").
- 2701 at 02:00 Monday: stopped incident vehicles (an emergency vehicle) inside
  the region would count as queue.
- People in high-visibility vests stood inside regions (2701 and 4703 at
  07:00). The detector keeps COCO vehicle classes 2, 3, 5 and 7 only, so people
  are not counted.
- Not drafted but holding checkpoint queues: the 4703 contraflow lane and the
  far carriageway right of the kiosk row (TUAS MY_TO_SG); the upstream part of
  the 2702 flyover; the 4713 motorcycle lane and the far-right road.
- Signs to read on site or on a map: 2704 "KEEP LEFT Mon-Sat 4.30pm-9.30pm except
  Sun & PH" (first line unreadable) and the Woodlands Ctr Rd exit before the
  checkpoint; 4712 the left-turn lanes possibly feeding Tuas Ave 8; 4713 what
  the booth with the barrier arm is.

## Redraws of 16 November 2026 (still drafts; nothing confirmed)

Each redraw was drawn on the six review frames, then checked by an independent
agent and a skeptic on all six frames (overlays in
`ml/data/interim/region_overlays/v2/`). Every `_v2` entry has `replaces` set to
its first draft, so `load` deactivates the first draft and inserts the redraw,
unconfirmed. A dry run against the development database on 16 November printed
`replaced=3 unchanged=4 skipped=5`; the real load followed at 15:19:42 UTC with
the same counts (`committed`). In the development database the three `_v2`
regions are active and unconfirmed; their first drafts are inactive.

- **2702_flyover_to_causeway_v2**: the left edge now lies on the outer face of
  the left parapet. The first check failed it narrowly: in the middle (about
  x 0.72-0.74, y 0.62-0.66, where left-lane cars stop) the edge was still 2-4 px
  inside the balusters. Two vertices were moved out once more
  ((0.688, 0.5926) to (0.683, 0.5926) and (0.758, 0.7056) to (0.742, 0.7056))
  and looked at again at night (20261115_21) and in the evening peak
  (20261116_18). Still open: cars at the foot left of the white kerb lie outside,
  as before; a grille box and a lamp head inside the region could cause false
  detections.
- **2704_bke_to_checkpoint_v2**: the far-left vertices lie on the solid left edge
  line (x 0.417 at y 0.315, 0.409 at y 0.37-0.44, 0.4125 at y 0.52). Check
  result: pass with notes (the hard strip right of the lanes is inside, as
  before; no vehicle was seen there).
- **4713_approach_to_checkpoint_v2**: far end cut at y 0.325 (below the JOHOR
  label and the night glare strip); right edge on the motorcycle-lane railing;
  near edge on the guardrail (y 0.628 to 0.64), with the right end on the booth
  face, so the first queued cars and the vehicle at the booth window are inside.
  Check result: pass with notes. The booth change assumes the booth is the
  control point or a check before it (owner question, point 7). The cut
  shortens the measurable queue, the motorcycle lane past the booth is outside,
  and dense motorcycles at peaks undercount.

Known limit: a `_v2` entry names the region it replaces. In a database where
the first draft was never loaded (a new hosted or demonstration database),
`load` refuses it with "replaces names no active region of this camera". This
must be solved before the regions are loaded anywhere other than the
development database (Phase 12).

## Owner's map check, 19 November 2026

The owner checked four cameras on a map (checklist points 5 and 7), using the
map pictures in `ml/data/interim/maps/` (OpenStreetMap, Git-ignored) and their
own knowledge. Recorded in `regions.json` as evidence or doubts; no geometry
changed.

| Camera | Question | Owner's answer | Effect |
|---|---|---|---|
| 2702 | Do the ground road and the flyover lead to the departure booths? | Yes, both. Ground road: cars and buses. Flyover: cars and motorcycles. | Whose queue settled for both 2702 regions. |
| 2704 | Is there an exit before the checkpoint? | Yes: Woodlands Ctr Rd and Woodlands Ave 3. | The 2704 count mixes checkpoint and local traffic; recorded as a doubt. |
| 4712 | Do the left lanes feed a local exit? | No (a first answer about a Tuas West Dr detour was withdrawn the same day). All lanes lead to the checkpoint: the two leftmost lanes are for passenger vans, buses and lorries; the three lanes on the right diverge onto a flyover to the departure booths for cars and motorcycles. | Whose queue settled. The region counts both lane groups together (`camera_4712_lane_groups.png`); cars and heavy vehicles are separated only by the detector's classes. |
| 4713 | Is the booth with the barrier arm the departure control? | No. It is not used for any checks; the departure booths are inside the immigration centre. | Whose queue settled: nothing in the region has passed control. The queue's head is out of view. |

2702, added by the owner on 19 November 2026: the flyover on the left (under
the BKE label) and the ground road in the middle (under the "BKE / City"
gantry) carry MY_TO_SG traffic heading for the BKE. Their lane arrows point
away from the camera, and the vehicles have already left the Woodlands
arrival control, so under the whose-queue rule (ml_plan section 2) they are not
a Woodlands queue and stay undrafted. The two drafted 2702 regions (the
CAUSEWAY ground road and the right-hand flyover) carry SG_TO_MY traffic.

Still open: 4703 (the kiosk and bollard row, point 7). Optional: split 4712
into a heavy-vehicle region and a car and motorcycle region (not planned).

## The owner's checklist before confirming any region

1. Look at the overlays of every region on at least two frames, and check that the
   polygon covers only road where single vehicles can be told apart.
2. Night view: check that the regions still fit at night (headlight glare, dark far
   ends) once night frames exist. The far ends may need to be cut shorter at night.
3. Rain: check a rainy frame (spray, reflections, raindrops on the lens).
4. A second day (better: a weekday and a weekend day): check that the queues build in
   the drafted regions and that the cameras have not moved (a moved camera makes every
   polygon wrong).
5. Map position: open a map and check that each camera position and viewing direction
   match the stated reading (in particular 4703, 4712 and 4713, where no official text
   gives a direction, and the flyover of 2702).
6. Whose queue: confirm that 2701_causeway_to_johor and 4703_bridge_to_johor are past
   the Singapore checkpoint, and decide whether to raise them as a change to
   architecture.md (ml_plan section 2). They are not proposed for insertion.
7. Control points: confirm what the bollard and kiosk row on 4703 and the booth on 4713
   are. This does not change the drafted checkpoint, but it matters for the meaning of
   the queue.
8. 2702: confirm with a busier frame that the ground road labelled CAUSEWAY and the
   flyover carry departing traffic toward the checkpoint (vehicle fronts on the ground
   road were not read with certainty).
9. Burned-in labels: decide how to treat label rectangles inside a region (the 4713
   JOHOR label). A detection is placed in a region by the bottom-centre of its box,
   which keeps tall coaches on 2701 out of the next region.
10. Only after these checks may the owner set `is_confirmed = true` (with the
    confirm command). A wrong region is never edited: load a corrected copy under a
    new name with `replaces` set to the old name.

## Confirmations (filled by the owner)

| Date | Region | Checked frames (day / night / rain / second day) | Map checked | By | Region log line (at) |
|---|---|---|---|---|---|
| 19 Nov 2026 | 2701_causeway_to_woodlands | `_20261115_12`, `_20261116_07` / `_20261115_21` / `_20261116_18` (wet in view) / 16 Nov | map pictures only (no question asked) | owner | 2026-11-19T14:19:29.871541+00:00 |
| 19 Nov 2026 | 2702_ground_road_to_causeway | same four frame times | yes (leads to the departure booths; cars and buses) | owner | 2026-11-19T14:24:57.680034+00:00 |
| 19 Nov 2026 | 2702_flyover_to_causeway_v2 | same four frame times | yes (leads to the departure booths; cars and motorcycles) | owner | 2026-11-19T14:25:36.977952+00:00 |
| 19 Nov 2026 | 2704_bke_to_checkpoint_v2 | same four frame times | yes (exit to Woodlands Ctr Rd and Woodlands Ave 3 before the checkpoint) | owner | 2026-11-19T14:25:56.875485+00:00 |
| 19 Nov 2026 | 4703_bridge_from_johor | same four frame times | map pictures only; the kiosk row (point 7) is still open | owner | 2026-11-19T14:26:55.099667+00:00 |
| 19 Nov 2026 | 4712_aye_to_checkpoint | same four frame times | yes (all lanes lead to the checkpoint) | owner | 2026-11-19T14:27:12.064092+00:00 |
| 19 Nov 2026 | 4713_approach_to_checkpoint_v2 | same four frame times | yes (the booth with the arm is not a control point) | owner | 2026-11-19T14:27:29.508684+00:00 |

Each confirmation named the four pool frames `<camera>_20261115_12`,
`_20261115_21`, `_20261116_07` and `_20261116_18`; the command's own summary
for 2701 read "4 on 2 day(s); night: 1; pool weather rain: 2" (the rain count
is the modelled tag; only 18:00 on 16 November looks wet).
