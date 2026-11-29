# Research Notes: Verified External Facts

This file is the reference list of external facts the design depends on, each
with its source and its verification status on **11 November 2026**. The facts
were gathered in two passes: a research pass that read primary sources (official
documentation, package registries, live API responses), and an independent
verification pass that re-fetched each source and re-checked every claim.
Of 275 claims checked, 264 were confirmed, 8 were corrected and 3 could not be
verified. The tables below do not map one-to-one onto those counts. They show
five "Unverifiable" rows: three are the audited claims (the LTA notice, the
YOLOv10 CPU latency guess and the end date of the DigitalOcean student offer),
and two more (Open-Meteo paid prices and the Malaysian federal holiday lists)
are sources that could not be opened and were never among the 275 claims. They
show nine "Corrected" rows because one audited correction (Render plans) is
split over two rows. Nothing here has been tested by running project code,
because no project code exists yet beyond the repository skeleton.

One subsection is later than the rest: section 1.6 (the sources of the seeded
checkpoint names, checkpoint coordinates and camera rows) was added on
**12 November 2026**. Its facts were gathered and re-checked that day, are not
among the 275 claims above, and carry their own access date.

## Findings that changed the plan

1. **The camera feed was reduced to 8 cameras on 30 June 2026.** The
   data.gov.sg API returns 8 cameras instead of about 90, and Annex G of the
   DataMall user guide now lists the same 8. The DataMall response itself has
   not been seen, because there is no AccountKey yet. Six cameras are at the
   checkpoints (`2701`, `2702`, `2704`, `4703`, `4712`, `4713`); two are at
   Sentosa. See section 1.3 and 1.4.
2. **Nager.Date has no Malaysian data.** `MY` returns an empty HTTP 204 response
   in both API versions. See section 3.1.
3. **Throughput cannot be measured from the stills.** Images refresh about
   every 5 minutes (confirmed), so a vehicle cannot be followed from one frame
   to the next. This is a design inference from the confirmed cadence, not a
   quoted source. See section 1.4.
4. **A keyless mirror with history exists.** data.gov.sg republishes the LTA
   images with a capture timestamp and MD5 hash, needs no key, and returns the
   snapshot for any past moment through `date_time`. See section 1.2.
5. **A camera frame can show several carriageways.** This was seen on camera
   `2701` only, in frames heavily obscured by rain or haze; the other
   checkpoint frames are inspected in Phase 5. Official captions describe
   where the camera looks, not one traffic direction. See section 1.3.

## How to read the tables

| Status | Meaning |
|---|---|
| Confirmed | The verification pass re-fetched the primary source and it matched. |
| Confirmed† | Found by the verification pass itself and read from the primary source once. No second check was made. |
| Corrected | The first statement was wrong or incomplete. The row gives the corrected statement. |
| Unverifiable | The source could not be opened or does not exist. The row says what was missing. |

"Live call" means the URL was requested on 11 November 2026 and the response
was read directly. Estimates are listed separately from facts and are never
given a status.

---

## 1. Camera image APIs

### 1.1 LTA DataMall Traffic Images

| Fact | Source URL | Status |
|---|---|---|
| The current LTA DataMall API User Guide is version 6.11, dated 30 Oct 2026. | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf | Confirmed |
| Traffic Images (guide section 2.17) is `GET https://datamall2.mytransport.sg/ltaodataservice/Traffic-Imagesv2`. | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf | Confirmed |
| The key is sent in a request header named `AccountKey`, and the default response format is JSON. | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf | Confirmed |
| The documented response attributes are `CameraID`, `Latitude`, `Longitude` and `ImageLink`; no request parameters are documented, and none of the four attributes is a capture time or a hash. | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf | Confirmed |
| The user guide gives the update frequency as "1 to 5 minutes"; only the DataMall dynamic-data web page says just "Real-Time". | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf and https://datamall.lta.gov.sg/content/datamall/en/dynamic-data.html | Corrected |
| The guide contradicts itself on `ImageLink` expiry: section 2.17 says 15 minutes, the v5.1 changelog (01 Apr 2020) says 5 minutes, and the archived v6.7 guide (5 Feb 2026) said 5 minutes; neither value was tested live. | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf | Confirmed |
| Annex G (updated in guide v6.10, 1 Oct 2026) lists exactly eight cameras: 2701, 2702, 2704, 4703, 4712, 4713, 4798 and 4799. | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf | Confirmed |
| DataMall responses are generally limited to 500 records per call with `$skip` paging, Traffic Images returns all records in one call (changelog 3.6), and no per-second or per-minute rate limit is documented anywhere in the guide. | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf | Confirmed |
| The API Terms of Service allow up to 10 million calls a day (clause 4), let LTA change that threshold without warning (clause 5) and suspend or terminate access for any reason (clause 17), and permit commercial or non-commercial use. | https://datamall.lta.gov.sg/content/datamall/en/api-terms-of-service.html | Confirmed |
| An AccountKey is requested through a web form (name, email, contact number, a purpose list that includes "Research" and "Student Projects", a description, a CAPTCHA, and acceptance of the licence and terms); the page does not say how or when the key is delivered. | https://datamall.lta.gov.sg/content/datamall/en/request-for-api.html | Confirmed |
| The DataMall homepage says "To gain instant access, click on the request link below" and states no fee and no usage limit. | https://datamall.lta.gov.sg/content/datamall/en.html | Confirmed |
| The Singapore Open Data Licence v1.0 permits use, copying, distribution, modification and adaptation, commercial or not, royalty-free and perpetual; it requires a conspicuous attribution notice with a link to the licence, forbids implying official status or endorsement, and excludes rights over personal data in the dataset. | https://datamall.lta.gov.sg/content/datamall/en/SingaporeOpenDataLicence.html | Confirmed |
| With no `AccountKey` header every HTTPS path returns 404; with any `AccountKey` header, even an invalid one, real paths (`Traffic-Imagesv2`, `TrafficIncidents`) return 401 while non-existent paths still return 404; plain `http://` returns 403. | https://datamall2.mytransport.sg/ltaodataservice/Traffic-Imagesv2 (live probes) | Corrected |
| The optional response-format header, decoded from garbled PDF glyphs, is `accept: application/atom+xml` for XML; the guide does not show the JSON envelope for Traffic Images. | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf | Confirmed† |

### 1.2 data.gov.sg traffic-images (keyless mirror with history)

| Fact | Source URL | Status |
|---|---|---|
| The dataset "Traffic Images (API)" (`d_6cdb6b405b25aaaacbaf7689bcc6fae0`) is managed by LTA, was created on 08 Apr 2016, and is "free forever for personal or commercial use, under the Open Data Licence". | https://data.gov.sg/datasets/d_6cdb6b405b25aaaacbaf7689bcc6fae0/view | Confirmed |
| The OpenAPI specification embedded in the dataset page gives server `https://api.data.gov.sg/v1`, path `GET /transport/traffic-images`, an optional query parameter `date_time` in the form `YYYY-MM-DD[T]HH:mm:ss` (Singapore time), and an optional header `x-api-key`. | https://data.gov.sg/datasets/d_6cdb6b405b25aaaacbaf7689bcc6fae0/view | Confirmed |
| The same specification says the data is "Retrieved every 20 seconds from LTA's Datamall", recommends calling every minute, and says `date_time` returns the latest data available at that moment. | https://data.gov.sg/datasets/d_6cdb6b405b25aaaacbaf7689bcc6fae0/view | Confirmed |
| A keyless live call returned HTTP 200 with the shape `items[].cameras[]`, each camera having `timestamp`, `image`, `location.latitude`, `location.longitude`, `camera_id` and `image_metadata.height`, `.width`, `.md5`, plus `api_info.status` = `healthy`; no rate-limit headers were returned. | https://api.data.gov.sg/v1/transport/traffic-images | Confirmed |
| The live response differs from the published specification: there is no `image_id` (the specification marks it required), `camera_id` is a JSON string (the specification says number), and `location` is present (the specification omits it). | https://data.gov.sg/datasets/d_6cdb6b405b25aaaacbaf7689bcc6fae0/view and https://api.data.gov.sg/v1/transport/traffic-images | Confirmed |
| A downloaded camera 2701 JPEG was really 1920x1080, about 120 KB, and its MD5 equalled `image_metadata.md5`. | https://api.data.gov.sg/v1/transport/traffic-images | Confirmed |
| Image files are served with `Content-Type: application/octet-stream`, not `image/jpeg`. | https://api.data.gov.sg/v1/transport/traffic-images | Confirmed |
| `date_time` works for history: the feed had 50 cameras on 2016-06-01, 87 on 2020-01-15, 90 on 2024-01-15, 2025-06-01, 2026-01-15 and 2026-06-01, and 8 from 2026-10-01 onward. | https://api.data.gov.sg/v1/transport/traffic-images?date_time=2026-06-29T23:40:46 | Confirmed |
| The reduction happened at midnight Singapore time on 30 June 2026: the snapshot at 2026-06-29T23:59:55 has 90 cameras and the snapshot at 2026-06-30T00:01:55 has 8. | https://api.data.gov.sg/v1/transport/traffic-images?date_time=2026-06-29T23:40:46 | Confirmed |
| A `date=` parameter is ignored on this endpoint (the current snapshot is returned); only `date_time` selects history. | https://api.data.gov.sg/v1/transport/traffic-images?date=2026-11-10 | Confirmed |
| Historical image links still download: camera 2701 images from 2016, 2020 and 2024 returned HTTP 200. | https://api.data.gov.sg/v1/transport/traffic-images?date_time=2016-06-01T08:00:00 | Confirmed |
| Camera 2701 was 640x480 in the 2016-06-01 and 2020-01-15 snapshots and 1920x1080 from the 2024-01-15 snapshot onward; only camera 2701 was checked, and the date of the change between 2020 and 2024 was not established. | https://api.data.gov.sg/v1/transport/traffic-images?date_time=2020-01-15T08:00:00 | Confirmed |
| The year/month folders in historical image URLs follow UTC, not Singapore time (a 2016-06-01 07:58 SGT image sits under `/2016/05/`), so dates must not be derived from the path. | https://api.data.gov.sg/v1/transport/traffic-images?date_time=2016-06-01T08:00:00 | Confirmed† |
| No v2 path exists for this dataset: three guessed paths under `https://api-open.data.gov.sg/v2/real-time/api/` returned 404 while a control call to `two-hr-forecast` on the same host returned 200. | https://api-open.data.gov.sg/v2/real-time/api/traffic-images | Confirmed |
| Published data.gov.sg limits for the "v2 Realtime API" are 6 calls per 10 seconds without a key, 12 with a Developer key and 30 with a Production key, with HTTP 429 on excess. | https://guide.data.gov.sg/developer-guide/api-overview/api-rate-limits | Confirmed |
| That limit was not applied to the v1 traffic-images path on the day of checking: 14 keyless calls in 0.5 seconds all returned 200. | https://api.data.gov.sg/v1/transport/traffic-images | Confirmed† |
| A data.gov.sg API key is sent in the header `x-api-key`. | https://guide.data.gov.sg/developer-guide/api-overview/how-to-use-your-api-key | Confirmed |
| A data.gov.sg key is obtained by signing up, logging in with email and a one-time password, choosing Create API Key, and selecting Developer or Production with a use description; the key is shown once. | https://guide.data.gov.sg/developer-guide/api-overview/how-to-request-an-api-key | Confirmed |

### 1.3 The cameras

All eight cameras in the live response were 1920x1080. Coordinates are from the
live data.gov.sg response. Descriptions are from Annex G of the DataMall guide.
Captions are from the LTA OneMotoring page, matched by the camera ID in each
image filename.

