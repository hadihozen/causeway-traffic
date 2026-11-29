# Screenshots of the DEMONSTRATION: waiting times in both directions

**EVERY PICTURE AND EVERY NUMBER IN THIS FOLDER IS SYNTHETIC.**
The data is invented. It comes from the demonstration database
`causeway_traffic_demo` and the demonstration API on port 8001.
It is not real traffic. It is not a result about traffic or about model
quality. The congestion score is never a waiting time.

If you use a picture in a report or on a slide, write next to it:
"SYNTHETIC demonstration data - not real traffic".

- There are two sets of pictures, both taken on the emulator
  `causeway_api35` on 25 November 2026:
  - `demo_synthetic_01_...` to `demo_synthetic_21_...`: taken between 12:00
    and 12:09 Singapore time (SGT), BEFORE the change of that afternoon. They
    show the OLD layout (the notice scrolls away). See the next section.
  - `demo_synthetic_pinned_01_...` to `demo_synthetic_pinned_24_...`: taken
    between 15:14 and 15:29 SGT, AFTER the change (the notice is pinned).
    See the section "The pictures after the change".
- The clock at the top of each picture is the clock of the emulator in UTC
  ("4:00" is 12:00 SGT). The app itself shows Singapore time.
- Demonstration version on the screens:
  `random_forest/demo-waits-v2-r20261125t033655` (trained on synthetic data).
- **This was midday. No peak is live at midday.** The live minutes are low in
  both directions (about 9 to 18 minutes). That is expected.
- The evening peak towards Malaysia is seen in pictures 16 to 18 (the planner
  reads the pattern of a working day).
- The morning peak towards Singapore is NOT in any picture. In the app it
  shows in minutes only on Home and on the WOODLANDS and TUAS screens, and
  only between about 04:30 and 08:30 SGT. See `demo_synthetic_peaks_table.txt`
  for the pattern in numbers.

## The old pictures (01 to 21) show the state BEFORE the change

Until the afternoon of 25 November 2026 the purple notice "Demonstration
data - not real traffic" was the first item of the list, with a margin at
both sides. It scrolled away when you scrolled down. Since that afternoon
the notice is pinned: it stays under the title bar at every scroll position
(see "The pictures after the change" below). So every picture from 01 to 21
shows the OLD layout.

- The three pictures named `..._NOTICE_SCROLLED_AWAY.png` (02, 03 and 04)
  show the state before this change: Home scrolled, waiting times on the
  screen, and **no purple notice and no word "demonstration" or
  "synthetic"**.
- The other scrolled pictures (06, 07, 08, 09, 11, 12, 13, 14, 17, 18 and
  20) have no purple notice either, although their names do not say so.
  They carry only the small grey text "model trained on synthetic data
  (demonstration)" (06 to 14) or the sentence "Demonstration data - not real
  traffic." inside the plan text (17, 18, 20). This was checked by counting
  the purple of the notice (colour 6A1B9A) in each file: zero in all
  fourteen. Picture 06 was also looked at by eye.
- Pictures 01, 05, 10, 15, 16 and 19 show the old notice, with a margin at
  both sides.

**Never use a picture from 01 to 21 without the caption above.** They are
kept to show what changed. For a slide, use the pinned pictures.

## The pictures before the change (01 to 21)

