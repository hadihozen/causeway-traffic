# External API test fixtures

These files are **real responses** from the outside data sources of Phase 4.
They were fetched once, by hand, on **15 November 2026** (Singapore time), which
is 14 November 2026 in UTC. Automated tests replay them with `respx`, so the
tests need no network.

Rules for this folder:

- Every value in these files is what the server sent. No value was typed in or
  changed. Do not edit a value by hand.
- No file contains an API key. No key was used to fetch any of them.
- A deliberately broken variant (for example a response with a missing field)
  must NOT be saved here under a name that looks real. Build it inside the
  test from one of these files, or save it with `broken_` at the start of its
  name and say in this README what was changed.
- All requests were sent with the header `User-Agent: traffic-collector/0.1`
  and nothing else that identifies a person or a PC.

Times below are UTC. Singapore time is UTC plus 8 hours.

## Camera images: data.gov.sg

| File | Request | Fetched (UTC) | Status | What was trimmed |
|---|---|---|---|---|
| `datagovsg_traffic_images_live.json` | `GET https://api.data.gov.sg/v1/transport/traffic-images` | 2026-11-14 17:43:28 | 200 | Nothing. Byte-for-byte copy. 8 cameras: the six checkpoint cameras plus `4798` and `4799` (Sentosa). |
| `datagovsg_traffic_images_previous_frame.json` | Same URL with `?date_time=2026-11-15T01:12:00` | 2026-11-14 17:57:43 | 200 | Nothing. Byte-for-byte copy. 8 cameras. This is the snapshot just **before** the live file: its camera timestamps are `01:11:28`, the live file's are `01:16:08` (280 seconds later). Replay this file first and the live file second to test "a new frame arrived for every camera". |
| `datagovsg_traffic_images_past_2026.json` | Same URL with `?date_time=2026-11-14T08:00:00` | 2026-11-14 17:46:38 | 200 | Nothing. Byte-for-byte copy. 8 cameras. A different snapshot from the file above, so every timestamp, image URL and MD5 differs. |
| `datagovsg_traffic_images_past.json` | Same URL with `?date_time=2024-01-15T08:00:00` | 2026-11-14 17:44:55 | 200 | The real answer had 90 cameras. 82 camera objects were cut out. 8 are kept, in their original order: `1001`, `2701`, `2702`, `2704`, `2706`, `4703`, `4712`, `4713`. The kept objects, the snapshot timestamp and `api_info` are exact pieces of the original text. Camera `1001` is kept because it is 320x240, not 1920x1080. |
| `datagovsg_invalid_date_time_400.json` | Same URL with `?date_time=not-a-date` | 2026-11-14 17:46:40 | 400 | Nothing. This is the real error body for a bad `date_time`. |
| `sample_frame.jpg` | `GET https://images.data.gov.sg/api/traffic-images/2026/11/c0e49520-9ab4-4f48-b50a-5a6a5b15264b.jpg` | 2026-11-14 17:43:38 | 200 | Nothing. Byte-for-byte copy of one camera frame. |

About `sample_frame.jpg`:

- It is the frame of camera `4713` that `datagovsg_traffic_images_live.json`
  lists. It was the smallest of the six checkpoint frames downloaded.
- Size 121,673 bytes. JPEG, 1920 x 1080, RGB. Pillow verifies and decodes it.
- MD5 of the file: `bb614aea5bf332379547c73353870167`. This equals
  `image_metadata.md5` of camera `4713` in the live list, so a test can use the
  list and the file together.
- Capture time, as the list gives it: `2026-11-15T01:16:08+08:00`.
- The server sent it with `Content-Type: application/octet-stream`, not
  `image/jpeg`.
- It is a real LTA traffic camera image (night, wet road). It contains
  information from the "Traffic Images" dataset, accessed on 15 November 2026
  from data.gov.sg, under the Singapore Open Data Licence version 1.0. Copy the
  exact attribution sentence from the licence page before the image is shown
  anywhere outside the tests.

Good to know when writing tests from the live list: at the moment of the fetch
the feed was not fresh. The request was made at 01:43:28 Singapore time, the
snapshot timestamp in the file is 01:17:48 and the camera timestamps are
01:16:08. The file is real, but it shows a stalled feed, not a normal one.

## Weather: Open-Meteo

The five files with status 200 hold a degree sign in the unit text (one
non-ASCII character, stored as UTF-8). Everything else is ASCII. Open them as
UTF-8.