| `camera_id` | Latitude | Longitude | Annex G description | OneMotoring caption |
|---|---|---|---|---|
| 2701 | 1.447023728 | 103.7716543 | Woodlands Causeway (Towards Johor) | View from Woodlands Causeway (Towards Johor) |
| 2702 | 1.445554109 | 103.7683397 | Woodlands Checkpoint | View from Woodlands Checkpoint (Towards BKE) |
| 2704 | 1.429588536 | 103.769311 | BKE (Woodlands Checkpoint) - Woodlands F/O | View from Woodlands Flyover (Towards Checkpoint) |
| 4703 | 1.348697862 | 103.6350413 | Tuas Second Link | View from Second Link at Tuas |
| 4712 | 1.341244001 | 103.6439134 | AYE(Tuas) - Tuas Ave 8 Exit | View from After Tuas West Road |
| 4713 | 1.347645829 | 103.6366955 | Tuas Checkpoint | View from Tuas Checkpoint |
| 4798 | 1.25999999687243 | 103.823611110166 | Sentosa Tower 1 | View from Sentosa Gateway (Towards Telok Blangah) |
| 4799 | 1.26027777363278 | 103.823888890049 | Sentosa Tower 2 | View from Sentosa Gateway (Towards Sentosa) |

Cameras 4798 and 4799 are not used by this project.

| Fact | Source URL | Status |
|---|---|---|
| The live response contained exactly the eight camera IDs and coordinates in the table above, all 1920x1080. | https://api.data.gov.sg/v1/transport/traffic-images | Confirmed |
| The Annex G descriptions in the table are verbatim. | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf | Confirmed |
| The OneMotoring Traffic Cameras page has three tabs (Woodlands Checkpoint, Tuas Checkpoint, Sentosa Gateway), the captions in the table, and the footer "Last updated 29 June 2026". | https://onemotoring.lta.gov.sg/content/onemotoring/home/driving/traffic_information/traffic-cameras.html | Confirmed |
| OneMotoring serves 1920x1080 JPEGs from `https://datamall.lta.gov.sg/trafficsmart/images/` with filenames of the form `{CameraID}_{HHmm}_{yyyyMMddHHmmss}_{hash}.jpg`; the `HHmm` part runs about 10 minutes behind the 14-digit timestamp, and which of the two is the capture time is not documented. | https://onemotoring.lta.gov.sg/content/onemotoring/home/driving/traffic_information/traffic-cameras.html | Confirmed |
| Frames carry burned-in labels and show more than one carriageway: camera 2701 shows "JOHOR" (far) and "WOODLANDS" (near), and camera 2702 shows "BKE" and "CAUSEWAY"; the frames viewed (15:27 SGT) were heavily obscured by rain or haze. | https://onemotoring.lta.gov.sg/content/onemotoring/home/driving/traffic_information/traffic-cameras.html | Confirmed |
| An LTA notice is reported to say that from 30 June 2026 only the cameras at Woodlands and Tuas Checkpoints (including two on the AYE and BKE) and Sentosa Gateway remain in operation. | Not on the live OneMotoring page; seen only in search-engine summaries, and a news article reporting it returned 403. | Unverifiable |
| The archived v6.7 Annex G names the discontinued cameras: 2706 Entrance from Mandai Rd (Towards Checkpoint), 2707 Exit 5 to KJE (towards PIE), 2708 Exit 5 to KJE (Towards Checkpoint), 9703 SLE(Woodlands) - Woodlands South Flyover, 4707 AYE (MCE) - Entrance from Jln Ahmad Ibrahim, 4716 AYE (Tuas) - Entrance from Benoi Rd. | Archived copy of the user guide v6.7 (web.archive.org snapshot 20260308184845 of the PDF above) | Confirmed† |
| Those discontinued cameras were present in the 2026-06-29 snapshot and are absent from the live feed. | https://api.data.gov.sg/v1/transport/traffic-images?date_time=2026-06-29T18:00:00 | Confirmed |

What the official text says about direction, and what it does not:

- 2701 looks along the Causeway toward Johor (description, caption and
  burned-in labels agree).
- 2702 looks from the checkpoint toward the BKE (caption and labels).
- 2704 looks toward the checkpoint (caption only).
- 4703, 4712 and 4713 have no direction in any official text.

A caption gives the camera's viewing direction. It does not say which lanes
carry Malaysia-bound traffic and which carry Singapore-bound traffic. That is
why `camera_regions` exists and why regions start unconfirmed.

### 1.4 Refresh cadence

| Fact | Source URL | Status |
|---|---|---|
| Polling every 20 seconds for about 6 minutes showed the top-level item timestamp advancing every 20 seconds, but camera timestamps and MD5 values changed only at 15:20:48, 15:25:48 and 15:30:28 SGT, for all eight cameras together. | https://api.data.gov.sg/v1/transport/traffic-images | Confirmed† |
| Minute-by-minute history sampling of camera 2701 gave new images at 08:00:39, 08:05:39, 08:10:39 and 08:15:59 on 2026-11-10, and at 07:58:06 and 08:03:06 on 2024-01-15, so images refresh about every 5 minutes. | https://api.data.gov.sg/v1/transport/traffic-images?date_time=2026-11-10T08:05:30 | Confirmed |
| The archive cadence differs by era for camera 2701: about 3 minutes in 2016, irregular 1 to 3 minutes in 2020, and 5 minutes in 2024 and 2026. | https://api.data.gov.sg/v1/transport/traffic-images (history queries) | Confirmed† |
| A camera can be missing from a snapshot: one night-time sample (02:55 SGT) returned 7 cameras, with 4712 absent. A second case was seen on 12 November 2026 (01:51 SGT), with 4713 absent; see section 1.6. | https://api.data.gov.sg/v1/transport/traffic-images (history query) | Confirmed† |

Image size samples (measurements of a few frames, not constants):

- Six checkpoint cameras, daytime: 67,773 to 276,350 bytes, mean about 194 KB
  (research pass); 44,861 to 275,298 bytes, mean about 173 KB (verification
  pass).
- Night sample (02:55 SGT): 112 to 217 KB each, so night frames are not
  smaller.

### 1.5 Malaysian side

| Fact | Source URL | Status |
|---|---|---|
| Malaysia's official open API portal lists only Data Catalogue, OpenDOSM, GTFS Static, GTFS Realtime and Weather; there is no traffic camera, CCTV or checkpoint API. | https://developer.data.gov.my/ | Confirmed |
| A third-party article says the Malaysian Highway Authority (LLM) shows live highway CCTV on its website; the claim that its TuJu app does so comes from other outlets seen only as search results; no API was found and nothing was verified on LLM's own site. | https://techtrp.com/features/2026/02/12/cny-2026-heres-how-to-check-live-highway-traffic/ | Corrected |

This supports honesty rule 1 in `docs/architecture.md`: there is no verified
camera source for `JB_CIQ` or `SECOND_LINK`.

### 1.6 Seed reference data: checkpoint names, coordinates and camera rows (12 November 2026)

This subsection was added on **12 November 2026**. It records where the values
in `database/seed.sql` come from: the four rows of `locations` and the six rows
of `cameras` (`docs/database_design.md`, section 9). The seed file itself is
written in Phase 2; nothing here has been loaded into a database.

How these facts were gathered. A researcher collected them and an independent
verifier re-fetched each source on the same day. They are not part of the 275
claims counted at the top of this file, and their access date is 12 November
2026, not 11 November. In this subsection "Confirmed" means the verifier
re-fetched the source and it matched; "Not verified" means the verifier did not
see the value. Two sources were read directly: the camera API response (as raw
JSON) and the LTA user guide (the PDF itself). Every other page (ICA, Jabatan
Imigresen Malaysia, Nominatim, OneMap, Wikipedia, Wikidata) was read through a
tool that summarises page text, so those values were not seen as raw bytes.
The Nominatim coordinates came back identical to the researcher's to seven
decimal places.

**Names of the four locations**

| Code | Seeded name | Source of the official name | Status |
|---|---|---|---|
| `WOODLANDS` | Woodlands Checkpoint | Immigration and Checkpoints Authority (ICA), "Our Checkpoints", which lists Woodlands Checkpoint at 21 Woodlands Crossing, 738203: https://www.ica.gov.sg/about-us/our-checkpoints | Confirmed |
| `TUAS` | Tuas Checkpoint | The same ICA page, which lists Tuas Checkpoint at 501 Jalan Ahmad Ibrahim, 639937: https://www.ica.gov.sg/about-us/our-checkpoints | Confirmed |
| `JB_CIQ` | Bangunan Sultan Iskandar (Johor Bahru CIQ) | Jabatan Imigresen Malaysia (JIM), Johor, "Kawalan" page, which lists the immigration office at Bangunan Sultan Iskandar under land entry points: https://johor.imi.gov.my/johor/Kawalan.html. Second source: https://www.imi.gov.my/?p=150194 | Confirmed (the name "Bangunan Sultan Iskandar" only; see below for the part in brackets) |
| `SECOND_LINK` | Kompleks Sultan Abu Bakar (Second Link CIQ) | The same two JIM pages, which name Kompleks Sultan Abu Bakar | Confirmed (the name "Kompleks Sultan Abu Bakar" only) |

**"CIQ" is common usage, not the official wording.** In the two Malaysian
names the part in brackets is a project label that matches the wording of the
project brief. It is not part of the official name. The abbreviation "CIQ" does
not appear on either official Malaysian page that was opened; Jabatan Imigresen
Malaysia's English wording is "Immigration, Customs, Quarantine and Security
(ICQS)". "CIQ" was seen only in Wikipedia and in OpenStreetMap road names. In
the report, give the official names and say that "CIQ" is the everyday term.

**Coordinates of the four locations**

Each seeded coordinate is the centre point that Nominatim (the OpenStreetMap
search service) returns for the outline of the checkpoint building, rounded to
4 decimal places (about 11 m). This is map-pin accuracy, enough to place a
marker and to choose a weather grid cell. It is not survey accuracy. Each point
is the checkpoint building on its own side of the strait, not the middle of the
Causeway or of the Second Link bridge.

| Code | Seeded latitude, longitude | OpenStreetMap object and Nominatim centre point | Independent cross-check (distance from the seeded point) | Status |
|---|---|---|---|---|
| `WOODLANDS` | 1.4460, 103.7686 | Way 450538612, building named "Woodlands Checkpoint": 1.4459639, 103.7685701 | Singapore government OneMap geocoder, postal code 738203: about 40 m. Wikidata Q11289008: about 70 m | Confirmed, with an official cross-check |
| `TUAS` | 1.3484, 103.6358 | Way 842171838, building named "Tuas Checkpoint": 1.3483739, 103.6357654 | Two OneMap entries for postal code 639937, about 120 m north and about 130 m south; the seeded point lies between them | Confirmed, with an official cross-check |
| `JB_CIQ` | 1.4650, 103.7667 | Way 536596463, building named "Bangunan Sultan Iskandar": 1.4649976, 103.7667250 | English Wikipedia, "Sultan Iskandar Building": about 85 m | Confirmed against OpenStreetMap; **no official source** |
| `SECOND_LINK` | 1.3776, 103.5989 | Relation 3577321, building named "Kompleks Sultan Abu Bakar": 1.3775653, 103.5988656 | Wikidata Q17056507 and Malay Wikipedia: about 35 m. English Wikipedia: about 280 m | Confirmed against OpenStreetMap; **no official source** |

Search addresses used: `https://nominatim.openstreetmap.org/search` with the
queries "Woodlands Checkpoint Singapore", "Tuas Checkpoint Singapore",
"Bangunan Sultan Iskandar Johor Bahru" and "Kompleks Sultan Abu Bakar Johor"
(`format=jsonv2`); OneMap:
`https://www.onemap.gov.sg/api/common/elastic/search` with the postal code as
`searchVal`.

**The Malaysian coordinates rest on OpenStreetMap.** No official page that
publishes coordinates for either Malaysian complex was found. Both values come
from OpenStreetMap, a volunteer-edited map, and are corroborated only by
Wikipedia and Wikidata, which are also volunteer-edited. The two Singapore
coordinates are corroborated by the government OneMap geocoder. No street
address for either Malaysian complex was confirmed from an official page, so
none is seeded. The locality "Tanjung Kupang" for Kompleks Sultan Abu Bakar was
seen only in Wikipedia, Wikidata and an OpenStreetMap road name.

**OpenStreetMap attribution.** OpenStreetMap data is © OpenStreetMap
contributors and is published under the Open Database License (ODbL). Because
four seeded coordinates are taken from it, the project must credit
"OpenStreetMap contributors": in this file, in the report where the coordinates
are described, and in the app's map credits (Phase 9). This is in addition to
the attribution the map tiles need (section 7.3). The licence text was not
re-read for this note; before the report is submitted, check the attribution
wording OpenStreetMap asks for on its copyright page.