| File (`demo_synthetic_...`) | Screen | What it shows (all SYNTHETIC) | Label in the picture |
|---|---|---|---|
| `01_home_woodlands_notice_visible.png` | Home, top | The purple notice. WOODLANDS, Singapore to Malaysia: "Waiting time: 15.2 min (range 5.4 to 25.1 min)". The line for Malaysia to Singapore is below the screen edge | Purple notice |
| `01_home_woodlands_screen_texts.txt` | Home, top | The texts of the same screen at the same moment, read with `adb shell uiautomator dump`. It holds the notice AND both waiting times (15.2 and 12.0 min) | Notice text |
| `02_home_woodlands_both_directions_NOTICE_SCROLLED_AWAY.png` | Home, scrolled | WOODLANDS, both directions in one picture: 15.2 min (range 5.4 to 25.1) towards Malaysia and 12.0 min (range 3.0 to 21.1) towards Singapore | **None** (scrolled away) |
| `03_home_tuas_both_directions_NOTICE_SCROLLED_AWAY.png` | Home, scrolled | TUAS, both directions: 9.3 min (range 2.0 to 16.6) towards Malaysia and 9.7 min (range 3.6 to 15.9) towards Singapore | **None** (scrolled away) |
| `04_home_jb_ciq_paired_no_minutes_NOTICE_SCROLLED_AWAY.png` | Home, scrolled | JB_CIQ: a paired estimate copied from WOODLANDS. "Waiting time: not enough measured data yet (none is given for a paired estimate)". No minutes. This is the design | **None** (scrolled away) |
| `05_detail_woodlands_top_notice_visible.png` | WOODLANDS detail, top | The purple notice. The counts. "Congestion score: 36.1 of 100 (a proxy from camera counts, never a waiting time)" | Purple notice |
| `06_detail_woodlands_to_malaysia_forecasts_a.png` | WOODLANDS detail | Singapore to Malaysia: latest observation 18.4 min, 30-minute forecast 15.2 min, each with a range | "model trained on synthetic data (demonstration)" |
| `07_detail_woodlands_to_malaysia_forecasts_b.png` | WOODLANDS detail | Singapore to Malaysia: 60-minute forecast 14.5 min, 120-minute forecast 17.2 min | The same text |
| `08_detail_woodlands_to_singapore_forecasts_a.png` | WOODLANDS detail | Malaysia to Singapore: latest observation 10.1 min, 30-minute forecast 12.0 min | The same text |
| `09_detail_woodlands_to_singapore_forecasts_b.png` | WOODLANDS detail | Malaysia to Singapore: 60-minute forecast 12.3 min, 120-minute forecast 16.2 min | The same text |
| `10_detail_tuas_top_notice_visible.png` | TUAS detail, top | The purple notice. The counts and the congestion score | Purple notice |
| `11_detail_tuas_to_malaysia_forecasts_a.png` | TUAS detail | Singapore to Malaysia: latest observation 12.6 min, 30-minute forecast 9.3 min | The same text |
| `12_detail_tuas_to_malaysia_forecasts_b.png` | TUAS detail | Singapore to Malaysia: 60-minute forecast 9.9 min, 120-minute forecast 11.8 min | The same text |
| `13_detail_tuas_to_singapore_forecasts_a.png` | TUAS detail | Malaysia to Singapore: latest observation 8.9 min, 30-minute forecast 9.7 min | The same text |
| `14_detail_tuas_to_singapore_forecasts_b.png` | TUAS detail | Malaysia to Singapore: 60-minute forecast 9.6 min, 120-minute forecast 10.3 min | The same text |
| `15_detail_jb_ciq_paired_no_minutes_notice_visible.png` | JB_CIQ detail | The purple notice. A paired estimate copied from WOODLANDS. No minutes | Purple notice |
| `16_planner_to_malaysia_1830_pattern_notice_visible.png` | Planner, Singapore to Malaysia, Thursday 26 Nov 2026, 18:30 SGT | **The evening peak, from the pattern.** Recommended TUAS, waiting time 23.3 min, "Pattern-based estimate" | Purple notice |
| `17_planner_to_malaysia_1830_why.png` | The same plan, scrolled | The explanation. It ends with "Demonstration data - not real traffic." | That sentence |
| `18_planner_to_malaysia_1830_options.png` | The same plan, scrolled | The two options: TUAS 23.3 min and WOODLANDS 50.1 min | "Demonstration data - not real traffic." at the top |
| `19_planner_to_singapore_0630_paired_no_minutes_notice_visible.png` | Planner, Malaysia to Singapore, 26 Nov 2026, 06:30 SGT | The app compares JB_CIQ and SECOND_LINK here. Both are paired estimates, so NO minutes. Congestion "Severe". This is the design | Purple notice |
| `20_planner_to_singapore_0630_why.png` | The same plan, scrolled | The explanation. It ends with "Demonstration data - not real traffic." | That sentence |
| `21_settings_demonstration_mode.png` | Settings | "Server: http://10.0.2.2:8001" and "Server mode: demonstration (synthetic data)" | That line |

