# UI simplification around "estimated waiting time": design contract

Status: proposal, written on 9 December 2026 by the architect step. Revised on the same day after three reviews (honesty and data, backend feasibility, Flutter feasibility). The last section lists every finding and what was done with it. Nothing in this document is built yet.

How to read this document:

- Paths are relative to `C:\Users\hadip\FYP\traffic_prediction_app`. Backend paths start with `backend/`. Flutter paths are relative to `frontend/flutter_app/` and start with `lib/`, `test/` or `integration_test/`.
- Every statement about existing code carries `path:line`. Lines were read on 9 December 2026.
- "(report)" marks a fact taken from an inspection report and not read again by me. Check it before relying on it.
- "(P)" marks a proposed value. The owner may change it. It is not a measured result.
- "Level" means the congestion level LOW, MODERATE, HIGH or SEVERE. "Minutes" means a waiting time in minutes.
- No number in an example is a project result. Examples are shapes only.

---

## 1. Decisions and what the data can show

### 1.1 Owner decisions (9 December 2026, binding)

| Id | Decision |
|---|---|
| D1 | Malaysian side. The Malaysian checkpoint card shows its congestion level. The level is the paired estimate copied from the Singapore side and is labelled as an estimate. For minutes it shows "No estimate yet". The Total card is unavailable until both sides have a value. No invented numbers. No Malaysian-side model in this work. |
| D2 | Real mode. When no minutes exist, the large figure on a card is the level word, with a small line "Wait: no estimate yet". The forecast chart then plots the level forecast, not minutes. Minutes appear automatically when the API returns them (the demo database today). |
| D3 | Analytics. Build the observed-waiting-time analytics: past 7 days, today, five day-part bands, checkpoint comparison. Where no waits exist, show level figures instead: the share of time at High or Severe per day and per band. Never the mean congestion score. In addition the demo generator writes ongoing synthetic waits (source `synthetic`, demo database only, clearly labelled), with a one-time fill of the gap from 24 November to now, for all four checkpoints, both directions, car and motorcycle. |
| D4 | Navigation. Four tabs: Home, Analytics, Planner, Profile. Live traffic (map and camera images) and the detailed Predictions page stay in the app as pushed pages with a back arrow, opened from buttons on Home. Nothing is deleted. |

Consequence of D1 that every reader must know: the Malaysian leg never has minutes in this work. So the Total card is "Not available" in real mode and in demo mode. This is the decided behaviour, not a defect.

Reading of D3 used in this contract: the "share of time at High or Severe" is the share of the 5-minute periods that the cameras measured. It is not a share of the clock time, because collection has gaps (report: only 5 of the last 7 days have rows). Every such percentage is shown with its number of measured periods (sections 2.3 and 3.5).

### 1.2 What the data can and cannot show today

Source: `data_availability.md` (inspection report, measured on 9 December 2026), plus the code lines named.

| Figure the owner asked for | Real database today | Demo database today | Why |
|---|---|---|---|
| Singapore-side level now (Woodlands, Tuas) | Yes | Yes (synthetic) | Camera counts give a level. |
| Singapore-side level forecast +30, +60, +120 | Yes | Yes (synthetic) | `prediction_results`, horizons 0, 30, 60, 120 (`backend/app/schemas/predictions.py:49`). |
| Singapore-side waiting minutes | No | Yes (synthetic, confidence UNAVAILABLE) | Real: every `predicted_wait_minutes` is NULL and `wait_observations` has 0 rows (report). |
| Malaysian-side level | Estimate only | Estimate only | No camera. The level is copied from the paired Singapore checkpoint with confidence LOW (`backend/app/schemas/traffic.py:242-256`). |
| Malaysian-side waiting minutes | No | No | Paired rows never carry minutes (`backend/app/services/predictions.py:155-166`, reason `paired_estimate`). |
| Total waiting minutes | No | No | Needs minutes on both sides (D1). |
| Motorcycle or bus waiting minutes (forecast) | No | No | Stored waits refer to cars only (`backend/app/ml/label_policy.py:45`). `prediction_results` has no travel-mode column (report). |
| Observed waits, past 7 days and today | No (0 rows) | No rows in the last 7 days. Synthetic rows end on 24 November (Singapore side) and 31 October (Malaysian side) (report). | Section 4 adds the demo feed. |
| Observed waits for bus | No | No | The demo holds car and motorcycle only (report). D3 does not add bus. |
| Weather now, Singapore and Johor Bahru | Yes, while the collector runs | No rows | `weather_records`, areas SG and JB (`backend/app/schemas/analytics.py:50-51`). |
| Public holiday today, school holidays | Yes | Yes | `holiday_records`, `school_holiday_periods` (`backend/app/repositories/calendar_reads.py:24-69`). |

Rules that follow, and that every screen obeys:

1. A missing value is shown as words, never as 0 and never as a dash (existing rule WT9-1, `lib/core/texts.dart:39`).
2. A level is never converted to minutes. The congestion score is not shown on the new screens.
3. The app adds nothing and averages nothing. Every total, mean, share and "busiest period" comes from the API.
4. Demo answers carry `data_source: "synthetic"` and the screen shows the pinned demo notice (`lib/widgets/banners.dart:80-160`).

---

## 2. Screens

### 2.0 Common rules

Phone size used for the budget: 360 x 740 dp. Chrome: status bar 24, app bar 56, bottom bar 68 plus its 12 dp bottom margin (`lib/routing/app_shell.dart:140-160`), system navigation 24. Body height is then 556 dp. With the pinned demo notice (44 dp with one line of text, `lib/widgets/banners.dart:91-95`) it is 512 dp. The list adds 4 dp of top padding (`lib/features/home/home_screen.dart:241`). Content width: 328 dp (16 dp list padding on each side). Block heights below are proposed values (P). They were not measured on a device. The first-screen claim of Home is proved by an acceptance test (FB-16, section 6.3), not by this arithmetic.

Shared states. Each screen follows the pattern already used on Home (`lib/features/home/home_screen.dart:42-43`, `:131-165`): one `RequestPart<T>` per request, so one failed request does not blank the others. `RequestPart<T>` is the public copy of Home's private `_Part<T>` (section 5.1).

| State | When | What shows |
|---|---|---|
| Loading | First load, no answer yet | `SkeletonBox` placeholders (`lib/widgets/glass/glass.dart:422`) in place of each block. No text that looks like data. |
| Minutes available | The API gives `predicted_wait_minutes` for a leg | Minutes as the large figure. Level as the badge. |
| Level fallback | Minutes are null, a level exists | The level as a large pill (level figure rule below). "Wait: no estimate yet" below. |
| Unavailable | Neither minutes nor level | "No data" as the large figure. One reason line. |
| Error | The request failed and there is no saved answer | `ErrorState` (`lib/widgets/state_views.dart:29`) with the message and a "Try again" button. |
| Stale | The request failed and a saved answer is shown (`Fetched` from `ApiClient.getCached`, `lib/services/api_client.dart:179-232`), or the forecast is old (`forecast_status` is `stale`) | The existing old-data banner on top (`lib/widgets/banners.dart`), values with their own time. For an old forecast the card shows the measured level only and the chart shows "The forecast is out of date." |
| Updating | A live answer was received more than twice the refresh interval ago and a refresh of it is running (`needsUpdatingMark`, `lib/widgets/banners.dart:38-49`). This happens after the app or the tab was away. | The existing `UpdatingBanner` in the list, as on the old Home (`lib/features/home/home_screen.dart:284-312`). The answer is not shown as current. Home only (the only new screen with a timer). |
| Demo | Any shown answer has `data_source` `synthetic` | `PinnedDemoNotice` (`lib/widgets/banners.dart:119-160`) with the purple banner `banner.demo` under the title bar. Values as in the other states. |

Display words (section 5.2 has the code changes):

- Level: Low, Moderate, Heavy, Severe. `HIGH` is shown as "Heavy" in the whole app.
- Checkpoints, long: "Woodlands (Singapore)", "Tuas (Singapore)", "Johor Bahru CIQ (BSI)", "Sultan Abu Bakar Complex (KSAB)".
- Checkpoints, short (dropdowns and chart legends): "Woodlands", "Tuas", "BSI", "KSAB".
- Direction: "Singapore to Malaysia", "Malaysia to Singapore" (unchanged, `lib/core/labels.dart:43-52`).
- Vehicle: "Car", "Motorcycle", "Bus" (`lib/core/labels.dart:69-83`).

Rules for every new screen:

- Title rule. A title that contains "Waiting Time" stands only above minutes. In level mode (Home chart) and in level fallback (Analytics) the title changes to a congestion title. Each block below names both titles. A test fails if "Waiting Time" stands above a level figure (FB-10, FC-11).
- Level figure rule. A level shown as a large figure is a pill: fill `levelColor(level)`, text `onLevelColor(level)`, icon `levelIcon(level)`. This is the `LevelChip` look (`lib/widgets/level_chip.dart:18-30`), larger. Level-coloured text on a card is never used. The level colours are made as fills with dark navy text (`lib/core/theme.dart:12-31`); as a text colour on the light theme's card they do not reach the 4.5:1 contrast the design system tests for.
- Selection rule. An answer is shown only when its echoed `crossing`, `direction` and `travel_mode` equal the current shared selection (section 5.3). After a change of the selection a screen shows skeletons or an error, never the figures of the other journey.
- Word rule. The word "Measured" is used only for a level that `measured.congestion_level` gives at a checkpoint with cameras. It is never used for a horizon value, for minutes, for a planner leg or for a checkpoint without cameras.
- Credits. Each of the three simple screens ends with the existing `AttributionFooter` (`lib/widgets/attribution_footer.dart:5-11`): Home with `lta`, `holidays`, and `openMeteo` while a weather item with values is shown; Analytics with `lta`; Planner with `lta`. The credit texts exist (`lib/core/texts.dart:132-151`).

Header on the four tab screens (`AppTopActions`, `lib/routing/app_shell.dart:218-299`): the bell `nav.alerts` and the avatar `nav.settings` stay. The theme button `nav.theme` (`lib/routing/app_shell.dart:243-253`) is removed. The theme is changed in Profile only (`settings.theme`, `lib/features/settings/settings_screen.dart:300`). The header exists on the four tab screens and on their child pages. The three pushed top-level pages (`/map`, `/predictions`, `/overview`) show no `AppTopActions`: their only top-bar control is the back arrow (reason in section 5.5).

Bottom bar: four destinations with keys `nav.home`, `nav.analytics`, `nav.planner`, `nav.profile` and labels "Home", "Analytics", "Planner", "Profile".

### 2.1 Shared widget: journey selection panel

Widget `JourneySelectionPanel`. Used on Home, on Planner, and in the "Change" sheet of Analytics.

| Order | Control | Key | Label | Items |
|---|---|---|---|---|
| 1 | Dropdown | `journey.mode` | "Vehicle" | Car, Motorcycle, Bus |
| 2 | Dropdown | `journey.direction` | "Direction" | Singapore to Malaysia, Malaysia to Singapore |
| 3 | Dropdown | `journey.sg` | "Singapore side" | Woodlands, Tuas |
| 4 | Dropdown | `journey.my` | "Malaysian side" | BSI, KSAB |
| 5 | Button (optional) | `journey.check` | given by the screen | |

Layout at 360 dp. Inside a card the panel is 296 dp wide (328 minus the card padding, `lib/widgets/glass/glass.dart:75`). Two dropdowns side by side are 144 dp each. That is too narrow for "Singapore to Malaysia" (21 characters, `lib/core/labels.dart:43-52`): the value would be cut, and the two values differ in the part that is cut. So the four dropdowns stand in three rows:

| Row | Content |
|---|---|
| 1 | Vehicle, full width |
| 2 | Direction, full width, full text |
| 3 | Singapore side, Malaysian side, half width each (their values are short names) |
| 4 | The button, full width, when the screen gives one |

Height, expanded: about 250 to 290 dp with the button (P). No dropdown value is ellipsised at 360 dp (test FA-10).

Folded form. The expanded panel does not leave room for the answer on the first screen. So the panel has a folded form: one line of 44 dp with the key `journey.summary`, for example "Car, Singapore to Malaysia, Woodlands and BSI", and a text button "Change" (`journey.change`). This is the same line that Analytics shows.

| Screen | When folded | When expanded |
|---|---|---|
| Home | A selection is stored and no "Change" is open. This is the normal state. | No selection was ever stored (first run), or after "Change". Pressing "Check Waiting Time" stores the selection and folds the panel. |
| Planner | As Home. The time row and "Calculate Journey" stay visible below the folded line. | First run, or after "Change". Pressing "Calculate Journey" stores the selection and folds the panel. |
| Analytics | Always. "Change" opens a bottom sheet with the expanded panel and the button "Apply". | In the sheet only. |

This fold is a design proposal that changes the owner's sketch of a dashboard with four visible dropdowns. The numbers of section 2.2 show why it is needed. See open question Q9.

Rules:

- Controls 3 and 4 are one value, the crossing. Choosing Woodlands sets BSI. Choosing BSI sets Woodlands. Choosing Tuas sets KSAB. Choosing KSAB sets Tuas. The pairs are the seeded pairs (`database/seed.sql:89-90`).
- The panel edits a draft. The draft is written to the shared selection only when the button is pressed (Home, Analytics) or when the plan is requested (Planner).
- The draft follows the shared selection. When another tab changes the shared selection, each screen resets its draft to the new value (section 5.3).
- The button is never dead. With an unchanged draft it reloads the data. While a load runs it is disabled and shows a small spinner.
- The dropdown menus open as overlays. No scrollable field is built inside the panel: the main list of a screen must stay the first `Scrollable` (section 6.3, pinned-notice tests).

### 2.2 Home (tab 1, route `/home`)

Requests on load and every 60 seconds while the tab is visible and the app is in the foreground (existing timer, visibility and lifecycle rule, `lib/features/home/home_screen.dart:64-131`; one refresh on resume, none in the background, `:84-100`):

1. `GET /journey/estimate` for the stored selection. It feeds the cards, the total and the chart.
2. `GET /journey/context`. It feeds the weather and holiday line.
3. `GET /predictions/current`. Not displayed. It feeds the alert check only (`lib/features/home/home_screen.dart:169-189`). Its failure shows nothing.

Home no longer calls `GET /traffic/current`. No request is sent before the stored selection has been read (section 5.3).

Blocks in order:

| # | Block | Key | Content | Height (P) |
|---|---|---|---|---|
| 0 | App bar | `home.clock` (date line) | Title: app name with logo. Second line, small: date and time in Singapore time, for example "Wed 9 Dec, 14:05". Actions: `nav.alerts`, `nav.settings`. | 56 |
| - | Demo notice (demo only) | `banner.demo` | "Demonstration data - not real traffic" (`lib/core/texts.dart:11`) | 44 |
| - | Old-data banner (stale only) | existing key in `lib/widgets/banners.dart` | Existing text. | about 40 |
| - | Updating banner (after a long pause only) | existing `UpdatingBanner` | Existing text (section 2.0). | about 40 |
| 1 | Heading | `home.heading` | "Where are you heading?" and, smaller, "Check estimated checkpoint waiting times." | 52 |
| 2 | Journey panel | `home.selection` | Section 2.1. Button label "Check Waiting Time". | 44 folded; about 250 to 290 expanded |
| 3 | Two checkpoint cards, side by side, in travel order | `home.leg.<CODE>` | Section 2.2.1. For Malaysia to Singapore the Malaysian card is on the left. | about 150 to 170 |
| 4 | Total card | `home.total` | Section 2.2.2. | 88 |
| 5 | Forecast chart | `home.chart` | Section 2.2.3. | 200 |
| 6 | Weather and holiday line | `home.context` | Section 2.2.4. | 44 to 88 |
| 7 | Three links in a `Wrap` | `home.openMap`, `home.openPredictions`, `home.openOverview` | "Live cameras", "Forecast details", "All checkpoints". Each pushes a page (section 2.6). One row does not fit: three text buttons need about 390 dp of 328 (`lib/core/theme/app_theme.dart:160-163`). | 44 to 88 |
| 8 | Footer line | `home.updated`, `home.about` | "Received 14:05" (the time the estimate answer reached the phone; the key stays `home.updated`). Info button "About these figures" opens the sheet (section 2.7). | 36 |
| 9 | Credits | `footer.attribution` (existing key of `AttributionFooter`) | Section 2.0. | 20 to 60 |

Pull to refresh keeps the key `home.refresh` (`lib/features/home/home_screen.dart:236`).

Height budget, folded panel (the normal state): 4 (list padding) + 52 + 44 + 170 + 88 + three 12 dp gaps = 394 dp at most. The body has 556 dp, and 512 dp in demo mode. So the heading, the selection line, the two cards and the total are on screen without scrolling, also in demo mode. The chart starts on screen. Blocks 6 to 9 are below the fold. Whole page: about 800 to 900 dp.

Height budget, expanded panel (first run, or after "Change"): the panel alone is 250 to 290 dp, so the cards are partly below the fold until the button is pressed. This is accepted: the expanded state exists only while the user is choosing.

Acceptance test FB-16 (owner Flutter-B): at a 360 x 740 view, with the demo estimate fixture, inside the real shell, with the panel folded, the bottom edge of `home.total` is at or above the top edge of the `NavigationBar` without scrolling, and `tester.takeException()` is null. This test replaces the arithmetic above as the proof.

Errors:

- Estimate failed, no saved answer for this selection: blocks 3 to 5 are replaced by one `ErrorState` with key `home.estimateError`, the error message and "Try again". The panel stays usable.
- Estimate failed after the selection changed: the same error state. The cards of the previous selection are never shown under the new selection, also not as "old data" (section 5.3).
- Context failed, no saved answer: block 6 shows "Weather and holidays: not available" with key `home.contextError`. Nothing else changes.

#### 2.2.1 Checkpoint waiting card (`CheckpointWaitingCard`)

Keys: `home.leg.<CODE>` for the card, and inside it `.title`, `.figure`, `.badge`, `.sub`, `.time`. Example: `home.leg.WOODLANDS.figure`.

Layout: card padding 12, margin 0. Inner text width at 360 dp: (328 - 12) / 2 - 24 = 134 dp. At most five text lines: title (at most 2 lines), the figure row (a `Wrap` of the large figure and the badge), ONE sub line (at most 2 lines, about 44 characters), the time line (1 line). Height about 150 to 170 dp (P).

Home variant. Inputs: one `legs[]` entry of the estimate answer (section 3.2). The card reads horizon 0 for minutes and `measured` for the level.

| Line | Minutes available (camera checkpoint) | Level fallback, camera checkpoint | Malaysian checkpoint (never has minutes, D1) | Unavailable |
|---|---|---|---|---|
| Title | long checkpoint name | same | same | same |
| Large figure | minutes as the API gives them, for example "16.6 min" | the level as a large pill (section 2.0) | the level as a large pill | "No data" |
| Badge | the measured level as a `LevelChip` (`lib/widgets/level_chip.dart:7`) | "Measured" | "Estimate" | none |
| Sub line | "Model estimate, confidence: Unavailable" (the existing confidence word of horizon 0, `AppTexts.confidence`, `lib/core/texts.dart:25-26`) | "Wait: no estimate yet" | "No estimate yet" | the reason, see below |
| Time line | "Level measured 14:02" (`measured.observed_at`; the wording keeps the time with the level badge, not with the minutes); when that is null: "Forecast made 14:03" (`forecast_generated_at`) | "Level measured 14:02" | "From Woodlands 14:02" (the short name of `source_checkpoint` and `measured.observed_at`; never the word "Measured") | "No recent camera data" |

More rules:

- The time of the latest measurement is on the card in every state in which `measured.observed_at` is given. The forecast time is shown once, under the chart (2.2.3).
- The range of the minutes ("8.7 to 24.5 min") is not on the card. It is in the chart tooltip and on the checkpoint page. The demo minutes carry confidence UNAVAILABLE (report), and the sub line says so.
- Level for the fallback: `measured.congestion_level`. If it is null and horizon 0 has a level, the horizon-0 level is used, the badge reads "Forecast" (not "Measured") and the time line reads "Forecast made 14:03".
- Vehicle is Motorcycle or Bus: the API gives no minutes (reason `travel_mode_not_modelled`). The card is in level fallback and the sub line reads "Wait: estimated for cars only".
- `measured.level_is_provisional` true: the existing provisional label replaces the sub line's second line (`ProvisionalLabel`, `lib/widgets/estimate_labels.dart:59`).
- Unavailable reason line: the existing text for `measured.level_unavailable_reason` (`levelUnavailableText`, `lib/core/labels.dart:85` onwards).
- Tapping a card pushes `/checkpoint/<CODE>` (existing detail page, `lib/routing/app_router.dart:95-99`).

Planner variant. Used by section 2.4 block 5. Input: one `JourneyPlanLeg` (section 3.4) and the `estimate_basis` of its departure. A planner leg is never a measurement. It is the nearest stored forecast row, or, for a time more than 120 minutes ahead, a cell of the usual pattern whose wait is the median of past reports (`backend/app/ml/planner_rules.py:491`, `:644-646`).

| Line | Content |
|---|---|
| Title | long checkpoint name |
| Large figure | minutes if given; else the level as a large pill; else "No estimate" |
| Badge | "Forecast" when `estimate_basis` is `forecast`. "Usual pattern" when it is `historical_pattern`. On the leg with `is_paired_estimate` true: "Forecast, estimate" or "Usual pattern, estimate". Never "Measured". |
| Sub line, with minutes | Forecast: "Model estimate, confidence: ...". Pattern: "Typical past wait, n reports" (n = `wait_sample_count`), plus "(all days at this hour)" when `wait_is_fallback` is true. |
| Sub line, without minutes | "Wait: no estimate yet"; for Motorcycle or Bus "Wait: estimated for cars only"; on the paired leg "No estimate yet. Copied from Woodlands" (short name of `source_checkpoint`); for an unusable option the existing text of `unavailable_reason`. |
| Time line | Forecast: "Forecast made 14:03" (`forecast_generated_at`). Pattern: "From n past days" (n = `distinct_dates`). Never "Measured hh:mm". |

The departure time itself stands once above the two planner cards (`trip.for`, section 2.4).

#### 2.2.2 Total card (`TotalWaitingTimeCard`)

Key `home.total`, inside it `.value` and `.reason`. Input: the `totals[]` entry with `horizon_minutes` 0. Height 88 dp (P): under D1 the card always carries a reason line of up to two lines.

| Case | Value | Reason line |
|---|---|---|
| `total_wait_minutes` given | for example "38.2 min" | "Both checkpoints, model estimate" |
| reason `leg_unavailable` | "Not available" | "A checkpoint has no current forecast." |
| reason `travel_mode_not_modelled` | "Not available" | "Waiting times are estimated for cars only." |
| reason `malaysian_side_no_estimate` | "Not available" | "No waiting-time estimate for the Malaysian side yet." |
| reason `not_enough_measured_data` | "Not available" | "Not enough measured waiting times yet." |

Title on every case: "Total Estimated Waiting Time". The card never says "journey time": the drive between the checkpoints is not estimated.

#### 2.2.3 Forecast chart (`WaitingTimeForecastChart`)

Key `home.chart`. Library: fl_chart (already used, `lib/widgets/level_timeline_chart.dart`). Input: `legs[]` with `measured` and `horizons[]`.

- Mode rule: minutes mode when at least one horizon of at least one leg has `predicted_wait_minutes`. Otherwise level mode.
- Title (`home.chart.title`): minutes mode "Waiting Time Forecast". Level mode "Congestion Forecast", with the sub-line "No waiting-time estimate yet". The title never says "Waiting Time" above levels (title rule, section 2.0).
- X axis: four evenly spaced points "Now", "+30", "+60", "+120".
- The chart never reads a stored observation flag. The API does not send one (section 3.2).
- Minutes mode. Y axis in minutes. One line per leg that has minutes. All points are hollow and all segments are dashed: every point is a model estimate, also the "Now" point. The legend has no "Measured" entry. A leg without any minutes has no line, and its legend entry reads, for example, "BSI: no estimate". A horizon whose `predicted_wait_minutes` is null has no point, and the line is broken there: nothing is drawn across the gap. Small note under the chart: "Minutes are model estimates."
- Level mode. Y axis with four named rows: Low, Moderate, Heavy, Severe. No numbers on the axis.
  - Camera leg, "Now" point: drawn from `measured.congestion_level` as a filled dot. This is the only filled dot of the chart. When `measured.congestion_level` is null, the horizon-0 level is drawn hollow and its tooltip says "(model)".
  - Camera leg, later points: hollow dots, dashed segments.
  - Malaysian leg: no filled dot at any point. Its "Now" point is the leg's `measured.congestion_level` (the copy), drawn hollow.
  - Legend, level mode: "Woodlands", "BSI (estimate, copied from Woodlands)", and the two markers "Measured" (filled) and "Forecast" (hollow).
- Leg marking is by colour and stroke, not by dash, because every segment is dashed already. The Singapore leg is a 2 dp line in the first accent colour, drawn on top. The Malaysian leg is drawn under it as a 6 dp translucent line in the second accent colour. So the Malaysian leg stays visible when both legs have the same level, which is the normal case: it is the copy.
- Tooltip on touch. It lists both legs for the touched point. Examples:
  - "Woodlands, measured 14:02: Heavy"
  - "Woodlands, now: Heavy (model)" (no measured level)
  - "BSI, now: Heavy (estimate, copied from Woodlands)"
  - "Woodlands, +30 (14:35): Heavy (forecast)"
  - "BSI, +30 (14:35): Heavy (estimate, copied from Woodlands)"
  - "Woodlands, +60 (15:05): 18.0 min (model estimate, range 9.5 to 26.5), Moderate"
  - "Woodlands, +60 (15:05): no estimate, Moderate" (minutes mode, null horizon)
- Under the chart (`home.chart.made`): "Forecast made 14:03" (`forecast_generated_at` of the camera leg).
- Empty: both legs have `horizons` empty. The chart area shows "No forecast yet." for `no_forecast_yet` and "The forecast is out of date." for `stale`.

The row position of a level on the chart is a drawing position only. It is never printed as a number.

#### 2.2.4 Weather and holiday line (`WeatherHolidaySummary`)

Key `home.context`. One wrapped line of short items, built from the context answer (section 3.3).

| Item | Text examples |
|---|---|
| Weather, per area, status `ok` | "Singapore 31 °C, rain (15:45)". "Johor Bahru 30 °C, cloudy (15:45)". Every weather item ends with its valid time (`valid_at`, Singapore time). |
| Weather, status `stale` | "Singapore 31 °C, rain (old: Mon 7 Dec 13:10)", in the muted text style. The day is always given. |
| Weather, status `unavailable` | "Singapore weather: not available". No value is shown. This covers "no row" and "the newest row is older than 6 hours". |
| Public holiday today | "Public holiday in Singapore: Christmas Day". "Public holiday in Johor: Hari Hol Almarhum Sultan Iskandar". "No public holiday today" (both countries false). Unknown (`is_public_holiday` null for a country): "Holiday calendar not loaded (Singapore)". |
| School holidays | "School holidays: Singapore, Johor". Nothing when both are false. Unknown (`is_school_holiday` null for a country): "School calendar not loaded (Singapore)". |

The Malaysian entries are Johor's calendar (`backend/app/ml/calendar_flags.py:13-14`), so the line says "Johor", never "Malaysia".

The line has no sentence about any effect on traffic. It shows the day's facts only.

### 2.3 Analytics (tab 2, route `/analytics`)

New screen `WaitingAnalyticsScreen`. One request: `GET /journey/analytics` for the stored selection (section 3.5). Loaded when the tab opens, on pull to refresh (`waits.refresh`) and after the selection changes. No timer.

Two bases. `display_basis` of the answer decides:

- `observed_waits`: at least one leg has 30 or more counted waiting times in the past 7 days. The charts show minutes.
- `level_fallback`: otherwise. The charts show the share of measured camera periods at Heavy or Severe.

The level block is in every answer. So a single block that has no waiting times can still show its level figure (block rule below).