**The six camera rows**

| `source_camera_id` | Checkpoint | Description seeded | Coordinates seeded | In the verifier's API response | Status |
|---|---|---|---|---|---|
| `2701` | `WOODLANDS` | Woodlands Causeway (Towards Johor) | 1.447023728, 103.7716543 | Yes | Confirmed |
| `2702` | `WOODLANDS` | Woodlands Checkpoint | 1.445554109, 103.7683397 | Yes | Confirmed |
| `2704` | `WOODLANDS` | BKE (Woodlands Checkpoint) - Woodlands F/O | 1.429588536, 103.769311 | Yes | Confirmed |
| `4703` | `TUAS` | Tuas Second Link | 1.348697862, 103.6350413 | Yes | Confirmed |
| `4712` | `TUAS` | AYE(Tuas) - Tuas Ave 8 Exit | 1.341244001, 103.6439134 | Yes | Confirmed |
| `4713` | `TUAS` | Tuas Checkpoint | 1.347645829, 103.6366955 | **No** | Description confirmed; coordinates **not verified** |

| Fact | Source URL | Status |
|---|---|---|
| The six descriptions are verbatim from Annex G, page 82, of the LTA DataMall API User Guide, Version 6.11 (30 October 2026), read directly from the PDF. The PDF text for `4712` has a trailing space, which is trimmed. Cite version 6.11 for the descriptions. | https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf | Confirmed |
| One keyless call returned `items[0].timestamp` = 2026-11-12T01:51:11+08:00, every camera's own timestamp = 2026-11-12T01:50:51+08:00 and `api_info.status` = `healthy`. Seven cameras were returned: 2701, 2702, 2704, 4703, 4712, 4798 and 4799. | https://api.data.gov.sg/v1/transport/traffic-images | Confirmed (one call, read as raw JSON) |
| For the five checkpoint cameras in that response, latitude, longitude, width 1920 and height 1080 match the table in section 1.3 field by field. | https://api.data.gov.sg/v1/transport/traffic-images | Confirmed |
| **Camera `4713` was absent from the verifier's response.** Its coordinates and its 1920x1080 size are carried over from section 1.3 and the first researcher's call of 11 November 2026 (23:05 Singapore time, eight cameras), which cannot be observed again. Nothing the verifier saw contradicts them. The OneMotoring page was serving a current `4713` image at the same time. | https://api.data.gov.sg/v1/transport/traffic-images | Not verified |
| Which checkpoint a camera belongs to follows from its id: `27xx` cameras stand at Woodlands and `47xx` cameras at Tuas. This is the project's reading of the descriptions and coordinates, not a statement by LTA. | Section 1.3 | Project design |

What follows for the seed:

- All six cameras are seeded as active. A camera missing from one response is
  a fact about that moment (section 1.4 records `4712` missing from another
  snapshot), so the collector must tolerate it and must not switch a camera
  off because of one response.
- Camera coordinates are seeded unrounded, as the provider returns them.
- When Phase 2 runs, the coordinates of `4713` are pasted from a raw API
  response that contains the camera. If they differ from the values above,
  `seed.sql` is corrected before it is first loaded.
- A camera's description is LTA's label. It is not a statement of traffic
  direction; no official text gives a direction for `4703`, `4712` or `4713`.

Other points that were not verified, or not checked:

- The ICA page also lists a separate "Woodlands Train Checkpoint"
  (11 Woodlands Crossing, 738103). It is not one of the four seeded locations.
- English Wikipedia's coordinate for Tuas Checkpoint is about 400 m from the
  seeded point. It was treated as imprecise, because the two official OneMap
  points lie within about 130 m of the seeded value. It was not checked
  against imagery.
- The publication date of https://www.imi.gov.my/?p=150194 could not be
  confirmed.
- Pages the first researcher reported as unreachable (`mcba.moha.gov.my`,
  `www.llm.gov.my`, the `imi.gov.my` announcements index) were not tried again.
- The paired checkpoints are about 2.1 km (Causeway) and about 5.2 km (Second
  Link) apart, so each pair may fall in the same weather grid cell. This was
  not checked.

---

## 2. Weather (Open-Meteo)

| Fact | Source URL | Status |
|---|---|---|
| The forecast endpoint is `GET https://api.open-meteo.com/v1/forecast` and needs no key. | https://open-meteo.com/en/docs | Confirmed |
| The variable names `temperature_2m`, `relative_humidity_2m`, `precipitation`, `rain`, `showers`, `weather_code` and `wind_speed_10m` are valid in `current`, `hourly` and `minutely_15`; a misspelt variable returns HTTP 400. | https://open-meteo.com/en/docs (and a live call) | Confirmed |
| `current` values are based on 15-minute model data (`current.interval` = 900 seconds). | https://open-meteo.com/en/docs | Confirmed |
| Fifteen-minute data is native only in North America and Central Europe and is interpolated from hourly data elsewhere, so the Singapore and Johor `current` and `minutely_15` values are interpolated hourly model output, not observations. | https://open-meteo.com/en/docs | Confirmed |
| Default units are Celsius, km/h and mm, with ISO 8601 times; `timezone` defaults to GMT and accepts a tz database name such as `Asia/Singapore`. | https://open-meteo.com/en/docs | Confirmed |
| `forecast_days` accepts 0 to 16 (default 7; 17 returns HTTP 400), and `past_days` is documented as 0 to 92, although the live API accepted 93. | https://open-meteo.com/en/docs (and live calls) | Confirmed |
| Comma-separated `latitude` and `longitude` lists return a JSON array with one element per location; `location_id` appears only from the second element onward. | https://api.open-meteo.com/v1/forecast?latitude=1.3521,1.4927&longitude=103.8198,103.7414&current=temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m&timezone=Asia%2FSingapore&forecast_days=1 | Confirmed |
| Each element has the keys `latitude`, `longitude`, `generationtime_ms`, `utc_offset_seconds`, `timezone`, `timezone_abbreviation`, `elevation`, and a `<block>_units` plus `<block>` pair for each requested block (`current`, `minutely_15`, `hourly`); with `timezone=Asia/Singapore` the offset is 28800 seconds. | Same live call | Confirmed |
| Requested coordinates snap to the model grid: 1.3521, 103.8198 became 1.3708259, 103.80237 (Singapore test point) and 1.4927, 103.7414 became 1.5114235, 103.752975 (Johor Bahru test point). | Same live call | Confirmed |
| Free non-commercial limits are 10,000 calls a day, 5,000 an hour, 600 a minute and 300,000 a month. | https://open-meteo.com/en/terms and https://open-meteo.com/en/pricing | Confirmed |
| The terms treat public research and education as non-commercial and treat sites or apps with subscriptions or advertisements as commercial. | https://open-meteo.com/en/terms | Confirmed |
| A request with more than 10 variables or more than 2 weeks of data per location counts as more than one call (for example 15 variables = 1.5 calls). | https://open-meteo.com/en/pricing | Confirmed |
| Paid-plan prices. | https://open-meteo.com/en/pricing contains no currency amounts in its HTML. | Unverifiable |
| Open-Meteo data is licensed CC BY 4.0, and a link such as "Weather data by Open-Meteo.com" must appear next to any place the data is displayed. | https://open-meteo.com/en/licence | Confirmed |
| The Historical Weather endpoint is `GET https://archive-api.open-meteo.com/v1/archive`, requires `latitude`, `longitude`, `start_date` and `end_date`, and offers hourly and daily variables only. | https://open-meteo.com/en/docs/historical-weather-api | Confirmed |
| Archive sources are ERA5 (from 1940, 5-day delay), ERA5-Land (from 1950) and ECMWF IFS 9 km (from 2017, updated every 6 hours, no delay). | https://open-meteo.com/en/docs/historical-weather-api | Confirmed |
| The default archive blend is not observation-only: a call for 2026-11-01 to 2026-11-11 returned non-null values for hours of that day that had not yet happened. | https://archive-api.open-meteo.com/v1/archive?latitude=1.3521,1.4927&longitude=103.8198,103.7414&start_date=2026-11-01&end_date=2026-11-11&hourly=temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m&timezone=Asia%2FSingapore | Confirmed |
| Adding `models=era5` to the same call is accepted and returned nulls after 2026-11-06T07:00, which matches the documented delay of about 5 days. | Same archive call with `&models=era5` | Confirmed† |
| The Historical Forecast endpoint is `https://historical-forecast-api.open-meteo.com/v1/forecast`, takes the same parameters as the forecast endpoint, and has coverage from about 2022 (a live call for 2022-01-01 at the Singapore point returned 200). | https://open-meteo.com/en/docs/historical-forecast-api | Confirmed |

---

## 3. Public holidays

### 3.1 Nager.Date

| Fact | Source URL | Status |
|---|---|---|
| The v3 endpoint `GET https://date.nager.at/api/v3/PublicHolidays/{year}/{countryCode}` is live for `SG` and returns the fields `date`, `localName`, `name`, `countryCode`, `fixed`, `global`, `counties`, `launchYear`, `types`, with the header `Cache-Control: public,max-age=604800`. | https://date.nager.at/api/v3/PublicHolidays/2026/SG | Confirmed |
| v3 returns HTTP 204 with an empty body for `MY` in 2026 and 2027. | https://date.nager.at/api/v3/PublicHolidays/2026/MY | Confirmed |
| `AvailableCountries` returns 204 countries; `SG` is present and `MY` is absent. | https://date.nager.at/api/v3/AvailableCountries | Confirmed |
| The v4 endpoint is `GET https://nagerholidays.com/api/v4/Holidays/{CountryCode}/{Year}` (country before year, the reverse of v3), returns the fields `date`, `name`, `countryCode`, `nationalHoliday`, `subdivisionCodes`, `holidayTypes`, and also returns HTTP 204 for `MY`. | https://nagerholidays.com/api/v4/Holidays/MY/2026 | Confirmed |
| v3 `SG` 2026 has 11 records, all `global: true`, on 2026-01-01, 02-17, 02-18, 03-21, 04-03, 05-01, 05-27, 06-01, 08-10, 11-09 and 12-25. | https://date.nager.at/api/v3/PublicHolidays/2026/SG | Confirmed |
| v3 `SG` 2027 has 11 records on 2027-01-01, 02-06, 02-08, 03-10, 03-26, 05-01, 05-17, 05-20, 08-09, 10-28 and 12-25. | https://date.nager.at/api/v3/PublicHolidays/2027/SG | Confirmed |
| Singapore's Ministry of Manpower lists Vesak Day on Sun 31 May 2026, National Day on Sun 9 Aug 2026 and Deepavali on Sun 8 Nov 2026, each with the following Monday as a public holiday, and Chinese New Year on Sat 6 and Sun 7 Feb 2027 with Mon 8 Feb as a public holiday. | https://www.mom.gov.sg/employment-practices/public-holidays | Confirmed |
| For holidays that fall on a Sunday, v3 lists only the observed Monday (1 Jun, 10 Aug, 9 Nov 2026; 8 Feb 2027) and v4 lists only the actual Sunday (31 May, 9 Aug, 8 Nov 2026; 7 Feb 2027), so neither version alone gives both days. | https://www.mom.gov.sg/employment-practices/public-holidays, https://date.nager.at/api/v3/PublicHolidays/2026/SG and https://nagerholidays.com/api/v4/Holidays/SG/2026 | Corrected |
| v3 marks sub-national holidays with `global: false` and a `counties` array of ISO 3166-2 codes (example: Australia 2026 Labour Day, `["AU-WA"]`); v3 `counties` corresponds to v4 `subdivisionCodes`. | https://date.nager.at/api/v3/PublicHolidays/2026/AU | Confirmed |
| The documentation URL `https://date.nager.at/Api` redirects to `https://nagerholidays.com/Api`, which documents only v4 and states "No Rate Limits" and CORS enabled. | https://nagerholidays.com/Api | Confirmed |
| The Nager.Date repository is MIT-licensed, and the public REST API needs no licence key (the NuGet package and Docker image do). | https://github.com/nager/Nager.Date | Confirmed |
| The repository README lists the v3 web API as end of life on 2027-01-31; v4 was released on 2026-06-30. | https://github.com/nager/Nager.Date | Confirmed† |