A wording to know: the detail screens show a waiting time under "Latest
observation" too. That number is a model estimate for now. It is not a
measured wait. In the demonstration the counts under "Measured now" are
invented as well.

## The two text files

- `demo_synthetic_peaks_table.txt`: the invented waits by hour, and the
  pattern of a working day from the active historical average (read from the
  demonstration database on 25 November 2026). Morning peak towards Singapore:
  47.7 min at 06:00 (WOODLANDS) and 22.5 min at 07:00 (TUAS), against 12.2 and
  8.7 at midday. Evening peak towards Malaysia: 50.1 min at 18:00 (WOODLANDS)
  and 25.9 min at 19:00 (TUAS), against 11.0 and 8.9 at midday.
- `demo_synthetic_replay_validation_block.txt`: an offline check. The serving
  demonstration model was run on the validation part of its own synthetic
  dataset (files only, no database, the test part not loaded). Its 30-minute
  forecasts on working days are highest at 06:00 towards Singapore and at
  18:00 or 19:00 towards Malaysia.

Both files are SYNTHETIC too. They are a check that the pipeline works. They
are not a result.

## The pictures after the change (pinned notice)

Taken on 25 November 2026 between 15:14 and 15:29 SGT, on the emulator
`causeway_api35`, with the demonstration API on port 8001 and the app built
for that address. The clock at the top is again UTC ("7:14" is 15:14 SGT).
Every figure is SYNTHETIC. Same caption as above: "SYNTHETIC demonstration
data - not real traffic".

What to look at: on every screen with demonstration figures the purple strip
"Demonstration data - not real traffic" sits directly under the title bar,
from the left edge to the right edge, also when the list is scrolled. In all
18 pictures that have it, the strip covers the same rows of the picture: from
row 275 to row 390 of 2400 (counted in the files). That is 116 pixels, or
44 dp on this emulator (2.625 pixels per dp). The list starts below it. So
when the notice comes or goes, the list moves by 44 dp (not 48 dp).

