# UI redesign proposal: glass design system (draft for owner approval)

Status: APPROVED by the owner on 4 December 2026 with the recommended
choices D1 (bundle Inter), D2 (keep the approved planner), D3 (add the
detections endpoint) and D4 (build Android; prove other widths with widget
tests). Built the same day; what was done and checked is in section 8.
Source: the owner's "Front-end UI/UX design prompt" (glassmorphism).

## 0. Starting point (checked in the code, 4 December 2026)

The Flutter app is not a prototype. It already has, and the redesign keeps:

| Already there | Where |
|---|---|
| Riverpod 3.5 state, go_router 18 routing, dio API client with JWT refresh | `lib/providers`, `lib/routing`, `lib/services` |
| Every screen talks to the FastAPI backend; nothing is hardcoded | `lib/services/*_api.dart` |
| Screens: welcome, login, register, onboarding, home, map, checkpoint detail (camera images, history chart, forecasts), planner + history + detail, analytics (7 views), alert settings, field report, settings, about | `lib/features/*` |
| Map with flutter_map + OpenStreetMap tiles (switchable off) | `lib/features/map/map_screen.dart` |
| Charts with fl_chart | `analytics_chart.dart`, `history_chart.dart` |
| Loading, empty, error and stale states; offline cache | `widgets/state_views.dart`, `services/response_cache.dart` |
| 47 test files (unit, widget, contract, integration) | `test/`, `integration_test/` |