| File | Request | Fetched (UTC) | Status | What was trimmed |
|---|---|---|---|---|
| `open_meteo_forecast_two_locations.json` | `GET https://api.open-meteo.com/v1/forecast?latitude=1.3521,1.4927&longitude=103.8198,103.7414&current=temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m&timezone=Asia/Singapore&forecast_days=1` | 2026-11-14 17:44:57 | 200 | Nothing. Byte-for-byte copy. A JSON array of 2 elements (Singapore, then Johor Bahru). |
| `open_meteo_forecast_two_locations_later.json` | The same forecast request, sent 23 minutes later | 2026-11-14 18:08:05 | 200 | Nothing. Byte-for-byte copy. Same shape. Its `current.time` is `2026-11-15T02:00`; the first file's is `2026-11-15T01:30`. Replay the two files in this order to test "a new valid time arrived". |
| `open_meteo_archive_one_day.json` | `GET https://archive-api.open-meteo.com/v1/archive?latitude=1.3521,1.4927&longitude=103.8198,103.7414&start_date=2026-11-01&end_date=2026-11-01&hourly=temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m&timezone=Asia/Singapore&models=era5` | 2026-11-14 17:45:22 | 200 | Nothing. Byte-for-byte copy. 24 hourly values for each of the 2 locations. Both locations fall in the same ERA5 grid cell, so their values are identical. |
| `open_meteo_archive_one_day_default_model.json` | The same request without `&models=era5` | 2026-11-14 17:45:25 | 200 | Nothing. Byte-for-byte copy. Here the two locations have different values. |
| `open_meteo_archive_one_day_with_nulls.json` | The `models=era5` request for `start_date=2026-11-09&end_date=2026-11-09` | 2026-11-14 17:45:42 | 200 | Nothing. Byte-for-byte copy. The first 8 hours have values, the last 16 hours are `null` (ERA5 runs some days behind). Use it to test that a missing value is stored as NULL, never 0. |
| `open_meteo_bad_variable_400.json` | The forecast request with `current=temperature_2m,not_a_variable` | 2026-11-14 17:45:44 | 400 | Nothing. This is the real error body for an unknown variable name. |

The commas and the slash in the query were sent percent-encoded (`%2C`, `%2F`),
which is what `httpx` does with a `params` dictionary.

## Public holidays: Nager.Date

| File | Request | Fetched (UTC) | Status | What was trimmed |
|---|---|---|---|---|
| `nager_sg_2026_v3.json` | `GET https://date.nager.at/api/v3/PublicHolidays/2026/SG` | 2026-11-14 17:45:47 | 200 | Nothing. Byte-for-byte copy. 11 holidays. |
| `nager_sg_2026_v4.json` | `GET https://nagerholidays.com/api/v4/Holidays/SG/2026` | 2026-11-14 17:45:49 | 200 | Nothing. Byte-for-byte copy. 11 holidays. |
| `nager_sg_2027_v3.json` | `GET https://date.nager.at/api/v3/PublicHolidays/2027/SG` | 2026-11-14 17:46:04 | 200 | Nothing. Byte-for-byte copy. 11 holidays. |
| `nager_sg_2027_v4.json` | `GET https://nagerholidays.com/api/v4/Holidays/SG/2027` | 2026-11-14 17:46:06 | 200 | Nothing. Byte-for-byte copy. 11 holidays. |
| `nager_my_2026_v3_204_response.json` | `GET https://date.nager.at/api/v3/PublicHolidays/2026/MY` | 2026-11-14 17:46:00 | 204 | See "Response records" below. The real body was empty (0 bytes). |
| `nager_my_2026_v4_204_response.json` | `GET https://nagerholidays.com/api/v4/Holidays/MY/2026` | 2026-11-14 17:46:02 | 204 | See "Response records" below. The real body was empty (0 bytes). |

## Camera images: LTA DataMall, called without a key

| File | Request | Fetched (UTC) | Status | What was trimmed |
|---|---|---|---|---|
| `datamall_no_key_response.json` | `GET https://datamall2.mytransport.sg/ltaodataservice/Traffic-Imagesv2` with no `AccountKey` header | 2026-11-14 17:46:21 | 404 | See "Response records" below. The real body is plain text, not JSON. |
| `datamall_placeholder_key_response.json` | The same URL with the header `AccountKey` set to a placeholder text that is not a key | 2026-11-14 17:46:23 | 500 | See "Response records" below. The plan expected 401 here. The server answered 500 because its own key-checking service was failing at that moment. |

No real DataMall key exists yet, so there is no fixture of a successful
DataMall answer. Do not invent one.

## Response records

Four answers above are not JSON documents that a test can load directly: two
have an empty body and one is plain text. So that every fixture is still a
UTF-8 JSON file, each of the four is saved as a small "response record" with
these keys:

| Key | Content |
|---|---|
| `_about` | One sentence that says what the record is. Written for this project, not sent by the server. |
| `request` | The method, the URL and the request headers. The placeholder key text is not stored. |
| `fetched_at_utc` | When the request was sent. |
| `status` | The HTTP status code received. |
| `headers` | Three response headers, when the server sent them: `content-type`, `content-length`, `cache-control`. All other headers (dates, request ids, cache ids) were left out. |
| `body_text` | The body exactly as received. An empty string means the body had 0 bytes. |

In a test, reply with `status` and with `body_text` as the body.