| File (`demo_synthetic_pinned_...`) | Screen | What it shows (all SYNTHETIC) | Purple notice |
|---|---|---|---|
| `01_settings_server_line_no_notice.png` | Settings | "Server: http://10.0.2.2:8001" and "Server mode: demonstration (synthetic data)". No traffic figure | No (no figures here) |
| `02_home_top.png` | Home, top | The notice above the WOODLANDS card: Singapore to Malaysia, 30-minute forecast "Waiting time: 23.3 min (range 13.4 to 33.1 min)" | Yes |
| `03_home_scrolled_woodlands_both_directions.png` | Home, scrolled | WOODLANDS in both directions in one picture: 23.3 min (range 13.4 to 33.1) towards Malaysia and 20.6 min (range 11.6 to 29.7) towards Singapore. **The key picture: scrolled, and the notice is still there** | Yes |
| `04_home_scrolled_tuas_both_directions.png` | Home, scrolled further | The two waiting times of TUAS: 11.4 min (range 4.1 to 18.7) and 14.2 min (range 8.1 to 20.4). The title "Tuas Checkpoint" is scrolled out of this picture; the two times are those of TUAS | Yes |
| `05_home_end_received_lines.png` | Home, end of the list | The last card (a paired estimate, no minutes), "How levels are worked out", "Measured traffic received: 25 Nov 2026, 15:15 SGT", "Forecasts received: 25 Nov 2026, 15:15 SGT" and the LTA credit | Yes |
| `06_home_pull_to_refresh_spinner.png` | Home, during a pull to refresh | The refresh spinner inside the list, below the notice. (No text dump was saved for this picture.) | Yes |
| `07_checkpoint_top.png` | WOODLANDS screen, top | "Measured now" for both directions: counts and congestion score (a proxy, never a waiting time) | Yes |
| `08_checkpoint_scrolled_forecasts_sg_to_my.png` | WOODLANDS screen, scrolled | Singapore to Malaysia: latest observation 19.2 min, 30-minute forecast 22.9 min, 60-minute forecast (High) | Yes |
| `09_checkpoint_scrolled_forecasts_my_to_sg.png` | WOODLANDS screen, scrolled | Singapore to Malaysia 120-minute forecast 34.3 min; Malaysia to Singapore latest observation 14.9 min | Yes |
| `10_checkpoint_end_camera_section.png` | WOODLANDS screen, end | The history chart and "Camera images" after "Show latest camera images" was tapped: three camera names, each "No stored image from this camera yet.", and "Reload images". The demonstration has no camera images | Yes |
| `11_planner_before_request_no_notice.png` | Planner, before a request | The empty form. No answer, no figure | No (no figures yet) |
| `12_planner_answer_top.png` | Planner, after "Get recommendation" | Singapore to Malaysia, arriving 26 Nov 2026, 18:30 SGT. "Plan number 11". Recommended TUAS, waiting time 23.3 min. The notice came with the answer and the form moved down | Yes |
| `13_planner_scrolled_compared_options.png` | Planner, scrolled | "Compared options": #1 TUAS 23.3 min, #2 WOODLANDS 50.1 min (the evening peak, from the pattern) | Yes |
| `14_my_plans_top.png` | My plans | Two stored plans: JB_CIQ, Malaysia to Singapore (paired estimate, no minutes) and TUAS, Singapore to Malaysia, 23.3 min | Yes |
| `15_my_plans_scrolled.png` | My plans, scrolled | The TUAS row with 23.3 min | Yes |
| `16_one_plan_top.png` | Plan 11, top | Recommended Tuas Checkpoint (TUAS), 23.3 min, pattern-based estimate | Yes |
| `17_one_plan_end.png` | Plan 11, end | "Compared options": #1 TUAS 23.3 min, #2 WOODLANDS 50.1 min | Yes |
| `18_analytics_top.png` | Analytics, top | "Daily", all camera checkpoints, both directions; the start of the WOODLANDS chart (congestion score, never a waiting time) | Yes |
| `19_analytics_end.png` | Analytics, end | The last daily rows (mean congestion score per day, up to 25 Nov 2026) and the LTA credit | Yes |
| `20_analytics_loading_no_notice.png` | Analytics, loading after "Peak hours" was chosen | Grey selectors, a spinner, "Loading...". No figure. (No text dump was saved for this picture.) | No (no figures while loading) |
| `21_map_no_notice.png` | Map | Four pins on OpenStreetMap. No traffic figure. The map cannot know if the data is synthetic (owner point Q1) | No |
| `22_report_screen_demo_mode.png` | Report a waiting time | Only "Reports cannot be sent to the demonstration server." No form | No (no figures) |
| `23_home_old_data_top.png` | Home, demonstration API stopped, after a pull | Two amber "Old data: ..." banners in the list, WOODLANDS 22.4 min with "(old data)" on its time lines | Yes |
| `24_home_old_data_scrolled.png` | The same, scrolled | WOODLANDS 22.4 min and 18.8 min, each "(old data)". The amber banners have scrolled away (they still scroll, as before); the purple notice stays | Yes |

The words in this table were read from the pictures. The checks behind
them, and what was not checked, are in the run log of this task.

## What was NOT seen

- No peak was seen in a LIVE forecast. The demonstration ran only from about
  11:40 to 12:10 SGT and from 15:08 to 15:28 SGT on 25 November 2026.
- The SECOND_LINK screens were not opened. The JB_CIQ screen and the TUAS
  screen were not opened after the change (only WOODLANDS); old picture 15
  shows JB_CIQ in the OLD layout.
- No picture was taken with a large font or with the phone held sideways.

## How to show the demonstration yourself

The steps (start, what to open, what you will see, the sentence to say aloud,
stop, and the way back to the real API) are in
`docs/phase9_flutter_guide.md`, section 19, "Showing the demonstration with
waiting times in both directions" (added 25 November 2026).