### 3.2 Malaysian public holidays (`holidays` library)

| Fact | Source URL | Status |
|---|---|---|
| The `holidays` package on PyPI is at 0.108 (uploaded 2 Nov 2026), MIT-licensed, requires Python 3.11 or later, and supports `MY` and `SG`. | https://pypi.org/pypi/holidays/json | Confirmed |
| Its Malaysia module uses subdivision code `01` for Johor (aliases `JHR` and `Johor`), supports the languages `ms_MY` (default), `en_US` and `th`, and has only the public-holiday category. | https://raw.githubusercontent.com/vacanza/holidays/dev/holidays/countries/malaysia.py | Confirmed |
| That `MY-01` is the ISO 3166-2 code for Johor is supported only by a secondary source (Wikipedia); iso.org was not opened. | https://raw.githubusercontent.com/vacanza/holidays/dev/holidays/countries/malaysia.py | Confirmed |
| Read from the source code, not executed: Johor's weekend is Friday-Saturday for 2014 to 2024 and Saturday-Sunday from 2025, with in-lieu rules switching accordingly. | https://raw.githubusercontent.com/vacanza/holidays/dev/holidays/countries/malaysia.py | Confirmed† |
| Read from the source code, not executed: Johor (`subdiv="01"`) adds Thaipusam, the Sultan's birthday (23 Mar), Hari Hol (21 Jul 2026, 11 Jul 2027) and Awal Ramadan; Islamic, Chinese, Deepavali and Vesak dates are marked confirmed through 2027; the ad-hoc 20 Mar 2026 Aidilfitri holiday is included. | https://raw.githubusercontent.com/vacanza/holidays/dev/holidays/countries/malaysia.py | Confirmed† |
| Read from the source code, not executed: Deepavali is added only when a subdivision is passed, so `holidays.MY()` without `subdiv` omits it. | https://raw.githubusercontent.com/vacanza/holidays/dev/holidays/countries/malaysia.py | Confirmed† |
| The official Malaysian federal holiday lists for 2026 and 2027. | The library cites `kabinet.gov.my/storage/2025/08/HKA-2026.pdf` and `kabinet.gov.my/storage/2026/08/HKA_2027.pdf`; the site failed TLS verification and the PDFs were not read. | Unverifiable |

---

## 4. School holidays

School holidays are date ranges from the education ministries. They are typed
by hand from the sources below into `ml/data/reference/school_holidays.csv`,
which a loader copies into `school_holiday_periods` in Phase 4. They are never
mixed with public holidays.

### 4.1 Singapore (MOE; primary and secondary schools)

| Period | 2026 | 2027 |
|---|---|---|
| Term 1 | Fri 2 Jan to Fri 13 Mar | Mon 4 Jan to Fri 12 Mar |
| March vacation | Sat 14 Mar to Sun 22 Mar | Sat 13 Mar to Sun 21 Mar |
| Term 2 | Mon 23 Mar to Fri 29 May | Mon 22 Mar to Fri 28 May |
| Mid-year vacation | Sat 30 May to Sun 28 Jun | Sat 29 May to Sun 27 Jun |
| Term 3 | Mon 29 Jun to Fri 4 Sep | Mon 28 Jun to Fri 3 Sep |
| September vacation | Sat 5 Sep to Sun 13 Sep | Sat 4 Sep to Sun 12 Sep |
| Term 4 | Mon 14 Sep to Fri 20 Nov | Mon 13 Sep to Fri 19 Nov |
| Year-end vacation | Sat 21 Nov to Thu 31 Dec | Sat 20 Nov to Fri 31 Dec |
| Single school holidays | Mon 6 Jul (Youth Day), Fri 4 Sep (Teachers' Day), Fri 2 Oct (Children's Day, primary only) | Mon 5 Jul (Youth Day), Tue 10 Aug (day after National Day), Fri 3 Sep (Teachers' Day), Fri 8 Oct (Children's Day, primary only) |
| Off-in-lieu school closures | Mon 23 Mar (Hari Raya Puasa) | Tue 9 Feb, Mon 3 May, Mon 27 Dec |

| Fact | Source URL | Status |
|---|---|---|
| The 2026 column above matches the MOE press release for 2026. | https://www.moe.gov.sg/news/press-releases/20250730-school-terms-and-holidays-for-2026 | Confirmed |
| The 2027 column above matches the MOE press release for 2027, published 14 Jul 2026. | https://www.moe.gov.sg/news/press-releases/20260714-school-terms-and-holidays-for-2027 | Confirmed |
| MOE's calendar page shows the 2026 dates in a static fetch; its 2027 tab is not in the fetched HTML, so the press release is the 2027 source. | https://www.moe.gov.sg/calendar | Confirmed |

Junior college and Millennia Institute term dates were only partly legible and
are not recorded here.

### 4.2 Malaysia (KPM; Kumpulan B, which includes Johor)

| Period | 2026 | 2027 |
|---|---|---|
| School session | 12 Jan to 4 Dec | 4 Jan to 3 Dec |
| Cuti Penggal 1 | 21 Mar to 29 Mar | 6 Mar to 14 Mar |
| Cuti Pertengahan Tahun | 23 May to 7 Jun | 22 May to 6 Jun |
| Cuti Penggal 2 | 29 Aug to 6 Sep | 28 Aug to 5 Sep |
| Cuti Akhir Persekolahan | 5 Dec to 31 Dec | 4 Dec to 31 Dec |
| Extra KPM festive days | 16, 19, 20 Feb; 19, 20 Mar; 10 Nov (except Sarawak) | 5, 9, 10, 11, 12 Feb; 18, 19 May; 21 May; 27 and 29 Oct (except Sarawak) |

| Fact | Source URL | Status |
|---|---|---|
| KPM's academic calendar index lists downloads for Sesi 2027, 2026, 2025/2026 (Pindaan), 2024/2025 and 2023/2024. | https://www.moe.gov.my/kalendar-akademik-semasa | Confirmed |
| The 2026 column above matches the official 2026 calendar, which lists Johor in Kumpulan B; Kumpulan A is Kedah, Kelantan and Terengganu (starting 11 Jan 2026). | https://www.moe.gov.my/storage/files/shares/Takwim/Takwim%20Persekolahan/Kalendar%20Akademik%202026.pdf | Confirmed |
| The 2027 column above matches the official 2027 calendar (a scanned PDF), which lists Johor in Kumpulan B. | https://www.moe.gov.my/storage/files/shares/Takwim/Takwim%20Persekolahan/Kalendar%20Akademik%20Tahun%202027.pdf | Confirmed |
| In the Sesi 2025/2026 (Pindaan) calendar Johor is in Kumpulan B, and the Kumpulan B year-end break ran from 20 Dec 2025 to 11 Jan 2026. | https://www.moe.gov.my/storage/files/shares/Takwim/Takwim%20Persekolahan/Kalendar%20Akademik%202025_2026%20%28Pindaan%29.pdf | Confirmed |
| In the Sesi 2024/2025 calendar Johor is in Kumpulan A; that session ran to 16 Jan 2025 (A) and 17 Jan 2025 (B), so January 2025 is a transition month. | Sesi 2024/2025 PDF linked from https://www.moe.gov.my/kalendar-akademik-semasa | Confirmed† |
| The 2027 calendar was issued as Surat Siaran KPM Bil. 1 Tahun 2026 dated 2 Oct 2026, and the 2028 session starts on 3 Jan 2028; the circular number, its date and the 2028 start rest on a third-party mirror of the cover letter only. | https://www.pendidik2u.my/wp-content/uploads/2026/10/surat-siaran-kpm-kalendar-akademik-2027.pdf | Confirmed |
| RTM reported on 11 Oct 2024 that Johor schools would follow the Kumpulan B (Monday to Friday) schedule from January 2025 after the state weekend moved to Saturday-Sunday on 1 Jan 2025. | https://berita.rtm.gov.my/?p=120464 | Confirmed |

---

## 5. Computer vision and ML stack

### 5.1 Detector

| Fact | Source URL | Status |
|---|---|---|
| `ultralytics` 8.4.210 was uploaded to PyPI on 2026-11-10, is licensed AGPL-3.0, declares Python >=3.8, and requires `torch>=1.8.0` and `torchvision>=0.9.0` unconditionally. | https://pypi.org/pypi/ultralytics/json | Confirmed |
| Ultralytics supports YOLOv10 weights `yolov10n.pt`, `s`, `m`, `b`, `l` and `x` for detection training, validation, prediction and export; the export table lists ONNX and OpenVINO, but the page also says not all export formats are currently supported for YOLOv10. | https://docs.ultralytics.com/models/yolov10/ | Confirmed |
| Published YOLOv10 COCO results at 640 pixels (AP50-95 / TensorRT FP16 latency on a T4 GPU) are n 38.5 / 1.84 ms, s 46.3 / 2.49 ms and m 51.1 / 4.74 ms; no CPU latency is published. | https://docs.ultralytics.com/models/yolov10/ | Confirmed |
| The original THU-MIG/yolov10 repository is AGPL-3.0, not archived, and was last pushed on 2025-03-14; its README says a smaller confidence threshold can be set to detect smaller or more distant objects. | https://api.github.com/repos/THU-MIG/yolov10 | Confirmed |
| The paper is "YOLOv10: Real-Time End-to-End Object Detection" (Wang et al., NeurIPS 2024, Advances in Neural Information Processing Systems 37, pp. 107984-108011), which uses consistent dual assignments for NMS-free training. | https://arxiv.org/abs/2405.14458 | Confirmed |
| COCO class indices in Ultralytics are 2 car, 3 motorcycle, 5 bus and 7 truck (0 person, 1 bicycle). | https://raw.githubusercontent.com/ultralytics/ultralytics/main/ultralytics/cfg/datasets/coco.yaml | Confirmed |
| Ultralytics states that AGPL-3.0 suits academic research and university coursework, that it requires open-sourcing the entire project, that trained models fall under AGPL-3.0 by default, and that an Enterprise Licence is needed otherwise. | https://www.ultralytics.com/license | Confirmed |
| Prediction defaults are `imgsz=640` (a tuple is height, width), `conf=0.25`, `iou=0.5`, `max_det=300`, `rect=True`; `classes` takes a list of class IDs; `tile` (default `False`) runs fixed tiled inference and returns boxes in original-image coordinates. | https://docs.ultralytics.com/modes/predict/ | Confirmed |
| Validation defaults are `conf=0.001`, `iou=0.7`, `split='val'`; results expose `metrics.box.map`, `.map50`, `.map75` and `.maps`; `classes` restricts evaluation to the given IDs. | https://docs.ultralytics.com/modes/val/ | Confirmed |
| The Ultralytics SAHI guide is marked deprecated in favour of the `tile` argument. | https://docs.ultralytics.com/guides/sahi-tiled-inference/ | Confirmed |
| Export uses `format="onnx"` or `format="openvino"`, both accepting `imgsz`, `dynamic`, `nms` and `batch`; `quantize=8` gives INT8 and replaces the deprecated `half`/`int8` flags. | https://docs.ultralytics.com/modes/export/ and https://docs.ultralytics.com/integrations/openvino/ | Confirmed |
| Proxy CPU figures from other models: YOLO11 n/s/m take 56.1 / 90.0 / 183.2 ms on CPU with ONNX at 640 (hardware not stated), and YOLO26n takes 27 to 33 ms in PyTorch on recent Core Ultra laptops against 3 to 9 ms with OpenVINO. | https://docs.ultralytics.com/models/yolo11/ and https://docs.ultralytics.com/integrations/openvino/ | Confirmed |
| YOLOv10 CPU latency (the research pass guessed n about 30 to 60 ms and s about 60 to 100 ms at 640, about four times that at 1280). | No primary source publishes YOLOv10 CPU latency; the figures are an extrapolation and must be replaced by a benchmark on the development PC. | Unverifiable |
| `opencv-python` latest is 5.0.0.93, a new major version, and the Ultralytics requirement excludes only 4.13.0.90 with no upper limit, so it will be installed; compatibility was not tested. | https://pypi.org/pypi/opencv-python/json | Confirmed |