| # | Block | Key | Content | Height (P) |
|---|---|---|---|---|
| 0 | App bar | | Title "Analytics". Actions: `nav.alerts`, `nav.settings`. | 56 |
| 1 | Selection line | `waits.selection`, button `waits.change` | The folded panel of section 2.1: "Car, Singapore to Malaysia, Woodlands and BSI". "Change" opens a bottom sheet with the expanded panel and the button "Apply". | 44 |
| 2 | Basis line | `waits.basis` | See "Basis line" below. | 36 |
| 3 | Three summary cards in one row (`AnalyticsSummaryCard`) | `waits.summary.today`, `waits.summary.week`, `waits.summary.busiest` | Section 2.3.1. | 104 |
| 4 | Weekly chart (`WeeklyWaitingTimeChart`) | `waits.weekly`, title `waits.weekly.title` | Observed: title "Average Waiting Time - Past 7 Days". Fallback: title "Heavy or Severe Congestion - Past 7 Days", axis in %. Section 2.3.2. | 200 |
| 5 | Today card | `waits.today`, title `waits.today.title` | Observed: title "Today's Waiting Time". Fallback, or no waits today: title "Today's Congestion". Section 2.3.3. | 132 |
| 6 | Day-part chart (`PeakHourBarChart`) | `waits.dayparts` | Title "Busiest Times of Day". Five bands: "00-05", "05-10", "10-16", "16-21", "21-24". Caption "Singapore time, past 28 days". Section 2.3.5. | 200 |
| 7 | Comparison (`CheckpointComparisonChart`) | `waits.comparison` | Title "Checkpoint Comparison". Horizontal bars, one per checkpoint. Caption "Past 7 days". Section 2.3.4. | 180 |
| 8 | Footer | `waits.latest`, `waits.updated`, `waits.about` | "Latest report 8 Dec, 13:40." from `latest_observed_at` ("No reports yet" when null). In level fallback: "Latest camera period 14:00." from `level_fallback.latest_bucket_at`. Then "Received 14:05" and "About these figures". | 36 to 56 |
| 9 | Credits | `footer.attribution` | `AttributionFooter` with `lta` (section 2.0). | 20 |

Height budget: blocks 1 to 4 need about 420 dp with gaps. They fit the body (556 dp, 512 dp in demo). The rest is reached by scrolling. Whole page: about 1,050 dp. No overflow at 360 x 740 (FC-10).

Basis line (`waits.basis`):

| Case | Text |
|---|---|
| Observed, real data | "Reported waiting times, past 7 days" |
| Observed, `data_source` `synthetic` (then `observation_sources` is `["synthetic"]`) | "Generated demonstration waiting times, past 7 days" |
| Level fallback, levels exist | "Not enough waiting times recorded yet. Showing congestion levels from the cameras." |
| Level fallback, `level_fallback.level_rule` says that no rule serves (no serving forecaster) | "No waiting times and no congestion levels available yet." |

Count words. With real data a count reads "n reports". With `data_source` `synthetic` every count reads "n generated values": the demo rows were generated, not reported by anyone. "few reports" becomes "few values". The examples below use the real wording.

Block rule for a missing observed figure, in the basis `observed_waits`:

- A summary card (Today, Week) whose combined figure is null shows the fallback card of the same group, with its congestion label and its number of periods.
- The Today card with no waits today shows its fallback form.
- A chart never mixes units. In the observed basis a day, band or checkpoint without waits shows "No reports" and no bar or point.

#### 2.3.1 Summary cards

Layout: three cards in one row, each (328 - 16) / 3 = 104 dp wide, padding 12, so 80 dp of text width. Label: at most 2 lines, `bodySmall`. Value: `titleMedium` in a `FittedBox(fit: BoxFit.scaleDown)`, one line. Small line: at most 2 lines. Height 104. Below 340 dp of content width the three cards wrap to two rows.

| Card | Observed form | Fallback form |
|---|---|---|
| Today | Label "Today, both sides". Value `today.combined_mean_wait_minutes`, for example "34.5 min". Small line: "sum of 2 averages, 110 reports" (`today.observation_count`). `today.low_sample` true: the value is in the muted style and the small line reads "few reports (12)". Combined figure null: the fallback form. | Label "Heavy/Severe today". Value `level_fallback.today.high_or_severe_share` as a percentage. Small line: "of 160 periods" (`level_buckets`). Share null: "Not enough data" and "12 periods". |
| Week | Label "7 days, both sides". Value `week.combined_mean_wait_minutes`. Small line and low-sample rule as Today. | Label "Heavy/Severe, 7 days". Value `level_fallback.week.high_or_severe_share`. Small line "of 1,500 periods". |
| Busiest | Label "Busiest period". Value: the band label of `busiest_period.band_code`, for example "16-21". Null: "Not enough data" (no band has 30 reports on both sides). | Same, from `level_fallback.busiest_period`. Reason `no_level_rule`: "No levels yet". |

The combined figure is a sum of two averages, one per checkpoint. No single report measured a whole journey: each row is one vehicle at one checkpoint (`backend/app/models/ground_truth.py:57`). So the cards say "both sides" and "sum of 2 averages", never "average journey".

A percentage is the API's share times 100, printed with no decimals. This is formatting. The share and both counts come from the API.

#### 2.3.2 Weekly chart

- Observed basis: line chart, two lines (one per leg), seven days, oldest on the left. A day whose leg has `observation_count` 0 has no point; a grey marker with the tooltip "No reports" stands on the axis instead. A point with `low_sample` true is hollow and its tooltip adds "few reports (n)".
- Tooltip, observed: "Tue 8 Dec: Woodlands 21.0 min (96 reports)".
- Level fallback: one bar per day, `level_fallback.daily[].high_or_severe_share` of the camera checkpoint of this crossing. Axis 0 to 100 %. Sub-title: "Share of measured 5-minute periods at Heavy or Severe, Woodlands cameras". A day with a null share shows a grey marker and "Not enough data (12 periods)".
- Tooltip, fallback: "Tue 8 Dec: 25% of 160 measured 5-minute periods (of 288)". The three numbers are `high_or_severe_share`, `level_buckets` and `window_buckets`. The app does not work out coverage itself.

#### 2.3.3 Today card

Observed form (title "Today's Waiting Time"), one row per value of `today` (section 3.5):

| Row | Example |
|---|---|
| Singapore side | "21.0 min (56 reports)" |
| Malaysian side | "13.5 min (54 reports)" |
| Both sides | "34.5 min", with the note "sum of the two averages" |
| Shortest single report | "4.0 min", with the note "at one checkpoint" |
| Longest single report | "61.0 min", with the note "at one checkpoint" |
| Reports | "110" |

A null value reads "No reports yet". The shortest and longest values are single reports at one checkpoint. They are not the shortest or longest total, and the row labels say so.

Fallback form (title "Today's Congestion"): the line "No waiting times recorded today." and the row "Heavy or Severe today: 25% of 160 measured 5-minute periods (of 169 so far)" (`high_or_severe_share`, `level_buckets`, `window_buckets` of `level_fallback.today`). Share null: "Not enough data (12 periods)".

#### 2.3.4 Comparison

- Observed basis: four bars, the mean of each checkpoint for the chosen direction and vehicle. Each bar ends with its count, "(96)". A bar with `low_sample` true is hollow. A checkpoint with 0 reports has no bar and reads "No reports".
- Level fallback: two bars, Woodlands and Tuas, `high_or_severe_share`. Each bar ends with "of n periods". Tooltip as in 2.3.2. Caption: "The Malaysian checkpoints have no cameras."

#### 2.3.5 Day-part chart

- Observed basis: per band two bars, one per leg, the leg's `mean_wait_minutes`. A leg with count 0 in a band has no bar and the text "No reports". A bar with `low_sample` true is hollow. Tooltip: "16-21: Woodlands 28.0 min (140 reports)".
- The band named by `busiest_period.band_code` is highlighted. When `busiest_period.band_code` is null the caption reads "Not enough reports to name a busiest period". This explains why the tallest bar and the "Busiest" card can differ: the card needs 30 reports on both sides.
- Level fallback: one bar per band, `level_fallback.day_parts[].high_or_severe_share`, axis in %. A null share reads "Not enough data". Tooltip: "16-21: 62% of 1,200 measured 5-minute periods (of 1,620)". The highlighted band is `level_fallback.busiest_period.band_code`.

States of the whole screen: loading (skeletons), error with no saved answer for this selection (`ErrorState`, key `waits.error`, "Try again"), stale (old-data banner), demo (pinned notice), server busy (HTTP 503: the existing analytics message of the old screen is reused, `lib/features/analytics/analytics_screen.dart` (report)).

What is no longer on this tab: the kind selector with seven kinds, the mean congestion score, row counts, the level rule line. They remain on the page "Advanced analytics" (section 2.5).

### 2.4 Planner (tab 3, route `/planner`)

New screen `JourneyPlannerScreen`. One request per press: `POST /journey/plan` (section 3.4).

| # | Block | Key | Content | Height (P) |
|---|---|---|---|---|
| 0 | App bar | `trip.history` (action) | Title "Planner". Actions: history icon (pushes `/planner/history`), `nav.alerts`, `nav.settings`. | 56 |
| 1 | Journey panel without its own button | `trip.selection` | Section 2.1. Folded (44 dp) once a selection is stored; expanded on first run or after "Change". | 44 folded; about 200 to 240 expanded |
| 2 | Time row | `trip.time.now`, `trip.time.pick`, `trip.time.value` | "Leave now" or a picked date and time. Same picker rules as the old form (`lib/features/planner/planner_screen.dart:366-384`). Caption: "Time you reach the first checkpoint". | 56 |
| 3 | Button | `trip.submit` | "Calculate Journey" | 48 |
| 4 | Time error (when present) | `trip.timeError` | The API's 422 message for the time. | 24 |
| 5 | Answer: time heading and two cards | `trip.for`, `trip.leg.<CODE>` | Heading "For 14:05 today" (`requested_departure_at`, Singapore time). Then the Planner variant of the card (section 2.2.1), fed with the two legs of the requested time and the `estimate_basis` of that departure. The cards say "Forecast" or "Usual pattern", never "Measured". | 24 + about 150 to 170 |
| 6 | Answer: total | `trip.total` | The card of section 2.2.2. | 88 |
| 7 | Answer: later departures | `trip.later`, rows `trip.dep.<n>`, caption `trip.best` | Title "Later departures". Four rows, n = 0 to 3. Section 2.4.1. | about 220 |
| 8 | Answer: links | `trip.details`, `trip.savedAsCar`, `trip.compare` | Vehicle is Car and `plan_id` is given: "Full details" pushes `/planner/plan/<id>`. Vehicle is not Car and `plan_id` is given: no "Full details" link; the line "Saved in My plans as a car plan." (`trip.savedAsCar`) stands in its place. Always: "Compare both crossings" pushes `/planner/compare` (the old form). | 40 |
| 9 | Footer | `trip.about` | "About these figures". | 36 |
| 10 | Credits | `footer.attribution` | `AttributionFooter` with `lta` (section 2.0). | 20 |

Before the first answer, block 5 to 8 are replaced by `EmptyState` (`lib/widgets/state_views.dart:71`) with key `trip.empty` and the text "Choose a time and press Calculate Journey."

Height budget, folded panel: blocks 1 to 3 need 44 + 56 + 48 plus gaps, about 172 dp. The heading, the two cards and the total (24 + 170 + 88 plus gaps, about 310 dp) then fit as well: about 480 dp of 556 dp (512 dp in demo). The table needs a scroll.

Why the "Full details" link is hidden for Motorcycle and Bus: the stored plan page prints "Expected car waiting time ... minutes" (`backend/app/ml/planner_rules.py:925-936`). A link from a motorcycle answer to that page would hand the car value to another vehicle. The plan is still in "My plans", where every plan is described as a car plan.

#### 2.4.1 Later departures table

One row per `departures[]` entry:

| Column | Content |
|---|---|
| Time | "14:05" (Singapore time), with the day when it is not today |
| Basis | "Forecast" or "Usual pattern" (`estimate_basis` `forecast` or `historical_pattern`) |
| First checkpoint | minutes if given, else the level word, else "No estimate" |
| Second checkpoint | same |
| Total | minutes if given, else "Not available" |
| Mark | "Best time" on the row with `is_recommended` true |

Caption under the table (`trip.best`), from `ranked_by`, `plan_checkpoint_code` and `recommendation_unavailable_reason` of the answer:

| Case | Caption |
|---|---|
| `ranked_by` `waiting_time` | "Best time: shortest car wait at Woodlands" (short name of `plan_checkpoint_code`) |
| `ranked_by` `congestion_level` | "Best time: lowest congestion level at Woodlands" |
| reason `ranked_by_car_wait` (no row is marked) | "Best time is worked out for cars only." |
| reason `no_estimate` | no caption |

The stored plan is always the plan for the camera checkpoint of the crossing (section 3.4). It is the only leg with estimates of its own. So "Best time" rests on the same Singapore-side figures that the table shows, in both directions.

Under the table, when any row is pattern-based: the API's `pattern_note`. Under the table always: the API's `journey_time_note`. For this answer it is the new sentence `JOURNEY_PLAN_NOTE` (section 3.4), which fits a table with both checkpoints. The old planner sentence says "the other end of the crossing ... [is] not estimated" (`backend/app/ml/planner_rules.py:145-149`) and would contradict the table.

States:

- Loading: the button shows a spinner, the old answer stays visible and dimmed. An old answer is kept only when it belongs to the current selection.
- `plan_status` `no_estimate`: blocks 5 to 7 show the levels that exist and the line "No estimate for this time. The plan was not saved." (`trip.noEstimate`).
- HTTP 429: "Daily limit reached. Try again tomorrow." (`trip.limit`). The limit is 200 plans per day (`backend/app/services/planner.py:80`).
- HTTP 401: handled by the existing session flow.
- Other errors: `ErrorState`, key `trip.error`, "Try again".
- Demo: pinned notice while an answer with `data_source` `synthetic` is shown.

### 2.5 Profile (tab 4, route `/settings`)

The existing Settings screen with a new title and one new tile. Nothing else moves.

| # | Block | Key | Change |
|---|---|---|---|
| 0 | App bar title | | "Settings" becomes "Profile" (`lib/features/settings/settings_screen.dart:140`). |
| 1 | Display name, save | `settings.displayName`, `settings.saveName`, `settings.nameError` | none (`:152-172`) |
| 2 | Tiles | `settings.preferences`, `settings.alerts`, `settings.report`, `settings.about` | none (`:178-204`) |
| 3 | New tile | `settings.advancedAnalytics` | Title "Advanced analytics". Subtitle "Detailed camera statistics, including the congestion score". Pushes `/settings/advanced-analytics`. Placed after `settings.report`. |
| 4 | Server, theme, log out | `settings.server`, `settings.serverMode`, `settings.theme`, `settings.logout` | none (`:209-300`) |

Page "Advanced analytics": the existing `AnalyticsScreen` class, unchanged except its title ("Analytics" becomes "Advanced analytics", `lib/features/analytics/analytics_screen.dart:179` (report)). It keeps all seven kinds, its keys `analytics.*` (`lib/features/analytics/analytics_screen.dart:188-309`) and its texts. This is the only place where the mean congestion score can still be read. It is kept for the academic demonstration of the camera statistics.

### 2.6 Pushed pages

All pushed pages show a back arrow. The three top-level pages (`/map`, `/predictions`, `/overview`) have no bell and no avatar (section 5.5). Opened directly (deep link, no page below), the arrow goes to `/home`, as the checkpoint page already does (`lib/features/traffic/checkpoint_detail_screen.dart:258`).

| Page | Route | Opened from | Content | Change |
|---|---|---|---|---|
| Live traffic | `/map` | `home.openMap` | Map and camera images, keys `live.*` (`lib/features/map/map_screen.dart:147-330`) | Becomes a top-level route. Gets a back arrow. The header actions (bell, avatar) are removed. Content otherwise unchanged. |
| Forecast details | `/predictions` | `home.openPredictions` | The detailed predictions page, keys `predictions.*` (`lib/features/predictions/predictions_screen.dart:78-413`) | Becomes a top-level route. Gets a back arrow. The header actions (bell, avatar) are removed. Content otherwise unchanged. Its button `predictions.planLater` still goes to the Planner tab (`:201-205`). |
| All checkpoints | `/overview` | `home.openOverview` | The old dashboard: the four checkpoint summary cards, the map preview panel and the forecast overview panel. | New page `OverviewScreen` made from the old Home (section 5.2). Title "All checkpoints". The greeting header and the header actions are not shown. |
| Compare both crossings | `/planner/compare` | `trip.compare` | The old planner form and answer view, keys `planner.*` (`lib/features/planner/planner_screen.dart:290-493`) | Routed under the Planner tab. Content unchanged. |
| Advanced analytics | `/settings/advanced-analytics` | `settings.advancedAnalytics` | Section 2.5. | Title only. |
| Checkpoint details | `/checkpoint/:code` | cards | Existing page. | none |
| My plans, one plan | `/planner/history`, `/planner/plan/:planId` | `trip.history`, `trip.details` | Existing pages. | none |

The lead named two pushed pages. This contract has three more routes ("All checkpoints", "Compare both crossings", "Advanced analytics") so that no working feature is removed. Section 5.6 explains each.

### 2.7 "About these figures" sheet

Widget `AboutFiguresSheet`, a modal bottom sheet with key `about.sheet`. It is opened with `showModalBottomSheet(isScrollControlled: true)` and holds a `DraggableScrollableSheet` (initial size 0.6, maximum 0.9 of the screen height) whose content is a `ListView`. A plain column of up to eleven paragraphs would overflow. Opened by `home.about`, `waits.about`, `trip.about`. It holds the long honesty statements that no longer sit on the three simple screens. Statements, each a short paragraph with a bold lead:

| Id | Lead | Text |
|---|---|---|
| A1 | Levels | "Levels (Low, Moderate, Heavy, Severe) come from vehicle counts in camera images of the Singapore checkpoints." |
| A2 | Malaysian side | "The Malaysian checkpoints have no cameras. Their level is copied from the paired Singapore checkpoint. It is an estimate with low confidence." |
| A3 | Minutes | "Waiting minutes are model estimates for cars. They appear only when the model has enough measured waiting times. Until then the app shows the level and 'no estimate yet'. The range of an estimate is shown when you touch the chart." |
| A4 | Forecast | "Values for +30, +60 and +120 minutes are forecasts. They are not confirmed outcomes." |
| A5 | Total | "The total is the sum of the two checkpoint estimates, worked out by the server. It is not the journey time. The drive across the bridge is not estimated." |
| A6 | Reports | "Analytics use waiting times that were reported or timed and then accepted. Each figure shows how many reports it rests on. Fewer than 30 is marked as 'few reports'. The figure for both sides is the sum of the two checkpoint averages. Shortest and longest are single reports at one checkpoint." |
| A7 | No reports | "Where waiting times are missing, analytics show the share of the 5-minute periods measured by the cameras that were Heavy or Severe. It is a share of the measured periods, not of the whole day, and it is not a waiting time." |
| A8 | Demonstration | "In demonstration mode every figure is synthetic. It is not real traffic. The demonstration waiting times are generated, not reported by anyone. The Malaysian-side demonstration values are generated from the Singapore-side demonstration traffic." (shown only when the screen shows demo data) |
| A9 | Weather and holidays | "Weather is the Open-Meteo model value for the area, not a measurement at the checkpoint. Malaysian holidays are those of Johor. Weather and holidays are shown for your information." |
| A10 | Planner | "For a time more than 2 hours ahead the planner uses the usual pattern for that day and hour. It does not react to today's traffic." (Planner only; limit `backend/app/ml/planner_rules.py:43`) |
| A11 | Best time | "'Best time' marks the departure with the shortest car wait at the Singapore checkpoint. When no waits exist it marks the lowest congestion level. It is worked out for cars only." (Planner only) |

The number 30 in A6 is the `min_observations` value of the API answer. The sheet prints the API value.

---

## 3. API contract

### 3.1 Overview

Four new operations under one new tag `journey`, prefix `/api/v1/journey`.

| # | Method and path | Token | Purpose |
|---|---|---|---|
| J1 | `GET /api/v1/journey/estimate` | none | Two legs now and at +30, +60, +120, with totals |
| J2 | `GET /api/v1/journey/context` | none | Weather now and holidays today |
| J3 | `POST /api/v1/journey/plan` | required (guests allowed) | Both legs at the chosen time and three later times; stores the plan for the camera checkpoint of the crossing |
| J4 | `GET /api/v1/journey/analytics` | none | Observed waiting-time analytics with the level fallback |

Auth policy, justified against the existing routers:

- J1, J2 and J4 return public traffic facts, like the predictions routes, which need no token (`backend/app/api/v1/predictions.py:29-30`), and like the analytics routes (report). The app caches them like the other public answers (`lib/services/api_client.dart:179-232`).
- J3 stores a row for one account, like `POST /planner/recommend`, which needs a token and accepts guests (`backend/app/api/v1/planner.py:19-21`, `:53-98`).

Router order. The existing order is health, auth, users, traffic, observations, predictions, planner, analytics (`backend/app/api/v1/router.py:13-23`). The journey routers are included after planner and before analytics. Reason: a test requires the seven analytics paths to be the last paths of the OpenAPI document (`backend/tests/test_api_phase8_imports.py:550-569`).

Counts after this work: 48 operations on 44 paths under 9 tags (today 44 on 40 under 8, `backend/tests/test_api_app.py:169-211`).

Path of J4. The lead proposed `GET /api/v1/analytics/waiting-times`. This contract uses `/api/v1/journey/analytics`. Reasons: a test allows exactly ten operations under `/planner` and `/analytics` (`backend/tests/test_api_phase8_imports.py:451-464`); the analytics router's route list is pinned to seven (`:533-547`); and the Phase 10 field check compares the app's `AnalyticsKind` paths with every `/api/v1/analytics/...` path (`scripts/p10_fields/code_lists.py`, about `:380-386` (report)). A path outside `/analytics` leaves all three untouched. It is still one request.

Shared types (existing): `Direction`, `CountryCode`, `Crossing` (`backend/app/schemas/common.py:26-34`), `CongestionLevel`, `DataSourceName`, `LevelUnavailableReason` (`backend/app/schemas/traffic.py:172-190`), `HorizonMinutes`, `ConfidenceLevel`, `PredictionStatus` (`backend/app/schemas/predictions.py:49-58`), `EstimateBasisName`, `PlanStatus`, `UnusableReason` (`backend/app/schemas/planner.py:44-60`).

New types, in `backend/app/schemas/journey.py`:

| Type | Values | Meaning |
|---|---|---|
| `JourneyTravelMode` | `car`, `motorcycle`, `bus` | The vehicle chosen in the app. `other` is not offered. |
| `JourneyWaitUnavailableReason` | `not_enough_measured_data` | The model gives no minutes for this checkpoint yet (existing meaning, `backend/app/services/predictions.py:155-166`). |
| | `paired_estimate` | Checkpoint without cameras: minutes are never given (existing meaning). |
| | `no_usable_forecast` | The stored row cannot be shown (existing meaning). |
| | `travel_mode_not_modelled` | New. The chosen vehicle is not `car`. Stored waits are car waits (`backend/app/ml/label_policy.py:45`). The car value is never returned for another vehicle. |
| `JourneyTotalUnavailableReason` | `leg_unavailable` | One of the two checkpoints has no current forecast row (J1) or no usable estimate (J3) for this time. |
| | `travel_mode_not_modelled` | The chosen vehicle is not `car`. |
| | `malaysian_side_no_estimate` | The checkpoint without cameras has no minutes. |
| | `not_enough_measured_data` | The camera checkpoint has no minutes. |
| `JourneyRecommendationUnavailableReason` | `no_estimate` | J3: no departure has a usable estimate, so nothing is recommended and nothing is stored. |
| | `ranked_by_car_wait` | J3: the chosen vehicle is not `car` and the stored order rests on car minutes. No departure is marked. |

Constant `MODELLED_TRAVEL_MODE = "car"` in `backend/app/schemas/journey.py`. It is a copy of `label_policy.WAIT_TRAVEL_MODE`, because `app.ml.label_policy` may not be imported by API code (`backend/tests/test_api_phase8_imports.py:68-110`). The same copy pattern exists at `backend/app/schemas/analytics.py:50-51`. A test asserts that the two are equal (section 6.3, BJ-04).

Other new constants in `backend/app/schemas/journey.py`: `JOURNEY_PLAN_NOTE` (the sentence under the Planner table, section 3.4) and `WEATHER_UNAVAILABLE_AFTER_SECONDS` = 21600 (P), the age after which weather is not shown at all (section 3.3).

Required keys. No field of a journey response model has a default value, so every key is in the `required` list of its schema. The field check reports a key that the app needs and the schema does not require (`scripts/p10_fields/compare.py:313-318`). BJ-03 and BA-10 assert `model_fields[name].is_required()` for every field.

Rule for a leg's wait reason, in this order: (1) the stored reason is `paired_estimate`: keep it. (2) the vehicle is not `car`: minutes, lower and upper become null and the reason is `travel_mode_not_modelled`. (3) otherwise the stored values and reason.

Rule for a total, in this order: (1) a leg has no row for this time: null, `leg_unavailable`. (2) the vehicle is not `car`: null, `travel_mode_not_modelled`. (3) the leg without cameras has no minutes: null, `malaysian_side_no_estimate`. (4) the camera leg has no minutes: null, `not_enough_measured_data`. (5) otherwise the sum of the two legs' minutes, rounded to one decimal, reason null.

Errors, all in the existing `ErrorResponse` shape (`backend/app/schemas/common.py:93-103`):

| Status | When | Operations |
|---|---|---|
| 401 | No token or a bad token | J3 |
| 422 | A parameter or body field is missing or not valid; the departure time is in the past or too far ahead | J1, J3, J4 |
| 429 | The account already stored 200 plans today (`backend/app/services/planner.py:80`, `:600-602`) | J3 |
| 503 | Database not reachable; for J4 also: all four analytics slots are busy (`backend/app/services/analytics.py:132-135`, `:693-721`). J4 takes one slot on every request, because the level block is always computed (section 3.5). | all |

No new setting is added. A pin forbids new settings between two existing ones (`backend/app/core/config.py:279-280`), and the existing values are enough. The new limits of this contract (`WEATHER_UNAVAILABLE_AFTER_SECONDS`, `min_observations`) are constants in the schema modules, as `MIN_BUCKETS_PER_FIGURE` is (`backend/app/schemas/analytics.py:48`).

### 3.2 J1 `GET /api/v1/journey/estimate`

Query parameters, all required:

| Name | Type | Validation |
|---|---|---|
| `crossing` | `Crossing` | `CAUSEWAY` or `SECOND_LINK`, else 422 |
| `direction` | `Direction` | `SG_TO_MY` or `MY_TO_SG`, else 422 |
| `travel_mode` | `JourneyTravelMode` | `car`, `motorcycle` or `bus`, else 422 |

Response 200, `JourneyEstimateResponse` (12 keys, declared order):

| # | Field | Type | Source |
|---|---|---|---|
| 1 | `retrieved_at` | datetime (UTC) | request time (`RequestTime`, `backend/app/api/deps.py:95`) |
| 2 | `forecast_max_age_seconds` | int | `settings.predictions_max_age_seconds` (`backend/app/core/config.py:288`); the limit behind `forecast_status` |
| 3 | `measured_max_age_seconds` | int | `settings.traffic_current_max_age_seconds` (`backend/app/core/config.py:270`); the limit behind the `measured` block. Both default to 900 but are set independently. |
| 4 | `data_source` | `DataSourceName` | `settings.data_source_stamp` (`backend/app/core/config.py:528`) |
| 5 | `crossing` | `Crossing` | the parameter |
| 6 | `direction` | `Direction` | the parameter |
| 7 | `travel_mode` | `JourneyTravelMode` | the parameter |
| 8 | `modelled_travel_mode` | str | `MODELLED_TRAVEL_MODE` |
| 9 | `serving_model` | `ServingModel` or null | existing schema and read (`backend/app/services/predictions.py:214-225`) |
| 10 | `legs` | list of `JourneyLeg`, exactly 2 | travel order: the checkpoint of the country you leave comes first (`backend/app/ml/planner_rules.py:56`) |
| 11 | `totals` | list of `JourneyTotal`, exactly 4 | horizons 0, 30, 60, 120 in this order; rule in 3.1 |
| 12 | `notice` | str or null | `DEMO_NOTICE` when `data_source` is `synthetic` (`backend/app/schemas/levels.py:28`), else null |

The app compares fields 5 to 7 with its current selection before it shows the answer (section 5.3).

`JourneyLeg` (12 keys):

| # | Field | Type | Source |
|---|---|---|---|
| 1 | `position` | int | 1 or 2 |
| 2 | `checkpoint_code` | str | `locations.code` |
| 3 | `checkpoint_name` | str | `locations.name` |
| 4 | `country_code` | `CountryCode` | `locations.country_code` |
| 5 | `has_camera_coverage` | bool | `locations.has_camera_coverage` |
| 6 | `is_paired_estimate` | bool | `DirectionPredictions.is_paired_estimate` (`backend/app/services/predictions.py:252`) |
| 7 | `source_checkpoint` | str or null | `DirectionPredictions.source_checkpoint` (`:253`): the code of the camera checkpoint the level is copied from; null for a camera checkpoint |
| 8 | `measured` | `JourneyMeasured` | the traffic service, see below |
| 9 | `forecast_status` | `PredictionStatus` | `DirectionPredictions.status`: `ok`, `stale`, `no_forecast_yet` (`:254-285`) |
| 10 | `forecast_generated_at` | datetime or null | `DirectionPredictions.generated_at` |
| 11 | `forecast_age_seconds` | int or null | `DirectionPredictions.age_seconds` |
| 12 | `horizons` | list of `JourneyHorizon` | four entries when `forecast_status` is `ok`; empty for `stale` and `no_forecast_yet` (existing behaviour, `:254-276`) |

`JourneyMeasured` (4 keys):