So the work is a **new design system and new layouts over the existing data
layer**, not a rewrite. The folder layout stays `lib/features/...` (it is the
prompt's `screens/...` under another name); renaming would break 47 test files
for no user benefit.

## 1. What the data can and cannot show (honesty rules that shape the UI)

| Prompt asks for | What the backend has | What the UI will show |
|---|---|---|
| Estimated / predicted waiting time | No measured waits yet (decision 9); `predicted_wait_minutes` is NULL, every forecast says "class only" | A clear "Waiting time not available yet - congestion level only" line. Never a number. Turns on by itself if waits are added later. |
| Prediction confidence "only if calibrated" | Calibrated HIGH / MEDIUM / LOW from residuals (Phase 7) | The level as a badge, no percentage |
| Traffic trend vs previous observation | `/traffic/{code}/history` | Up / down / steady arrow from the last two stored buckets |
| Johor Bahru CIQ, Second Link CIQ | No camera on the Malaysian side; paired estimates copied from Woodlands / Tuas | Shown with a "Paired estimate" label and LOW confidence cap, as today |
| YOLO detection boxes on camera images | The API serves images and per-region counts, density and saturation; it does **not** serve box coordinates | Image + per-region counts and density beside it. Boxes would need a new endpoint (decision D3) |
| Journey planner: start location, destination, travel time | `/planner/recommend` takes direction, departure time, checkpoints; no routing or geocoding service in scope | Direction + departure + checkpoint comparison. "Travel time to the checkpoint: not available" (decision D2) |
| Analytics incl. weather and holiday context | 7 backend views incl. weather-impact and holiday-impact | All 7, with date and checkpoint filters where the endpoint supports them |
| Simulated camera feeds | Demo mode only, already labelled | Demo badge stays on every demo value |

## 2. Theme system

`lib/core/theme/` (replaces `core/theme.dart`):

- `app_colors.dart` - tokens. Dark (default): background #07111F, surface
  #101D30, primary #4D8DFF, cyan #38D9E8, purple #8B7CFF, text #F5F7FA,
  muted #A6B3C5. Light: same accents, background #EEF3FA, surface white,
  text #0B1A2E. Glass fill white 7% (dark) / white 60% (light), border white 12%.
- Congestion: LOW green, MODERATE yellow, HIGH orange, SEVERE red, unknown
  grey. The data's word "High" is kept (the prompt says "Heavy"); always shown
  as text + icon, never colour alone. Contrast checked to WCAG AA on both themes.
- `app_typography.dart` - type scale (display 32, title 22, heading 18, body
  15, caption 12). Font: see decision D1.
- `app_spacing.dart` - 4-pt spacing, radii 12 / 20 / 28.
- `app_motion.dart` - 150 / 250 / 400 ms, ease-out; respects the system
  "reduce animations" setting.
- `app_theme.dart` - `ThemeData` for dark and light from the tokens.
- Theme mode: System / Dark / Light in Settings and a toggle in the top bar,
  saved in shared_preferences.

## 3. Glass components (`lib/widgets/glass/`)

Built and tested before any screen:

| Widget | Use |
|---|---|
| `GlassCard` | translucent fill + 1px border + soft shadow, radius 20. **Real blur (BackdropFilter) only where content moves behind it** (navigation bars, map overlays, sheets, dialogs); cards over the fixed background use the same look without blur, because blur on every card makes low-end Android phones stutter |
| `AppBackground` | deep-navy gradient with two soft colour glows, drawn once |
| `GlassNavBar` / `GlassSideRail` | bottom navigation (phone), side rail (tablet/desktop width) |
| `GradientButton`, `GlassIconButton` | primary action (gradient), secondary actions |
| `StatusBadge` | congestion level: colour dot + word + icon, animated pulse on SEVERE only |
| `ConfidenceBadge`, `EstimateLabel`, `DemoBadge` | existing meanings, new look |
| `CheckpointCard` | name, level, trend, wait line, updated time, "View details" |
| `MetricTile` | a single number with label |
| `SkeletonBox` | shimmer loading placeholder |
| `GlassSheet`, `GlassDialog`, `AppToast` | bottom sheets, confirm dialogs, toasts |
| `EmptyState`, `ErrorState` | restyled `state_views.dart` |
| `ChartCard` | fl_chart wrapper: observed line solid, forecast dashed + shaded, "now" marker |

## 4. Navigation

| Width | Layout |
|---|---|
| < 600 (phones) | Top bar (logo, notifications bell, theme toggle, avatar) + glass bottom bar with 5 tabs |
| 600-1024 (tablets) | Side rail with icons + labels, two-column content |
| > 1024 (desktop / wide) | Full side bar, grid of 2-4 columns, larger map |

Tabs: **Dashboard · Live traffic · Predictions · Planner · Analytics**.
Avatar menu: Profile and settings, Alert settings, Report a wait (field
observations), About, Log out. Bell: alert settings and recent alerts.
The current "Map" tab moves into Dashboard (overview map) and Live traffic
(full map).

Transitions: shared fade-through between tabs, slide for detail pages.

## 5. Screen designs

Phone layouts below; wider screens put the same blocks side by side.

### Dashboard
```
[logo Causeway AI]            [bell] [moon] [avatar]
Good morning, <name>
Your Causeway traffic overview   Updated 10:42 (2 min ago)
[ SG -> MY | MY -> SG ]  direction switch
+--------------------+ +--------------------+
| Woodlands          | | Tuas               |
| (*) MODERATE  ^    | | (*) LOW      =     |
| Wait: not avail.   | | Wait: not avail.   |
| +60 min: HIGH      | | +60 min: LOW       |
| 10:40   Details >  | | 10:40   Details >  |
+--------------------+ +--------------------+
| JB CIQ  (paired)   | | Second Link (paired)|
+--------------------+ +--------------------+
+------------- map (glass frame) -------------+
|  4 coloured markers, tap -> mini sheet      |
+---------------------------------------------+
+------- AI prediction overview --------------+
| Next 2 h at Woodlands  [chart: past solid,  |
|  forecast dashed]  Model: Random Forest     |
|  status: serving  Last forecast 10:40       |
+---------------------------------------------+
```

### Live traffic
Checkpoint chips across the top; full-height map on wide screens. Grid of
camera cards (image, camera name, image time, level, vehicle counts from the
detector, density bar). Tap -> detail page: large image (pinch zoom), regions
with counts by type, density, saturation, confidence, detector version.
Pull to refresh.

### Predictions
Selectors: direction (stands for origin -> destination), checkpoint, date and
time, horizon (+30 / +60 / +120 min). Result card: predicted level (big
badge), confidence, waiting time line, basis (model / pattern / paired),
model name and version, data freshness. Chart: last 24 h observed + forecast
points. Fixed note: "Forecasts are estimates and can differ from real
conditions."

### Planner
Inputs: direction, departure time (now / pick), checkpoints to compare,
"compare later" hours. Results: one comparison card per option side by side,
recommended option highlighted **only when the backend gives a
recommendation**; otherwise "Not enough reliable data to recommend". History
list of saved plans.

### Analytics
Filter row: date range, checkpoint, direction. Tabs (scrollable chips): Daily,
Weekly, Monthly, Peak hours, Checkpoint comparison, Weather impact, Holiday
impact. Each in a `ChartCard` with tooltips, a "based on N buckets" line and
a table toggle for accessibility.

### Authentication and onboarding
Welcome (gradient background, logo, "Continue as guest", "Log in",
"Register"), login and register as glass forms, onboarding slides restyled.

### Profile and settings
Profile, theme mode, map tiles on/off, alert settings, about, log out with a
confirm dialog.

## 6. Build order (each step: code, tests, run on the emulator, then next)

1. Theme tokens + glass widgets + widget tests (both themes, three widths).
2. App shell: responsive navigation, top bar, theme toggle, transitions.
3. Dashboard.
4. Live traffic + camera detail.
5. Predictions (new screen; uses `/predictions/current` and `/predictions/{code}`).
6. Planner.
7. Analytics.
8. Authentication, onboarding, settings restyle.
9. Full test suite, overflow checks at 360 / 768 / 1280 px, golden-free
   widget tests for both themes, run on the Android emulator against the
   local demo API (port 8001), then a release build for the phone (R-9).

## 7. Decisions for the owner

- **D1 Font.** Inter / Poppins / Manrope must be downloaded once (TTF files
  bundled in the app; Google Fonts, SIL Open Font License, free). The
  `google_fonts` package instead fetches fonts from Google at run time on
  every phone. Options: (a) you allow a one-time download of Inter to bundle
  it (recommended); (b) keep Roboto, the Android system font (no download).
- **D2 Planner start / destination and travel time.** Needs a routing and
  geocoding service (a new external API with keys and terms) = a scope change.
  Recommended: keep the approved planner (direction + time + checkpoints) and
  show travel time as "not available".
- **D3 YOLO boxes on camera images.** Needs a new read-only backend endpoint
  that returns the stored box coordinates per frame (the boxes are kept,
  `keep_detections: true`). Recommended: yes, as a small backend addition with
  tests, or no (counts and density only).
- **D4 Platforms.** Only Android can be built on this PC. iPhone needs a Mac;
  Windows desktop needs Visual Studio. Recommended: build and test Android;
  prove tablet and desktop layouts with widget tests at those widths.