### 5.2 Frameworks and Python version

| Fact | Source URL | Status |
|---|---|---|
| `torch` 2.15.0 (uploaded 2026-10-28) is the latest on PyPI, requires Python >=3.11, and has Windows wheels for Python 3.11 to 3.15. | https://pypi.org/pypi/torch/json | Confirmed |
| `torch` 2.14.1 requires Python >=3.10 and has Windows wheels for Python 3.10 to 3.14. | https://pypi.org/pypi/torch/2.14.1/json | Confirmed |
| PyTorch's previous-versions page lists 2.14.1 with `torchvision` 0.29.1 as its newest entry (2.15.0 is not listed yet) and gives the CPU install command `pip install torch==2.14.1 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cpu`. | https://pytorch.org/get-started/previous-versions/ | Confirmed |
| `torchvision` 0.29.2 (uploaded 2026-10-28) requires `torch>=2.14.0`; the CPU index already carries `torch-2.15.0+cpu` and `torchvision-0.29.2+cpu`. | https://pypi.org/pypi/torchvision/json and https://download.pytorch.org/whl/cpu/torch/ | Confirmed |
| The PyPI Windows wheels for torch are CPU-only: this is inferred from their size (118 to 121 MB against 514 MB for Linux) and from CUDA dependencies carrying a Linux-only marker, not from an install. | https://pypi.org/pypi/torch/json | Confirmed† |
| PyTorch 2.15 CUDA builds are cu132 and cu134 only and need NVIDIA driver 580 or newer and a Turing-class or newer GPU. | https://github.com/pytorch/pytorch/releases/latest | Confirmed |
| `tensorflow` 2.21.0 (uploaded 2026-03-06) requires Python >=3.10 and has Windows wheels for Python 3.10 to 3.13 only. | https://pypi.org/pypi/tensorflow/json | Confirmed |
| TensorFlow 2.10 was the last release with GPU support on native Windows; from 2.11 the options are WSL2 or CPU-only. | https://www.tensorflow.org/install/pip | Confirmed |
| `scikit-learn` 1.9.1 (uploaded 2026-09-10) requires Python >=3.11 and has Windows wheels for Python 3.11 to 3.15. | https://pypi.org/pypi/scikit-learn/json | Confirmed |
| `onnxruntime` 1.31.1 (uploaded 2026-10-26) requires Python >=3.11 and has Windows wheels for Python 3.11 to 3.14. | https://pypi.org/pypi/onnxruntime/json | Confirmed |
| `openvino` 2026.4.1 (uploaded 2026-10-01) requires Python >=3.10 and has Windows wheels for Python 3.10 to 3.14. | https://pypi.org/pypi/openvino/json | Confirmed |
| Python 3.15 and 3.14 are in bugfix status; 3.13, 3.12 and 3.11 are security-only, which means no new binary installers; 3.10 reached end of life on 2026-10-01. | https://devguide.python.org/versions/ | Confirmed |
| `TimeSeriesSplit(n_splits=5, *, max_train_size=None, test_size=None, gap=0)` exists in scikit-learn 1.9.1, and `gap` excludes samples between each training set and its test set. | https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html | Confirmed |

What these rows mean for the Python version: the highest minimum in the stack
is `numpy` 2.5.4 (Python >=3.12, section 6.1), and every package checked has a
Windows wheel for Python 3.13. TensorFlow, the alternative LSTM framework, stops
at 3.13. So Python 3.13 satisfies everything, which is consistent with the 3.13
pin in `docs/architecture.md`. The research did not check whether the whole
stack also installs on 3.14 or 3.15. Python 3.13 is already security-only, so
its last Windows installer (3.13.17, section 6.2) will not be replaced.

### 5.3 Labelling tools and datasets

| Fact | Source URL | Status |
|---|---|---|
| CVAT exports "Ultralytics YOLO" detection datasets as a zip with `data.yaml`, `train.txt`, `images/<subset>/` and `labels/<subset>/`, one line per box as `label_id cx cy rw rh`, normalised. | https://docs.cvat.ai/docs/dataset_management/formats/format-yolo-ultralytics/ | Confirmed |
| Label Studio exports YOLO (YOLOv3/v4 style), COCO and Pascal VOC for rectangle labels, and sorts labels alphabetically by default. | https://labelstud.io/guide/export | Confirmed |
| UA-DETRAC has 100 sequences and over 140,000 frames with vehicle boxes, occlusion, weather, vehicle category and truncation labels (Wen et al.); its download location and licence were not checked. | https://arxiv.org/abs/1511.04136 | Confirmed |

### 5.4 Related work

These are citations for the report. Only abstracts or summary pages were read
unless stated.

| Fact | Source URL | Status |
|---|---|---|
| Nubert et al. (2018) use the public LTA camera dataset to classify traffic density into 5 classes with a CNN, on a small self-labelled set from 3 cameras, instead of detecting vehicles. | https://arxiv.org/abs/1809.01564 | Confirmed |
| Ho et al. (2022) count vehicles from open Singapore traffic images and validate only indirectly, by a 0.93 correlation with roadside particulates over two weeks. | https://arxiv.org/abs/2211.13455 | Confirmed |
| Zhang et al. (2017) regress density maps and counts from web-camera data (60 million frames, 212 cameras) because of low resolution, low frame rate, occlusion and perspective; the CVPR 2017 venue must be cited from the CVF proceedings, which were not opened. | https://arxiv.org/abs/1703.05868 | Confirmed |
| FHWA-HOP-11-025 (Sept 2011) separates "current" from "actual" border wait time, used licence-plate matching as ground truth, and found that no technology consistently met the 85 percent accuracy target (the best reached about 70 percent). | https://ops.fhwa.dot.gov/publications/fhwahop11025/bwt_techbrf.htm | Confirmed |
| Lin et al. (2019), "Developing Predictive Border Crossing Delay Models", applies MLP, CNN, LSTM and GRU models to Bluetooth delay data at three Niagara Frontier crossings and includes an Android app. | https://rosap.ntl.bts.gov/view/dot/50534 | Confirmed |
| Lin, Handley and Sadek (2017) build prediction intervals for hourly border traffic volume and judge them by coverage and sharpness. | https://arxiv.org/abs/1711.04848 | Confirmed |
| Ben Taieb et al. (2011) find that "Multiple-Output strategies are the best performing approaches" for multi-step forecasting on the NN5 data. | https://arxiv.org/abs/1108.3259 | Confirmed |
| Wen et al. (2017), MQ-RNN, is the precedent for direct multi-horizon forecasting with quantile regression. | https://arxiv.org/abs/1711.11053 | Confirmed |
| Romano, Patterson and Candes (2019) define Conformalized Quantile Regression. | https://arxiv.org/abs/1905.03222 | Confirmed |
| Stankeviciute, Alaa and van der Schaar (NeurIPS 2021) extend conformal prediction to multi-horizon forecasters; the guarantee assumes exchangeable independent series, which a single time series does not satisfy. | https://proceedings.neurips.cc/paper/2021/hash/312f1ba2a72318edaaa995a67835fad5-Abstract.html | Confirmed |
| Gibbs and Candes (2021) define Adaptive Conformal Inference for data whose distribution shifts. | https://arxiv.org/abs/2106.00170 | Confirmed |
| Xu and Xie (ICML 2021, PMLR 139:11559-11569) define EnbPI, conformal intervals for time series without exchangeability or data splitting. | https://arxiv.org/abs/2010.09107 and https://proceedings.mlr.press/v139/xu21h.html | Confirmed |
| Angelopoulos and Bates, "A Gentle Introduction to Conformal Prediction", is a tutorial with code that covers distribution shift and time series. | https://arxiv.org/abs/2107.07511 | Confirmed |

Not found: any peer-reviewed accuracy figure for a COCO-pretrained YOLO model on
LTA camera images, and any peer-reviewed paper on waiting-time estimation at the
Causeway or Second Link. Both gaps are stated as such in the report; neither is
filled with a guess.

Little's Law has no verified citation yet. The original paper
(DOI 10.1287/opre.9.3.383) returned 403. Cite it from a queueing textbook that
can be opened.

---

## 6. Backend, database and tooling versions

All versions are the latest stable on PyPI on 11 November 2026 unless a row says
otherwise. They were read from package metadata. No `pip install` has been run,
so the first install in Phase 1 is the real compatibility test.

### 6.1 Python packages

| Fact | Source URL | Status |
|---|---|---|
| `fastapi` 0.162.4 (uploaded 2026-11-10) requires Python >=3.10. | https://pypi.org/pypi/fastapi/json | Confirmed |
| `uvicorn` 0.54.0 (uploaded 2026-09-25) requires Python >=3.10. | https://pypi.org/pypi/uvicorn/json | Confirmed |
| `SQLAlchemy` 2.1.8 (uploaded 2026-11-04) requires Python >=3.11 and lists `greenlet` only under its `asyncio` extra. | https://pypi.org/pypi/SQLAlchemy/json | Confirmed |
| `alembic` 1.20.1 requires Python >=3.10 and SQLAlchemy >=2.0. | https://pypi.org/pypi/alembic/json | Confirmed |
| `psycopg` 3.3.8 requires Python >=3.10, and its `binary` extra pins `psycopg-binary==3.3.8`, which has Windows wheels for Python 3.10 to 3.15. | https://pypi.org/pypi/psycopg/json and https://pypi.org/pypi/psycopg-binary/json | Confirmed |
| `pydantic` 2.14.3 was uploaded on 2026-11-05 (not 2026-11-04) and requires Python >=3.10. | https://pypi.org/pypi/pydantic/json | Corrected |
| `pydantic-settings` 2.16.2 requires Python >=3.11. | https://pypi.org/pypi/pydantic-settings/json | Confirmed |
| `PyJWT` 2.15.1 requires Python >=3.9 and pulls `cryptography` only through its `crypto` extra, which HS256 does not need. | https://pypi.org/pypi/PyJWT/json | Confirmed |
| `pwdlib` 0.3.1 (uploaded 2026-08-12) requires Python >=3.10 and has an `argon2` extra (`argon2-cffi>=23.1.0`); `argon2-cffi` latest is 25.1.0. | https://pypi.org/pypi/pwdlib/json and https://pypi.org/pypi/argon2-cffi/json | Confirmed |
| `passlib` latest is 1.7.4, uploaded 2020-10-08, with no release since. | https://pypi.org/pypi/passlib/json | Confirmed |
| `bcrypt` 5.0.0 (2025-09-25) raises `ValueError` for passwords longer than 72 bytes instead of silently truncating them. | https://pypi.org/pypi/bcrypt/json | Confirmed |
| `httpx` 0.28.1 is the latest stable release (1.0 exists only as development pre-releases). | https://pypi.org/pypi/httpx/json | Confirmed |
| `httpx2` 2.16.0 is a separate package maintained by Pydantic Services Inc. as a continuation of httpx, imported as `httpx2`; FastAPI's `standard` extra now lists it. | https://pypi.org/pypi/httpx2/json | Confirmed |
| `tenacity` 9.2.1 requires Python >=3.10. | https://pypi.org/pypi/tenacity/json | Confirmed |
| `APScheduler` stable is 3.11.3 (uploaded 2026-06-28); version 4 exists only as alphas 4.0.0a1 to a6, and its README warns against production use. | https://pypi.org/pypi/APScheduler/json and https://raw.githubusercontent.com/agronholm/apscheduler/master/README.rst | Confirmed |
| `pytest` 9.2.0 requires Python >=3.10; `respx` 0.23.1 depends on `httpx>=0.25.0` only; `ruff` is at 0.17.4. | https://pypi.org/pypi/pytest/json, https://pypi.org/pypi/respx/json, https://pypi.org/pypi/ruff/json | Confirmed |
| `pillow` 13.0.0 (2026-10-16) requires Python >=3.11; `numpy` 2.5.4 (2026-10-10) requires Python >=3.12; `pandas` 3.1.1 (2026-11-04) requires Python >=3.11. | https://pypi.org/pypi/pillow/json, https://pypi.org/pypi/numpy/json, https://pypi.org/pypi/pandas/json | Confirmed |
| `joblib` 1.6.0 requires Python >=3.10. | https://pypi.org/pypi/joblib/json | Confirmed |
| `firebase-admin` 7.7.0 (uploaded 2026-09-23) requires Python >=3.9; it is needed only if push notifications are added later. | https://pypi.org/pypi/firebase-admin/json | Confirmed |