| # | Field | Type | Source, camera checkpoint | Source, checkpoint without cameras |
|---|---|---|---|---|
| 1 | `congestion_level` | `CongestionLevel` or null | `DirectionTraffic.congestion_level` (`backend/app/schemas/traffic.py:287`) | `PairedEstimate.congestion_level` (`:251`) |
| 2 | `level_is_provisional` | bool | `DirectionTraffic.level_is_provisional` (`:288`) | `PairedEstimate.level_is_provisional` (`:252`) |
| 3 | `level_unavailable_reason` | `LevelUnavailableReason` or null | `DirectionTraffic.level_unavailable_reason` (`:290`) | `PairedEstimate.level_unavailable_reason` (`:253`); `no_camera` when there is no paired block |
| 4 | `observed_at` | datetime or null | `DirectionTraffic.observed_to` (`:269`) | `PairedEstimate.observed_to` (`:255`) |

`JourneyHorizon` (8 keys). All values come from the stored row as `/predictions/current` shows it (`backend/app/services/predictions.py:169-188`), after the wait-reason rule of 3.1:

| # | Field | Type |
|---|---|---|
| 1 | `horizon_minutes` | `HorizonMinutes` (0, 30, 60, 120) |
| 2 | `target_time` | datetime |
| 3 | `congestion_level` | `CongestionLevel` or null |
| 4 | `predicted_wait_minutes` | float or null |
| 5 | `wait_lower_minutes` | float or null |
| 6 | `wait_upper_minutes` | float or null |
| 7 | `wait_unavailable_reason` | `JourneyWaitUnavailableReason` or null (null exactly when minutes are given) |
| 8 | `confidence_level` | `ConfidenceLevel` |

`JourneyTotal` (3 keys): `horizon_minutes` (`HorizonMinutes`), `total_wait_minutes` (float or null), `total_unavailable_reason` (`JourneyTotalUnavailableReason` or null; null exactly when the total is given).

Not in this answer: the stored flag `is_observation` of `/predictions/current`. It is true for every horizon-0 row (`backend/app/services/predictions.py:175`). That includes rows whose level is the model's own class and not an observed class (`backend/app/serving/cycle.py:321-338`), the copied rows of a checkpoint without cameras (`:456-498`), and the horizon-0 minutes, which are a model estimate. The existing app filters this row out of its charts (`lib/widgets/level_timeline_chart.dart:47`). What was measured is stated only by the `measured` block.

Minutes can be missing at single horizons. A wait is stored for a horizon only when the hour band of its target time passed the label policy (`backend/app/serving/cycle.py:349-356`). So one leg can have minutes at some horizons and null at others. The chart rule for this is in section 2.2.3.

How it is built (no new SQL):

1. Locations of the crossing: `locations_repo.list_locations_with_pairs` (`backend/app/repositories/locations.py:18`), filtered by `crossing`, ordered by the direction.
2. Forecasts: `predictions_service.current_predictions(session, now=..., max_age_seconds=..., data_source=...)` (`backend/app/services/predictions.py:325-350`), then the two checkpoints and the one direction are picked. The per-checkpoint function `checkpoint_predictions` (`:353-378`) may be used instead.
3. Measured level: `traffic_service.current_traffic(session, now=..., max_age_seconds=settings.traffic_current_max_age_seconds, data_source=...)` (`backend/app/services/traffic.py:843-869`), same picking. Or `checkpoint_traffic` (`:872-908`).
4. The rules of 3.1.

Example (a), real mode today. Illustrative shape. The levels and times are made up. Minutes are null because none exist.

```json
{
  "retrieved_at": "2026-12-09T06:05:00Z",
  "forecast_max_age_seconds": 900,
  "measured_max_age_seconds": 900,
  "data_source": "real",
  "crossing": "CAUSEWAY",
  "direction": "SG_TO_MY",
  "travel_mode": "car",
  "modelled_travel_mode": "car",
  "serving_model": {
    "model_type": "random_forest",
    "version": "sept-nov-v1-r20261124t145947",
    "training_data_source": "real",
    "training_data_start": null,
    "training_data_end": null
  },
  "legs": [
    {
      "position": 1,
      "checkpoint_code": "WOODLANDS",
      "checkpoint_name": "Woodlands Checkpoint",
      "country_code": "SG",
      "has_camera_coverage": true,
      "is_paired_estimate": false,
      "source_checkpoint": null,
      "measured": {
        "congestion_level": "HIGH",
        "level_is_provisional": false,
        "level_unavailable_reason": null,
        "observed_at": "2026-12-09T06:02:10Z"
      },
      "forecast_status": "ok",
      "forecast_generated_at": "2026-12-09T06:03:00Z",
      "forecast_age_seconds": 120,
      "horizons": [
        {"horizon_minutes": 0, "target_time": "2026-12-09T05:55:00Z", "congestion_level": "HIGH", "predicted_wait_minutes": null, "wait_lower_minutes": null, "wait_upper_minutes": null, "wait_unavailable_reason": "not_enough_measured_data", "confidence_level": "MEDIUM"},
        {"horizon_minutes": 30, "target_time": "2026-12-09T06:25:00Z", "congestion_level": "HIGH", "predicted_wait_minutes": null, "wait_lower_minutes": null, "wait_upper_minutes": null, "wait_unavailable_reason": "not_enough_measured_data", "confidence_level": "MEDIUM"},
        {"horizon_minutes": 60, "target_time": "2026-12-09T06:55:00Z", "congestion_level": "MODERATE", "predicted_wait_minutes": null, "wait_lower_minutes": null, "wait_upper_minutes": null, "wait_unavailable_reason": "not_enough_measured_data", "confidence_level": "LOW"},
        {"horizon_minutes": 120, "target_time": "2026-12-09T07:55:00Z", "congestion_level": "MODERATE", "predicted_wait_minutes": null, "wait_lower_minutes": null, "wait_upper_minutes": null, "wait_unavailable_reason": "not_enough_measured_data", "confidence_level": "LOW"}
      ]
    },
    {
      "position": 2,
      "checkpoint_code": "JB_CIQ",
      "checkpoint_name": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
      "country_code": "MY",
      "has_camera_coverage": false,
      "is_paired_estimate": true,
      "source_checkpoint": "WOODLANDS",
      "measured": {
        "congestion_level": "HIGH",
        "level_is_provisional": false,
        "level_unavailable_reason": null,
        "observed_at": "2026-12-09T06:02:10Z"
      },
      "forecast_status": "ok",
      "forecast_generated_at": "2026-12-09T06:03:00Z",
      "forecast_age_seconds": 120,
      "horizons": [
        {"horizon_minutes": 0, "target_time": "2026-12-09T05:55:00Z", "congestion_level": "HIGH", "predicted_wait_minutes": null, "wait_lower_minutes": null, "wait_upper_minutes": null, "wait_unavailable_reason": "paired_estimate", "confidence_level": "LOW"},
        {"horizon_minutes": 30, "target_time": "2026-12-09T06:25:00Z", "congestion_level": "HIGH", "predicted_wait_minutes": null, "wait_lower_minutes": null, "wait_upper_minutes": null, "wait_unavailable_reason": "paired_estimate", "confidence_level": "LOW"},
        {"horizon_minutes": 60, "target_time": "2026-12-09T06:55:00Z", "congestion_level": "MODERATE", "predicted_wait_minutes": null, "wait_lower_minutes": null, "wait_upper_minutes": null, "wait_unavailable_reason": "paired_estimate", "confidence_level": "LOW"},
        {"horizon_minutes": 120, "target_time": "2026-12-09T07:55:00Z", "congestion_level": "MODERATE", "predicted_wait_minutes": null, "wait_lower_minutes": null, "wait_upper_minutes": null, "wait_unavailable_reason": "paired_estimate", "confidence_level": "LOW"}
      ]
    }
  ],
  "totals": [
    {"horizon_minutes": 0, "total_wait_minutes": null, "total_unavailable_reason": "malaysian_side_no_estimate"},
    {"horizon_minutes": 30, "total_wait_minutes": null, "total_unavailable_reason": "malaysian_side_no_estimate"},
    {"horizon_minutes": 60, "total_wait_minutes": null, "total_unavailable_reason": "malaysian_side_no_estimate"},
    {"horizon_minutes": 120, "total_wait_minutes": null, "total_unavailable_reason": "malaysian_side_no_estimate"}
  ],
  "notice": null
}
```

Example (b), demo mode. Illustrative shape. Every value is synthetic or made up. Only the fields that differ from (a) are shown. The Malaysian leg and the totals are as in (a).

```json
{
  "data_source": "synthetic",
  "serving_model": {
    "model_type": "random_forest",
    "version": "demo-ownerwaits-v1-r20261208t130103",
    "training_data_source": "synthetic",
    "training_data_start": null,
    "training_data_end": null
  },
  "legs": [
    {
      "position": 1,
      "checkpoint_code": "WOODLANDS",
      "horizons": [
        {"horizon_minutes": 0, "target_time": "2026-12-09T05:55:00Z", "congestion_level": "MODERATE", "predicted_wait_minutes": 16.6, "wait_lower_minutes": 8.7, "wait_upper_minutes": 24.5, "wait_unavailable_reason": null, "confidence_level": "UNAVAILABLE"},
        {"horizon_minutes": 30, "target_time": "2026-12-09T06:25:00Z", "congestion_level": "MODERATE", "predicted_wait_minutes": 18.0, "wait_lower_minutes": 9.5, "wait_upper_minutes": 26.5, "wait_unavailable_reason": null, "confidence_level": "UNAVAILABLE"},
        {"horizon_minutes": 60, "target_time": "2026-12-09T06:55:00Z", "congestion_level": "HIGH", "predicted_wait_minutes": 22.4, "wait_lower_minutes": 12.0, "wait_upper_minutes": 32.8, "wait_unavailable_reason": null, "confidence_level": "UNAVAILABLE"},
        {"horizon_minutes": 120, "target_time": "2026-12-09T07:55:00Z", "congestion_level": "HIGH", "predicted_wait_minutes": 25.1, "wait_lower_minutes": 13.9, "wait_upper_minutes": 36.3, "wait_unavailable_reason": null, "confidence_level": "UNAVAILABLE"}
      ]
    }
  ],
  "notice": "Demonstration data - not real traffic"
}
```

With `travel_mode=motorcycle` on the demo database, the Woodlands horizons of (b) carry null minutes with the reason `travel_mode_not_modelled`, and every total carries `travel_mode_not_modelled`.

### 3.3 J2 `GET /api/v1/journey/context`

No parameters.

Response 200, `JourneyContextResponse` (8 keys):

| # | Field | Type | Source |
|---|---|---|---|
| 1 | `retrieved_at` | datetime | request time |
| 2 | `data_source` | `DataSourceName` | `settings.data_source_stamp`. It names the database, not each row. |
| 3 | `timezone` | str | `TIMEZONE_NAME` (`backend/app/schemas/analytics.py:33`) |
| 4 | `local_date` | date | the Singapore date of the request (`day_types.local_date`, `backend/app/ml/day_types.py:79-82`) |
| 5 | `weather_max_age_seconds` | int | `settings.health_weather_stale_seconds`, default 2700 (`backend/app/core/config.py:222`). Older than this: `stale`. |
| 6 | `weather_unavailable_after_seconds` | int | `WEATHER_UNAVAILABLE_AFTER_SECONDS`, 21600 (P), a constant in `backend/app/schemas/journey.py`. Older than this: `unavailable`, no value is returned. |
| 7 | `weather` | list of `JourneyWeather`, exactly 2 | SG first, then JB |
| 8 | `holidays` | list of `JourneyHoliday`, exactly 2 | SG first, then MY |

`JourneyWeather` (9 keys):

| # | Field | Type | Meaning |
|---|---|---|---|
| 1 | `area_code` | str | `SG` or `JB` (`backend/app/schemas/analytics.py:50-51`) |
| 2 | `country_code` | `CountryCode` | `SG` or `MY` |
| 3 | `status` | `ok`, `stale`, `unavailable` | `ok`: the newest row is at most `weather_max_age_seconds` old. `stale`: older than that, at most `weather_unavailable_after_seconds` old. `unavailable`: no row for the area, or the newest row is older than `weather_unavailable_after_seconds`. |
| 4 | `valid_at` | datetime or null | `weather_records.valid_at` of the newest row at or before the request time. It is the time the values are valid for, not a measurement time and not the fetch time (`backend/app/models/collected.py:392-393`). |
| 5 | `age_seconds` | int or null | request time minus `valid_at` |
| 6 | `temperature_c` | float or null | column `temperature_c` |
| 7 | `weather_code` | int or null | column `weather_code` (WMO code) |
| 8 | `condition` | str or null | mapped from `weather_code` in the backend, table below; null when the code is null |
| 9 | `source` | str or null | column `source`; always `open_meteo` when given |

For status `unavailable` keys 4 to 9 are all null, also when an old row exists. A value from many hours ago is not shown as weather "now".

The values are grid-cell model values of the provider, not measurements (`backend/app/models/collected.py:347-350`). The field is therefore named `valid_at`, as the lead's direction named it, and the About sheet says so (A9).

Only rows with `source` `open_meteo` are read. The other stored source, `open_meteo_archive` (`backend/app/models/vocab.py:63`), is left out: its rows are identical for SG and JB (report), so Johor Bahru would show a copy of Singapore's values.

Columns: `backend/app/models/collected.py:346` onwards. Rain amounts are not returned. The table has two rain columns with an interval, and this contract does not define a rate.

`condition` mapping (P). It follows the WMO code table used by Open-Meteo. Backend-A must check it against the provider documentation named in `docs/external_api_plan.md` before use.

| `weather_code` | `condition` |
|---|---|
| 0 | `clear` |
| 1, 2 | `partly_cloudy` |
| 3 | `cloudy` |
| 45, 48 | `fog` |
| 51 to 57 | `drizzle` |
| 61 to 67, 80 to 82 | `rain` |
| 95 to 99 | `thunderstorm` |
| any other value | `other` |

`JourneyHoliday` (6 keys):

| # | Field | Type | Meaning |
|---|---|---|---|
| 1 | `country_code` | `CountryCode` | `SG`, then `MY`. Every stored Malaysian row is Johor's calendar (`backend/app/ml/calendar_flags.py:13-14`, `:109-118`); the app says "Johor". |
| 2 | `is_public_holiday` | bool or null | three states; null means the year is not loaded |
| 3 | `holiday_names` | list of str | names of today's holiday rows that are not void; empty when none |
| 4 | `sources` | list of str | the distinct `holiday_records.source` values of those rows (`backend/app/models/reference.py:278`), sorted; empty when none |
| 5 | `is_school_holiday` | bool or null | true when today lies in a stored school period of the country; false when the year is loaded and no period matches; else null |
| 6 | `school_holiday_names` | list of str | names of the matching periods; empty when none |

How it is built:

- Flags: `calendar_reads_repo.read_holiday_calendar(session, first_year=y, last_year=y)` (`backend/app/repositories/calendar_reads.py:24-69`), then `calendar_flags.public_holiday_flags` (`backend/app/ml/calendar_flags.py:109-118`). The per-country school flag is worked out in the journey service from `HolidayCalendar.school_periods` and `school_years`, with the same rule as `school_holiday` (`:121-134`) but for one country at a time.
- Names, sources and weather need three new reads. They go into a new API-side repository `backend/app/repositories/context_reads.py` (SQLAlchemy and models only; it commits nothing).

SQL sketches of the new reads:

```sql
-- latest_weather(session, *, area_code, at): no age limit, the service sets the status
SELECT area_code, valid_at, temperature_c, weather_code, source
FROM weather_records
WHERE area_code = :area_code AND valid_at <= :at AND source = 'open_meteo'
ORDER BY valid_at DESC
LIMIT 1;

-- holiday_rows_on(session, *, day)
SELECT country_code, name, source
FROM holiday_records
WHERE holiday_date = :day AND is_void = false
ORDER BY country_code, id;

-- school_period_names_on(session, *, day)
SELECT country_code, subdivision_code, name
FROM school_holiday_periods
WHERE start_date <= :day AND end_date >= :day
ORDER BY country_code, start_date;
```

The existing `latest_weather_at` (`backend/app/repositories/weather_records.py:85-106`) is not reused. It returns nothing for an old row, and this answer must tell a `stale` row from no row. The school subdivisions kept are those of `SCHOOL_SUBDIVISIONS` (`backend/app/ml/calendar_flags.py:30-32`).

Example (a), real mode today. Illustrative shape. Temperatures and codes are made up. The holiday facts are those measured on 9 December 2026 (report). The source strings of the school rows are not shown, because `sources` lists public-holiday rows only.

```json
{
  "retrieved_at": "2026-12-09T06:05:00Z",
  "data_source": "real",
  "timezone": "Asia/Singapore",
  "local_date": "2026-12-09",
  "weather_max_age_seconds": 2700,
  "weather_unavailable_after_seconds": 21600,
  "weather": [
    {"area_code": "SG", "country_code": "SG", "status": "ok", "valid_at": "2026-12-09T05:45:00Z", "age_seconds": 1200, "temperature_c": 31.0, "weather_code": 61, "condition": "rain", "source": "open_meteo"},
    {"area_code": "JB", "country_code": "MY", "status": "ok", "valid_at": "2026-12-09T05:45:00Z", "age_seconds": 1200, "temperature_c": 30.0, "weather_code": 3, "condition": "cloudy", "source": "open_meteo"}
  ],
  "holidays": [
    {"country_code": "SG", "is_public_holiday": false, "holiday_names": [], "sources": [], "is_school_holiday": true, "school_holiday_names": ["Year-end vacation"]},
    {"country_code": "MY", "is_public_holiday": false, "holiday_names": [], "sources": [], "is_school_holiday": true, "school_holiday_names": ["Cuti Akhir Persekolahan"]}
  ]
}
```

Example (b), demo mode. The demo database has no weather rows (report).

```json
{
  "retrieved_at": "2026-12-09T06:05:00Z",
  "data_source": "synthetic",
  "timezone": "Asia/Singapore",
  "local_date": "2026-12-09",
  "weather_max_age_seconds": 2700,
  "weather_unavailable_after_seconds": 21600,
  "weather": [
    {"area_code": "SG", "country_code": "SG", "status": "unavailable", "valid_at": null, "age_seconds": null, "temperature_c": null, "weather_code": null, "condition": null, "source": null},
    {"area_code": "JB", "country_code": "MY", "status": "unavailable", "valid_at": null, "age_seconds": null, "temperature_c": null, "weather_code": null, "condition": null, "source": null}
  ],
  "holidays": [
    {"country_code": "SG", "is_public_holiday": false, "holiday_names": [], "sources": [], "is_school_holiday": true, "school_holiday_names": ["Year-end vacation"]},
    {"country_code": "MY", "is_public_holiday": false, "holiday_names": [], "sources": [], "is_school_holiday": true, "school_holiday_names": ["Cuti Akhir Persekolahan"]}
  ]
}
```

The answer makes no statement about any effect of weather or holidays on a forecast.

### 3.4 J3 `POST /api/v1/journey/plan`

Token required (`CurrentUser`, `backend/app/api/deps.py:155`). Guests allowed. Status 200, as `POST /planner/recommend` (`backend/app/api/v1/planner.py:53-56`).

Body `JourneyPlanRequest` (4 keys; `model_config = ConfigDict(extra="forbid")`, so an unknown key gives 422, as `PlanRequest` does, `backend/app/schemas/planner.py:70-101`):

| # | Field | Type | Validation |
|---|---|---|---|
| 1 | `crossing` | `Crossing` | required |
| 2 | `direction` | `Direction` | required |
| 3 | `travel_mode` | `JourneyTravelMode` | required |
| 4 | `departure_time` | `AwareDatetime` or null, default null | null means now. A value without a time zone gives 422. An after-validator, the same as `PlanRequest._check_departure_year` (`backend/app/schemas/planner.py:85-93`), refuses a year outside `PREDICTIONS_MIN_YEAR` to `PREDICTIONS_MAX_YEAR` (2020 to 2099, `backend/app/schemas/predictions.py:43-47`) on the value as given. Then the planner's limits: not in the past beyond the tolerance, at most 31 days ahead (`backend/app/ml/planner_rules.py:43-47`, `:375-383`). |

Why the year validator is needed: without it an extreme date reaches the service. There the conversion to UTC overflows, or the `PlanRequest` built in step 4 raises a pydantic error inside the service. Only `RequestValidationError` is mapped to 422 (`backend/app/core/errors.py:355`, `:406`), so the answer would be a 500.

`departure_time` is the time the traveller reaches the first checkpoint. Both legs are estimated for that same time. The drive between the two checkpoints is not estimated.

Response 200, `JourneyPlanResponse` (17 keys):

| # | Field | Type | Source |
|---|---|---|---|
| 1 | `retrieved_at` | datetime | request time |
| 2 | `data_source` | `DataSourceName` | the stored plan's `data_source` (`PlanResponse.data_source`, `backend/app/schemas/planner.py:181`) |
| 3 | `crossing` | `Crossing` | the body |
| 4 | `direction` | `Direction` | the body |
| 5 | `travel_mode` | `JourneyTravelMode` | the body |
| 6 | `modelled_travel_mode` | str | `MODELLED_TRAVEL_MODE` |
| 7 | `plan_status` | `PlanStatus` | `ok` or `no_estimate` (`backend/app/schemas/planner.py:44`) |
| 8 | `plan_id` | int or null | the stored plan; null for `no_estimate` (nothing is stored, `backend/app/services/planner.py:535-556`) |
| 9 | `requested_departure_at` | datetime | the first of the four times |
| 10 | `recommended_departure_at` | datetime or null | `PlanResponse.recommendation.departure_at`; null for `no_estimate` and when the recommendation is withheld (see "Vehicles other than car") |
| 11 | `ranked_by` | `RankedBy` or null | what the shown recommendation rests on: the stored `PlanResponse.ranked_by` (`waiting_time` or `congestion_level`, `backend/app/schemas/planner.py:66`); null exactly when `recommended_departure_at` is null |
| 12 | `recommendation_unavailable_reason` | `JourneyRecommendationUnavailableReason` or null | `no_estimate`, `ranked_by_car_wait`, or null; null exactly when `recommended_departure_at` is given |
| 13 | `plan_checkpoint_code` | str | the checkpoint the plan is made and stored for: the camera checkpoint of the crossing, `WOODLANDS` or `TUAS`, in both directions |
| 14 | `departures` | list of `JourneyDeparture`, exactly 4 | the requested time and 1, 2 and 3 hours later (`backend/app/ml/planner_rules.py:395-405`) |
| 15 | `journey_time_note` | str | the new constant `JOURNEY_PLAN_NOTE` of `backend/app/schemas/journey.py` (text below) |
| 16 | `pattern_note` | str or null | `planner_rules.PATTERN_NOTE` (`backend/app/ml/planner_rules.py:150-154`) when any departure is pattern-based, else null |
| 17 | `notice` | str or null | `DEMO_NOTICE` when `data_source` is `synthetic` |

`JOURNEY_PLAN_NOTE` (exact text, pinned by BJ-21): "Waiting times are car waiting times at each checkpoint. The Malaysian checkpoint has no cameras: its level is copied from the Singapore side. The drive to and between the checkpoints and the total journey time are not estimated." The old sentence `planner_rules.JOURNEY_NOTE` (`backend/app/ml/planner_rules.py:145-149`) is not used here. It says that the other end of the crossing is not estimated and speaks of "the named checkpoint only". That contradicts an answer that lists both ends. `JOURNEY_NOTE` itself is not changed; the stored-plan pages keep it.

`JourneyDeparture` (7 keys):

| # | Field | Type | Meaning |
|---|---|---|---|
| 1 | `departure_at` | datetime | |
| 2 | `is_requested_time` | bool | true on the first entry |
| 3 | `estimate_basis` | `EstimateBasisName` | `forecast` (within 120 minutes) or `historical_pattern` (`backend/app/ml/planner_rules.py:386-392`). It depends on the time only, so both legs share it. |
| 4 | `legs` | list of `JourneyPlanLeg`, exactly 2 | travel order |
| 5 | `total_wait_minutes` | float or null | rule of 3.1 |
| 6 | `total_unavailable_reason` | `JourneyTotalUnavailableReason` or null | rule of 3.1 |
| 7 | `is_recommended` | bool | true when `departure_at` equals `recommended_departure_at`; false on every entry when that is null |

`JourneyPlanLeg` (17 keys). Values come from the planner's `Option` (`backend/app/ml/planner_rules.py:228-259`), after the wait-reason rule of 3.1. The leg carries what the card needs to state its basis: a planner leg is never a measurement.

| # | Field | Type | Source |
|---|---|---|---|
| 1 | `position` | int | 1 or 2 |
| 2 | `checkpoint_code` | str | step 1 |
| 3 | `checkpoint_name` | str | step 1 |
| 4 | `country_code` | `CountryCode` | step 1 |
| 5 | `is_paired_estimate` | bool | `Option.is_paired_estimate` |
| 6 | `source_checkpoint` | str or null | `Option.checkpoint.pair_code` for a checkpoint without cameras; null for a camera checkpoint |
| 7 | `congestion_level` | `CongestionLevel` or null | `Option.congestion_level` |
| 8 | `predicted_wait_minutes` | float or null | `Option.predicted_wait_minutes`. Forecast basis: the stored forecast row's minutes. Pattern basis: the median of past car reports of the cell (`:644-646`). |
| 9 | `wait_unavailable_reason` | `JourneyWaitUnavailableReason` or null | rule of 3.1 |
| 10 | `confidence_level` | `ConfidenceLevel` | `Option.confidence_level` |
| 11 | `unavailable_reason` | `UnusableReason` or null | why this option cannot be used (`backend/app/schemas/planner.py:48-60`) |
| 12 | `forecast_generated_at` | datetime or null | `Option.forecast.generated_at` for a forecast option (`:185-196`); null for a pattern option |
| 13 | `sample_count` | int or null | pattern option: `Option.cell.sample_count`, the past 5-minute periods behind the level (`:222-227`); null for a forecast option |
| 14 | `distinct_dates` | int or null | pattern option: `Option.cell.distinct_dates`; else null |
| 15 | `is_fallback` | bool or null | pattern option: `Option.cell.is_fallback`; else null |
| 16 | `wait_sample_count` | int or null | pattern option with minutes: `Option.cell.wait_sample_count`, the past reports behind the median; null when `predicted_wait_minutes` is null and for a forecast option |
| 17 | `wait_is_fallback` | bool or null | pattern option with minutes: `Option.cell.wait_is_fallback`; else null |

Keys 13 to 17 have the names and meanings of the existing `PlanOption` keys (`backend/app/schemas/planner.py:102-134`). The existing plan text prints these counts (`backend/app/ml/planner_rules.py:909`, `:933-934`); the journey answer does not drop them.

How it is built, in this order:

1. The two locations of the crossing with their pairs (`locations_repo.list_locations_with_pairs`), in travel order. Code, name, country code and camera coverage of both legs are copied into plain values here. No ORM row is read after step 4: the session expires every loaded row at the commit inside `recommend` (default `expire_on_commit`, `backend/app/database/session.py:80`), and a later attribute read would issue new statements.
2. The four departure times: `planner_rules.check_departure`, then `planner_rules.candidate_departures(departure, later_hours=3)` (`backend/app/ml/planner_rules.py:375-405`). A refused time gives the planner's 422. Steps 3 and 4 get the same `now` (the request time), so both work on the same four times.
3. A read-only estimate of both legs at the four times, through a new public function in `backend/app/services/planner.py`:
   `estimate_options(session, *, locations: Sequence[tuple[Location, Location | None]], departures, direction, now, max_age_seconds, data_source, database_mode) -> list[planner_rules.Option]`.
   It builds the `planner_rules.Checkpoint` records with the existing `_checkpoint` (`backend/app/services/planner.py:123-134`), calls the existing private `_build_options` (`:250-348`) and returns only the option list of its tuple result. It does not use `_compared_locations`, because that refuses the two ends of one crossing (`:177-200`). It writes nothing and does not commit.
4. The last database action: the existing `planner_service.recommend` (`backend/app/services/planner.py:472-607`) with `PlanRequest(direction, departure_time, checkpoint_codes=[code of the camera checkpoint of the crossing], preferred_checkpoint_code=None, compare_later_hours=3)`. This stores the plan, applies the 200-per-day limit (`:600-602`) and commits once (`:603-607`). The plan appears in `GET /planner/history` and `GET /planner/{plan_id}` unchanged.
5. The response is assembled from the plain values of step 1, the options of step 3 (legs) and the answer of step 4 (`plan_status`, `plan_id`, `recommended_departure_at`, `ranked_by`, `data_source`, `notice`). No statement runs after the commit.

Why the plan is stored for the camera checkpoint in both directions. The camera checkpoint (WOODLANDS or TUAS) is the only leg with estimates of its own; the other leg is its copy. A plan for the Malaysian checkpoint never has minutes (`backend/app/ml/planner_rules.py:508-511`), so it is ranked by level only, with ties going to the earlier time (`:687-710`). In the demo the Singapore leg of the same table has minutes. "Best time" could then mark a row whose shown minutes are higher than another row's. With the camera checkpoint named, the ranking uses the minutes shown in the table when every usable departure has them, and the level otherwise. The planner accepts a named code of either country for either direction; it only refuses two ends of one crossing (`backend/app/services/planner.py:185-198`).

Vehicles other than car. The stored plan and its order are car figures (`label_policy.WAIT_TRAVEL_MODE`, `backend/app/ml/label_policy.py:45`; `recommend` has no vehicle input). The lead's direction B3 requires that new calculations are stored and listed, so:

- The plan is still stored. History and the daily limit work as for a car.
- Every leg's minutes are null with `travel_mode_not_modelled`; `wait_sample_count` and `wait_is_fallback` are null with them.
- When the stored answer has `ranked_by` `waiting_time`, its order rests on car minutes (`backend/app/ml/planner_rules.py:698-701`). Then `recommended_departure_at` is null, every `is_recommended` is false, `ranked_by` is null and `recommendation_unavailable_reason` is `ranked_by_car_wait`. The car value does not reach another vehicle through the order.
- When the stored answer has `ranked_by` `congestion_level`, the recommendation is passed through. Levels come from camera counts of all vehicles.
- The screen shows no "Full details" link for these vehicles (section 2.4): the stored plan page prints car minutes (`:925-936`).

The alternative, not storing a plan for a vehicle other than car at all, is open question Q3.

Example (a), real mode today. Illustrative shape. Levels and the plan id are made up. Two of the four departures are shown. The other two have the same shape.

```json
{
  "retrieved_at": "2026-12-09T06:05:00Z",
  "data_source": "real",
  "crossing": "CAUSEWAY",
  "direction": "SG_TO_MY",
  "travel_mode": "car",
  "modelled_travel_mode": "car",
  "plan_status": "ok",
  "plan_id": 41,
  "requested_departure_at": "2026-12-09T06:05:00Z",
  "recommended_departure_at": "2026-12-09T08:05:00Z",
  "ranked_by": "congestion_level",
  "recommendation_unavailable_reason": null,
  "plan_checkpoint_code": "WOODLANDS",
  "departures": [
    {
      "departure_at": "2026-12-09T06:05:00Z",
      "is_requested_time": true,
      "estimate_basis": "forecast",
      "legs": [
        {"position": 1, "checkpoint_code": "WOODLANDS", "checkpoint_name": "Woodlands Checkpoint", "country_code": "SG", "is_paired_estimate": false, "source_checkpoint": null, "congestion_level": "HIGH", "predicted_wait_minutes": null, "wait_unavailable_reason": "not_enough_measured_data", "confidence_level": "MEDIUM", "unavailable_reason": null, "forecast_generated_at": "2026-12-09T06:03:00Z", "sample_count": null, "distinct_dates": null, "is_fallback": null, "wait_sample_count": null, "wait_is_fallback": null},
        {"position": 2, "checkpoint_code": "JB_CIQ", "checkpoint_name": "Bangunan Sultan Iskandar (Johor Bahru CIQ)", "country_code": "MY", "is_paired_estimate": true, "source_checkpoint": "WOODLANDS", "congestion_level": "HIGH", "predicted_wait_minutes": null, "wait_unavailable_reason": "paired_estimate", "confidence_level": "LOW", "unavailable_reason": null, "forecast_generated_at": "2026-12-09T06:03:00Z", "sample_count": null, "distinct_dates": null, "is_fallback": null, "wait_sample_count": null, "wait_is_fallback": null}
      ],
      "total_wait_minutes": null,
      "total_unavailable_reason": "malaysian_side_no_estimate",
      "is_recommended": false
    },
    {
      "departure_at": "2026-12-09T08:05:00Z",
      "is_requested_time": false,
      "estimate_basis": "forecast",
      "legs": [
        {"position": 1, "checkpoint_code": "WOODLANDS", "checkpoint_name": "Woodlands Checkpoint", "country_code": "SG", "is_paired_estimate": false, "source_checkpoint": null, "congestion_level": "MODERATE", "predicted_wait_minutes": null, "wait_unavailable_reason": "not_enough_measured_data", "confidence_level": "LOW", "unavailable_reason": null, "forecast_generated_at": "2026-12-09T06:03:00Z", "sample_count": null, "distinct_dates": null, "is_fallback": null, "wait_sample_count": null, "wait_is_fallback": null},
        {"position": 2, "checkpoint_code": "JB_CIQ", "checkpoint_name": "Bangunan Sultan Iskandar (Johor Bahru CIQ)", "country_code": "MY", "is_paired_estimate": true, "source_checkpoint": "WOODLANDS", "congestion_level": "MODERATE", "predicted_wait_minutes": null, "wait_unavailable_reason": "paired_estimate", "confidence_level": "LOW", "unavailable_reason": null, "forecast_generated_at": "2026-12-09T06:03:00Z", "sample_count": null, "distinct_dates": null, "is_fallback": null, "wait_sample_count": null, "wait_is_fallback": null}
      ],
      "total_wait_minutes": null,
      "total_unavailable_reason": "malaysian_side_no_estimate",
      "is_recommended": true
    }
  ],
  "journey_time_note": "Waiting times are car waiting times at each checkpoint. The Malaysian checkpoint has no cameras: its level is copied from the Singapore side. The drive to and between the checkpoints and the total journey time are not estimated.",
  "pattern_note": null,
  "notice": null
}
```

A pattern-based leg (a departure more than 120 minutes ahead) has this shape. The counts are made up:

```json
{"position": 1, "checkpoint_code": "WOODLANDS", "checkpoint_name": "Woodlands Checkpoint", "country_code": "SG", "is_paired_estimate": false, "source_checkpoint": null, "congestion_level": "MODERATE", "predicted_wait_minutes": null, "wait_unavailable_reason": "not_enough_measured_data", "confidence_level": "LOW", "unavailable_reason": null, "forecast_generated_at": null, "sample_count": 96, "distinct_dates": 8, "is_fallback": false, "wait_sample_count": null, "wait_is_fallback": null}
```

Example (b), demo mode. As (a) with `data_source` `synthetic`, `notice` "Demonstration data - not real traffic", and minutes on the Woodlands leg, for example `"predicted_wait_minutes": 16.6, "wait_unavailable_reason": null, "confidence_level": "UNAVAILABLE"`. When every usable departure has minutes, `ranked_by` is `waiting_time`. The totals stay null with `malaysian_side_no_estimate`. The values are synthetic.

Example (c), demo mode with `travel_mode` `motorcycle`, when the stored order is by car minutes: every leg has null minutes with `travel_mode_not_modelled`, `"recommended_departure_at": null`, `"ranked_by": null`, `"recommendation_unavailable_reason": "ranked_by_car_wait"`, every `is_recommended` false, and `plan_id` given.

### 3.5 J4 `GET /api/v1/journey/analytics`

Query parameters, all required: `crossing`, `direction`, `travel_mode`, as in J1.

Definitions:

- "Observed wait": a row of `wait_observations` with `quality_status` `accepted` (`ground_truth.LABEL_STATUS`, `backend/app/ml/ground_truth.py:37`) and a source allowed for the database mode: `field_timing` and `user_report` in real and test mode, `synthetic` in demo mode (`ground_truth.label_sources_for`, `backend/app/ml/ground_truth.py:88-98`). Each row is one vehicle at one checkpoint (`backend/app/models/ground_truth.py:57`). No row measures a whole journey.
- Dates and hours are Singapore time (`backend/app/ml/day_types.py:73-82`; day bounds `backend/app/ml/ground_truth.py:183-189`).
- Daily window: today and the 6 dates before it. Pattern window: today and the 27 dates before it (P). Comparison window: the daily window.
- Bands by the Singapore hour of `observed_at`: `00_05` hours 0 to 4, `05_10` hours 5 to 9, `10_16` hours 10 to 15, `16_21` hours 16 to 20, `21_24` hours 21 to 23.
- `min_observations` = 30 (P). Same reasoning as the existing `MIN_BUCKETS_PER_FIGURE` ("inconclusive below 30 samples", `backend/app/schemas/analytics.py:48`). A figure below it is still returned, with `low_sample` true.
- `display_basis`: `observed_waits` when at least one leg has `min_observations` or more observed waits in the daily window, for this direction and vehicle. Otherwise `level_fallback`. Reason for the limit: a registered user's single report is accepted automatically (`backend/app/services/observations.py:343-348`). One such report must not switch the whole screen away from the camera figures.
- The level block `level_fallback` is in every answer, never null. So a block without observed waits can show its level figure (D3: "where no waits exist, show level figures").
- Combined mean of a group: the sum of the two legs' means when both legs have at least one observed wait. Otherwise null with the reason `no_observations` (neither leg has one) or `one_side_missing`. It is a sum of two averages, not an average of journeys.
- Group `low_sample`: true when either leg has fewer than `min_observations` waits in the group. A combined figure from 1 + 1 reports is marked.
- Busiest period: the band with the highest combined mean among bands where both legs have at least `min_observations` waits. If no band qualifies: null with the reason `not_enough_observations`.
- `latest_observed_at`: the newest `observed_at` among the counted waits of both legs in the pattern window. `observed_at` is the moment the vehicle joined the queue (`backend/app/models/ground_truth.py:125-127`). A user report may be entered up to 24 hours later (`backend/app/core/config.py:226`), so this time, not the fetch time, tells how fresh the figures are.
- "Measured period": a 5-minute period (`BUCKET_SECONDS` = 300, `backend/app/schemas/analytics.py:34`) for which the cameras gave a level. `level_buckets` counts them. `window_buckets` is the number of 5-minute periods that the group's window holds up to the request time. A share is a share of `level_buckets`. It is not a share of the clock time.
- Means are rounded to one decimal. Shares are rounded to four decimals.

Response 200, `JourneyAnalyticsResponse` (23 keys):

| # | Field | Type | Meaning |
|---|---|---|---|
| 1 | `retrieved_at` | datetime | |
| 2 | `data_source` | `DataSourceName` | `settings.data_source_stamp` |
| 3 | `timezone` | str | `TIMEZONE_NAME` |
| 4 | `crossing` | `Crossing` | |
| 5 | `direction` | `Direction` | |
| 6 | `travel_mode` | `JourneyTravelMode` | |
| 7 | `display_basis` | `observed_waits` or `level_fallback` | which form the charts take |
| 8 | `observation_sources` | list of str | the allowed sources of this database mode |
| 9 | `min_observations` | int | 30 (P) |
| 10 | `daily_start_date` | date | first date of the daily window |
| 11 | `daily_end_date` | date | today |
| 12 | `pattern_start_date` | date | first date of the pattern window |
| 13 | `pattern_end_date` | date | today |
| 14 | `latest_observed_at` | datetime or null | definition above; null when no observed wait lies in the pattern window |
| 15 | `legs` | list of `JourneyAnalyticsLeg`, exactly 2 | travel order |
| 16 | `today` | `JourneyWaitGroup` | `group_key` `today` |
| 17 | `week` | `JourneyWaitGroup` | `group_key` `week`, the whole daily window |
| 18 | `daily` | list of `JourneyWaitGroup`, exactly 7 | oldest first; `group_key` is the date, for example `2026-12-03` |
| 19 | `day_parts` | list of `JourneyWaitGroup`, exactly 5 | band order; `group_key` is the band code; pattern window |
| 20 | `busiest_period` | `JourneyBusiest` | |
| 21 | `checkpoint_comparison` | list of `CheckpointWaitFigure`, exactly 4 | order WOODLANDS, TUAS, JB_CIQ, SECOND_LINK; this direction and vehicle; daily window |
| 22 | `level_fallback` | `JourneyLevelFallback` | always given |
| 23 | `notice` | str or null | `DEMO_NOTICE` when `data_source` is `synthetic` |

The app compares fields 4 to 6 with its current selection before it shows the answer (section 5.3).

`JourneyAnalyticsLeg` (5 keys): `position` (int), `checkpoint_code` (str), `checkpoint_name` (str), `country_code` (`CountryCode`), `has_camera_coverage` (bool).

`WaitFigure` (6 keys): `checkpoint_code` (str), `mean_wait_minutes` (float or null), `min_wait_minutes` (float or null), `max_wait_minutes` (float or null), `observation_count` (int), `low_sample` (bool: `observation_count` is below `min_observations`). The three minute fields are null exactly when the count is 0.

`JourneyWaitGroup` (10 keys):

| # | Field | Type | Meaning |
|---|---|---|---|
| 1 | `group_key` | str | `today`, `week`, a date, or a band code |
| 2 | `start_hour` | int or null | bands only: 0, 5, 10, 16, 21 |
| 3 | `end_hour` | int or null | bands only: 5, 10, 16, 21, 24 |
| 4 | `legs` | list of `WaitFigure`, exactly 2 | travel order |
| 5 | `combined_mean_wait_minutes` | float or null | rule above |
| 6 | `combined_unavailable_reason` | `no_observations`, `one_side_missing` or null | |
| 7 | `min_wait_minutes` | float or null | the smallest single observed wait among both legs: one report at one checkpoint |
| 8 | `max_wait_minutes` | float or null | the largest single observed wait among both legs: one report at one checkpoint |
| 9 | `observation_count` | int | both legs together |
| 10 | `low_sample` | bool | true when either leg has fewer than `min_observations` waits in the group |

Keys 7 and 8 are kept because the owner asked for the minimum and maximum of today. They are single reports, not totals, and the screen labels them "Shortest single report" and "Longest single report" (section 2.3.3).

`JourneyBusiest` (3 keys): `band_code` (str or null), `combined_mean_wait_minutes` (float or null), `unavailable_reason` (`not_enough_observations` or null).

`CheckpointWaitFigure` (8 keys): `checkpoint_code`, `checkpoint_name`, `country_code`, `mean_wait_minutes`, `min_wait_minutes`, `max_wait_minutes`, `observation_count`, `low_sample`. Types as in `WaitFigure`.

`JourneyLevelFallback` (11 keys). All figures are for the camera checkpoint of the crossing and the chosen direction. The existing analytics code already maps a checkpoint without cameras to its paired camera checkpoint (`backend/app/services/analytics.py:440-476`).

| # | Field | Type | Meaning |
|---|---|---|---|
| 1 | `source_checkpoint` | str | `WOODLANDS` or `TUAS` |
| 2 | `min_buckets` | int | `MIN_BUCKETS_PER_FIGURE`, 30 (`backend/app/schemas/analytics.py:48`) |
| 3 | `level_rule` | `LevelRule` | the existing schema (`backend/app/schemas/levels.py:46-52`), built as the existing analytics answer builds it (`backend/app/services/analytics.py:811-820`). It says which rule gave the levels, or that no serving forecaster exists. |
| 4 | `latest_bucket_at` | datetime or null | the start of the newest 5-minute period with camera rows for `source_checkpoint` in the daily window; null when there is none |
| 5 | `today` | `JourneyLevelGroup` | `group_key` `today` |
| 6 | `week` | `JourneyLevelGroup` | `group_key` `week`, the daily window as one group |
| 7 | `daily` | list of `JourneyLevelGroup`, exactly 7 | |
| 8 | `day_parts` | list of `JourneyLevelGroup`, exactly 5 | pattern window |
| 9 | `busiest_period` | `JourneyLevelBusiest` | the band with the highest share among bands that have a share |
| 10 | `checkpoint_comparison` | list of `JourneyLevelCheckpoint`, exactly 2 | WOODLANDS, TUAS; daily window |
| 11 | `note` | str | `ANALYTICS_WAIT_NOTE` (`backend/app/schemas/analytics.py:54-57`) |