### 6.2 Python, PostgreSQL and Docker

| Fact | Source URL | Status |
|---|---|---|
| The latest Python 3.13 release with a Windows 64-bit installer is 3.13.17 (2026-10-21); 3.13.18 is source-only. | https://www.python.org/ftp/python/ and https://www.python.org/downloads/windows/ | Confirmed |
| The Docker image tags `python:3.13-slim` and `python:3.13.18-slim-trixie` point to the same image. | https://hub.docker.com/v2/repositories/library/python/tags/3.13-slim | Confirmed |
| PostgreSQL 18 is the newest major version (18.6, supported until 2030-11-14); PostgreSQL 19 was at RC 1 on 2026-10-15. | https://www.postgresql.org/support/versioning/ | Confirmed |
| A PostgreSQL minor release was scheduled for 2026-11-12, so a pin to `18.6` goes stale immediately; the `postgres:18` tag follows minor releases. | https://www.postgresql.org/support/versioning/ | Confirmed† |
| From version 18 the official `postgres` image uses a version-specific data directory (`/var/lib/postgresql/18/docker`) and declares its volume at `/var/lib/postgresql`. | https://raw.githubusercontent.com/docker-library/docs/master/postgres/README.md | Confirmed |
| The Windows installer listed by postgresql.org is the EDB interactive installer, which includes the server, pgAdmin and StackBuilder; EDB offers 18.6 for Windows x86-64. | https://www.postgresql.org/download/windows/ and https://www.enterprisedb.com/downloads/postgres-postgresql-downloads | Confirmed |
| pgAdmin 4 is at v9.19 (2026-10-29) and supports Windows 10 or later. | https://www.pgadmin.org/download/pgadmin-4-windows/ | Confirmed |
| `pg_dump -Fc` writes a compressed custom-format archive that is restored with `pg_restore`. | https://www.postgresql.org/docs/current/app-pgdump.html | Confirmed |
| TimescaleDB is a PostgreSQL extension, Apache 2.0 outside its `tsl/` directory, and supports PostgreSQL 15 to 18; the design does not use it. | https://raw.githubusercontent.com/timescale/timescaledb/main/README.md | Confirmed |
| Docker Desktop's WSL 2 backend needs WSL 2.1.5 or later, a 64-bit CPU with SLAT, 8 GB RAM and virtualisation enabled in firmware; its edition list names Windows 11 "Enterprise, Pro, or Education" 23H2 or higher, with a separate note that Home editions can run Linux containers only. | https://docs.docker.com/desktop/setup/install/windows-install.md | Confirmed |
| WSL 2 is available on Windows 10 and 11 Home and needs the "Virtual Machine Platform" and "Windows Subsystem for Linux" features. | https://learn.microsoft.com/en-us/windows/wsl/faq | Confirmed |
| Docker Desktop is free for personal use, education, non-commercial open source and small businesses (fewer than 250 employees and under 10 million USD revenue). | https://docs.docker.com/subscription/desktop-license/ | Confirmed |
| Compose prefers the file name `compose.yaml`; `docker-compose.yml` is still read for backwards compatibility. | https://docs.docker.com/compose/intro/compose-application-model.md | Confirmed |
| The top-level `version` key in a Compose file is obsolete and produces a warning. | https://docs.docker.com/reference/compose-file/version-and-name.md | Confirmed |

### 6.3 Windows package IDs (winget)

Read with `winget show --id <ID> -e --source winget` on 11 November 2026 and
cross-checked against the `microsoft/winget-pkgs` repository.

| Tool | winget ID | Version |
|---|---|---|
| Python 3.13 | `Python.Python.3.13` | 3.13.17 |
| Git | `Git.Git` | 2.56.0.4 |
| VS Code | `Microsoft.VisualStudioCode` | 1.145.2 |
| PostgreSQL 18 | `PostgreSQL.PostgreSQL.18` | 18.6-5 |
| pgAdmin 4 | `PostgreSQL.pgAdmin` | 9.19 |
| Docker Desktop | `Docker.DockerDesktop` | 4.99.0 |
| Bruno | `Bruno.Bruno` | 4.3.0 |
| Postman | `Postman.Postman` | 12.36.1 |
| Android Studio | `Google.AndroidStudio` | 2026.2.2.8 |

| Fact | Source URL | Status |
|---|---|---|
| The IDs and versions above are what the winget source returned. | https://github.com/microsoft/winget-pkgs | Confirmed |
| The winget Android Studio package (2026.2.2.8) is one build behind the website's Rabbit 2 Patch 1 (2026.2.2.9). | https://github.com/microsoft/winget-pkgs and https://developer.android.com/studio | Confirmed |
| There is no Flutter SDK package under the Google publisher in winget. | https://github.com/microsoft/winget-pkgs | Confirmed |
| The third-party site winget.run is out of date (it shows Docker Desktop 4.17.0) and must not be used to look up versions. | https://winget.run/pkg/Docker/DockerDesktop | Confirmed |

### 6.4 Scheduler and authentication design facts

| Fact | Source URL | Status |
|---|---|---|
| The APScheduler 3.x FAQ says sharing a job store between processes misbehaves and advises running the scheduler in a dedicated process. | https://apscheduler.readthedocs.io/en/3.x/faq.html | Confirmed |
| The APScheduler 3.x user guide documents explicit job IDs with `replace_existing=True`, `max_instances` (default one) and coalescing. | https://apscheduler.readthedocs.io/en/3.x/userguide.html | Confirmed |
| With `--workers N`, each Uvicorn worker is a separate process that runs application start-up once. | https://fastapi.tiangolo.com/deployment/server-workers/ | Confirmed |
| FastAPI's `lifespan` context manager replaces `on_event`; the old handlers are not called when `lifespan` is given. | https://fastapi.tiangolo.com/advanced/events/ | Confirmed |
| Uvicorn's `--workers` option is not valid together with `--reload`. | Uvicorn `docs/settings.md` in the Kludex/uvicorn repository; see https://uvicorn.dev/settings/ | Confirmed† |
| Uvicorn binds to `127.0.0.1` port `8000` by default; `--host 0.0.0.0` makes it reachable from the local network. | https://uvicorn.dev/settings/ | Confirmed |
| The official FastAPI JWT tutorial uses PyJWT and `pwdlib[argon2]`, HS256, 30-minute access tokens and a dummy-hash check against timing attacks; it does not use python-jose and does not cover refresh tokens. | https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/ | Confirmed |
| The pwdlib README says that passlib's maintenance status is in question and that passlib stops working from Python 3.13. | https://raw.githubusercontent.com/frankie567/pwdlib/main/README.md | Confirmed |
| PyJWT warns (`InsecureKeyLengthWarning`) when an HS256 key is shorter than 32 bytes, and `decode` supports a `require` option and `leeway`. | https://pyjwt.readthedocs.io/en/stable/usage.html | Confirmed |
| RFC 9700 section 2.2.2 says refresh tokens for public clients must be sender-constrained or rotated. | https://datatracker.ietf.org/doc/html/rfc9700 | Confirmed |

---

## 7. Flutter and Android

### 7.1 Toolchain

| Fact | Source URL | Status |
|---|---|---|
| Flutter stable for Windows is 3.47.9 with Dart 3.13.7, released 2026-10-29; the archive is `flutter_windows_3.47.9-stable.zip`. | https://storage.googleapis.com/flutter_infra_release/releases/releases_windows.json | Confirmed |
| Flutter 3.50 is already in beta (3.50.0-0.4.pre, 2026-11-04, Dart 3.14), so a new stable release could arrive during the project. | https://storage.googleapis.com/flutter_infra_release/releases/releases_windows.json | Confirmed† |
| The official quick install is driven from VS Code (Flutter: New Project, Download SDK, Add SDK to PATH); the manual route extracts the zip to a path without spaces or special characters and adds `flutter\bin` to the user `Path`. | https://docs.flutter.dev/install/quick and https://docs.flutter.dev/install/manual | Confirmed |
| Flutter's Android setup asks for the latest stable Android Studio, the API Level 36 platform, the SDK tools, `flutter doctor --android-licenses`, and `flutter devices` to check a phone. | https://docs.flutter.dev/platform-integration/android/setup | Confirmed |
| The current stable Android Studio is "Rabbit 2 \| 2026.2.2 Patch 1" (`android-studio-rabbit2-patch1-windows.exe`, 1.5 GB). | https://developer.android.com/studio | Confirmed |
| Flutter 3.47.9 template defaults are Gradle 9.3.1, Android Gradle Plugin 9.1.0, Kotlin Gradle Plugin 2.4.0, compileSdk 36, targetSdk 36, minSdk 24; minimum Java is 17 and the highest supported Android Gradle Plugin is 9.2. | https://raw.githubusercontent.com/flutter/flutter/3.47.9/packages/flutter_tools/lib/src/android/gradle_utils.dart | Confirmed |
| Flutter uses the JDK bundled with Android Studio by default; `flutter config --jdk-dir` overrides it and `flutter doctor -v` shows which is used. | https://docs.flutter.dev/release/breaking-changes/android-java-gradle-migration-guide | Confirmed |
| On Windows the recommended emulator accelerator is the Windows Hypervisor Platform; AEHD is sunset on 2026-12-31; `emulator -accel-check` reports the status. | https://developer.android.com/studio/run/emulator-acceleration | Confirmed |
| Inside the Android emulator, `10.0.2.2` is an alias for the host computer's loopback address. | https://developer.android.com/studio/run/emulator-networking-address | Confirmed |
| Wireless debugging needs Android 11 (API 30) or later and `adb pair ipaddr:port` with a pairing code. | https://developer.android.com/tools/adb | Confirmed |
| Android Studio on Windows needs 64-bit Windows 10 or later and 8 GB RAM (16 GB with the emulator). | https://developer.android.com/studio | Confirmed† |

### 7.2 Packages