`JourneyLevelGroup` (6 keys): `group_key` (str), `start_hour` (int or null), `end_hour` (int or null), `high_or_severe_share` (float 0 to 1, or null), `level_buckets` (int: the measured periods of the group), `window_buckets` (int: the 5-minute periods the group's window holds up to the request time; 288 for a full past day).

`high_or_severe_share` = (periods at HIGH + periods at SEVERE) / `level_buckets`. It is null when `level_buckets` is below `min_buckets`: the existing code withholds the level counts in that case (`backend/app/services/analytics.py:536-578`). A day needs only 30 measured periods (2.5 hours) to get a share, and real collection is patchy (report: two of the last 7 days have no rows, others cover 2 to 11 hours). That is why `level_buckets` and `window_buckets` are both returned and both shown. The mean congestion score is not in this answer.

`JourneyLevelBusiest` (3 keys): `band_code` (str or null), `high_or_severe_share` (float or null), `unavailable_reason` (`not_enough_data`, `no_level_rule` or null).

`JourneyLevelCheckpoint` (5 keys): `checkpoint_code`, `checkpoint_name`, `high_or_severe_share`, `level_buckets`, `window_buckets`.

Without a serving forecaster of this data source (the test database, or after a deactivation) the existing code gives no level at all (`_serving_context` returns None, `backend/app/services/analytics.py:414-438`; `with_levels` false, `:549`). Then every share is null, every `level_buckets` is 0, `level_rule` says so, and `busiest_period.unavailable_reason` is `no_level_rule`, not `not_enough_data`.

How it is built:

- Observed waits: one new read in a new repository `backend/app/repositories/wait_analytics_reads.py`. The rows are grouped and averaged in Python in the service `backend/app/services/journey_analytics.py`.

```sql
-- accepted_waits(session, *, location_ids, direction, travel_mode, sources, start, end)
SELECT location_id, observed_at, wait_minutes
FROM wait_observations
WHERE quality_status = 'accepted'
  AND source = ANY(:sources)
  AND location_id = ANY(:location_ids)               -- the four checkpoints
  AND direction = :direction
  AND travel_mode = :travel_mode
  AND observed_at >= :start AND observed_at < :end   -- the pattern window
ORDER BY observed_at, id;
```

- The index `ix_wait_observations_location_direction_observed` serves this read (`backend/app/models/ground_truth.py:56-118`). The existing `label_rows` (`backend/app/repositories/wait_observations.py:427-469`) is not reused: it cannot filter by checkpoint, direction or vehicle.
- Level block: one new public function in `backend/app/services/analytics.py`, for example `journey_level_figures(session, *, checkpoint_code, direction, now, data_source)`. It takes one analytics slot exactly as `_analytics` does (`backend/app/services/analytics.py:693-721`) and answers 503 when none is free. Inside, it reuses the existing grouping `_pair_analytics` (`:581-687`), which accepts any `group_spans` and any `classify` function: one call grouped by day, one by the five bands, one with a single 7-day group, and one per camera checkpoint for the comparison. No new `AnalyticsKind` is added, so the kind pins and `ANALYTICS_DEFAULT_DAYS` (`backend/app/schemas/analytics.py:37-47`) stay untouched.
- `latest_bucket_at` needs no new read. `_pair_analytics` calls `classify(bucket_start)` once for every 5-minute period with rows, in time order (`:581-687`). The `classify` function that `journey_level_figures` passes in remembers the newest start it saw.
- `window_buckets` is arithmetic on the window bounds and the request time, done in the backend. No read.
- The slot is taken on every request, because the level block is in every answer. The observed-wait read is one indexed query.

Example (a), real mode today (`display_basis` `level_fallback`; the real database has 0 observed waits). Illustrative shape for a request at 14:05 Singapore time. Shares and counts are made up. Lists are cut short here and marked in brackets. The real answer has 7, 5, 4 and 2 entries as stated above.

```json
{
  "retrieved_at": "2026-12-09T06:05:00Z",
  "data_source": "real",
  "timezone": "Asia/Singapore",
  "crossing": "CAUSEWAY",
  "direction": "SG_TO_MY",
  "travel_mode": "car",
  "display_basis": "level_fallback",
  "observation_sources": ["field_timing", "user_report"],
  "min_observations": 30,
  "daily_start_date": "2026-12-03",
  "daily_end_date": "2026-12-09",
  "pattern_start_date": "2026-11-12",
  "pattern_end_date": "2026-12-09",
  "latest_observed_at": null,
  "legs": [
    {"position": 1, "checkpoint_code": "WOODLANDS", "checkpoint_name": "Woodlands Checkpoint", "country_code": "SG", "has_camera_coverage": true},
    {"position": 2, "checkpoint_code": "JB_CIQ", "checkpoint_name": "Bangunan Sultan Iskandar (Johor Bahru CIQ)", "country_code": "MY", "has_camera_coverage": false}
  ],
  "today": {
    "group_key": "today", "start_hour": null, "end_hour": null,
    "legs": [
      {"checkpoint_code": "WOODLANDS", "mean_wait_minutes": null, "min_wait_minutes": null, "max_wait_minutes": null, "observation_count": 0, "low_sample": true},
      {"checkpoint_code": "JB_CIQ", "mean_wait_minutes": null, "min_wait_minutes": null, "max_wait_minutes": null, "observation_count": 0, "low_sample": true}
    ],
    "combined_mean_wait_minutes": null, "combined_unavailable_reason": "no_observations",
    "min_wait_minutes": null, "max_wait_minutes": null, "observation_count": 0, "low_sample": true
  },
  "week": {"group_key": "week", "start_hour": null, "end_hour": null, "legs": ["(two WaitFigure entries as in today)"], "combined_mean_wait_minutes": null, "combined_unavailable_reason": "no_observations", "min_wait_minutes": null, "max_wait_minutes": null, "observation_count": 0, "low_sample": true},
  "daily": ["(seven groups, group_key 2026-12-03 to 2026-12-09, all with count 0)"],
  "day_parts": ["(five groups, group_key 00_05 to 21_24, all with count 0)"],
  "busiest_period": {"band_code": null, "combined_mean_wait_minutes": null, "unavailable_reason": "not_enough_observations"},
  "checkpoint_comparison": ["(four CheckpointWaitFigure entries, all with count 0)"],
  "level_fallback": {
    "source_checkpoint": "WOODLANDS",
    "min_buckets": 30,
    "level_rule": "(a LevelRule object, as in the existing analytics answers)",
    "latest_bucket_at": "2026-12-09T06:00:00Z",
    "today": {"group_key": "today", "start_hour": null, "end_hour": null, "high_or_severe_share": 0.25, "level_buckets": 160, "window_buckets": 169},
    "week": {"group_key": "week", "start_hour": null, "end_hour": null, "high_or_severe_share": 0.31, "level_buckets": 1500, "window_buckets": 1897},
    "daily": [
      {"group_key": "2026-12-03", "start_hour": null, "end_hour": null, "high_or_severe_share": 0.3, "level_buckets": 280, "window_buckets": 288},
      {"group_key": "2026-12-04", "start_hour": null, "end_hour": null, "high_or_severe_share": null, "level_buckets": 12, "window_buckets": 288}
    ],
    "day_parts": [
      {"group_key": "00_05", "start_hour": 0, "end_hour": 5, "high_or_severe_share": 0.02, "level_buckets": 1100, "window_buckets": 1680},
      {"group_key": "16_21", "start_hour": 16, "end_hour": 21, "high_or_severe_share": 0.62, "level_buckets": 1200, "window_buckets": 1620}
    ],
    "busiest_period": {"band_code": "16_21", "high_or_severe_share": 0.62, "unavailable_reason": null},
    "checkpoint_comparison": [
      {"checkpoint_code": "WOODLANDS", "checkpoint_name": "Woodlands Checkpoint", "high_or_severe_share": 0.31, "level_buckets": 1500, "window_buckets": 1897},
      {"checkpoint_code": "TUAS", "checkpoint_name": "Tuas Checkpoint", "high_or_severe_share": 0.12, "level_buckets": 1480, "window_buckets": 1897}
    ],
    "note": "(the text of ANALYTICS_WAIT_NOTE)"
  },
  "notice": null
}
```

Example (b), demo mode after the feed of section 4 runs (`display_basis` `observed_waits`). Illustrative shape. Every value is synthetic or made up. Only the parts that differ from (a) are shown.

```json
{
  "data_source": "synthetic",
  "display_basis": "observed_waits",
  "observation_sources": ["synthetic"],
  "latest_observed_at": "2026-12-09T05:40:00Z",
  "today": {
    "group_key": "today", "start_hour": null, "end_hour": null,
    "legs": [
      {"checkpoint_code": "WOODLANDS", "mean_wait_minutes": 21.0, "min_wait_minutes": 4.0, "max_wait_minutes": 61.0, "observation_count": 56, "low_sample": false},
      {"checkpoint_code": "JB_CIQ", "mean_wait_minutes": 13.5, "min_wait_minutes": 5.5, "max_wait_minutes": 40.0, "observation_count": 54, "low_sample": false}
    ],
    "combined_mean_wait_minutes": 34.5, "combined_unavailable_reason": null,
    "min_wait_minutes": 4.0, "max_wait_minutes": 61.0, "observation_count": 110, "low_sample": false
  },
  "daily": [
    {"group_key": "2026-12-03", "start_hour": null, "end_hour": null, "legs": ["(two WaitFigure entries)"], "combined_mean_wait_minutes": 33.0, "combined_unavailable_reason": null, "min_wait_minutes": 3.5, "max_wait_minutes": 58.0, "observation_count": 190, "low_sample": false}
  ],
  "busiest_period": {"band_code": "16_21", "combined_mean_wait_minutes": 44.0, "unavailable_reason": null},
  "level_fallback": "(given as in (a), with the synthetic camera levels of the demo database)",
  "notice": "Demonstration data - not real traffic"
}
```

With `travel_mode=bus` on the demo database there are no observed waits (the demo has no bus rows). The answer then has `display_basis` `level_fallback`, as in (a) but with `data_source` `synthetic`.

---

## 4. Demo synthetic-wait feed (D3, B4)

### 4.1 What exists

- The demo waits were made by `generate_waits_for_day(seed, region, local_day)` (`backend/app/demo/generator.py:272-298`): a Poisson number of waits per day (mean 40, `:68`), between 05:00 and 23:00, car or motorcycle, with `wait = 5.0 + 1.5 * total_vehicle_count + noise`, cut to 0 to 600. The vehicle count comes from `generate_bucket(seed, region, bucket_start)` (`:222-263`). Each call has its own random stream built from the seed (`:134-135`).
- There are four demo regions, all on the Singapore side: Woodlands and Tuas, each in both directions (`backend/app/demo/regions.py:45-52`).
- Loading the demo data replaces all synthetic waits: `replace_synthetic_waits` deletes every synthetic row and inserts the new ones (`backend/app/repositories/wait_observations.py:523-570`). Its first action is the database guard `assert_synthetic_writes_allowed`.
- The guard asks the database for its own name and raises unless it is the demo or the test database (`backend/app/repositories/provenance.py:38-40`, `:63-70`).
- The demo worker runs only in demo mode (`backend/app/workers/demo_worker.py:343-347`), runs the database guard (`:349`), holds an advisory lock so that only one worker runs (`:75`, `:173-195`), reads the seed from the bundle manifest (`:223-234`), and on each pass feeds synthetic traffic and then forecasts (`:87-148`, `:281-303`). Today it adds no wait (`:9-11`).
- A synthetic wait row must have no user and no review time (`backend/app/models/ground_truth.py:56-118`). The table has no unique key for such rows, so the writer itself must prevent duplicates.

### 4.2 Design

New module `backend/app/demo/wait_feed.py` (pure generation), new repository `backend/app/repositories/synthetic_wait_feed.py` (database), and one new step in the demo worker pass, after the traffic feed.

Series. 16 series: four checkpoints, two directions, two vehicles (car, motorcycle). No bus (D3). Series index = checkpoint index x 4 + direction index x 2 + vehicle index, with the orders WOODLANDS, TUAS, JB_CIQ, SECOND_LINK; SG_TO_MY, MY_TO_SG; car, motorcycle.

Traffic source of a series: the demo region of the camera checkpoint of the same crossing, same direction. So JB_CIQ uses the Woodlands region and SECOND_LINK uses the Tuas region (pairs: `database/seed.sql:89-90`). The Malaysian-side waits are invented from Singapore-side synthetic traffic. They are not a model of the Malaysian side. The module's docstring must say so, and the About sheet says so (A8).

Time slots. 30 minutes, slot index = Unix seconds // 1800. Around the clock.

Random stream of one series and slot: `numpy.random.SeedSequence([seed, 3, series_index, slot_index])`. Stream id 3 is new; 1 and 2 are taken (`backend/app/demo/generator.py:134-135`). So the rows of a slot depend only on the seed, the series and the slot. Running twice gives the same rows.

Rows of one series and slot:

1. Count: Poisson with mean 2.0 for car and 1.0 for motorcycle (P, invented).
2. Time of each row: slot start plus a uniform offset inside the slot, whole seconds.
3. Minutes: `5.0 + 1.5 * total_vehicle_count + normal(0, 4)`, the same formula as `generate_waits_for_day`, with the vehicle count of the 5-minute bucket that contains the time. For motorcycle the result is multiplied by 0.6 (P, invented). Cut to 0 to 600. Rounded as the existing function rounds.
4. Columns: `source` `synthetic`, `quality_status` `accepted`, `user_id` NULL, `reviewed_at` NULL, `cleared_at` NULL, `quality_notes` `generated:demo_feed_v1`.

The marker `generated:demo_feed_v1` starts with the existing note `generated` (`ground_truth.NOTE_GENERATED`, `backend/app/ml/ground_truth.py:64`) and tells feed rows from loaded rows.

The invented values (2.0, 1.0, 0.6) are module constants with a comment "invented for the demonstration". By arithmetic they give about 1,150 rows per day over all series. This is not a measurement.

Where the feed starts. There is no fixed start date in the code. A fixed date (25 November 2026) is right only for today's bundle. A demo reset generates waits up to yesterday by default (`backend/app/demo/reset.py:279-282`, `backend/app/demo/generator.py:727-742`) and the loader replaces every synthetic wait with them, feed rows included (`backend/app/repositories/wait_observations.py:523-570`). A feed that then filled again from 25 November would put its rows on top of the freshly loaded rows of Woodlands and Tuas for the same days. Counts would double and each mean would mix two generators. So:

- `FEED_START` = 00:00 Singapore time of the day after the bundle's last day. The bundle's last day is `end_date` of the generator manifest (`backend/app/demo/generator.py:463-467`), the same manifest the worker already reads for the seed (`backend/app/workers/demo_worker.py:223-234`). A new function `read_bundle_end(bundle_dir) -> date` reads it; `read_seed` is not changed. Today the manifest has `end_date` 2026-11-24 (report), so `FEED_START` is 25 November 2026, 00:00 Singapore time. This is the one-time gap fill of D3. It needs no separate command.
- The database is asked as well, per series, so that a manifest that does not match the database can still not cause an overlap.

The worker step `run_wait_feed_once(session_factory, *, seed, bundle_end_date, now, max_slots)`:

1. One read: the newest `observed_at` of the synthetic waits of each series (same checkpoint, direction and vehicle; any `quality_notes`, so loaded rows count too).
2. For each of the 16 series, the first slot to write is the slot after the one that holds that newest row, but not before `FEED_START`. A series with no synthetic row starts at `FEED_START`.
3. The last slot to write is the last slot that ended at or before `now`. No row is ever in the future.
4. At most `WAIT_FEED_MAX_SLOTS` = 336 slots (7 days) per series and pass (P). A long gap is filled over several passes. The traffic feed has the same kind of cap (`backend/app/workers/demo_worker.py:76`).
5. Insert the rows of all series for these slots in one transaction. The worker commits, as it does for the traffic feed.

Why this cannot duplicate: a pass writes whole slots of a series in one transaction, and the next pass starts that series after its newest row. Slots without rows at the end of a pass are generated again next time and give no rows again, because the stream is fixed by seed, series and slot.

After a demo reload (`replace_synthetic_waits`) the feed rows are gone and the bundle rows are new. The manifest then names the new last day, and each series continues after the bundle's last row. Loaded rows and feed rows never cover the same slot.

Place in the worker pass. `run_wait_feed_once` is called in `_run_logged` (`backend/app/workers/demo_worker.py:281-303`) after a successful traffic feed and before `forecast_job`, in its own `try`/`except`. A failure of the wait feed is logged. It does not change the return value and never skips the forecast: the minutes on Home must not stop because the analytics feed failed. `run_feed_once` is not changed: a test pins that it changes `traffic_records` only (`backend/tests/test_demo_worker.py:308-325`).

### 4.3 Safety guards

| # | Guard | Where |
|---|---|---|
| G1 | The worker exits unless the database mode is `demo`. | existing, `backend/app/workers/demo_worker.py:343-347` |
| G2 | The worker's database guard. | existing, `:349` |
| G3 | One worker at a time (advisory lock). | existing, `:75`, `:173-195` |
| G4 | The first statement of the new insert function is `provenance_repo.assert_synthetic_writes_allowed(session)`. It raises on any database other than the demo database or the test database (`causeway_traffic_test`, admitted for the rolled-back tests only). This guard is what protects the real database. | new code, existing guard `backend/app/repositories/provenance.py:38-40`, `:63-70` |
| G5 | The insert function has no `source`, `quality_status` or `quality_notes` parameter. It always writes `synthetic`, `accepted` and the marker. | new code |
| G6 | The generation code lives in `app.demo` and the step in `app.workers`. The API process may load neither (`FORBIDDEN_MODULES`, `backend/tests/test_api_phase8_imports.py:68-110`). The new repository `app.repositories.synthetic_wait_feed` is not covered by that list today, so it is added to `FORBIDDEN_MODULES` in the same file, as was done for `app.repositories.historical_patterns` (`:108`). Then no API module can load the insert function, and no HTTP request can start the feed. Test BD-10. | existing test, one new list entry (owner: Backend-A, with the count pins) |
| G7 | The seed comes from the bundle manifest. | existing, `backend/app/workers/demo_worker.py:223-234` |
| G8 | The real database's provenance check still fails on any synthetic row. | existing, `backend/app/demo/provenance_check.py:44-60` |

No agent of this work runs the worker or writes to a database. The owner starts the demo worker.

### 4.4 Known effects

- The Malaysian-side demo rows end on 31 October (report). The feed starts on 25 November for every series (the day after the bundle's last day, section 4.2). The Malaysian series keep a gap from 1 to 24 November. The 28-day pattern window therefore rests on fewer days for the Malaysian leg until 22 December. See open question Q4.
- A later retraining of the demo model would read the feed rows as labels, because `synthetic` is the label source of demo mode (`backend/app/ml/ground_truth.py:88-98`).
- The observed demo waits (this feed) and the forecast demo minutes (the demo model) are two separate synthetic sources. They can show different sizes. Both are labelled synthetic.

---

## 5. Flutter architecture

### 5.1 New files

| File | Content | Owner |
|---|---|---|
| `lib/models/journey_models.dart` | Models of J1, J2, J3 and `JourneyPlanRequest` | Flutter-A |
| `lib/models/journey_analytics_models.dart` | Models of J4 | Flutter-A |
| `lib/services/journey_api.dart` | `JourneyApi` | Flutter-A |
| `lib/providers/journey_selection_provider.dart` | `JourneySelection`, `journeySelectionProvider` | Flutter-A |
| `lib/core/journey.dart` | Pure helpers: crossing to checkpoint codes, travel order | Flutter-A |
| `lib/widgets/glass/glass_dropdown.dart` | `GlassDropdown<T>` | Flutter-A |
| `lib/widgets/journey/journey_selection_panel.dart` | `JourneySelectionPanel` | Flutter-A |
| `lib/widgets/journey/checkpoint_waiting_card.dart` | `CheckpointWaitingCard`, `WaitingCardData` | Flutter-A |
| `lib/widgets/journey/total_waiting_time_card.dart` | `TotalWaitingTimeCard` | Flutter-A |
| `lib/widgets/journey/about_figures_sheet.dart` | `AboutFiguresSheet` | Flutter-A |
| `lib/core/request_part.dart` | `RequestPart<T>`, `RequestOutcome<T>`, `captureRequest()`: the public copy of `_Part`, `_Outcome` and `_capture` of `lib/features/home/home_screen.dart:495-536`, plus `reset()` for a selection change | Flutter-A |
| `lib/widgets/journey/waiting_time_forecast_chart.dart` | `WaitingTimeForecastChart` | Flutter-B |
| `lib/widgets/journey/weather_holiday_summary.dart` | `WeatherHolidaySummary` | Flutter-B |
| `lib/features/overview/overview_screen.dart` | `OverviewScreen` (the old Home, moved) | Flutter-B |
| `lib/features/overview/overview_panels.dart` | The old `dashboard_panels.dart`, moved | Flutter-B |
| `lib/widgets/journey/analytics_summary_card.dart` | `AnalyticsSummaryCard` | Flutter-C |
| `lib/widgets/journey/weekly_waiting_time_chart.dart` | `WeeklyWaitingTimeChart` | Flutter-C |
| `lib/widgets/journey/peak_hour_bar_chart.dart` | `PeakHourBarChart` | Flutter-C |
| `lib/widgets/journey/checkpoint_comparison_chart.dart` | `CheckpointComparisonChart` | Flutter-C |
| `lib/features/analytics/waiting_analytics_screen.dart` | `WaitingAnalyticsScreen` | Flutter-C |
| `lib/features/planner/journey_planner_screen.dart` | `JourneyPlannerScreen` | Flutter-D |
| `lib/features/planner/journey_plan_view.dart` | The answer view with the later-departures table | Flutter-D |

### 5.2 Changed and moved files

| File | Change | Owner |
|---|---|---|
| `lib/features/home/home_screen.dart` | Moved to `lib/features/overview/overview_screen.dart`, class renamed `OverviewScreen`. Changes there: app bar title "All checkpoints" with a back arrow; no greeting header; no `AppTopActions` (`:229`); no alert check; it may keep its private `_Part` copy or use the shared `RequestPart` (Flutter-B decides); page keys renamed from `home.` to `overview.` (`home.refresh`, `home.trafficError`, `home.forecastError`, `home.levelRule`, `home.model`, `lib/features/home/home_screen.dart:236-388`). Then a new `home_screen.dart` is written for the new Home. | Flutter-B |
| `lib/features/home/dashboard_panels.dart` | Moved to `lib/features/overview/overview_panels.dart`. Keys `home.map`, `home.openMap`, `home.ai`, `home.ai.*`, `home.openPredictions` (`:145-380`) become `overview.*`. The two buttons use `context.push` instead of `context.go` (`:156`, `:381`). The greeting header (`:59`) is no longer built. | Flutter-B |
| `lib/features/home/checkpoint_summary_card.dart` | Not changed. It stays where it is and keeps its keys. The Phase 10 marker scheme reads its `home.dir.*` sections (`integration_test/p10_steps.dart:155-174`). | none |
| `lib/features/home/alert_check.dart` | Not changed. Called by the new Home. | none |
| `lib/core/labels.dart` | `levelLabel('HIGH')` returns "Heavy" (`:19-20`). `checkpointLabel`: `JB_CIQ` "Johor Bahru CIQ (BSI)", `SECOND_LINK` "Sultan Abu Bakar Complex (KSAB)" (`:60-63`). New `checkpointShortLabel(code)`: "Woodlands", "Tuas", "BSI", "KSAB". `confidenceLabel` is not changed (`:28-41`): confidence HIGH stays "High". | Flutter-A |
| `lib/core/texts.dart` | New `AppTexts` entries for every string of section 2. No existing text is removed. | Flutter-A |
| `lib/features/notifications/alert_settings_screen.dart` | The level word "High" in the sentence at `:267` becomes "Heavy". The sentence is pinned by `test/account/alert_settings_test.dart:188-191`, which changes with it. | Flutter-A |
| `lib/models/api_codes.dart` | New `Crossings` (`CAUSEWAY`, `SECOND_LINK`) and `kJourneyTravelModes` (car, motorcycle, bus). The line `all = [car, motorcycle, bus, other];` (`:65-71`) must keep its exact text; a test pins it. | Flutter-A |
| `lib/providers/api_providers.dart` | New `journeyApiProvider` (pattern `:15-45`). | Flutter-A |
| `lib/services/key_value_store.dart` | Doc comment (`:3-5`) extended: the store also holds display choices that are not personal data (theme, journey selection). No code change. | Flutter-A |
| `lib/routing/routes.dart` | New constants `overview` (`/overview`), `plannerCompare` (`/planner/compare`), `settingsAdvancedAnalytics` (`/settings/advanced-analytics`). | Flutter-A |
| `lib/routing/app_shell.dart` | Four tabs (`:25-41`). `kSettingsBranch = 3` (`:44`). `nav.theme` removed (`:243-253`). The guard of `_select` (`:54-64`) is kept. The bell (`:236-241`) gets the same check: while `reportSendingProvider` is true it does nothing, because `context.go` to `/settings/alerts` would remove the report screen. The avatar's branch for "no shell above" (`:264-268`) gets the check too: while a report is being sent it goes to `AppRoutes.settingsReport`, not to `AppRoutes.settings`. After this work no screen outside the shell shows the avatar, so this branch is a safety net. | Flutter-A |
| `lib/routing/app_router.dart` | Section 5.5. | Flutter-A |
| `lib/features/settings/settings_screen.dart` | Title "Profile" (`:140`). New tile `settings.advancedAnalytics`. | Flutter-A |
| `lib/features/analytics/analytics_screen.dart` | Title "Advanced analytics" only. | Flutter-A |
| `lib/features/map/map_screen.dart`, `lib/features/predictions/predictions_screen.dart` | A back arrow as `leading` that pops, or goes to `/home` when nothing is below. `AppTopActions` is removed from both (`map_screen.dart:90`, `predictions_screen.dart:73`), as on `/checkpoint/:code`, which has none (`lib/features/traffic/checkpoint_detail_screen.dart:251-259`). Nothing else. | Flutter-A |
| `lib/features/planner/planner_screen.dart` | Not changed. Routed at `/planner/compare`. | none |
| `lib/features/planner/plan_answer_view.dart`, `plan_history_screen.dart`, `plan_detail_screen.dart` | Not changed. | none |
| `integration_test/p10_steps.dart` | `p10PrintHomeMarkers` opens "All checkpoints" (`home.openOverview`) if it is not open, reads the four sections and does NOT go back (`:155-174`): the test that calls it scrolls to and taps `home.dir.WOODLANDS.SG_TO_MY` right after (`integration_test/p10_e2e_test.dart:56-67`). A new step `p10BackToHome` pops to Home; the tests call it before `p10ExpectTestServer`. `p10ExpectTestServer` is unchanged: the avatar keeps the key `nav.settings` (`:181-194`) and is tapped on Home. | Flutter-A |

### 5.3 Providers and types

```dart
// lib/providers/journey_selection_provider.dart
class JourneySelection {
  const JourneySelection({required this.travelMode, required this.direction, required this.crossing});
  final String travelMode; // 'car' | 'motorcycle' | 'bus'
  final String direction;  // 'SG_TO_MY' | 'MY_TO_SG'
  final String crossing;   // 'CAUSEWAY' | 'SECOND_LINK'
  JourneySelection copyWith({String? travelMode, String? direction, String? crossing});
  // operator == and hashCode over the three fields
}

class JourneySelectionState {
  const JourneySelectionState({required this.value, required this.isStored});
  final JourneySelection value; // the stored value, or the default when nothing is stored
  final bool isStored;          // false on first run: the panel then opens expanded (2.1)
}

const String kJourneySelectionKey = 'ui.journey_selection';
const JourneySelection kDefaultJourneySelection =
    JourneySelection(travelMode: 'car', direction: 'SG_TO_MY', crossing: 'CAUSEWAY');

// null until the store has been read
final journeySelectionProvider =
    NotifierProvider<JourneySelectionSetting, JourneySelectionState?>(JourneySelectionSetting.new);

class JourneySelectionSetting extends Notifier<JourneySelectionState?> {
  @override JourneySelectionState? build();    // null now; the stored value or the default when read
  Future<void> set(JourneySelection value);    // state first (isStored true), then save; a failed save is ignored
}
```

Loading rule. The provider does NOT copy `ThemeModeSetting` here. That class returns a default at once and sets the saved value a moment later (`lib/providers/theme_mode_provider.dart:18-29`; the store read is async, `lib/services/key_value_store.dart:20`). For the selection this would be a race: Home starts its first request in `initState` (`lib/features/home/home_screen.dart:61`) with the default journey; the saved selection arrives right after; Home's single-flight refresh (`:131`, `_running ??= _load()`) swallows the reload; and the default journey's figures stay under the saved selection until the next 60-second tick. So:

- The state is null until the stored value has been read. A read error or a value that does not parse gives the default with `isStored` false.
- A screen sends no journey request while the state is null. It shows its skeletons.

Stored form: one string `travelMode|direction|crossing`, for example `car|SG_TO_MY|CAUSEWAY`, in the existing `KeyValueStore` (`lib/services/key_value_store.dart:6-10`, provider `lib/providers/core_providers.dart:32-34` (report)). A value that does not parse into three known codes is ignored. The stored string is not JSON, so it adds no key to the Phase 10 field check.

Consistency rule for the three screens (Home, Analytics, Planner). The tabs stay alive in the indexed stack, so a hidden tab must follow a change made on another tab. Each screen listens to `journeySelectionProvider` with `ref.listen`. On a change it:

1. resets its draft to the new value;
2. clears its journey parts with `RequestPart.reset()` (shown = null, error = null, so skeletons show). No answer of another selection stays on screen;
3. reloads. If a load is running, its result is dropped and one more load follows. A hidden tab reloads when it is shown again.

An answer is shown only when its echoed `crossing`, `direction` and `travel_mode` (J1 fields 5 to 7, J4 fields 4 to 6, J3 fields 3 to 5) equal the current selection. This closes the second gap: the existing per-request state keeps "the previous answer" after a network failure without looking at the query (`lib/features/home/home_screen.dart:521-530`). After a change from Woodlands to Tuas with a failed request it would show the Woodlands cards as "old data" under a panel that says Tuas. With `reset()` on every change and the echo check, a failed request after a change gives the error state. The client's own cache is keyed by the query (`lib/services/api_client.dart:185`), so an old answer of the same selection can still be shown as old data.

```dart
// lib/core/request_part.dart: the public copy of home_screen.dart:495-536
Future<RequestOutcome<T>> captureRequest<T>(Future<Fetched<T>> Function() call);
class RequestPart<T> {
  Fetched<T>? shown;
  AppError? error;
  bool get pending;                      // nothing received yet and no error yet
  void apply(RequestOutcome<T> outcome); // the two cases of _Part.apply, unchanged
  void reset();                          // new: shown = null, error = null
}
```

```dart
// lib/core/journey.dart: static mapping only, no figures
String sgCheckpointOf(String crossing);   // CAUSEWAY -> WOODLANDS, SECOND_LINK -> TUAS
String myCheckpointOf(String crossing);   // CAUSEWAY -> JB_CIQ,   SECOND_LINK -> SECOND_LINK
String crossingOfCheckpoint(String code); // the reverse, for the dropdown sync
```

The app uses these for the dropdown texts and the folded selection line only. The order and names of the legs on cards and charts come from the API answer.

Other providers: `journeyApiProvider` (`Provider<JourneyApi>`). The existing `refreshIntervalsProvider` (`lib/providers/ui_providers.dart:9-21`) keeps driving the Home timer; the overview page uses the same `home` interval. No screen state is put into a global provider: each screen keeps its `RequestPart<T>` fields, as Home keeps its `_Part<T>` fields today.

### 5.4 Models and the Phase 10 rules

Rules (taken from the existing models, for example `lib/models/prediction_models.dart:9-32`, `:150-180`):

1. One Dart class per API schema. A doc comment directly above the class names the API schema and its key count: `/// JourneyLeg (12 keys).`
2. `fromJson` reads every key exactly once with a function of `lib/core/json_read.dart` (`readString`, `readStringOrNull`, `readInt`, `readIntOrNull`, `readDouble`, `readDoubleOrNull`, `readBool`, `readBoolOrNull`, `readUtc`, `readUtcOrNull`, `readMap`, `readMapOrNull`, `readList`, `readStringList`; `:20-167`). The key is a string literal. The order follows the API order.
3. A nullable nested object uses the `_mapOrNull` pattern (`lib/models/prediction_models.dart:166`, `:207-211`).
4. Dates without a time are read as strings. The app does not do date arithmetic on them. Five keys have the API type `date`: `JourneyContextResponse.local_date` and `JourneyAnalyticsResponse.daily_start_date`, `daily_end_date`, `pattern_start_date`, `pattern_end_date`. The field check reports an API date kept as text unless it is listed (`scripts/p10_fields/compare.py:299-304`). So each of the five gets an entry under `TEXT_ON_PURPOSE` in `scripts/p10_fields/pins.json`, with the reason used for `AnalyticsResponse.start_date` (`pins.json:32-58`). The `group_key` of a daily group is typed `str` in the API and needs no entry.
5. A request body class has `toJson()` that always sends every key, nulls included (`lib/models/planner_models.dart:6-36`). It is added to `WRITERS` in `scripts/p10_fields/pins.json:19-24`.
6. `serving_model` reuses the existing `ServingModel` (`lib/models/prediction_models.dart:9-32`). `level_rule` reuses the existing `LevelRule` (`lib/models/traffic_models.dart:82`).
7. No key is optional. Every API key is required (section 3.1), and no new model accepts null for a key the API never sends as null. Then the check needs no new `LENIENT` entry.

| Dart class | API schema | Keys |
|---|---|---|
| `JourneyEstimate` | `JourneyEstimateResponse` | 12 |
| `JourneyLeg` | `JourneyLeg` | 12 |
| `JourneyMeasured` | `JourneyMeasured` | 4 |
| `JourneyHorizon` | `JourneyHorizon` | 8 |
| `JourneyTotal` | `JourneyTotal` | 3 |
| `JourneyContext` | `JourneyContextResponse` | 8 |
| `JourneyWeather` | `JourneyWeather` | 9 |
| `JourneyHoliday` | `JourneyHoliday` | 6 |
| `JourneyPlan` | `JourneyPlanResponse` | 17 |
| `JourneyDeparture` | `JourneyDeparture` | 7 |
| `JourneyPlanLeg` | `JourneyPlanLeg` | 17 |
| `JourneyPlanRequest` (written) | `JourneyPlanRequest` | 4 |
| `JourneyAnalytics` | `JourneyAnalyticsResponse` | 23 |
| `JourneyAnalyticsLeg` | `JourneyAnalyticsLeg` | 5 |
| `WaitFigure` | `WaitFigure` | 6 |
| `JourneyWaitGroup` | `JourneyWaitGroup` | 10 |
| `JourneyBusiest` | `JourneyBusiest` | 3 |
| `CheckpointWaitFigure` | `CheckpointWaitFigure` | 8 |
| `JourneyLevelFallback` | `JourneyLevelFallback` | 11 |
| `JourneyLevelGroup` | `JourneyLevelGroup` | 6 |
| `JourneyLevelBusiest` | `JourneyLevelBusiest` | 3 |
| `JourneyLevelCheckpoint` | `JourneyLevelCheckpoint` | 5 |

Sum of this table: 21 read classes with 183 keys read (J1 39, J2 23, J3 41, J4 80), and 4 keys written.

### 5.5 API service, router

```dart
// lib/services/journey_api.dart
class JourneyApi {
  JourneyApi(this._client);

  // GET /journey/estimate, public, cached (pattern: PredictionsApi.current)
  Future<Fetched<JourneyEstimate>> estimate({
    required String crossing, required String direction, required String travelMode});

  // GET /journey/context, public, cached
  Future<Fetched<JourneyContext>> context();

  // POST /journey/plan, token required, never cached (pattern: PlannerApi.recommend)
  Future<Fetched<JourneyPlan>> plan(JourneyPlanRequest request);

  // GET /journey/analytics, public, cached, receiveTimeout ApiTimeouts.analyticsReceive
  Future<Fetched<JourneyAnalytics>> analytics({
    required String crossing, required String direction, required String travelMode});
}
```

Patterns: `lib/services/predictions_api.dart` (`getCached`), `lib/services/planner_api.dart` (`postJson` with `AuthMode.required`, then `parseAnswer`), `lib/services/analytics_api.dart` (the longer timeout, `lib/config/api_config.dart:157`). Query names are exactly `crossing`, `direction`, `travel_mode`. The cache key contains the query (`lib/services/api_client.dart:185`), so each selection has its own saved answer.

Router after the change (`lib/routing/app_router.dart:95-187` today):

| Kind | Path | Screen |
|---|---|---|
| Top level (no bottom bar) | `/checkpoint/:code` | existing |
| Top level | `/map` | `MapScreen` |
| Top level | `/predictions` | `PredictionsScreen` |
| Top level | `/overview` | `OverviewScreen` |
| Branch 0 | `/home` | `HomeScreen` (new) |
| Branch 1 | `/analytics` | `WaitingAnalyticsScreen` |
| Branch 2 | `/planner` | `JourneyPlannerScreen` |
| Branch 2 child | `/planner/history`, `/planner/plan/:planId` | existing |
| Branch 2 child | `/planner/compare` | `PlannerScreen` (old) |
| Branch 3 | `/settings` | `SettingsScreen` |
| Branch 3 child | `/settings/preferences`, `/settings/alerts`, `/settings/about`, `/settings/report` | existing |
| Branch 3 child | `/settings/advanced-analytics` | `AnalyticsScreen` (old) |

- The tab index equals the branch index for all four tabs. `selected` at `lib/routing/app_shell.dart:71` is then never null.
- The pushed pages are opened with `context.push`, so the Home tab stays below them and its 60-second timer pauses while they cover it, as it does under `/checkpoint/:code` today (`lib/features/home/home_screen.dart:64-123`).
- RP10-9. The guard asks nothing. While a report is being sent, a second tap on the selected Profile tab or on the avatar does nothing; a change to another tab is allowed and the report screen stays alive (`_select`, `lib/routing/app_shell.dart:54-64`; avatar handler `:255-275`). Both stay.
- Why the pushed top-level pages have no bell and no avatar. Outside the shell the avatar handler finds no `StatefulNavigationShell` and falls back to `context.go(AppRoutes.settings)` without the guard (`lib/routing/app_shell.dart:264-268`). That resets the Profile branch and removes a report screen that still waits for the server's answer. Today every screen with `AppTopActions` is inside the shell, so this path is never taken. With `/map`, `/predictions` and `/overview` outside the shell it would be: Profile, Report, Send (pending), Home tab, "Live cameras", avatar. So these three pages show the back arrow only. The bell has the same unguarded reset today (`:240`); it gets the guard (section 5.2).
- `/planner/compare` and `/settings/advanced-analytics` are children of a tab branch. They keep the header.
- The avatar keeps its key `nav.settings`. The Profile tab has the key `nav.profile`. Reason: existing tests and the Phase 10 steps tap `nav.settings` (`integration_test/p10_steps.dart:181-194`).

### 5.6 What happens to every existing feature

| Feature | Where it lives now | Where it lives after |
|---|---|---|
| Greeting with the user's name, "Your Causeway traffic overview" | Home header (`lib/features/home/dashboard_panels.dart:59-80`) | Not shown. Home opens with "Where are you heading?" (owner's layout). The "Updated" line moves to the Home footer. |
| Four checkpoint cards, both directions each | Home | "All checkpoints" page, one tap from Home |
| Map preview panel | Home (`home.map`) | "All checkpoints" page (`overview.map`) |
| Forecast overview panel with checkpoint and direction chips | Home (`home.ai`) | "All checkpoints" page (`overview.ai`) |
| Level rule line and model line | Home (`home.levelRule`, `home.model`) | "All checkpoints" page; short form in the About sheet (A1) |
| Refresh every 60 s while visible, pull to refresh | Home | Home and "All checkpoints". No request while the app is in the background, one refresh on resume (`lib/features/home/home_screen.dart:84-100`), as today. |
| "Updating" mark after the app or the tab was away (SCR9-9, `lib/features/home/home_screen.dart:284-312`) | Home | Home (estimate part) and "All checkpoints" |
| Time of the latest measurement ("Observed: ...", "Measured traffic received: ...", `lib/features/home/home_screen.dart:394-411`) | Home | Home card time line "Level measured 14:02" in every state that has the time; Home footer "Received 14:05"; unchanged on "All checkpoints" |
| Data-source credits (`AttributionFooter`, Home: `lib/features/home/home_screen.dart:412`) | every data screen | unchanged on the old pages; added to the new Home, Analytics and Planner (section 2.0) |
| Bell and avatar in the top bar | every main screen | the four tab screens and their child pages; not on `/map`, `/predictions`, `/overview` (section 5.5) |
| Alert check after each load | Home | Home (same code, fed by `GET /predictions/current`) |
| Old-data banner, partial-failure messages | Home | Home (estimate and context parts) and "All checkpoints" (as before) |
| Pinned demo notice | six screens | the same screens plus the new Home, Analytics and Planner |
| Live map and camera images | tab | pushed page `/map` from Home |
| Detailed predictions | tab | pushed page `/predictions` from Home |
| Planner: compare Woodlands and Tuas, preferred checkpoint, later hours, waiting-time saving | Planner tab | pushed page "Compare both crossings" from the Planner tab |
| My plans, one stored plan | under Planner | unchanged; plans made by the new planner appear there too |
| Analytics, seven kinds, score, counts | Analytics tab | Profile, "Advanced analytics" |
| Settings, preferences, alerts, about, report a waiting time | avatar | Profile tab and avatar |
| Theme switch | top bar and Settings | Profile only |
| Checkpoint details, frame viewer | pushed pages | unchanged |
| Welcome, login, register, onboarding | unchanged | unchanged |

Nothing is deleted from the app. One element is no longer shown: the greeting line. The bell and the avatar are not shown on the three pushed pages; both are one "back" away.

### 5.7 Texts leaving the simple screens, and where each honesty statement lives

| Statement | Before | After |
|---|---|---|
| Paired estimate: "Paired estimate copied from ... (Singapore side); no camera at this checkpoint" (`lib/core/texts.dart:12-15`) | Home cards | Home card: badge "Estimate" and the time line "From Woodlands 14:02". Chart legend: "BSI (estimate, copied from Woodlands)". Full sentence: About sheet A2, "All checkpoints", checkpoint details. |
| Provisional level (`lib/core/texts.dart:16-17`) | Home cards | Still on the card (`ProvisionalLabel`). |
| No minutes: "not enough measured data yet" (`lib/core/texts.dart:37`) | Home, predictions, planner | Card: "Wait: no estimate yet". Reason in full: About sheet A3. Old pages unchanged. |
| Minutes are car waits at one checkpoint (`AppTexts.waitScope`, used at `lib/widgets/wait_text.dart:37`) | under every wait | Card: "Model estimate, confidence: ..." in one sub line. Total card: "Both checkpoints, model estimate". The range: chart tooltip and checkpoint details. Full: A3 and A5. |
| Forecast is not an outcome | predictions page disclaimer (`predictions.disclaimer`, `lib/features/predictions/predictions_screen.dart:133`) | Chart: every forecast point is hollow, every segment dashed, tooltips say "(forecast)" or "(model estimate)"; "measured" only on the measured point of the camera leg; A4. The page keeps its disclaimer. |
| Pattern-based estimate (`lib/core/texts.dart:18-19`) | planner answer | Planner cards: badge "Usual pattern" and "From n past days". Planner table: "Usual pattern" and the API's `pattern_note`; A10. |
| The planner does not estimate journey time | planner answer | Under the table: the API's `journey_time_note` (the new `JOURNEY_PLAN_NOTE`, which fits a table with both checkpoints); A5. The old planner pages keep `planner_rules.JOURNEY_NOTE`. |
| Confidence of counts and of analytics (`lib/core/texts.dart:27-34`) | Home, analytics | "All checkpoints" and "Advanced analytics", unchanged. |
| The score is a proxy, never a waiting time | analytics | "Advanced analytics", unchanged. The new Analytics tab shows no score; A7. |
| Demonstration data | pinned notice | pinned notice on every screen that shows demo data; Analytics says "generated", not "reported"; A8. |
| A share is a share of measured periods | (new figure) | Every fallback percentage carries its number of measured periods; A7. |

### 5.8 Shared widget interfaces

```dart
GlassDropdown<T>({Key? key, required String label, required T value,
    required List<(T, String)> items, required ValueChanged<T> onChanged});

JourneySelectionPanel({Key? key, required JourneySelection value,
    required ValueChanged<JourneySelection> onChanged,
    required bool folded, VoidCallback? onChange,       // folded: the one-line summary with "Change"
    String? actionLabel, VoidCallback? onAction, bool busy = false});
// The keys journey.mode, journey.direction, journey.sg, journey.my, journey.check,
// journey.summary, journey.change are fixed inside.

class WaitingCardData {                      // a view of API fields; no arithmetic
  factory WaitingCardData.fromLeg(JourneyLeg leg, {required String travelMode});
  // Planner variant (2.2.1): the basis sits on the departure, not on the leg.
  factory WaitingCardData.fromPlanLeg(JourneyPlanLeg leg,
      {required String travelMode, required String estimateBasis});
}
CheckpointWaitingCard({Key? key, required String keyPrefix,  // 'home.leg.WOODLANDS', 'trip.leg.WOODLANDS'
    required WaitingCardData data, VoidCallback? onTap});

TotalWaitingTimeCard({Key? key, required String keyPrefix,   // 'home.total', 'trip.total'
    required double? minutes, required String? reason});

enum AboutTopic { home, analytics, planner }
Future<void> showAboutFigures(BuildContext context,
    {required AboutTopic topic, required bool demo, int? minObservations});
```

`WaitingCardData.fromPlanLeg` never produces the word "Measured" and never a "Measured hh:mm" line (FA-11).

---

## 6. Tests and guards

### 6.1 Existing tests, pins and scripts that must change

Backend and scripts. The lines of the count pins were read again during the review.

| File | What changes | Owner |
|---|---|---|
| `backend/tests/test_api_app.py:46-91`, `:183-187`, `:202-211` | `EXPECTED_ENDPOINTS` plus four; 40 paths become 44; tag set plus `journey`; test names. | Backend-A |
| `backend/tests/test_api_phase4_imports.py:390-391`, `test_api_phase6_imports.py:254-255`, `test_api_phase7_imports.py:350-351`, `test_api_phase8_imports.py:437-438` | Count pins: 40 paths become 44, 44 operations become 48. | Backend-A |
| `backend/tests/test_api_phase4_imports.py:393-402`, `test_api_phase6_imports.py:256-265`, `test_api_phase7_imports.py:352-361`, `test_api_phase8_imports.py:439-448` | The exact tag set gains `journey` (with `test_api_app.py:202-211` these are five places). | Backend-A |
| `backend/tests/test_api_phase8_imports.py:68-110` | `FORBIDDEN_MODULES` gains `app.repositories.synthetic_wait_feed` (guard G6, section 4.3). | Backend-A |
| Checked, no change: `test_api_phase5_imports.py:477-490` (the order of the traffic routes, no count); `test_api_phase6_imports.py:276-289`, `:336` (the seven observation operations and their order); `test_api_phase8_imports.py:451-464`, `:533-547`, `:550-569` (planner and analytics paths); `PHASE8_API_MODULES` (`test_api_phase8_imports.py:114-131`, `:181-187`, `:253-266`: only the listed names are compared, filtered by `sys.modules`, so new modules do not appear); `backend/tests/test_p8_schemas.py` (it imports only the analytics, levels and planner schema modules, `:23-25`) | none | none |
| `scripts/p10/app_step.py:113-118` | `"HIGH": "High"` becomes `"HIGH": "Heavy"`. | Flutter-A |
| `backend/tests/test_p10_e2e_app_step.py:141`, `:186`, `:237`, `:268` | "Congestion: High" becomes "Congestion: Heavy". | Flutter-A |
| `scripts/p10_fields/pins.json:11-18` | `PINS`. Today: `model_classes` 45, `keys_read` 378, `keys_written` 20, `call_sites` 26, `code_lists` 40, `unparsed_reads` 0. Expected from section 5.4, if every schema is mirrored one to one: `model_classes` plus 21 or 22, `keys_read` plus 183 (561), `keys_written` plus 4 (24), `call_sites` plus 4 (30). These are expectations. Flutter-A sets the numbers the script prints. `unparsed_reads` must stay 0. | Flutter-A |
| `scripts/p10_fields/pins.json:19-24` | `WRITERS` gains `JourneyPlanRequest.toJson`. | Flutter-A |
| `scripts/p10_fields/pins.json:32-58` | `TEXT_ON_PURPOSE` gains five entries (schema, key, reason): `JourneyContextResponse.local_date`, `JourneyAnalyticsResponse.daily_start_date`, `.daily_end_date`, `.pattern_start_date`, `.pattern_end_date`, each with the reason used for `AnalyticsResponse.start_date`. Without them the check reports "an API date kept as plain text" (`scripts/p10_fields/compare.py:299-304`), and `backend/tests/test_p10_fields_live.py:60-94` fails on any finding. | Flutter-A |
| `backend/tests/test_p7_demo_forecast.py:69-77`, `:89-143` | This file pins the worker pass. Its recorder replaces only `run_feed_once` and `forecast_job` and uses a fake session factory, so a new step would run for real. The recorder also replaces `demo_worker.run_wait_feed_once`. Expected order: feed, waits, forecast. The case "a failed feed skips the forecast" stays. New case: a failed wait feed still runs the forecast and the pass returns True. | Backend-C |
| `backend/tests/test_demo_worker.py:308-325` | Not changed: `run_feed_once` still changes `traffic_records` only. | none |
| Other tests of the demo worker under `backend/tests/` | Any test that says the worker adds no wait (`backend/app/workers/demo_worker.py:9-11`). Backend-C searches for `demo_worker` and updates them. | Backend-C |

Flutter. Line numbers were read again during the review.

| File | What changes | Owner |
|---|---|---|
| `test/foundation/router_test.dart:65-71`, `:91-94`, `:183-185` | Four tabs, new keys and labels; new pushed routes. `nav.analytics` opens `WaitingAnalyticsScreen` (today the test expects `AnalyticsScreen`). At `/settings/report` the Profile tab is selected (today the test expects no highlighted tab, `indicatorColor` transparent). | Flutter-A step 2 |
| `test/helpers/pump.dart:123-142` | `kProbePaths` gains the three new paths. | Flutter-A step 1 |
| `test/helpers/mocks.dart:47-214` | `MockJourneyApi`, `TestApis.journey`, its override, `stubAllPending`. `registerFallbacks` gains `registerFallbackValue(JourneyPlanRequest(...))`: `stubAllPending` must stub `journey.plan(any())`, and without the fallback value the `TestApis` constructor throws in every widget test file (`:47-49`, `:100-103`). | Flutter-A step 1 |
| `test/foundation/format_test.dart:68`, `test/foundation/widgets_test.dart:55-56`, `test/planning/plan_answer_view_test.dart:594`, `test/live/alert_check_test.dart:93` | "High" as a level word becomes "Heavy". | Flutter-A step 1 |
| `test/account/alert_settings_test.dart:188-191` | The pinned sentence "... is High or Severe." becomes "... is Heavy or Severe." (5.2). | Flutter-A step 1 |
| `test/account/onboarding_test.dart`, `test/foundation/format_test.dart`, `test/observations/report_screen_test.dart`, `test/planning/analytics_screen_test.dart`, `test/planning/planner_screen_test.dart` | The two Malaysian checkpoint names. | Flutter-A step 1 |
| `test/observations/report_screen_test.dart:1619`, `:1661`, `:1663` | The RP10-9 tests tap `nav.map`, which is no longer a tab. They use `nav.home`. | Flutter-A step 2 |
| `test/live/home_screen_test.dart` | Becomes `test/live/overview_screen_test.dart` for `OverviewScreen` (keys `overview.*`, "Heavy" at `:508`, no alert check, no greeting, no header actions). A new `test/live/home_screen_test.dart` is written. | Flutter-B |
| `test/live/home_refresh_test.dart:83-148` | The new Home calls `journey.estimate`, `journey.context` and `predictions.current` exactly once per refresh (today: `traffic.current`). T9L-36 uses `verifyNever` on `journey.estimate`. The lifecycle test (`:101-116`) stays: no request while paused, one refresh on resume. | Flutter-B, finished in wave 3 |
| `test/live/pinned_notice_shell_test.dart:86-111` | New Home keys in place of `home.card.WOODLANDS`; the "Live cameras" push in place of the `nav.map` tab. | Flutter-B, finished in wave 3 |
| `test/redesign/redesign_test.dart:193-199`, `:361` | RD-3 pumps `OverviewScreen` for the old keys (`home.card.WOODLANDS`, and `overview.ai` in place of `home.ai`; `home.header` is gone with the greeting) and adds the new Home at 360, 768 and 1366. RD-5 changes the theme through `settings.theme`, not `nav.theme`. | Flutter-A step 2 |
| `test/account/settings_test.dart:117` | Title "Profile". New tile test. | Flutter-A step 2 |
| `test/planning/analytics_screen_test.dart` | Title "Advanced analytics"; the screen is pumped at the new path. | Flutter-A step 2 |
| `test/planning/planner_screen_test.dart` | The screen is pumped at `/planner/compare`. | Flutter-A step 2 |
| `test/foundation/models_test.dart:72`, `:128-138` | Fixture count pins: unchanged, the new fixtures use a new prefix (6.2). New parser rows for the journey fixtures, inserted BEFORE the row `['analytics_']` (`:72`): the first matching row wins. The fixtures of J4 are named `journey_waits_*`, so they do not contain `analytics_` either. The `AnalyticsKind` test at `:435-454` is not touched. | Flutter-A step 2 |
| `test/contract/strict_keys_test.dart:55-92` | Four parser rows: `journey_estimate`, `journey_context`, `journey_plan`, `journey_waits`, inserted before the row `['analytics_']` (`:84`; first match wins, `:87-93`). The pins at `:42-48` stay. | Flutter-A step 2 |
| `test/helpers/demo_notice.dart` | Not changed. The helper holds no list of screens (`:38-134` are generic checks). The rule for the new pin tests is in 6.3. | none |
| `test/observations/p10_steps_test.dart`, `integration_test/p10_steps.dart:155-174` | `p10PrintHomeMarkers` opens "All checkpoints" and does not go back; new step `p10BackToHome` (5.2). | Flutter-A step 2 |
| `integration_test/app_flow_test.dart:76`, `:115-118`; `integration_test/p10_e2e_test.dart:41-67`; `integration_test/p10_closed_test.dart:39`; `integration_test/p11_timing_test.dart:73-97`, `:223` | The emulator tests of the Phase 10 and 11 marker scheme. Each first waits for a new Home key (`home.selection`), then opens `home.openOverview` and stays on "All checkpoints" for the `home.card.*` and `home.dir.*` steps and the "home" screenshot. `p11_timing_test.dart` reads `overview.trafficError` and `overview.forecastError` (renamed, 5.2). `app_flow_test.dart` reaches `analytics.levelRule` through Profile and "Advanced analytics", not through `nav.analytics`. `p10BackToHome` is called before `p10ExpectTestServer`. These four files are only compiled and analysed by the agents. The owner runs them. | Flutter-A step 2 |

No test taps `nav.predictions`. `nav.theme` is tapped only at `test/redesign/redesign_test.dart:361`; `nav.map` only at the lines named above (searched on review).

### 6.2 Samples for the field check

Facts:

- The field check builds the OpenAPI document itself, in test mode, without a database (`scripts/p10_field_check.py:52-108`). It needs no running server.
- A sample file is a JSON object with `request.method`, `request.path`, `status` and `body` (plus `label`, `headers`, `elapsed_ms_on_shared_cpu`); the check finds the operation by method and path and checks the body against its schema (`scripts/p10_fields/samples.py`; path matching `scripts/p10_fields/openapi_doc.py:188-206`).
- The existing fixtures were recorded from running servers: `EMPTY_TEST_DB__*` from the test-mode API, `SYNTHETIC_DEMO__*` from the demo API (`test/helpers/samples.dart:1-10`). No recorder script was found in the repository.
- Agents of this work may not start servers.

Plan:

1. Flutter-A writes ten fixture files by hand from the examples of section 3, completed to the full list lengths: `test/fixtures/api/MADEUP_SHAPE__journey_estimate_real.json`, `..._estimate_demo.json`, `..._context_real.json`, `..._context_demo.json`, `..._plan_real.json`, `..._plan_demo.json`, `..._plan_pattern.json` (a departure more than 120 minutes ahead, so all four departures are pattern-based), `..._plan_motorcycle_demo.json` (example (c) of 3.4), `..._waits_fallback.json`, `..._waits_observed.json`. The two J4 files are named `journey_waits_*`, not `journey_analytics_*`: the parser tables of two tests take the first row whose text occurs in the file name, and the existing row `analytics_` would catch them (`test/contract/strict_keys_test.dart:84-93`). Envelope as the existing files, with `"label": "MADEUP_SHAPE"`. The values are made up. The prefix says so. A line in `test/helpers/samples.dart:1-10` explains the new prefix.
   Other cases (a null horizon between horizons with minutes, a low-sample group, stale weather, a null school flag) are built inside the tests by changing a copy of a decoded fixture. They are made-up shapes too and are named so in the test.
2. The new prefix leaves the count pins for `EMPTY_TEST_DB__` (77), `SYNTHETIC_DEMO__` (51) and `MADEUP_TEST_DB__observations_` (8) untouched (`test/foundation/models_test.dart:128-138`).
3. The field check validates these ten files against the real OpenAPI document. If the backend and this contract differ, the check fails. This is the cross-check between the two teams.
4. Backend-A and Backend-B add one test each that loads the same files and validates each `body` with the Pydantic model (BJ-20, BA-12).
5. Later, when the owner runs the test-mode API and the demo API, real answers can be saved as `EMPTY_TEST_DB__journey_*` and `SYNTHETIC_DEMO__journey_*` and the two count pins raised. This step is outside this work.

### 6.3 New tests

Backend-A (`backend/tests/test_journey_*.py`):

| Id | Asserts |
|---|---|
| BJ-01 | The journey router declares `/journey/estimate` GET, `/journey/context` GET, `/journey/plan` POST in this order. |
| BJ-02 | OpenAPI: 48 operations, 44 paths, 9 tags; every journey path comes after the planner paths and before the analytics paths. |
| BJ-03 | Each new schema has exactly the fields of section 3 in that order, and `model_fields[name].is_required()` is true for every field of every response model. `JourneyHorizon` has no `is_observation`. |
| BJ-04 | `MODELLED_TRAVEL_MODE` equals `label_policy.WAIT_TRAVEL_MODE`. |
| BJ-05 | The new API modules import none of the forbidden modules. |
| BJ-06 | Travel order: SG_TO_MY gives the Singapore checkpoint first, MY_TO_SG the Malaysian one, for both crossings. |
| BJ-07 | Wait rule: paired stays `paired_estimate`; motorcycle and bus give null minutes with `travel_mode_not_modelled`; car keeps the stored values. A car value never appears for another vehicle. |
| BJ-08 | Total rule: the five cases of 3.1 in order; the sum is rounded to one decimal. |
| BJ-09 | A stale forecast gives empty `horizons` and totals with `leg_unavailable`. `forecast_max_age_seconds` and `measured_max_age_seconds` come from their two settings. |
| BJ-10 | The measured block of a checkpoint without cameras comes from the paired estimate. |
| BJ-11 | 422 for a missing or unknown `crossing`, `direction`, `travel_mode`. |
| BJ-12 | Context weather: `ok`; `stale` just past `weather_max_age_seconds`; `unavailable` with all values null just past `weather_unavailable_after_seconds`; an `open_meteo_archive` row is never returned; an empty table gives two `unavailable` entries and status 200. |
| BJ-13 | Context holidays: true, false and null; names and `sources` listed; void rows ignored; school flag per country, with null when the school year is not loaded. |
| BJ-14 | The `condition` mapping table. |
| BJ-15 | Plan: exactly one plan is stored through `recommend`, for the camera checkpoint of the crossing in both directions (`plan_checkpoint_code`); it is listed by the history service; four departures; `is_recommended` matches the stored recommendation; `ranked_by` is the stored value. A MY_TO_SG case with minutes on the Singapore leg: the recommended departure is the one with the smallest Singapore-leg minutes. |
| BJ-16 | Plan: 429 at the daily limit; `no_estimate` stores nothing and returns `plan_id` null with `recommendation_unavailable_reason` `no_estimate`. |
| BJ-17 | Plan, a vehicle other than car: null minutes with the reason; the plan is stored. With a stored order by `waiting_time`: no departure has `is_recommended` true, `recommended_departure_at` and `ranked_by` are null, the reason is `ranked_by_car_wait`. With a stored order by `congestion_level`: the recommendation is passed through. |
| BJ-18 | Plan: 401 without a token; 422 for a past time, a time without zone, an unknown field; `9999-12-31T23:59:59-12:00` and a year 1999 give 422, never 500. |
| BJ-19 | `estimate_options` writes nothing and does not commit. In the plan service no statement runs after the commit of `recommend`. |
| BJ-20 | The eight `MADEUP_SHAPE__journey_{estimate,context,plan}_*` bodies validate against the Pydantic models. |
| BJ-21 | `journey_time_note` is exactly `JOURNEY_PLAN_NOTE`, with the text of 3.4; `planner_rules.JOURNEY_NOTE` is unchanged. |
| BJ-22 | Plan legs: a forecast option carries `forecast_generated_at` and null counts; a pattern option carries `sample_count`, `distinct_dates`, `is_fallback` and null `forecast_generated_at`; `wait_sample_count` is null whenever the minutes are null; the paired leg names its `source_checkpoint`. |

Backend-B (`backend/tests/test_journey_analytics_*.py`):

| Id | Asserts |
|---|---|
| BA-01 | Band of a time at each boundary: 04:59 and 05:00, 09:59 and 10:00, 15:59 and 16:00, 20:59 and 21:00, Singapore time. |
| BA-02 | Only accepted rows of the allowed sources count. Pending, flagged and rejected rows do not. Synthetic rows do not count in test mode. |
| BA-03 | Daily: seven groups; a day without rows has count 0 and null minutes. `latest_observed_at` is the newest counted `observed_at` of both legs, null without rows. |
| BA-04 | Combined mean and its two reasons. |
| BA-05 | `low_sample` of a leg figure is true at 29 and false at 30. `low_sample` of a group is true when either leg is below 30 (also with 1 + 1 reports) and false at 30 + 30. The comparison figures carry the flag too. |
| BA-06 | Busiest period rule and its reason. |
| BA-07 | `display_basis`: `level_fallback` with 29 waits per leg in the daily window, `observed_waits` when one leg has 30. One accepted report does not switch the basis. `level_fallback` is never null. |
| BA-08 | Share = (HIGH + SEVERE) / `level_buckets`; null below 30 measured periods; `window_buckets` is 288 for a full past day and the periods elapsed so far for today; no key of the answer contains the word `score`. |
| BA-09 | 503 when the four slots are busy, on every request (the level block is always computed). |
| BA-10 | Schema field order; every field is required. |
| BA-11 | Comparison: four entries in the fixed order, filtered by direction and vehicle. |
| BA-12 | The two `MADEUP_SHAPE__journey_waits_*` bodies validate against the Pydantic model. |
| BA-13 | Without a serving forecaster: every share null, every `level_buckets` 0, `level_rule` says that no rule serves, `busiest_period.unavailable_reason` is `no_level_rule`. |
| BA-14 | `latest_bucket_at` is the start of the newest period with camera rows in the daily window, null without rows. |

Backend-C (`backend/tests/test_demo_wait_feed.py`, and the changed `backend/tests/test_p7_demo_forecast.py`). The database tests use the existing fixtures `worker_sessions` (`backend/tests/collection_fixtures.py:447`) and `no_synthetic_left` (`backend/tests/ground_truth_fixtures.py:111`).

| Id | Asserts |
|---|---|
| BD-01 | Same seed, series and slot give the same rows. |
| BD-02 | Another series or slot gives another stream. |
| BD-03 | Minutes within 0 to 600; each time inside its slot; no time after `now`. |
| BD-04 | Every row: `synthetic`, `accepted`, the marker, no user, no review time, no cleared time. |
| BD-05 | The insert function calls the provenance guard first and raises for another database name. |
| BD-06 | The feed continues each series after its newest synthetic row and writes nothing when it is up to date. |
| BD-07 | With a manifest `end_date` D and no synthetic row, the first feed row is not before D + 1 day, 00:00 Singapore time, and a pass stops at the cap. |
| BD-08 | All 16 series appear; no bus row. |
| BD-09 | With bundle rows up to yesterday for WOODLANDS SG_TO_MY car, the feed writes no row of that series at or before its newest bundle row, while the JB_CIQ series, which have no row, start at `FEED_START`. |
| BD-10 | The API import test fails when an API module imports `app.repositories.synthetic_wait_feed` (the name is in `FORBIDDEN_MODULES`). |
| BD-11 | `_run_logged`: the order is feed, waits, forecast; a failed wait feed is logged, the forecast still runs and the pass returns True; a failed traffic feed still skips both. |

Flutter-A:

| Id | Asserts |
|---|---|
| FA-01 | Each journey fixture parses with its model; strict keys. |
| FA-02 | `JourneyPlanRequest.toJson` sends four keys, a null time as null. |
| FA-03 | `JourneyApi`: paths, query names, auth mode, the longer timeout for analytics. |
| FA-04 | Selection provider: null until the store is read; a stored value is read before any screen sends its first request; default with `isStored` false when nothing is stored; value saved; a broken stored value ignored. |
| FA-05 | Shell: four tabs with the keys and labels of 2.0; tab index equals branch index. |
| FA-06 | `/map`, `/predictions`, `/overview`, `/planner/compare`, `/settings/advanced-analytics` show a back arrow; opened directly, back goes to `/home`. `/map`, `/predictions` and `/overview` show no `nav.alerts` and no `nav.settings`. |
| FA-07 | RP10-9: while a report is being sent, a second tap on the selected Profile tab or on the avatar does nothing; a change to another tab is allowed and the report screen stays alive. One more case starts on a pushed page ("Live cameras") while a send is pending, goes back, and proves that the report screen and its answer survive. |
| FA-08 | `nav.theme` is gone; the theme changes through `settings.theme`. |
| FA-09 | Labels: HIGH is "Heavy"; the two Malaysian names; the four short names; confidence HIGH is still "High". |
| FA-10 | Panel: choosing Woodlands sets BSI, BSI sets Woodlands, Tuas sets KSAB, KSAB sets Tuas; the shared selection changes only on the button; at 360 dp no dropdown value is ellipsised; folded and expanded forms. |
| FA-11 | `CheckpointWaitingCard`: each column of the Home table in 2.2.1; a null wait is never "0" or a dash; the measured time is shown in every state in which `measured.observed_at` is given; the Malaysian card never shows the word "Measured"; the level figure has a fill of `levelColor` and text of `onLevelColor` in both themes. Planner variant: a plan leg never shows "Measured"; a pattern-based leg shows "Usual pattern" and its counts. |
| FA-12 | `TotalWaitingTimeCard`: each row of 2.2.2. |
| FA-13 | Profile: title, the new tile opens the old analytics screen. |
| FA-14 | `RequestPart`: the two cases of `apply()` (answer; failure with and without an old answer) and `reset()`. |
| FA-15 | The bell does nothing while a report is being sent. |

Flutter-B, C, D: the scenario tests below, plus:

| Id | Asserts |
|---|---|
| FB-10 | Chart. Mode rule and the title per mode: "Waiting Time Forecast" only in minutes mode, "Congestion Forecast" in level mode. No "measured" text and no filled dot on the Malaysian leg, none in minutes mode, and none when `measured.congestion_level` is null. In level mode with equal levels both legs are in the chart data and in the tooltip. A fixture copy with horizon 60 null and the others with minutes: no point at +60, the line is broken, the tooltip says "no estimate". Empty texts. |
| FB-11 | Context line: each row of 2.2.4, with the valid time on every weather item, the "old:" form with the day, "not available", "Public holiday in Johor", "School calendar not loaded (Singapore)"; a failed context does not hide the cards. |
| FB-12 | Home calls estimate, context and predictions, and never `traffic.current`; the timer runs only while Home is visible; no request while the app is paused; exactly one refresh on resume. |
| FB-13 | The alert check still runs after a load and a failed predictions call shows nothing. |
| FB-14 | The three links push their pages; "About these figures" opens the sheet; the sheet scrolls and does not overflow at 360 x 740. |
| FB-15 | Overview page: the old Home tests with the renamed keys. |
| FB-16 | Acceptance of the first screen (2.2): 360 x 740 view, demo estimate fixture, real shell, folded panel: the bottom edge of `home.total` is at or above the top edge of the `NavigationBar` without scrolling; `tester.takeException()` is null. |
| FB-17 | Selection consistency: selection changed and the request failed gives the error state, never the other crossing's cards; selection changed on Analytics gives the new journey on Home when its tab is shown again; an answer whose echoed selection differs is not shown. |
| FB-18 | The Updating banner appears on return after more than two refresh intervals and goes when the refresh ends. The credits footer is on Home, with the weather credit only while a weather value is shown. |
| FC-10 | Low-sample and missing-day markers in the weekly chart, the day-part chart, the comparison and the summary cards; the "Busiest" caption when `busiest_period` is null; the "Change" sheet reloads with the new selection; no overflow at 360 x 740. |
| FC-11 | Titles per basis: no title with "Waiting Time" above a level figure; every fallback percentage stands next to its number of measured periods; "generated values" in place of "reports" with `data_source` `synthetic`; the footer shows the latest report time or the latest camera period. |
| FD-10 | The request body equals the form; "Compare both crossings" pushes its page; "Full details" is shown for Car only. The pattern plan fixture shows "Usual pattern" on both cards and never the word "Measured". |
| FD-11 | The caption under the table for each case of 2.4.1; the motorcycle fixture shows no "Best time" row, no minutes, "Best time is worked out for cars only." and "Saved in My plans as a car plan." |

Pinned demo notice on the new screens (S2, S6 and the Planner demo case). The test calls the existing `expectDemoNoticeStaysWhenScrolled` (`test/helpers/demo_notice.dart:216`) with a view of 360 x 640 set through `tester.view`, not `setPhoneSize` (411 x 891, `test/helpers/pump.dart:201-205`). Reason: the helper fails by design when the list cannot scroll 200 pixels (`test/helpers/demo_notice.dart:155-176`), and the new Home barely scrolls on the larger view. `endOfList` is the footer key of the screen (`home.about`, `waits.about`, `trip.about`). The main `ListView` must be the first `Scrollable` of the screen (`test/helpers/demo_notice.dart:24-26`): no horizontally scrolling row and no scrollable dropdown field may be built before or outside it.

The owner's seven scenarios. The task names "the owner's seven scenarios", but no document I could read lists them. The seven below are derived from the owner's request and from D1 to D4. See open question Q1.

| Id | Scenario | Test asserts | Owner |
|---|---|---|---|
| S1 | Real mode, car, Singapore to Malaysia, Causeway | Both cards show a level pill and "Wait: no estimate yet" or "No estimate yet"; the Woodlands card says "Measured" with its time; the Malaysian card says "Estimate" and "From Woodlands" and never "Measured"; the total reads "Not available" with the Malaysian-side reason; the chart is in level mode with the title "Congestion Forecast"; the text "Waiting Time Forecast" is absent; no demo notice. | Flutter-B |
| S2 | Demo mode, same journey | The Woodlands card shows minutes, "Model estimate, confidence: Unavailable" and the measured time; the Malaysian card shows a level and "No estimate yet"; the total is "Not available"; the chart is in minutes mode with the title "Waiting Time Forecast", one line, "BSI: no estimate" and no "Measured" legend entry; the demo notice is pinned. | Flutter-B |
| S3 | Malaysia to Singapore, and the checkpoint sync | The Malaysian card is on the left; changing the Singapore checkpoint changes the Malaysian one and the request uses the other crossing. | Flutter-B |
| S4 | Motorcycle or bus | No minutes anywhere, also on the demo fixtures; "Wait: estimated for cars only"; the total gives the cars-only reason; on the demo plan fixture no "Best time" row. | Flutter-B, Flutter-D |
| S5 | Failure, old data, empty | No answer: the error panel with "Try again", the panel still usable. Saved answer of the same selection: the old-data banner and the old values. Old forecast: the chart text. No button without an effect. | Flutter-B |
| S6 | Analytics in both bases | Fallback fixture: the basis line, the titles "Heavy or Severe Congestion - Past 7 Days" and "Today's Congestion", percentages each with its period count, "Not enough data" for a null share, no score, no minutes, no "Waiting Time" title. Observed fixture: the basis line "Generated demonstration waiting times, past 7 days", "generated values", three summary cards, seven days, today's rows with "Shortest single report", five bands, four bars, the demo notice. | Flutter-C |
| S7 | Planner | "Calculate Journey" sends one request; the heading "For ...", two cards with "Forecast" or "Usual pattern", the total and four rows appear; "Best time" marks one row and the caption names its basis; `no_estimate` and 429 show their texts; the plan id opens the stored plan. On the backend: BJ-15 and BJ-16. | Flutter-D |

### 6.4 Commands

From `C:\Users\hadip\FYP\traffic_prediction_app` (report, section 4 of `tests_guards.md`):

| Suite | Command |
|---|---|
| Backend tests, whole suite | `.\.venv\Scripts\python.exe -m pytest backend\tests` |
| Backend tests without a database | `.\.venv\Scripts\python.exe -m pytest backend\tests -m "not db and not live"` |
| Backend lint and format | `ruff check backend` and `ruff format --check backend`, with `--config backend\pyproject.toml` when run from the root |
| Phase 10 field check | `.\.venv\Scripts\python.exe scripts\p10_field_check.py` |
| Flutter analysis | in `frontend\flutter_app`: `flutter analyze` |
| Flutter format | in `frontend\flutter_app`: `dart format --output=none --set-exit-if-changed lib test integration_test` |
| Flutter tests | in `frontend\flutter_app`: `flutter test` |

Tests marked `db` use the test database. Whether an agent may run them under the rule "never write to any database" is the lead's decision (open question Q5). The emulator runs of Phase 10 (`scripts\p10_run.ps1`) start servers and are run by the owner only.

---

## 7. Work split

### 7.1 Packages and files

No file has two owners at the same time. Two hand-overs are stated in 7.2. "New" files are listed in 5.1 for Flutter. The owner column of 6.1 names the owner of every existing test and pin that changes.

| Package | Owns |
|---|---|
| Backend-A (journey estimate, context, plan, wiring) | New: `backend/app/api/v1/journey.py`, `backend/app/schemas/journey.py`, `backend/app/services/journey.py`, `backend/app/repositories/context_reads.py`, `backend/tests/test_journey_*.py` (not `test_journey_analytics_*`). Edits: `backend/app/api/v1/router.py`, `backend/app/services/planner.py` (adds `estimate_options` only), the count pins, tag sets and the `FORBIDDEN_MODULES` entry of 6.1 (`test_api_app.py`, `test_api_phase4_imports.py`, `test_api_phase6_imports.py`, `test_api_phase7_imports.py`, `test_api_phase8_imports.py`). |
| Backend-B (analytics) | New: `backend/app/schemas/journey_analytics.py`, `backend/app/services/journey_analytics.py`, `backend/app/repositories/wait_analytics_reads.py`, `backend/tests/test_journey_analytics_*.py`. Takes over `backend/app/api/v1/journey_analytics.py` from Backend-A (7.2). Edits: `backend/app/services/analytics.py` (adds `journey_level_figures` only). |
| Backend-C (demo feed) | New: `backend/app/demo/wait_feed.py`, `backend/app/repositories/synthetic_wait_feed.py`, `backend/tests/test_demo_wait_feed.py`. Edits: `backend/app/workers/demo_worker.py` (`run_wait_feed_once`, `read_bundle_end`, the step in `_run_logged`), `backend/tests/test_p7_demo_forecast.py`, and any other demo worker test that says the worker adds no wait. Not `backend/tests/test_demo_worker.py:308-325`, which stays as it is. |
| Flutter-A (foundation, shell, Profile) | Step 1: the Flutter-A files of 5.1 (with `lib/core/request_part.dart`); `lib/core/labels.dart`, `lib/core/texts.dart`, `lib/models/api_codes.dart`, `lib/providers/api_providers.dart`, `lib/services/key_value_store.dart`, `lib/routing/routes.dart`, `lib/features/notifications/alert_settings_screen.dart`; `test/helpers/pump.dart`, `test/helpers/mocks.dart`, `test/helpers/samples.dart`; the ten fixtures; the label and name tests of 6.1 and `test/account/alert_settings_test.dart`; `scripts/p10/app_step.py`, `backend/tests/test_p10_e2e_app_step.py`. Step 2: `lib/routing/app_shell.dart` (four tabs, bell guard, avatar fallback), `lib/routing/app_router.dart`, `lib/features/settings/settings_screen.dart`, `lib/features/analytics/analytics_screen.dart` (title), `lib/features/map/map_screen.dart`, `lib/features/predictions/predictions_screen.dart` (back arrow, no header actions); `integration_test/p10_steps.dart` and the four emulator test files of 6.1; `test/foundation/router_test.dart`, `test/foundation/models_test.dart`, `test/contract/strict_keys_test.dart`, `test/account/settings_test.dart`, `test/planning/analytics_screen_test.dart`, `test/planning/planner_screen_test.dart`, `test/observations/p10_steps_test.dart`, `test/observations/report_screen_test.dart` (the three `nav.map` lines), `test/redesign/redesign_test.dart`; `scripts/p10_fields/pins.json`. |
| Flutter-B (Home) | `lib/features/home/home_screen.dart` (move, then new), `lib/features/home/dashboard_panels.dart` (move), the Flutter-B files of 5.1, `test/live/home_screen_test.dart`, `test/live/overview_screen_test.dart`, `test/live/home_refresh_test.dart`, `test/live/pinned_notice_shell_test.dart`, the acceptance test FB-16. Not `test/live/alert_check_test.dart`: its one label line belongs to Flutter-A step 1. |
| Flutter-C (Analytics) | The Flutter-C files of 5.1, `test/planning/waiting_analytics_screen_test.dart`. |
| Flutter-D (Planner) | The Flutter-D files of 5.1, `test/planning/journey_planner_screen_test.dart`. |

### 7.2 Order

| Wave | Packages | Notes |
|---|---|---|
| 1 (parallel) | Backend-A, Backend-B, Backend-C, Flutter-A step 1 | First action of Backend-A, before the others depend on it: it creates `backend/app/api/v1/journey_analytics.py` with only the empty `router` object and hands the file to Backend-B; it includes both routers in `router.py` (journey, then journey analytics, both after planner and before analytics, `backend/app/api/v1/router.py:10-23`); it sets the count pins, the tag sets and the `FORBIDDEN_MODULES` entry to their final values (48, 44, 9 tags). A route reaches the application only through `router.py`, so this is what lets the HTTP-level tests of both packages run in wave 1 (BJ-11, BJ-16, BJ-18, BA-09). The count and tag pin tests are expected to fail until both packages have added their routes. Flutter-A step 1 changes no route: the app still runs with five tabs. |
| 2 (parallel) | Flutter-B, Flutter-C, Flutter-D | They build on step 1. New screens are tested with `pumpScreen` (`test/helpers/pump.dart`), which needs no app router entry. Flutter-B's new Home already pushes `/map`, `/predictions`, `/overview` by their `AppRoutes` constants. |
| 3 | Flutter-A step 2, then Flutter-B for its two shell tests | Flutter-A switches the shell and the router, updates Profile, the Phase 10 steps, the emulator test files and `pins.json`. Then Flutter-B finishes `home_refresh_test.dart` and `pinned_notice_shell_test.dart`, which need the real shell. |
| 4 | Everyone | All commands of 6.4. The field check ties the two sides together through the ten fixtures. |

Between wave 2 and wave 3 the `/overview` route does not exist in the app router yet. Flutter-B's tests use probes for it. The app is complete only after wave 3, and the whole Flutter suite must be green then, not between the waves.

Hand-overs:

1. Flutter-A step 1 changes the level word at `test/live/home_screen_test.dart:508` together with the label. After that the file belongs to Flutter-B.
2. Backend-A creates the empty router file `backend/app/api/v1/journey_analytics.py` at the start of wave 1. After that the file belongs to Backend-B.

### 7.3 Shared interfaces

| Interface | Defined in | Between |
|---|---|---|
| The four operations and their schemas | section 3 | backend packages and Flutter-A |
| `router` object with `APIRouter(prefix="/journey", tags=["journey"])` in `journey.py` and in `journey_analytics.py` | 3.1 | Backend-A, Backend-B |
| `planner_service.estimate_options(...)` | 3.4 | inside Backend-A |
| `analytics_service.journey_level_figures(...)` | 3.5 | inside Backend-B |
| Fixture files `MADEUP_SHAPE__journey_*.json` | 6.2 | Flutter-A, Backend-A, Backend-B |
| `JourneySelection`, `JourneySelectionState`, `journeySelectionProvider`, `JourneyApi`, models | 5.3 to 5.5 | Flutter-A to B, C, D |
| `RequestPart<T>`, `RequestOutcome<T>`, `captureRequest()` | 5.1, 5.3 | Flutter-A to B, C, D |
| Widgets and their constructors | 5.8 | Flutter-A to B, C, D |
| Route constants, label functions, `AppTexts` entries | 5.2 | Flutter-A to B, C, D |
| Widget keys | section 2 | all Flutter packages and the tests |

---

## 8. Risks and what was not verified

Risks:

| # | Risk | Effect, and what limits it |
|---|---|---|
| R1 | Under D1 the Total card never shows a number, in real and in demo mode. | The owner's dashboard has a card that always reads "Not available". It is decided (D1). The card states the reason. |
| R2 | Removed by the review. The stored flag `is_observation` is true for every horizon-0 row, also for a model class, a copied row and model minutes (`backend/app/services/predictions.py:175`, `backend/app/serving/cycle.py:321-338`, `:456-498`). | The flag is no longer in the journey answer (3.2) and the chart never uses it (2.2.3). "Measured" appears only for `measured.congestion_level` of a camera checkpoint. FB-10 and FA-11 fail if it appears elsewhere. What remains: the horizon-0 `target_time` is a bucket start, some minutes before the forecast time; the chart labels the point "Now". |
| R3 | Home reads the predictions twice per refresh (estimate, and the alert check). | More database work per minute and user. Both reads exist today in other forms. If it matters, the alert check can later use the estimate answer. |
| R4 | The demo feed and the demo forecast are separate synthetic sources (4.4). | Analytics and the Home card can disagree in size in the demo. Both are labelled. |
| R5 | A demo reload deletes the feed rows; a demo retraining reads them as labels; the Malaysian series keep a gap in November (4.4). | After a reload the feed continues each series after the bundle's last row, so loaded rows and feed rows never cover the same slot (4.2, BD-09). The retraining effect must be known before the next demo training. |
| R6 | The numbers for `pins.json` are expectations from this contract. | Flutter-A sets them from the script's output and explains every difference. |
| R7 | The journey fixtures are made-up shapes until real answers are recorded. | The prefix says so. The field check still proves that the shape matches the API. |
| R8 | Block heights are proposed values. The first-screen claim holds only with the folded panel (2.1, 2.2). Long names can wrap to two lines. | The acceptance test FB-16 proves the claim at 360 x 740 in demo mode. Card titles allow two lines. A check on the emulator is still needed before the layout is called done. The fold needs the owner's agreement (Q9). |
| R9 | The WMO mapping of `condition` is not checked against the provider's documentation. | Backend-A checks it; unknown codes map to `other`, never to a wrong word. |
| R10 | Plans for motorcycle or bus are stored as car plans, with the existing "car waiting time" wording. | The journey answer shows no minutes for them and marks no "Best time" when the stored order rests on car minutes (3.4). The screen has no link to the stored plan for these vehicles and says "Saved in My plans as a car plan." (2.4). The plan is still in "My plans" with its car wording. Open question Q3. |
| R11 | The new store entry `ui.journey_selection` sits in a store whose comment allows only the answer cache (`lib/services/key_value_store.dart:3-5`). | The comment is extended, as was done in effect for the theme (`lib/providers/theme_mode_provider.dart:7-9`). The entry holds three codes, no personal data. |
| R12 | The alert title "High congestion: ..." (`lib/features/home/alert_check.dart:148`) and "High congestion alert" (`lib/features/notifications/alert_settings_screen.dart:265`) keep the word "High". | They are phrases, not level labels. Open question Q6. |
| R13 | J4 takes one of the four analytics slots on every request, because the level block is in every answer (3.5). | More 503 answers when several analytics requests run at once. The app shows the existing "server busy" message. The new Analytics tab sends one request per open, not seven. |
| R14 | Weather older than 6 hours is not shown at all (3.3). The collector runs only while the owner's machine is up (report). | After a night without collection the line reads "weather: not available" until the next collection. This is intended: an old value is not "now". The limit is a proposed value (Q2). |
| R15 | The three pushed pages lose the bell and the avatar (5.5). | One "back" reaches them. Without this, a report that is being sent could be lost. Open question Q10. |

Not verified by me (taken from the inspection reports, or not read in full):

- Resolved on review, see 6.1: the lines of the endpoint-count pins and tag sets, how `PHASE8_API_MODULES` is compared, and that `test_p8_schemas.py` does not look at new modules.
- `scripts/p10_fields/code_lists.py` (the analytics path comparison) and whether a new constant list in `lib/models/api_codes.dart` needs a row there.
- Whether any Flutter test has a list of allowed fixture prefixes that would reject `MADEUP_SHAPE__`.
- The keys inside `lib/features/home/checkpoint_summary_card.dart` other than `home.dir.*` and `home.card.*`, and the title line of `lib/features/analytics/analytics_screen.dart`.
- The rounding used by `generate_waits_for_day`, and whether any constraint or test restricts `quality_notes` (`NOTE_GENERATED` is `"generated"`, `backend/app/ml/ground_truth.py:64`; the column holds 1000 characters, `:66`).
- Resolved on review: `PlanRequest`'s year validator is copied to `JourneyPlanRequest` (3.4). The question of a stored plan for a checkpoint without cameras is moot: the plan is stored for the camera checkpoint in both directions (3.4).
- Whether a named Singapore checkpoint with direction MY_TO_SG runs through `recommend` without a refusal. The code accepts a named code of either country (`backend/app/services/planner.py:185-198`), but this case was not run. BJ-15 covers it.
- Checked on review: the generator manifest has `start_date` 2026-09-13, `end_date` 2026-11-24 and `seed` 20261119 (`ml/data/synthetic/generated/generator_manifest.json`).
- The reviewers' measurements of text widths and heights at 360 dp. They are estimates from font sizes; FB-16 and the overflow tests decide.
- No test, script, server or database was run for this document.

Open questions for the owner or the lead:

| # | Question |
|---|---|
| Q1 | Which are the owner's seven scenarios? This contract defines S1 to S7 itself (6.3). |
| Q2 | Are these proposed values accepted: 30 observations as the "few reports" limit and as the limit for showing minutes charts in Analytics, 7 days for the comparison, 28 days for the day parts, 6 hours as the age after which weather is not shown? |
| Q3 | Should a plan for motorcycle or bus be stored at all? This contract stores it as a car plan (the lead's direction B3: history and the daily limit keep working), marks no "Best time" from car minutes and hides the link to the stored plan. The alternative from the review: store nothing for these vehicles (`plan_id` null, the line "Not saved: plans are stored for cars only"). |
| Q4 | Demo feed: are the invented rates (2 car and 1 motorcycle report per 30 minutes), the motorcycle factor 0.6 and the start on the day after the bundle's last day (today 25 November) accepted? Should the Malaysian series start on 1 November to close their gap? |
| Q5 | Who records real API samples, and may agents run the `db` tests? |
| Q6 | Should the alert texts say "Heavy congestion" instead of "High congestion"? |
| Q7 | Should the first selection come from the user's saved preferences instead of the fixed default (car, Singapore to Malaysia, Causeway)? |
| Q8 | Is "Advanced analytics" the wanted name, and is one entry in Profile enough? |
| Q9 | Is the folded journey panel accepted? The review showed that the expanded panel (four dropdowns in three rows, about 250 to 290 dp) cannot share the first screen with the two cards and the total at 360 x 740. This contract folds the panel to one line with "Change" once a selection is stored. The alternative is a dashboard that needs a scroll to reach the answer. |
| Q10 | Are the pushed pages "Live cameras", "Forecast details" and "All checkpoints" accepted without the bell and the avatar? The alternative keeps them and relies on the guarded fallback of 5.2 alone. |
| Q11 | Are four dropdowns in three rows accepted (Direction needs the full width)? The alternative is one "Crossing" dropdown ("Woodlands - BSI", "Tuas - KSAB") in place of the two checkpoint dropdowns. |

---

## Review log (9 December 2026)

Three reviewers read the first version of this contract: honesty and data (H), backend feasibility (B), Flutter feasibility (F). Each finding was checked against the source files before the contract was changed. 47 findings: 44 accepted, 3 accepted in part (the part not taken is named), 0 rejected as a whole. Where two findings asked for different fixes of the same problem, the line says which fix was taken.

| Id | Severity | Finding, in one line | Result |
|---|---|---|---|
| H1 | blocker | The chart called a point "Measured" from `is_observation`, which is only "horizon 0" | Accepted. `is_observation` removed from `JourneyHorizon`; chart rules rewritten (2.2.3, 3.2, R2, FB-10). |
| H2 | major | Level charts kept "Waiting Time" titles | Accepted. Title rule in 2.0; titles per mode in 2.2.3 and 2.3; S1, S6, FB-10, FC-11. |
| H3 | major | The Planner reused the Home card, which says "Measured" | Accepted, merged with B8 and F6. Planner variant of the card (2.2.1); `JourneyPlanLeg` has 17 keys (3.4). |
| H4 | major | "Best time" for motorcycle or bus was ranked by car minutes | Accepted. Recommendation withheld when the stored order is by car wait (3.4); caption and hidden link (2.4); BJ-17, FD-11. The link is hidden, not renamed. |
| H5 | major | For Malaysia to Singapore the stored plan was ranked by level while the table showed minutes | Accepted. The plan is stored for the camera checkpoint in both directions; `ranked_by` returned (3.4, 2.4.1, BJ-15). |
| H6 | major | Summary cards, comparison and day parts showed no counts and no low-sample mark; no day-part spec | Accepted. Group `low_sample`; counts on cards and bars; new section 2.3.5; BA-05, FC-10. |
| H7 | major | "Share of time" was a share of measured periods; coverage not shown | Accepted. Wording changed; `window_buckets` added; every percentage shows its periods (2.3, 3.5, A7). |
| H8 | major | A fixed feed start overlaps loaded rows after a demo reset | Accepted, merged with B5. Per-series start after the newest synthetic row, not before the day after the bundle's last day (4.2, BD-09). |
| H9 | major | Stale weather read as current; archive rows; field named `observed_at` | Accepted. Source filter, `valid_at`, 6-hour limit, valid time on every item (3.3, 2.2.4, A9, BJ-12, FB-11). |
| H10 | minor | "Shortest" and "Longest" next to a combined figure read as totals | Accepted. Rows renamed "single report"; cards say "both sides, sum of 2 averages". The two group keys are kept, because the owner asked for minimum and maximum. |
| H11 | minor | No rule for a null horizon between horizons with minutes | Accepted. Gap rule in 2.2.3; note in 3.2; FB-10. |
| H12 | minor | `journey_time_note` contradicted the table | Accepted, same as B1. New constant `JOURNEY_PLAN_NOTE` (3.4, BJ-21). |
| H13 | minor | School flag null looked like "no school holiday"; "Malaysia" for Johor's calendar | Accepted (2.2.4, 3.3, FB-11). |
| H14 | minor | One accepted report switched the whole screen and removed the level block | Accepted. Basis needs 30 waits in 7 days on one leg; the level block is always returned; block rule in 2.3. Charts do not mix units: a missing group reads "No reports". |
| H15 | minor | Analytics showed the fetch time, not the latest observation | Accepted, same as B16. `latest_observed_at`; for levels `latest_bucket_at` (the newest period with camera rows, which the existing loop can give without a new read). |
| H16 | minor | Demo rows were called "reports" | Accepted. "Generated demonstration waiting times", "generated values" (2.3, A8, S6). |
| H17 | minor | G6 claimed a test that does not cover the new repository | Accepted, same as B10 (4.3, 6.1, BD-10). |
| B1 | major | `JOURNEY_NOTE` contradicts an answer with both ends | Accepted (see H12). |
| B2 | major | Non-car plans: "Best time" and the details link leak car minutes | Accepted in part. The finding's second form is taken: the plan is stored, `is_recommended` is forced false when the order rests on car minutes, and the details link is hidden. Its first form (store nothing for these vehicles) is not taken, because the lead's direction B3 requires new calculations to be stored and listed. It stays open as Q3. |
| B3 | major | Name the camera checkpoint in `checkpoint_codes` for both directions | Accepted (see H5). The key is named `ranked_by`, as in the stored answer; `plan_checkpoint_code` added. |
| B4 | major | No year validator on `departure_time`: an extreme date gives 500 | Accepted (3.4, BJ-18). |
| B5 | major | The feed start must come from the manifest's last day | Accepted, merged with H8 (4.2, BD-07). |
| B6 | major | The worker test file was not named; a failed wait feed would skip the forecast | Accepted (4.2, 6.1, 7.1, BD-11). |
| B7 | major | Five date keys need `TEXT_ON_PURPOSE`; response fields must have no default | Accepted (3.1, 5.4, 6.1, BJ-03, BA-10). |
| B8 | major | No mapping for a plan leg on the card | Accepted (see H3); `forecast_generated_at` added. |
| B9 | minor | The list of count pins was inexact | Accepted. 6.1 rewritten with the lines read again; phase 5, `PHASE8_API_MODULES` and `test_p8_schemas.py` marked "checked, no change". |
| B10 | minor | G6: add the feed repository to `FORBIDDEN_MODULES` | Accepted in part. Added to the list in `test_api_phase8_imports.py`; G4 now names the test database. Not added to `test_api_phase7_imports.py`: that list bans `app.repositories.prediction_results`, which the API uses today, so it is applied to a narrower set of modules and its scope was not checked. |
| B11 | minor | `valid_at`, and a holiday source | Accepted. `JourneyWeather.valid_at`; `JourneyHoliday.sources` (6 keys). |
| B12 | minor | No way to say "no serving forecaster" in the level block | Accepted. `level_rule`, reason `no_level_rule`, BA-13. |
| B13 | minor | One `max_age_seconds` for two settings | Accepted. Two fields (12 keys). The measured setting is at `config.py:270`, not `:232` as the finding wrote. |
| B14 | minor | `estimate_options` signature; rows expire at the commit | Accepted (3.4 steps 1, 3, 5; BJ-19). |
| B15 | minor | Routes reach the app only through `router.py`; wave order unclear | Accepted (7.2: empty router file, wiring and pins at the start of wave 1). |
| B16 | minor | Latest observation time missing in J4 | Accepted (see H15). The key is named `latest_observed_at`. |
| F1 | major | The Home height budget did not hold at 360 x 740 | Accepted. Chrome corrected (556 and 512 dp); folded panel; card of at most five lines; Total 88; links in a `Wrap`; acceptance test FB-16. The confidence word stays on the card inside the one sub line; the range moves to the chart tooltip. The fold is put to the owner as Q9. |
| F2 | major | Pushed top-level pages open a way around RP10-9; the guard was described wrongly | Accepted. No header actions on the three pushed pages; guard on the bell and on the avatar fallback; sentence corrected (5.2, 5.5, FA-06, FA-07, FA-15). |
| F3 | major | Selection race at start, wrong-journey old data, drafts not reset | Accepted (5.3, selection rule in 2.0, FA-04, FB-17). |
| F4 | major | Existing tests that break were not named or owned | Accepted (6.1 with an owner column, 7.1, 5.2 for `p10_steps.dart`). |
| F5 | major | `TEXT_ON_PURPOSE`, the `analytics_` parser row, the mock fallback value | Accepted. Both remedies for the parser row are taken: the fixtures are named `journey_waits_*` and the new rows stand first (6.1, 6.2). |
| F6 | major | The card was defined only for a `JourneyLeg` | Accepted (see H3). `fromPlanLeg` takes the basis; the departure time stands once above the cards (`trip.for`). |
| F7 | major | The "Updating" mark and the data-source credits were dropped silently | Accepted (2.0, 2.2 to 2.4, 5.6, FB-12, FB-18). |
| F8 | minor | Level-coloured text fails contrast on the light theme | Accepted. Level figure rule in 2.0; FA-11. |
| F9 | minor | Two dropdowns per row cut the direction text | Accepted. Four dropdowns in three rows (2.1, FA-10). The one-"Crossing" alternative is Q11. |
| F10 | minor | Dash marks nothing when every segment is dashed | Accepted in part. Leg marking by colour and stroke is taken (2.2.3). The part "the Now point is filled when `is_observation` is true" is not taken: it contradicts H1; the filled dot comes from `measured.congestion_level` of the camera leg only. |
| F11 | minor | Three summary cards and the About sheet overflow | Accepted (2.3.1, 2.7, FC-10, FB-14). |
| F12 | minor | `_Part` is private to the old Home file | Accepted. `lib/core/request_part.dart`, FA-14 (5.1, 5.3, 7.3). |
| F13 | minor | `demo_notice.dart` holds no screen list; the pin-test rule was missing | Accepted (6.1, 6.3). |
| F14 | minor | The measurement time was missing from Home in the minutes state | Accepted. "Level measured hh:mm" on the card in every state that has it; forecast time under the chart; footer "Received hh:mm". |

## Changes after review (9 December 2026)

Behaviour that the sections above describe and that was changed after the adversarial review and the live emulator check of 9 December 2026. Where a row and an older section differ, the row holds.

| id | what changed | why |
|---|---|---|
| R1 / R10 (backend) | 3.5, level block, `busiest_period` (`JourneyLevelBusiest`): a band is named only when its HIGH-or-SEVERE share is above 0; among those bands the highest share wins, on an equal share the earlier band. When at least one band has a share and none is above 0, the answer is `band_code` null, `high_or_severe_share` null and the NEW reason `no_high_or_severe_periods`. `unavailable_reason` is now one of `not_enough_data` (a forecaster serves, no band has a share), `no_level_rule` (no forecaster serves), `no_high_or_severe_periods`, or null. The shares in `day_parts` are unchanged (a measured 0.0 stays 0.0). The observed-waits `busiest_period` is unchanged: a band takes part only with 30 waits on both sides. Code: `backend/app/services/analytics.py` (`journey_level_busiest`), `backend/app/schemas/journey_analytics.py`. Tests: BA-14 changed (it pinned `00_05` at 0.0), three new rule tests. | The old rule named the first band with a share even at 0.0: "Busiest period 00-05" for a checkpoint with no Heavy or Severe period, a tie-break shown as a finding. |
| R8 (backend) | 3.4 steps 3 to 5: the estimates of J3 are read ONCE. `planner.estimate_options` now returns an `OptionEstimates` record (the options and what they were read for); `planner.recommend` takes it as the new optional argument `estimates` and then stores the plan from those options without a second read (it refuses estimates of another request with a ValueError). `journey_plan` passes it. So the camera leg of every table row is the option the stored plan ranked: the `is_recommended` row is the best shown row by `ranked_by`, and `GET /planner/{plan_id}` shows the same figures, also when a new forecast cycle is stored during the request. The statement "planner.py adds estimate_options only" no longer holds: `recommend` gained the optional argument; `POST /planner/recommend` passes none and is unchanged. Still one commit, last (BJ-19). LIMIT that stays: the two checkpoints are read by separate statements under READ COMMITTED, so in that same rare moment the copied level of the leg without cameras can come from a neighbouring cycle; that leg has no minutes and takes no part in the ranking (J1 has the same property). Tests: two new R8 tests in `test_journey_plan.py`; BJ-19 reads `estimates.options`. | Two reads of the camera checkpoint could see two forecast cycles: "Best time" on a row whose shown minutes were not the smallest, and other figures on "Full details". |
| R9 (backend) | 4.2 step 2, 4.4, BD-07, BD-09: the feed start rule is per series. Every series starts at the slot after the slot of its OWN newest synthetic row, but never earlier than 28 days before FEED_START (FEED_START = 00:00 Singapore time of the day after the bundle's `end_date`); a series with no row starts 28 days before FEED_START (`wait_feed.FEED_BACKFILL_DAYS = 28`, `wait_feed.earliest_start`). Unchanged: at most 336 slots per series and pass, oldest first; never a future row; one transaction per pass. Consequences: (a) after a demo reset the Malaysian series (which the bundle never holds) are filled for the 28 days before FEED_START, over five passes (about five worker cycles; the newest days come last); (b) a series the bundle holds goes on right after its own newest bundle row, so it can get feed rows late on the bundle's last day; no slot of a series holds a bundle row and a feed row; (c) a database on which the feed has already run is not back-filled (its newest rows are recent). 4.4 now also covers the reset case. Tests: BD-04, BD-06, BD-07 and both BD-09 tests changed to the new rule; new test of the reset case (rows on all 28 dates for JB_CIQ and SECOND_LINK, a combined J4 figure on each of the 7 days). | With one start (FEED_START) for all 16 series, a reset left JB_CIQ and SECOND_LINK without rows before today: six one-sided days and a lopsided, unflagged 7-day figure in J4. |
| MINMAX (backend, lead decision) | 3.5: `min_wait_minutes` and `max_wait_minutes` (in `WaitFigure`, `JourneyWaitGroup` and `CheckpointWaitFigure`) are rounded to one decimal, half up, like the means (stored 6.45 -> 6.5, 20.25 -> 20.3). The app prints what the API sends. | A wait is stored with two decimals; the app showed means with one decimal next to smallest and largest values with two. |
| WMO1 (backend, lead decision) | 3.3 condition table: WMO code 1 ("mainly clear") maps to `clear` (it was `partly_cloudy`); `partly_cloudy` is code 2 alone. | Code 1 is "mainly clear" in the provider's code list. |
| R23 (Planner) | 2.4 block 4 (`trip.timeError`): the time error (the app's own range check or the API's 422 sentence about the time) is removed as soon as the time is set again: a tap on "Leave now" or a confirmed pick in the pickers. Leaving a picker without a time keeps the earlier time and its error. The next press of "Calculate Journey" checks the time again; a time out of range is still never sent. Code: `lib/features/planner/journey_planner_screen.dart` (`_pickTime`, the "Leave now" chip). Tests: PL9-1a extended, one new R23 test, the 422 test extended (`test/planning/journey_planner_screen_test.dart`). | The red line stayed under the button after the time on screen had been changed to a valid one, until the next press. |
| L3 (Planner) | 2.4 block 7 and 2.4.1: under the table of departures the API's two notes (`pattern_note` when given, `journey_time_note` always) are no longer always on screen. They stand in ONE row inside the card `trip.later`, key `trip.notes`, title "About this estimate" (`AppTexts.tripNotesTitle`), folded at first; a tap opens it in place and shows both texts, word for word as the API sends them, under their unchanged keys `trip.patternNote` and `trip.journeyNote`; a second tap folds it. The caption `trip.best` stays in view above the row. A new answer after a request shows the row folded again. Code: `lib/features/planner/journey_plan_view.dart` (`_EstimateNotes`). Tests: the tests of the two notes open the row first; the overflow tests at 360 and 320 dp run with the row open. | Owner: no long explanations on the Planner. The two paragraphs took about nine lines at 360 dp. |
| R25 / R29 (onboarding, travel preferences; answers Q7 in part) | 5.6 said onboarding is unchanged, and Q7 was open. Now: (a) when the travel answers are saved in first-run onboarding (not on Profile > Travel preferences: see the row "R25 / R29 edit mode" below) and NO journey selection is stored on the phone yet, the shared journey selection is stored from the answers: `usual_direction` gives the direction, `preferred_checkpoint_code` gives its crossing (WOODLANDS, JB_CIQ -> CAUSEWAY; TUAS, SECOND_LINK -> SECOND_LINK); an answer that was not given keeps the default (SG_TO_MY, CAUSEWAY); the vehicle is not asked and stays `car`. With neither of the two answers nothing is stored (the first-run panel stays expanded). A stored selection, or one chosen in this run, is never replaced; a store that cannot be read is left alone, and a store that does not answer within 2 s is not waited for (the save then ends without a journey). "Skip for now" and a failed save store nothing. No network call is added: Home then makes its first request for that journey (5.3 unchanged: the selection is read from the key-value store only; `_load` does not read the preferences, so a sign-in on another phone still starts from the default). (b) The two first-run texts name "Profile" and say what is true: "These answers set your first journey on Home, Analytics and Planner, when none is saved on this phone yet. They are also the defaults of "Compare both crossings" and are used for your alerts. You can change them later in Profile > Travel preferences." and "Local alerts can be turned on later in Profile > Alerts." (`AppTexts.onboardingIntro`, `AppTexts.onboardingAlertsHint`; keys `onboarding.intro`, `onboarding.alertsHint`). Code: `lib/providers/journey_selection_provider.dart` (`journeySelectionFromAnswers`, `seedFromAnswers`), `lib/features/onboarding/onboarding_screen.dart`. Tests: `test/account/onboarding_test.dart` (new group and four changed tests). | The first-run screen promised that the answers set the planner's defaults and pointed to "Settings"; Home, Analytics and Planner ignored the answers and no screen is called Settings. |
| R24 (emulator test steps) | 5.2 / 6.1, `integration_test/`: a tap on a button of a list is made only in a frame in which a tap at its centre reaches it (`p10TapWhenHittable`: scroll into view, one frame, hit test, tap; at most 10 s). `p10OpenOverview` and `_expectHome` (app_flow) scroll and tap again when "All checkpoints" has not appeared 3 s after a tap (at most 5 taps); `p11_timing_test.dart` taps `home.openOverview` only when it is reachable, starts `overview_ms` at the tap that was made, and taps again when the page is not there 2 s later (it still does not wait for Home to settle). No app code changed. These files were compiled and analysed only, not run on the emulator. Test on mocks: two new R24 cases in `test/observations/p10_steps_test.dart` (they fail with the old steps). | The answers of Home could arrive between the scroll and the tap and move the button below the end of the list; the tap then landed on the bottom bar and the run failed with "Not found within 30 s". |
| R26 (Phase 10 helper) | 6.1 (`scripts/p10/app_step.py`): the words the helper writes into record.json and record.md name the screen that was really compared in step 12: "The page All checkpoints (opened from Home) equals the API ...", evidence lines `All checkpoints <code> <direction>: ...`, "the answers read when the app showed the page All checkpoints (opened from Home) (RUN/samples_home)", step text "The app on the emulator; the page All checkpoints (opened from Home) compared with the API" (`scripts/p10/main.py`), sample note "by the helper when the app showed the page All checkpoints (step 12)" (`scripts/p10/record.py`), and one new evidence line after the first picture: "the picture 01_home shows the page All checkpoints, one tap from Home; the new Home screen (the journey cards, the total and the chart) is not compared in this step". NOT renamed, because the integration test, the helper's tests and earlier records use them: the markers `home` and `hometext`, the picture `test_mode_p10_<run>_01_home.png`, the folder `samples_home`, the files `..._home_snapshot_<n>__...json` and the function names. `docs/phase10_e2e_record.md` (earlier runs, when the cards were on Home) is not changed. Tests: `backend/tests/test_p10_e2e_app_step.py` (T10E-08 and T10E-06 pin the new words). | The next record would have said that Home was compared with the API, while the new Home is compared with nothing in that run. |
| R2 / R17 (Analytics) | 2.3 table row 5 and 2.3.3, Today card: THREE forms, not two. (a) Basis `observed_waits` with waits today: unchanged ("Today's Waiting Time"). (b) `today.observation_count` 0: unchanged ("Today's Congestion", "No waiting times recorded today.", the level row). (c) NEW, basis `level_fallback` with `today.observation_count` above 0: title "Today"; the line `waits.today.few` "8 reports today. Too few in the past 7 days to show waiting-time charts." ("8 generated values ..." in demo); one row per checkpoint with the API's `today.legs[]` figure, its count and its "few reports (n)" mark ("No reports yet" for a side without any); then the level row. No figure for both sides and no shortest/longest row in this form. The sentence "No waiting times recorded today." is printed only for a count of 0. The summary card stays in its congestion form. Code: `lib/features/analytics/waiting_analytics_screen.dart` (`_TodayCard`). Tests: two new R2/R17 tests (`test/planning/waiting_analytics_screen_test.dart`). | The fallback form always said that nothing was recorded today, also with accepted reports of today, while the footer of the same page gave the time of today's latest report. |
| R3 (Analytics) | 2.3.1 (cards Today and 7 days) and 2.3.3 (row "Both sides"), A6: the low-sample line of a figure for both sides no longer prints `observation_count` of the group. It names each checkpoint whose own `legs[].low_sample` is true with its own `legs[].observation_count`: "few reports: BSI 4", or "few reports: Woodlands 20, BSI 20" ("few values: ..." in demo); the Today row reads "sum of the two averages, few reports: BSI 4". A group marked low without a low checkpoint (not an answer the API gives) shows the words alone. "few reports (n)" stays for a figure of ONE checkpoint (leg rows, tooltips, comparison). A6 adds: "A figure for both sides is marked when either checkpoint has fewer than 30." Code: `lib/widgets/journey/analytics_summary_card.dart` (`fewWords`), `AppTexts.waitsFewLegs`. Tests: FC-10 low-sample test rewritten (it pinned "few reports (12)" from the group count; cases 300 + 4 and 20 + 20), screen test changed (it pinned "few reports (1,246)"), one new screen test. | The group is low when EITHER side is below the limit, and its count is both sides together: 300 + 4 read "few reports (304)" next to a help text that says "fewer than 30". |
| R4 / R21 (Analytics, About sheet) | 2.3 "Count words", 2.3.3, 2.7 (A6, A7), S6: with `data_source` `synthetic` the two Today rows read "Shortest single value" and "Longest single value" (real data: "... single report", unchanged). In the About sheet shown with demonstration data, A6 has the lead "Generated values" and a demo text ("In demonstration mode analytics use generated waiting times. Nobody reported them. Each figure shows how many generated values it rests on. Fewer than 30 is marked as 'few values'. ... Shortest and longest are single values at one checkpoint."), and A7 has the lead "No values". The ids A1 to A11 and A8 are unchanged. S6 for the demo fixture now expects "Shortest single value". Code: `AppTexts.waitsRowShortest/Longest`, `AppTexts.aboutReports(.., synthetic)`, `lib/widgets/journey/about_figures_sheet.dart`. Tests: S6 screen test changed (it pinned "Shortest single report" on the demo fixture) and now checks that no text of the demo page contains the word "report"; new About test. | A generated value was called a "report" on the card that says "Generated values" two rows below, and in the About statements shown in demo. |
| R5 / R20 (Analytics) | 2.3 first paragraph and block 8: besides the three load moments, the answer is asked again when the tab is shown again or the app resumes AND the answer on screen is older than 5 minutes (`kWaitsReloadAfter`), was received on another Singapore date, or is an answer for another date than the current Singapore date. No refresh timer: the age check runs at those two moments only (the one timer of the screen is the midnight timer of the row "R5 / R20 midnight" below); the figures stay until the new answer arrives; a failed request follows the old-data rule. "Today" is the day of the answer (`daily_end_date`; if unreadable, the Singapore date of `retrieved_at`). When it is not the current Singapore date at a build, no text says "today": a line above the figures (`waits.otherDay`, "These figures are for Tue 8 Dec, not for today."), the cards "Tue 8 Dec, both sides" and "Heavy/Severe, Tue 8 Dec", the Today card "Waiting Time, Tue 8 Dec" / "Congestion, Tue 8 Dec" / "Tue 8 Dec", "No waiting times recorded on Tue 8 Dec.", "Heavy or Severe on Tue 8 Dec: 25% of 280 measured 5-minute periods (of 288)" (no "so far"). Footer: "Received Tue 8 Dec 23:50" when not received today; the latest camera period carries its day when it is not of the current date (compared with the phone clock, not with `retrieved_at`). The limit first written here (a page left open and untouched in the foreground across 00:00 was not rebuilt) is removed by the row "R5 / R20 midnight" below. Code: `waiting_analytics_screen.dart` (`WidgetsBindingObserver`, `_reloadIfOutdated`, `waitsAnswerOtherDay`). Tests: new group "R5 R20" (six tests, with a fake clock). | The tab keeps its state for the life of the process: an answer of yesterday stood under "Today" with "Received 23:50" and no date. |
| R6 / R18 (Analytics) | 2.3.2 and 2.3.5, level fallback: a share of exactly 0 keeps its API value (the bar has no height) and gets a mark of its own on the axis, in the slot of the grey marker: a "0" above a short line in the bar colour (`WaitsZeroMarker`). A touch shows the bar's tooltip ("Sat 5 Dec: 0% of 250 measured 5-minute periods (of 288)"). The legend then has the entry "No period at Heavy or Severe"; "Not enough data" with the grey marker stays for a null share only. No value is changed and no percentage stands without its periods. Code: `weekly_waiting_time_chart.dart`, `peak_hour_bar_chart.dart`. Tests: three new R6 tests (a real tap on the mark). The minutes bar chart of the day parts: see the row "R6 / R18 minutes" below. | fl_chart paints nothing for a rod of height 0 and takes a touch only on the rod: a measured 0 % looked emptier than a missing value and its period count could not be read. |
| R19 (Analytics, app side of R1) | 2.3.1 (Busiest card), 2.3.5: reason `no_high_or_severe_periods` (`LevelBusiestReasons.noHighOrSeverePeriods`): the card value and the caption read "No Heavy or Severe periods" ("Busiest period: No Heavy or Severe periods"), no band is highlighted. Also for an answer of an older server that names a band with `high_or_severe_share` 0: the band is not shown as busiest. Code: `waitsBusiestBand`, `waitsNoLevelBusiestWords` (`weekly_waiting_time_chart.dart`). Tests: card, caption and screen tests with a MADE-UP variant of the fallback fixture. | A busiest period was named where nothing was ever busy. |
| R22 (Analytics) | 2.1 / 5.3, "Change" sheet: the sheet listens to the shared selection. When it changes while the sheet is open (the bottom bar is not covered by the sheet), the draft is reset to the new value. "Apply" on the untouched sheet then reloads that journey and writes nothing back. Code: `_ChangeSheet` (`ConsumerStatefulWidget`). Tests: one new screen test, one new shell test (`test/live/journey_shell_test.dart`). | "Apply" wrote the journey the sheet was opened with over a newer choice made on Home. |
| R28 / L4 (Analytics, lead decision, owner's wording) | 2.3 block 6, 2.3.1, 2.3.5: the bands are named "12AM-5AM", "5AM-10AM", "10AM-4PM", "4PM-9PM", "9PM-12AM" everywhere (card, caption, tooltips, axis); the API codes stay `00_05` and so on; a code the app does not know is shown as it is. The chart title is "Peak Hours" in both bases. Under the bars a label stands on two lines ("4PM-" above "9PM") and is scaled to the room of its band, so it is never cut and never overlaps (320 and 360 dp tested); the chart is 14 dp taller so the bars keep their height. Code: `bandLabel` (`lib/core/labels.dart`), `PeakHourBarChart.axisLabel`, `WaitsAxisLabel.maxWidth`. Tests: every test that named a band or the old title changed. | The owner asked for these labels and for a chart called Peak Hours; "16-21" can be read as dates. |
| L6 (Analytics) | 2.3.2, 2.3.5, minutes charts: the value axis ends at a tick at or above the largest mean drawn (`waitsMinutesScale`: steps of 1, 2, 5, 10, 20, 50 ... minutes, at most five steps), the top grid line carries its number, and the grid uses the same step. The percentage charts stay 0 to 100. A drawing scale only: no figure changes. Tests: new L6 tests (means of 6 to 9 give an axis to 10). | The axis ended at the largest value: only 0 and 5 were labelled and the lines ran above the last labelled grid line. |
| R0 / R11 / R27 / L1 (Home) | 2.0 selection rule, 2.1, 2.2 blocks 3 to 5, 5.3: Home now follows the Planner's rule. While the dropdowns of the open panel differ from the journey that was last checked (the stored selection), the two cards, the total and the chart are not shown; ONE line stands in their place, key `home.pendingSelection`: "Press Check Waiting Time to see this journey." (`AppTexts.homePendingSelection`). The figures return when "Check Waiting Time" is pressed (the new journey is loaded) or when the dropdowns are set back to the checked journey (no request). What belongs to the hidden estimate goes with it: the demonstration notice of the estimate, its old-data and "Updating" banners, its error panel and the line "Received hh:mm". The timed refresh of the checked journey runs on underneath; a draft is never requested or stored. "Change" alone (dropdowns equal to the checked journey) hides nothing. Tests: `home_screen_test.dart` S3 CHANGED (it pinned that the Woodlands cards stay), six new tests (vehicle, direction, first run, banners, error, refresh), one new shell test. | Car minutes stood under a panel that read "Motorcycle" or "Bus", and one crossing's or direction's figures under dropdowns that named another: a car value shown for another vehicle. |
| R7 / R15 (Home) | 2.2.1, 2.2.3, 2.5, F14: a time printed as a clock time alone ("Forecast made", "Level measured", "From <checkpoint>", "Camera data from", the chart tooltip "<checkpoint>, measured", the valid time of the weather values, "Received") carries its day when it is not on the current Singapore date: "Forecast made 6 Dec, 09:12", "Level measured 9 Dec, 23:58", "Singapore 31 °C, rain (9 Dec, 23:45)". On the current Singapore date it stays the time alone. One helper, `AppTexts.sgClockOrDate(instant, now:)`; the widgets take the screen's clock as `now` (without it: the time alone, as before). | A forecast made three days ago read "Forecast made 09:12", as if it were of today. |
| R12 / L5 (journey dropdowns, all tabs) | 2.1, FA-10 (`GlassDropdown`): the whole box of a dropdown opens its menu: the label, the padding and both edges, at least 44 dp high and as wide as its place (before, only the value text and the arrow answered a tap). The opened menu has the colour of a glass card (`GlassDropdown.menuColorOf`: the glass fill over the page background) and corners of 20 dp (`AppRadius.md`), in the light and in the dark theme. | Taps near the edge of a box did nothing; the menu was a flat square sheet that did not match the cards. |
| R13 (Home chart, journey dropdowns) | 2.2.3, 2.1, small-screen rules: (a) the axis texts of the forecast chart stand on ONE line each, are never broken inside a word and never overlap; they follow the system font size up to 1.3 and no further (`WaitingTimeForecastChart.maxAxisTextScale`), the width of the value column and the height of the time row are measured from the texts, and a label that still does not fit is drawn smaller as a whole. The plot keeps its 132 dp of drawing height; at text scale 1.0 nothing changes. All other texts of the card follow the full system setting. (b) A dropdown value, label or menu item is never cut with dots: when it does not fit on its line it is drawn smaller as a whole. Tests with the real font at 320, 360 and 411 dp and text scales 1.0 to 2.0 (`forecast_chart_fit_test.dart`, `journey_panel_fit_test.dart`, `home_first_screen_test.dart`). | From text scale 1.15 "Moderate" broke as "Modera / te", axis words ran into each other and dropdown values ended in dots. |
| R14 (Home) | 2.2 block 1 (`home.clock`): the clock line shows the new minute at the change of the minute (a one-shot timer to the next full minute, set again each time). It sends no request. It is stopped while Home is not the visible tab or the app is in the background, and the line is right at once on return. When the day changes at 00:00 Singapore time, the times of the answer on screen get their day (R7). | The line was written only when the screen was built for another reason, so it could stand minutes behind. |
| R16 (Home) | 2.0 "Updating" rule, 2.5, 5.6: the rule of the estimate (SCR9-9) also holds for the weather and holiday line. While its request runs and the answer on screen is older than twice the refresh interval and not marked old, the line is not shown; its placeholder (`home.context.loading`) stands in its place, with no weather credit. A fresh answer replaces it; a failed request brings the saved answer back under the old-data banner, which names its day. A pause shorter than twice the interval keeps the line. | After a night in the background "No public holiday today" and yesterday's weather stood unmarked while the refresh ran. |
| R30 (Home card) | 2.2.1 "More rules", H1: the card of a Malaysian checkpoint presents a value of the source checkpoint as copied ("From Woodlands hh:mm", badge "Estimate") ONLY when that value is the camera-measured level. A level or minutes that come from the model have the badge "Forecast, estimate" and the time line "Forecast made hh:mm" (none when the API gives no forecast time). With no level at all the card reads "No data" and names the camera rows of the source in words that cannot be read as a copied level: "Woodlands camera data from hh:mm". The Singapore card is unchanged. Test: the earlier test only checked that a time is present; it now pins every line word for word. | A model level was shown under "From Woodlands 14:02" as if it had been measured by the camera at that time. |
| L2 (Home chart) | 2.2.3: the line under the level chart (`home.chart.sub`) reads "Waiting times are estimated for cars only." (`AppTexts.chartCarsOnly`, the same words as the total card) when the vehicle is not the car. "No waiting-time estimate yet" stays for the car only. | "yet" promised motorcycle and bus riders an estimate the model does not make. |
| R5 / R20 midnight (Analytics, integration) | 2.3 first paragraph ("no timer") and the row R5 / R20 above: the screen has ONE timer. While the tab is on screen and the app is in the foreground, a one-shot timer waits for the next 00:00 of the Singapore clock (`_armDayTimer`). When it fires the page is rebuilt, so the figures of the day that has ended carry their day in place of "today" at once, the answer of the new day is asked once (`_reloadIfOutdated`), and the timer is set for the following midnight. It is cancelled while the tab is hidden or the app is in the background (the day is checked on return, as before) and when the screen is disposed. Nothing is asked on a schedule otherwise: there is still no refresh timer. A request that is already running at 00:00 is not doubled; if its answer is of the ended day, the figures stay marked with their day until the next pull, tab return or resume. Code: `waiting_analytics_screen.dart`. Tests: two new tests in the group "R5 R20" (a page left open across 00:00; midnight in the background and under a hidden tab). | Honesty rule "an old value never reads as current": without it a page left open across midnight kept yesterday's figures under "Today" until it was touched. |
| R6 / R18 minutes (Analytics, integration) | 2.3.5, minutes chart of the day parts (basis `observed_waits`): an average of exactly 0.0 min keeps its API value (the bar has no height) and gets the zero mark on the axis of its band (`WaitsZeroMarker`, the line in the colour of that checkpoint, a neutral colour when both checkpoints are at 0). A touch shows the words of the bar ("12AM-5AM: Woodlands 0.0 min (31 reports)", one line per checkpoint at 0). A band has one place for a marker: when one checkpoint has no report and the other an average of 0, the grey marker says both lines. The legend then has the entry "Average of 0 min" (`AppTexts.waitsZeroMinutesLegend`). No value is changed. The weekly minutes chart is a line chart: a point at 0 is drawn on the axis and needs no mark. Code: `peak_hour_bar_chart.dart` (`observedZero`, `observedMarkerWords`), `weekly_waiting_time_chart.dart` (colour of the mark). Tests: two new R6 widget tests (MADE-UP variant of the observed fixture, a real tap on the mark). | The same defect as R6 / R18 in the other basis: a real average of 0 looked like nothing, while a missing value had a marker. |
| R6 / R18 font size (Analytics, closing pass) | 2.3.2, 2.3.5 and the row R6 / R18 above: the zero mark (`WaitsZeroSign`: the "0" above the short line) is a mark of a fixed size, like the icon of the grey marker. Its "0" does not follow the font size of the phone (`TextScaler.noScaling`; 12 dp of number and 3 dp of line in the slot of 18 dp), and the drawing sits in a `FittedBox(scaleDown)`, so it can never be pushed out of its slot. The words of the mark (tooltip, legend entry, the day or band label) follow the font size as before. Unchanged (R28): a mark on an axis is drawn with its label, and a label wider than the room of its day or band is drawn smaller as a whole, the mark with it (grey marker and zero mark alike); the mark in the legend keeps its full size. Code: `lib/widgets/journey/weekly_waiting_time_chart.dart`. Tests: `test/planning/waiting_analytics_fit_test.dart` (new; real font, font scales 1.0 to 2.0, both fallback charts, the minutes day-part chart and the legends), one new test with two font scales in `waiting_analytics_widgets_test.dart`. | From the font scale 1.3 the "0" grew out of its 18 dp slot: an overflow on every mark (1 px at 1.3, 9 px at 2.0) and, in a release build, the coloured line pushed onto the label below. |
| R19 card (Analytics, closing pass) | 2.3.1 layout line ("Value: `titleMedium` in a `FittedBox`, one line") and the row R19 above: a card value that is WORDS in place of a figure ("No Heavy or Severe periods", "Not enough data", "No levels yet"; `AnalyticsSummaryData.isWords`) is no longer forced onto one line. It is drawn in 12 px bold, wrapped at the spaces on as many lines as it needs (at most three at 340 to 411 dp), never scaled down and never cut; it follows the font size of the phone up to 1.3 (`AnalyticsSummaryCard.wordsMaxTextScale`) so that a single word still fits the narrowest card. A figure (minutes, a percentage) or a band keeps its one line in `titleMedium` in the `FittedBox`. The row uses `IntrinsicHeight`, so the three cards stay equally high. Code: `lib/widgets/journey/analytics_summary_card.dart`. Tests: `waiting_analytics_fit_test.dart` (real font at 340, 360, 393 and 411 dp: 12 px, no word broken, cards equal; 320 dp; font scales 1.3 and 2.0), two new tests in `waiting_analytics_widgets_test.dart`. | The 26-letter sentence on one scaled line was 5 to 7 px high on the card ("Not enough data" 9 to 11 px): on screen, but not readable. |
| R2 / R17 basis line (Analytics, closing pass) | 2.3 block 2 (the table row "no rule serves"): the line "No waiting times and no congestion levels available yet." is printed only when the answer holds no waiting time of the journey at all (`today.observation_count` 0, `week.observation_count` 0 and `latest_observed_at` null). When no rule serves and waiting times exist (too few for the charts), the line reads "Not enough waiting times recorded yet. No congestion levels available yet." (`AppTexts.waitsBasisFewNoLevels`). Footer (block 8): when a report time follows the camera text, the camera text ends with a full stop: "No camera period yet. Latest report 9 Dec, 13:40." (alone it stays "No camera period yet"). Code: `waiting_analytics_screen.dart` (`_BasisLine.textOf`, `_LatestLine.textOf`). Tests: new group "O5 no level rule with waiting times" (two tests) in `waiting_analytics_screen_test.dart`. | With no serving forecaster and 8 reports today the page said that no waiting times are available, directly above "8 reports today" and "20.0 min (8 reports)"; the footer joined two texts without a full stop. |
| R25 / R29 edit mode (travel preferences, closing pass; for the lead to confirm) | The row R25 / R29 above, part (a): the journey selection is stored from the travel answers ONLY by the save of first-run onboarding, whose intro says so. The save of Profile > Travel preferences (edit mode) saves the answers and never sets or stores the journey of Home, Analytics and Planner, also when none is stored on the phone yet (a user who skipped onboarding then still sees the first-run panel on Home and chooses there). Everything else of the row is unchanged. Code: `lib/features/onboarding/onboarding_screen.dart` (`_save`). Tests: `test/account/onboarding_test.dart`: the edit-mode test CHANGED (it pinned `car|SG_TO_MY|CAUSEWAY` stored after a save on Travel preferences; it now pins that nothing is stored), one new edit-mode test with both journey answers. | The edit page shows no intro, so nothing on it said that a save there also switches Home, Analytics and Planner to another journey; the task named the save of onboarding only. The other choice (keep the behaviour and say so in one line on the edit page) was not taken. |
| R7 Planner (lead, 10 December 2026) | 2.4 blocks 3 and 9 and the row R7 / R15 above, which covered Home only: on the Planner the receive time `trip.received` always carries its day ("Received 9 Dec, 14:05", `AppTexts.receivedDated`), because the Planner has no running clock and an answer can stay on screen into another day. A Planner card's "Forecast made hh:mm" carries its day when the forecast was made on another Singapore day than the time of the screen (`WaitingCardData.fromPlanLeg` takes `now` from `JourneyPlanView.now`); on the same day it stays clock-only, so the first screen keeps its height at 360 x 740. One new unit test in `test/journey/journey_widgets_test.dart`; `trip.received` pin changed in `test/planning/journey_planner_screen_test.dart`. | The verifier of the Home group found that the Planner still printed both times clock-only; an old time must never read as one of today. |