| Fact | Source URL | Status |
|---|---|---|
| `flutter_riverpod` 3.5.0 (2026-11-06) needs Dart ^3.12.0; Riverpod 3 removed the `Ref` subclasses and `AsyncValue.valueOrNull` and moved legacy providers to `legacy.dart`. | https://pub.dev/api/packages/flutter_riverpod | Confirmed |
| `go_router` 18.1.4 (2026-11-09) needs Dart ^3.12.0 and Flutter >=3.44.0; URLs are case-sensitive since 15.0.0. | https://pub.dev/api/packages/go_router | Confirmed |
| `dio` 5.11.1 (2026-09-04) needs Dart >=2.18.0 <4.0.0. | https://pub.dev/api/packages/dio | Confirmed |
| `fl_chart` 1.3.1 (2026-11-09) needs Flutter >=3.27.4. | https://pub.dev/api/packages/fl_chart | Confirmed |
| `flutter_secure_storage` 11.2.0 (2026-09-16) builds with Flutter's default compileSdk 36 and minSdk 24, because 11.1.0 stopped pinning compileSdk 37; version 11.0.0 removed `encryptedSharedPreferences`. | https://pub.dev/packages/flutter_secure_storage/changelog | Corrected |
| `shared_preferences` 2.5.6 (2026-10-05) needs Dart ^3.11.0 and Flutter >=3.41.0. | https://pub.dev/api/packages/shared_preferences | Confirmed |
| `cached_network_image` 4.0.6 (2026-10-29) needs Flutter >=3.44.0 and `material_ui` ^1.3.0. | https://pub.dev/api/packages/cached_network_image | Confirmed |
| `flutter_map` 8.3.2 (2026-08-27) needs Flutter >=3.27.0 and `latlong2` >=0.9.1 <0.11.0; `latlong2` latest is 0.10.1. | https://pub.dev/api/packages/flutter_map and https://pub.dev/api/packages/latlong2 | Confirmed |
| `flutter_local_notifications` 23.0.0 (2026-11-06) requires compileSdk 37 and Android Gradle Plugin 9.1.1; the latest 22.x is 22.3.3 (2026-10-25), which keeps compileSdk 36. | https://pub.dev/api/packages/flutter_local_notifications | Confirmed |
| `flutter_local_notifications` on Android needs core-library desugaring (`desugar_jdk_libs` 2.1.4) and Java 17, and provides `requestNotificationsPermission()`. | https://pub.dev/packages/flutter_local_notifications | Confirmed |
| `intl` 0.20.3 (2026-06-25) is the version Flutter 3.47.9's `flutter_localizations` depends on. | https://pub.dev/api/packages/intl and https://raw.githubusercontent.com/flutter/flutter/3.47.9/packages/flutter_localizations/pubspec.yaml | Confirmed |
| `mocktail` latest is 1.0.5 (2026-04-10). | https://pub.dev/api/packages/mocktail | Confirmed |
| Android API 37 platforms and build-tools 37.0.0 are installable from Google's stable SDK channel, and Android Gradle Plugin 9.1.1 supports API 37; no build was run. | https://dl.google.com/android/repository/repository2-3.xml | Confirmed† |
| `material_ui` and `cupertino_ui` are opt-in packages from Flutter 3.47, and the in-framework Material libraries are formally deprecated in 3.50. | https://docs.flutter.dev/release/breaking-changes/material-ui-and-cupertino-ui | Confirmed |
| `firebase_messaging` 17.0.1 and `firebase_core` 5.1.0 (2026-10-23) need minSdk 24; they are needed only if push notifications are added later. | https://pub.dev/api/packages/firebase_messaging | Confirmed |
| Firebase's Flutter documentation deprecates `getToken()` in favour of Firebase Installation IDs, and the Admin SDK send call recommends `fid` over the deprecated `token`. | https://firebase.google.com/docs/cloud-messaging/flutter/get-started and https://firebase.google.com/docs/cloud-messaging/send/admin-sdk | Confirmed |

### 7.3 Maps

| Fact | Source URL | Status |
|---|---|---|
| The OpenStreetMap tile policy requires the exact HTTPS tile URL, visible attribution, a distinct User-Agent (library defaults are blocked), honouring cache headers, and no bulk download or offline use; there is no service guarantee and access can be blocked without notice. | https://operations.osmfoundation.org/policies/tiles/ | Confirmed |
| `flutter_map` sets the User-Agent through `userAgentPackageName`; a missing or generic value such as `com.example.app` gets blocked tiles on non-web platforms; `RichAttributionWidget` and `SimpleAttributionWidget` satisfy the attribution rule. | https://docs.fleaflet.dev/tile-servers/using-openstreetmap-direct | Confirmed |
| `google_maps_flutter` 2.19.0 needs an API key in the Android manifest and the "Maps SDK for Android" enabled. | https://pub.dev/api/packages/google_maps_flutter | Confirmed |
| The Maps SDK for Android requires a Google Cloud project with billing enabled. | https://developers.google.com/maps/documentation/android-sdk/cloud-setup | Confirmed |

The seeded checkpoint coordinates are also OpenStreetMap data, so the credit to
"OpenStreetMap contributors" is needed for them as well as for the map tiles
(section 1.6).

### 7.4 Reaching the API, permissions and release

| Fact | Source URL | Status |
|---|---|---|
| Cleartext HTTP is disabled by default for apps targeting API 28 or higher; it is allowed per domain with a network security configuration (`cleartextTrafficPermitted="true"`). | https://developer.android.com/privacy-and-security/security-config | Confirmed |
| Flutter documents a debug-only cleartext setup using `android/app/src/debug/AndroidManifest.xml` plus `res/xml/network_security_config.xml`, and does not recommend it for release builds. | https://docs.flutter.dev/release/breaking-changes/network-policy-ios-android | Confirmed |
| `--dart-define` and `--dart-define-from-file` (`.json` or `.env`) set compile-time values read with `String.fromEnvironment`; `--dart-define` wins on duplicate keys. | https://raw.githubusercontent.com/flutter/flutter/3.47.9/packages/flutter_tools/lib/src/runner/flutter_command.dart | Confirmed |
| `fromEnvironment` is only guaranteed to work when called as a `const` expression. | https://dart.dev/libraries/core/environment-declarations | Confirmed |
| `New-NetFirewallRule` supports `-DisplayName`, `-Direction Inbound`, `-Protocol TCP`, `-LocalPort`, `-Action Allow` and `-Profile`; the rule planned for Phase 9 (the setup guide configures no firewall rule in Phase 1) will be composed from these parameters, not copied from an official example. | https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallrule | Confirmed |
| `POST_NOTIFICATIONS` is a runtime permission from Android 13 (API 33), and notifications are off by default on new installs. | https://developer.android.com/develop/ui/views/notifications/notification-permission | Confirmed |
| Android WorkManager's minimum periodic interval is 15 minutes and exact timing is not guaranteed. | https://developer.android.com/develop/background-work/background-tasks/persistent/getting-started/define-work | Confirmed |
| Flutter's Android release guide gives the `keytool` command, the `key.properties` keys and the output paths for `flutter build appbundle` and `flutter build apk --split-per-abi`. | https://docs.flutter.dev/deployment/android | Confirmed |
| Google Play registration costs 25 USD once and needs identity verification. | https://support.google.com/googleplay/android-developer/answer/6112435 | Confirmed |
| Personal Play accounts created after 13 Nov 2023 need a closed test with at least 12 testers opted in for 14 continuous days before production access. | https://support.google.com/googleplay/android-developer/answer/14151465 | Confirmed |

### 7.5 iOS

| Fact | Source URL | Status |
|---|---|---|
| Flutter's iOS setup assumes a Mac with the latest Xcode. | https://docs.flutter.dev/platform-integration/ios/setup | Confirmed |
| The Apple Developer Program costs 99 USD per membership year. | https://developer.apple.com/programs/enroll/ | Confirmed |
| A free Apple account allows up to 3 devices, with app IDs and provisioning profiles that expire after 7 days; distribution requires membership. | https://developer.apple.com/support/compare-memberships/ | Confirmed |
| Codemagic's free plan gives 500 macOS M2 build minutes a month; pay-as-you-go is 0.095 USD a minute on M2. | https://codemagic.io/pricing/ | Confirmed |
| GitHub Actions macOS standard runners cost 0.062 USD a minute; standard runners are free in public repositories. | https://docs.github.com/en/billing/reference/actions-runner-pricing and https://docs.github.com/en/billing/concepts/product-billing/github-actions | Confirmed |

---

## 8. Deployment and hosting

Prices and free-tier limits change often. Every row here must be re-checked
before Phase 12 and before the final report.

### 8.1 Compute

| Fact | Source URL | Status |
|---|---|---|
| Render Free web services spin down after 15 minutes without inbound traffic, take about one minute to spin up, share 750 free instance hours per workspace per month, and have no persistent disk. | https://render.com/docs/free | Confirmed |
| Render's free web instance has 0.1 CPU and 512 MB RAM (plan ID `free`); the next plans are `0.5c-512mb` (7 USD a month) and `1c-2g` (25 USD a month); "Starter" and "Standard" are legacy names. | https://render.com/docs/compute-plans and https://render.com/pricing.md | Corrected |
| Render has no free plan for background workers, private services or cron jobs; they start at `0.5c-512mb`. | https://render.com/docs/compute-plans | Corrected |
| Render regions include Singapore. | https://render.com/docs/regions | Confirmed |
| Render terminates TLS at its load balancer, redirects HTTP to HTTPS, and expects the service to bind `0.0.0.0` on the default `PORT` 10000. | Render documentation, read by the verification pass through a summarising fetch; no single URL was recorded. | Confirmed† |
| Render keeps logs for 7 days on the Hobby plan. | https://render.com/docs/logging | Confirmed |
| Render secret files are mounted at `/etc/secrets/<filename>`, and secrets must not be committed in `render.yaml`. | https://render.com/docs/configure-environment-variables | Confirmed |
| Railway gives a 5 USD trial for 30 days, then a Free plan with 1 USD of credit a month (1 vCPU, 0.5 GB RAM, 0.5 GB volume); Hobby is 5 USD a month including 5 USD of usage. | https://railway.com/pricing and https://docs.railway.com/reference/pricing/plans | Confirmed |
| Railway cron jobs must be at least 5 minutes apart, run in UTC, and are skipped if the previous run is still running. | https://docs.railway.com/reference/cron-jobs | Confirmed |
| Railway "Serverless" services sleep after about 5 to 10 minutes without outbound packets, and the first request afterwards may be slow or fail with 502. | https://docs.railway.com/reference/app-sleeping | Confirmed |
| Fly.io has no free tier for new organisations; a shared-cpu-1x machine with 1 GB RAM costs 8.50 USD a month in Singapore. | https://docs.fly.io/about/pricing | Confirmed |
| Hetzner's cost-optimised CX23 (2 vCPU, 4 GB, 40 GB) costs 5.99 EUR a month but is EU-only and showed "currently unavailable"; in Singapore the CPX12 (1 vCPU, 2 GB) costs 15.99 EUR a month. | https://www.hetzner.com/cloud/cost-optimized/ and https://www.hetzner.com/cloud/regular-performance/ | Confirmed |
| DigitalOcean Basic droplets cost 6 USD a month for 1 GiB and 12 USD a month for 2 GiB. | https://www.digitalocean.com/pricing/droplets | Confirmed |
| Oracle Cloud Always Free includes Arm A1 capacity of 1,500 OCPU-hours and 9,000 GB-hours a month (2 OCPU and 12 GB), 200 GB block storage, and reclaims instances idle for 7 days (CPU, network and memory all under 20 percent). | https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm | Confirmed |
| Azure for Students gives 100 USD of credit within 12 months with no credit card, renewable annually. | https://azure.microsoft.com/en-us/free/students | Confirmed |
| The GitHub Student Developer Pack lists Azure and Heroku (13 USD a month for 24 months) and does not list DigitalOcean. | https://education.github.com/pack | Confirmed |
| That DigitalOcean's 200 USD student offer ended on 31 July 2026. | No official GitHub or DigitalOcean statement was found; the date appears only in search snippets. | Unverifiable |
| Caddy issues and renews HTTPS certificates automatically and needs ports 80 and 443 plus DNS. | Caddy documentation, read by the verification pass; no single URL was recorded. | Confirmed† |

### 8.2 Managed PostgreSQL

| Fact | Source URL | Status |
|---|---|---|
| Supabase Free gives a 500 MB database, 1 GB file storage, 5 GB egress, 2 active projects, a shared CPU with 500 MB RAM, and no automatic backups; projects are paused after one week of inactivity. | https://supabase.com/pricing | Confirmed |
| Supabase does not define what counts as "activity" for the 7-day pause rule. | https://supabase.com/docs/guides/platform/going-into-prod | Confirmed |
| The Supabase Nano compute size allows 60 direct connections and 200 pooler clients. | https://supabase.com/docs/guides/platform/compute-and-disk | Confirmed |
| Supabase's Singapore region is `ap-southeast-1`. | https://supabase.com/docs/guides/platform/regions | Confirmed |
| Supabase direct connections are IPv6 unless the IPv4 add-on is bought; the shared pooler in session mode (port 5432) works from IPv4-only persistent servers; transaction mode (port 6543) does not support prepared statements; the pooler username is `postgres.[PROJECT-REF]`. | https://supabase.com/docs/guides/database/connecting-to-postgres | Confirmed |
| Supabase recommends that Free projects export with the CLI `db dump` command, since only paid plans get daily backups. | https://supabase.com/docs/guides/platform/backups | Confirmed |
| Exceeding 500 MB on Supabase Free leads to a Fair Use restriction (HTTP 402 responses), not read-only mode; read-only mode starts at 95 percent disk usage. | https://supabase.com/pricing (read by the verification pass through a summarising fetch) | Confirmed† |
| Neon Free gives 1 GB per project and 100 compute-unit hours per project a month, and suspends after 5 minutes idle, which cannot be turned off; its Singapore region is `aws-ap-southeast-1`. | https://neon.com/pricing, https://neon.com/docs/introduction/plans and https://neon.com/docs/introduction/regions | Confirmed |
| Render Free Postgres has 1 GB of storage, no backups, and expires 30 days after creation. | https://render.com/docs/free | Confirmed |
| Aiven's free PostgreSQL has 1 CPU, 1 GB RAM, 1 GB disk and a maximum of 20 connections, with backups included, but may be powered off when inactive and its region may change. | https://aiven.io/docs/products/postgresql/concepts/pg-free-tier | Confirmed |

### 8.3 Object storage and image size

| Fact | Source URL | Status |
|---|---|---|
| Cloudflare R2's free tier is 10 GB-months of storage, 1 million Class A and 10 million Class B operations a month, with free egress. | https://developers.cloudflare.com/r2/pricing/ | Confirmed |
| Backblaze B2 gives the first 10 GB free, then from 6.95 USD per TB a month. | https://www.backblaze.com/cloud-storage/pricing | Confirmed |
| CPU-only PyTorch wheels for Linux x86_64 are 196 MB (2.14.1) and 210 MB (2.15.0), against 539 MB for the default PyPI wheel of 2.15.0. | https://download.pytorch.org/whl/cpu/torch/ and https://pypi.org/pypi/torch/json | Confirmed |
| The `onnxruntime` 1.31.1 Linux x86_64 wheel is 23.8 MB and the `openvino` 2026.4.1 wheel is 59.1 MB. | https://pypi.org/pypi/onnxruntime/json and https://pypi.org/pypi/openvino/json | Confirmed |
| The research pass sized storage for 10 cameras; the correct count is 6 checkpoint cameras, which gives 1,728 image rows a day (about 631,000 a year) and roughly 300 to 335 MB a day of full-resolution images at the sampled mean of 173 to 194 KB. | https://api.data.gov.sg/v1/transport/traffic-images | Corrected |

### 8.4 Estimates, not measurements

None of these has been measured. Each names the phase that replaces it with a
measurement.

| Estimate | Basis | Replaced by |
|---|---|---|
| The worker with PyTorch and YOLO needs roughly 1.5 to 2 GB of memory. | Research-pass estimate; no source and no measurement. | Measured in Phase 5 on the development PC and again in Phase 12. |
| A torch-free image is under 400 MB and uses under 500 MB of RAM. The research made this estimate for a worker whose detector runs through ONNX Runtime directly, with no PyTorch installed. The API image is torch-free as well, so the same figure is the only basis for expecting the API to fit in 512 MB. | Research-pass estimate from wheel sizes. | Built and measured in Phase 12. |
| Database rows take about 250 bytes each with indexes (about 158 MB a year for image rows). | Assumed row size multiplied by the row count. | Checked against the real database after collection starts (Phase 4). |
| Full-resolution images take about 0.3 GB a day (9 to 10 GB a month). | Two small samples of live frames. | Measured over at least one full week in Phase 4. |
| A frame downscaled to 640 pixels wide is about 30 to 40 KB. | Research-pass guess. | Measured in Phase 4 if downscaling is adopted. |
| On Neon Free, a write every 5 minutes would keep the database awake and use about 182 compute-unit hours a month, above the 100 allowed. | Arithmetic (0.25 CU x 730 h) plus an inference about what keeps Neon awake. | Not needed unless Neon replaces Supabase. |

---

## Open questions

Phase numbers follow `docs/roadmap.md` (Phase 4 is External API Integration,
Phase 5 Computer Vision, Phase 6 Dataset and Ground Truth, Phase 9 Flutter
Frontend, Phase 12 Deployment).

**Camera images**

| Question | How it will be resolved | When |
|---|---|---|
| What does the DataMall `Traffic-Imagesv2` JSON body look like (envelope, exact types), and are its images also 1920x1080? | Make the first authenticated call once an AccountKey arrives and save the raw response as a test fixture. | Phase 4, with the image collector |
| DataMall returns no capture time and no hash. How is `captured_at` obtained for the `UNIQUE (camera_id, captured_at)` rule? | Inspect real `ImageLink` values. Compute the MD5 locally. Decide whether a timestamp in the file name is trustworthy. The rule if it is not was settled on 12 November 2026: a frame with no trusted capture time is rejected and logged, never stored, and the fetch time is never used as the capture time (`docs/database_design.md`, section 4.4). The data.gov.sg mirror, which supplies a capture time, then stays the source. | Phase 4, with the image collector |
| Does an `ImageLink` expire after 5 or 15 minutes? | Request a saved link at 6 and at 16 minutes. | Phase 4, with the image collector |
| How and how fast is the AccountKey delivered? | Submit the request form and record the result. | Phase 1 |
| Do data.gov.sg rate limits apply to the v1 path, and will v1 be retired? | Handle HTTP 429 in the collector, poll once a minute and no faster (`docs/external_api_plan.md`, section 2.3), and re-check the developer guide. | Ongoing; re-check before the final report |
| How long will historical images stay downloadable? No retention promise is published. | Back-fill early and store the files or the features extracted from them. | Phase 4, when the back-fill starts |
| What are the real gaps and cadence per camera in the archive from 2024 onward, and on what date did each camera become 1920x1080? | Run an audit script over the archive before fixing the LSTM time step. | Phase 4, before the dataset builder (Phase 6) |
| Which lanes in each frame are Malaysia-bound and which Singapore-bound, especially for 4703, 4712 and 4713? | Inspect clear-weather frames by hand and set `is_confirmed` per region. | Phase 5 |
| Does storing and publishing work based on images that may show number plates need more than licence attribution? | Ask the supervisor about university ethics and data-protection requirements. | Before Phase 4 stores images long term |
| Is there any usable camera source on the Malaysian side? | Not pursued. The LLM site and its terms were not opened. The design assumes none. | Out of scope unless the supervisor asks |

**Weather and holidays**

| Question | How it will be resolved | When |
|---|---|---|
| How do `precipitation`, `rain` and `showers` relate, and which map to `rainfall_mm` and `precipitation_mm`? The research did not record the definitions. | Read the variable descriptions on the Open-Meteo docs page before writing the mapping. | Phase 4, with the weather collector |
| Should historical weather use the default archive blend or `models=era5`? | Decided in `docs/external_api_plan.md` (section 3): `models=era5`, stopping six days before today. ERA5 is reanalysis-only but arrives about 5 days late. | Decided; applied with the weather back-fill (Phase 4) |
| Is the `holidays` library correct for Johor in 2026 and 2027? It was read, not run. | Run it with `subdiv="01"` and compare against the official federal list, which could not be opened on 11 November 2026. | Phase 4, with the holiday collector |
| Which Nager.Date version is used for Singapore, given v3 ends on 2027-01-31 and each version drops either the Sunday or the Monday? | Decided in `docs/external_api_plan.md` (section 4.1): call both versions and store the union; after v3 ends, v4 plus the following Monday. Still to do: check the result against the Ministry of Manpower list. | Decided; the check is in Phase 4, with the holiday collector |
| What are Open-Meteo's paid prices, and would an app with advertisements need them? | Not needed for a non-commercial FYP. Re-check the terms if the app is ever published commercially. | Only if scope changes |
| Which school group applied to Johor before 2025? | Confirmed as Kumpulan A for Sesi 2024/2025. Add 2024 rows from that calendar to `ml/data/reference/school_holidays.csv` if the back-fill reaches 2024. | Before the CSV is loaded in Phase 4 |

**Computer vision and ML**

| Question | How it will be resolved | When |
|---|---|---|
| How fast is YOLOv10 on the development PC at 640 and 1280 pixels, in PyTorch, ONNX and OpenVINO? | Benchmark script in `ml/inference/`. | Phase 5 |
| How accurate is a COCO-pretrained detector on these frames by day, night and rain? | Hand-label an evaluation set and report per condition. | Phase 5 |
| Do ONNX and OpenVINO export work for YOLOv10 on `ultralytics` 8.4.210? | Run the export and compare outputs. | Phase 5 |
| Does `ultralytics` 8.4.210 work with OpenCV 5? | Smoke-test detection after the first install; constrain `opencv-python` below 5 if it fails. | Phase 1 install, Phase 5 use |
| Which citation is used for Little's Law? | Cite a queueing textbook the student can open. | Report writing |
| Is a third-party travel-time service usable as an extra proxy label? | Not adopted (decision 11 in `docs/architecture.md`). Its cost, terms and meaning were not researched. | Phase 6 only if reopened |
| Does the university accept publishing the repository under AGPL-3.0? | Ask the supervisor. | Before Phase 5 starts; mandatory before Phase 12 |

**Backend, tooling and mobile**

| Question | How it will be resolved | When |
|---|---|---|
| Do the pinned versions install together on Python 3.13? They were assembled from metadata only. | Run the first `pip install` and record the result. | Phase 1 |
| What are the official names and coordinates of the two Malaysian checkpoint complexes (`JB_CIQ`, `SECOND_LINK`)? | Answered in part on 12 November 2026 (section 1.6). The names, Bangunan Sultan Iskandar and Kompleks Sultan Abu Bakar, are confirmed on Jabatan Imigresen Malaysia pages. The coordinates rest on OpenStreetMap, with Wikipedia and Wikidata as the only cross-checks; no official page publishing coordinates was found. Still to do: look once more for an official source of the coordinates, and say in the report that they are map-pin values from a volunteer-edited map. | Names: done. Coordinates: before the final report |
| Are the seeded coordinates of camera `4713` right? The camera was absent from the verifier's API response on 12 November 2026 (section 1.6). | Paste the values from a raw API response that contains the camera, and correct `seed.sql` if they differ. | When Phase 2 runs, before the seed is first loaded |
| Is Docker Desktop formally supported on Windows 11 Home, or does it merely work? | Install it and record the result; the EDB installer is the fallback. | Phase 1 |
| Does `respx` intercept `httpx2` clients? | Not relevant while the project uses `httpx` 0.28.1 directly. | Only if the HTTP client changes |
| Do the mobile packages resolve together on Flutter 3.47.9? | Run `flutter pub get` and `flutter pub outdated`. | Phase 9 |
| Do packages that use `material_ui` clash with packages that still import the in-framework Material library? | Build the app and check for type errors. | Phase 9 |
| Which JDK does Android Studio Rabbit 2 bundle? | Read `flutter doctor -v` after installation. | Phase 1 |
| Can a phone on campus Wi-Fi reach the development PC? Client isolation cannot be checked from documentation. | Test on the real network; use the emulator or a phone hotspot if blocked. | Phase 9 |

**Deployment**

| Question | How it will be resolved | When |
|---|---|---|
| Do direct database writes from the worker count as "activity" that stops Supabase pausing a Free project? | Observe the project for more than 7 days, or add a scheduled read through the API. | Phase 12 |
| Does Oracle Always Free need a credit card, and is A1 capacity available in Singapore? | Check at sign-up; the Oracle free-tier page returned 403. | Phase 12, only for the fallback |
| Are current prices and limits for Render, Supabase and the fallback hosts unchanged? | Re-open every URL in section 8. | Phase 12 and before the final report |
| How large is the API image without PyTorch, and how much memory does it use? | Build it and measure. | Phase 12 |

---

## How to cite

These are web sources accessed on **11 November 2026**. In the report, cite each
one with its URL and that access date. The sources in section 1.6 were accessed
on **12 November 2026**; cite them with that date, and credit "OpenStreetMap
contributors" wherever the checkpoint coordinates are used. For package
versions, cite the package registry page (PyPI or pub.dev) and the version
number.

Prices, version numbers, rate limits and free-tier terms change without notice.
Several facts in this file were already different from what older tutorials
say. Before the final report is submitted, re-open every source that the report
relies on, update the access date, and correct any figure that has changed.

Three kinds of statement must stay separate in the report:

1. **Verified facts** from this file, cited to their source.
2. **Estimates** from section 8.4 and section 5.1, labelled as estimates until
   a later phase measures them.
3. **Measurements made by this project**, which do not exist yet and must not
   be claimed until the phase that produces them is complete.

Live API observations (camera counts, cadence, image sizes) are single-day
samples. Report them as "observed on 11 November 2026", not as guarantees.
