"""Builds docs/reports/supervisor_update_ml_2026-11-25.html from the result files.

Every model figure is read from ml/evaluation/results/sept_nov_v1 at build time,
so the document cannot drift from the files. Then print the HTML to PDF with a
browser (Chrome or Edge, "Save as PDF", or headless --print-to-pdf).

    .venv\\Scripts\\python.exe docs\\reports\\build_supervisor_update.py

The wording was corrected on 25 November 2026 after an independent fact check
(what the models were fitted on, accuracy beside the baselines, the peak hours,
the confidence cap, how the classes are made, the data source).
"""

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "ml" / "evaluation" / "results" / "sept_nov_v1"
RUN = RES / "final_run"
OUT = Path(__file__).with_name("supervisor_update_ml_2026-11-25.html")


def rows(name):
    with open(RUN / name, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


deciding = {r["model"]: r for r in rows("deciding.csv")}
comparison = rows("comparison.csv")
per_class = rows("per_class.csv")
per_pair = rows("per_pair.csv")
breakdowns = rows("breakdowns.csv")
final = json.loads((RUN / "final_run.json").read_text(encoding="utf-8"))
assert final["winner"] == "random_forest" and final["run_number"] == 1
assert final["dataset"] == "sept_nov_v1"
version = final["version"]
bench = {
    m: json.loads((RES / f"benchmark_{m}_{version}.json").read_text(encoding="utf-8"))
    for m in ("lstm", "random_forest")
}
thresholds = json.loads(
    (ROOT / "ml" / "data" / "processed" / "sept_nov_v1" / "class_thresholds.json").read_text(
        encoding="utf-8"
    )
)
assert thresholds["computed_on"] == "train"

MODELS = [
    ("persistence", "Persistence (baseline: stays as now)", "#2a78d6"),
    ("historical_average", "Historical average", "#eb6834"),
    ("random_forest", "Random Forest", "#1baf7a"),
    ("lstm", "LSTM", "#eda100"),
]
HORIZONS = [("30", "f1_30"), ("60", "f1_60"), ("120", "f1_120")]
STEPS = ("30", "60", "120")


def f3(value):
    return f"{float(value):.3f}"


def comp(model, horizon, column):
    for r in comparison:
        if r["model"] == model and r["horizon_minutes"] == horizon:
            return float(r[column])
    raise KeyError((model, horizon, column))


def cls(horizon, name, column="f1"):
    for r in per_class:
        if (
            r["model"] == "random_forest"
            and r["horizon_minutes"] == horizon
            and r["class"] == name
        ):
            return float(r[column])
    raise KeyError((horizon, name))


def pair_mean(pair):
    values = [
        float(r["f1_macro"])
        for r in per_pair
        if r["model"] == "random_forest" and r["pair"] == pair and r["horizon_minutes"] != "0"
    ]
    assert len(values) == 3
    return sum(values) / 3


def peak(model, horizon):
    for r in breakdowns:
        if (
            r["model"] == model
            and r["horizon_minutes"] == horizon
            and r["breakdown"] == "peak_hours"
        ):
            return float(r["f1_macro"])
    raise KeyError((model, horizon))


def pct(values):
    return " / ".join("%.0f" % (v * 100) for v in values)


rf, pers, lstm, hist = (
    deciding["random_forest"],
    deciding["persistence"],
    deciding["lstm"],
    deciding["historical_average"],
)
gain = float(rf["deciding_metric"]) - float(pers["deciding_metric"])
acc = {m: [comp(m, h, "accuracy") for h in STEPS] for m, _, _ in MODELS}
cov = [comp("random_forest", h, "class_coverage") for h in STEPS]
caps = [comp("random_forest", h, "coverage_cap") for h in STEPS]
assert caps == [0.0, 1.0, 1.0], caps
# One figure is printed for +60 and +120; both must round to the same percent.
assert round(cov[1] * 100) == round(cov[2] * 100), cov
class_f1 = {c: [cls(h, c) for h in STEPS] for c in ("LOW", "MODERATE", "HIGH", "SEVERE")}
hard = [v for c in ("MODERATE", "HIGH", "SEVERE") for v in class_f1[c]]
low_share = cls("30", "LOW", "support") / comp("random_forest", "30", "n")
pairs = {
    p: pair_mean(p)
    for p in ("TUAS/SG_TO_MY", "WOODLANDS/SG_TO_MY", "TUAS/MY_TO_SG", "WOODLANDS/MY_TO_SG")
}
# The sentences below are only true while these hold; stop the build otherwise.
for column in ("f1_30", "f1_60", "f1_120"):
    assert float(rf[column]) > float(pers[column]) and float(lstm[column]) > float(pers[column])
    assert float(hist[column]) < float(pers[column])
for h in STEPS:
    assert peak("random_forest", h) < peak("persistence", h)
    assert peak("lstm", h) < peak("persistence", h)

# ---- table -----------------------------------------------------------------
table_rows = []
for key, label, _ in MODELS:
    d = deciding[key]
    win = key == "random_forest"
    cells = "".join("<td>" + f3(d[c]) + "</td>" for _, c in HORIZONS)
    cells += "<td>" + f3(d["deciding_metric"]) + "</td>"
    row_class = ' class="win"' if win else ""
    name = label + (" (winner)" if win else "")
    table_rows.append("<tr" + row_class + "><th>" + name + "</th>" + cells + "</tr>")
TABLE = "".join(table_rows)

# ---- chart: grouped bars, one axis, a legend, values printed for the winner --
W, H, L, R, T, B = 660, 205, 44, 10, 14, 30
plot_w, plot_h = W - L - R, H - T - B
YMAX = 0.6
bar_w, gap = 30, 2
group_w = 4 * bar_w + 3 * gap
base = T + plot_h
svg = [
    '<svg viewBox="0 0 %d %d" width="100%%" role="img" '
    'aria-label="Macro-F1 on the test period by model and forecast horizon">' % (W, H)
]
for tick in (0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6):
    y = base - tick / YMAX * plot_h
    colour = "#c3c2b7" if tick == 0 else "#e1e0d9"
    svg.append(
        '<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="%s" stroke-width="1"/>'
        % (L, W - R, y, y, colour)
    )
    svg.append(
        '<text x="%d" y="%.1f" text-anchor="end" class="ax">%.1f</text>' % (L - 6, y + 3.5, tick)
    )
for gi, (h, column) in enumerate(HORIZONS):
    centre = L + plot_w * (gi + 0.5) / 3
    x0 = centre - group_w / 2
    for mi, (key, _label, colour) in enumerate(MODELS):
        value = float(deciding[key][column])
        x = x0 + mi * (bar_w + gap)
        y = base - value / YMAX * plot_h
        svg.append(
            '<path d="M%.1f,%.1f V%.1f Q%.1f,%.1f %.1f,%.1f H%.1f Q%.1f,%.1f %.1f,%.1f V%.1f Z" '
            'fill="%s"/>'
            % (
                x, base, y + 4, x, y, x + 4, y,
                x + bar_w - 4, x + bar_w, y, x + bar_w, y + 4, base, colour,
            )  # fmt: skip
        )
        if key == "random_forest":
            svg.append(
                '<text x="%.1f" y="%.1f" text-anchor="middle" class="val">%.3f</text>'
                % (x + bar_w / 2, y - 4, value)
            )
    svg.append(
        '<text x="%.1f" y="%d" text-anchor="middle" class="grp">+%s minutes ahead</text>'
        % (centre, H - 10, h)
    )
svg.append("</svg>")
SVG = "".join(svg)
LEGEND = "".join(
    '<span class="key"><span class="sw" style="background:%s"></span>%s</span>'
    % (colour, label.split(" (")[0])
    for _, label, colour in MODELS
)

VALUES = {
    "TABLE": TABLE,
    "SVG": SVG,
    "LEGEND": LEGEND,
    "RF_MEAN": f3(rf["deciding_metric"]),
    "PERS_MEAN": f3(pers["deciding_metric"]),
    "LSTM_MEAN": f3(lstm["deciding_metric"]),
    "ACC_RF": pct(acc["random_forest"]),
    "ACC_HA": pct(acc["historical_average"]),
    "ACC_PERS": pct(acc["persistence"]),
    "LOW_SHARE": "%.0f" % (low_share * 100),
    "LSTM_P95": "%.1f" % bench["lstm"]["p95_ms"],
    "RF_P95": "%.0f" % bench["random_forest"]["p95_ms"],
    "GAIN": "%.2f" % gain,
    "PEAK_PERS": "%.3f" % peak("persistence", "30"),
    "PEAK_RF": "%.3f" % peak("random_forest", "30"),
    "PEAK_LSTM": "%.3f" % peak("lstm", "30"),
    "LOW_MIN": "%.2f" % min(class_f1["LOW"]),
    "LOW_MAX": "%.2f" % max(class_f1["LOW"]),
    "HARD_MIN": "%.2f" % min(hard),
    "HARD_MAX": "%.2f" % max(hard),
    "P_TUAS_MY": "%.2f" % pairs["TUAS/SG_TO_MY"],
    "P_WOOD_MY": "%.2f" % pairs["WOODLANDS/SG_TO_MY"],
    "P_TUAS_SG": "%.2f" % pairs["TUAS/MY_TO_SG"],
    "P_WOOD_SG": "%.2f" % pairs["WOODLANDS/MY_TO_SG"],
    "COV30": "%.0f" % (cov[0] * 100),
    "COV60": "%.0f" % (cov[1] * 100),
    "VERSION": version,
}

TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Progress update: machine-learning results</title>
<style>
@page { size: A4; margin: 13mm 15mm 12mm 15mm; }
* { box-sizing: border-box; }
body { font-family: "Segoe UI", Arial, sans-serif; font-size: 9.4pt; line-height: 1.36; color: #0b0b0b; margin: 0;
       -webkit-print-color-adjust: exact; print-color-adjust: exact; }
h1 { font-size: 16pt; margin: 0 0 2pt 0; line-height: 1.2; }
.sub { color: #52514e; font-size: 9pt; margin: 0 0 6pt 0; }
h2 { font-size: 11pt; margin: 8pt 0 2pt 0; padding-bottom: 2pt; border-bottom: 1px solid #c3c2b7; break-after: avoid; }
p { margin: 3pt 0; }
ul, ol { margin: 2pt 0; padding-left: 15pt; }
li { margin: 1.2pt 0; }
.box { background: #f3f2ee; border-left: 3px solid #1baf7a; padding: 5pt 9pt; margin: 5pt 0; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0; font-size: 9.2pt; }
th, td { padding: 2.5pt 6pt; border-bottom: 1px solid #e1e0d9; text-align: right; font-variant-numeric: tabular-nums; }
th { text-align: left; font-weight: 400; }
thead th { font-weight: 600; border-bottom: 1px solid #c3c2b7; text-align: right; }
thead th:first-child { text-align: left; }
tr.win th, tr.win td { font-weight: 700; }
.fig { break-inside: avoid; margin: 5pt 0 2pt 0; }
.cap { font-size: 8.3pt; color: #52514e; margin: 1pt 0 0 0; }
.legend { font-size: 8.3pt; color: #52514e; margin: 0 0 2pt 44px; }
.key { margin-right: 12pt; white-space: nowrap; }
.sw { display: inline-block; width: 9pt; height: 9pt; border-radius: 2px; margin-right: 4pt; vertical-align: -1pt; }
svg text { font-family: "Segoe UI", Arial, sans-serif; }
.ax { font-size: 9px; fill: #898781; }
.grp { font-size: 10px; fill: #52514e; }
.val { font-size: 9px; fill: #0b0b0b; font-weight: 600; }
.foot { margin-top: 7pt; padding-top: 4pt; border-top: 1px solid #c3c2b7; font-size: 7.8pt; color: #52514e; }
.page2 { break-before: page; }
</style></head><body>

<h1>Progress update: machine-learning results</h1>
<p class="sub">Final-year project: AI-powered traffic flow prediction and visualisation for congestion management at the
Johor-Singapore Causeway checkpoints &nbsp;|&nbsp; Update for the supervisor, 25 November 2026</p>

<div class="box"><strong>In short.</strong> Three forecasting models were built from an 83-day dataset of real camera
data: fitted on the first 60% (about 50 days), tuned and calibrated on the next 25%, and compared once on the last 15%.
The <strong>Random Forest won</strong> (mean macro-F1 @RF_MEAN@, against @PERS_MEAN@ for the persistence baseline) and
now serves live forecasts of the congestion class 30, 60 and 120 minutes ahead. The LSTM came a close second
(@LSTM_MEAN@). The gain over the baseline is consistent on the validation and test periods but modest, and
<strong>waiting time in minutes is not predicted yet</strong>, because no measured waiting times exist.</div>

<h2>1. Data</h2>
<ul>
<li><strong>83 days of real frames</strong>, 1 September to 22 November 2026: 139,421 frames of LTA's traffic cameras
at Woodlands and Tuas (6 cameras), about one frame every 5 minutes per camera. Source: the data.gov.sg Traffic Images
API. Frames were collected live from 15 November and back-filled from the same API's archive for the earlier dates.</li>
<li>Vehicles in each frame are counted by YOLOv10n, and a congestion score is computed for each 5-minute period. The
four classes (Low, Moderate, High, Severe) are cut at the 50th, 80th and 95th percentiles of that score, for each
checkpoint and direction, in the training period. So the classes are <strong>relative levels of the project's own
camera score</strong>, not measured queues.</li>
<li>3.6% of the 5-minute periods are missing. They are never interpolated or carried forward: a missing period is
flagged for the model and never used as a target.</li>
<li>The split is by time, never shuffled: the first 60% for training (1 September to 20 October), then 15% validation,
10% calibration and the last 15% for the test (10 to 22 November). The test period was used <strong>once only</strong>.</li>
</ul>

<h2>2. Models compared</h2>
<p>Task: predict the congestion class 30, 60 and 120 minutes ahead, for each checkpoint and direction.
Score: macro-F1 on the test period (higher is better; 1.0 is perfect).</p>
<table>
<thead><tr><th>Model</th><th>+30 min</th><th>+60 min</th><th>+120 min</th><th>Mean</th></tr></thead>
<tbody>@TABLE@</tbody>
</table>
<div class="fig">
<div class="legend">@LEGEND@</div>
@SVG@
<p class="cap">Figure 1. Macro-F1 on the test period (10 to 22 November 2026), by model and forecast horizon.
Values are printed for the winner; the table above gives all of them.</p>
</div>
<ul>
<li><strong>Winner: Random Forest.</strong> It is the serving model.</li>
<li><strong>Accuracy barely separates the models</strong> (+30 / +60 / +120 minutes): Random Forest @ACC_RF@%,
historical average @ACC_HA@%, persistence @ACC_PERS@%. "Low" is about @LOW_SHARE@% of all periods, so a model can score
well on accuracy by favouring it. That is why macro-F1, which weighs the four classes equally, is the score.</li>
<li>Speed of one forecast (95th percentile, CPU only, Intel i5-13500H): LSTM @LSTM_P95@ ms, Random Forest @RF_P95@ ms.
The target was 1 second, so both pass.</li>
</ul>

<div class="page2"></div>
<h2>3. Honest reading of the result</h2>
<ul>
<li>Over all hours and all four checkpoint-direction pairs, the Random Forest and the LSTM beat the persistence baseline
at every horizon, but the gain is modest: about +@GAIN@ macro-F1 for the Random Forest. The historical average does not
beat persistence.</li>
<li><strong>In the peak hours neither trained model beats persistence</strong> (macro-F1 at +30 minutes: persistence
@PEAK_PERS@, Random Forest @PEAK_RF@, LSTM @PEAK_LSTM@; the same holds at +60 and +120). The gain comes from the quieter
hours.</li>
<li>For the Random Forest, "Low" is predicted well (F1 about @LOW_MIN@ to @LOW_MAX@). Moderate, High and Severe are much
harder (F1 about @HARD_MIN@ to @HARD_MAX@).</li>
<li>Results differ by direction (mean macro-F1 of the Random Forest): Tuas, Singapore to Malaysia @P_TUAS_MY@;
Woodlands, Singapore to Malaysia @P_WOOD_MY@; Tuas, Malaysia to Singapore @P_TUAS_SG@; Woodlands, Malaysia to
Singapore @P_WOOD_SG@.</li>
<li>The winner's score is slightly optimistic, because the same test period also chose the winner. The evaluation
report states this.</li>
<li>Each forecast carries a confidence level (High, Medium or Low) from a calibrated set of classes. At 30 minutes that
set contained the true class in @COV30@% of test cases (the target is 80%). At 60 and 120 minutes the measured figure
(@COV60@%) was outside the project's tolerance, so those forecasts are shown at Low confidence.</li>
</ul>

<h2>4. Limitations to declare</h2>
<ul>
<li><strong>No waiting-time prediction yet.</strong> There are 0 measured waiting-time labels, so the system predicts the
congestion class only and the app shows "not enough measured data yet" for waiting time. The congestion score is never
presented as a waiting time.</li>
<li><strong>The detector's counting accuracy is not measured.</strong> YOLOv10n is used as pretrained and no frame is
labelled yet, so the class labels themselves rest on unvalidated counts.</li>
<li><strong>Holidays are not evaluated.</strong> No public holiday of Singapore or Malaysia falls in the test period
(Deepavali, 8 and 9 November, ended the day before), and the training period holds only one (Malaysia Day).</li>
<li><strong>Singapore-side cameras only.</strong> The Malaysian sides (JB CIQ, Second Link) are shown as "paired
estimates" taken from the Singapore side, at Low confidence.</li>
<li>Only 83 days of data, so seasonal effects are not learned.</li>
</ul>

<h2>5. System status on 25 November 2026</h2>
<ul>
<li>On real data, collection, detection, forecasting and the API run today. The Random Forest writes a forecast every
5 minutes for Woodlands and Tuas in both directions.</li>
<li>The Flutter app has shown real traffic data on the emulator. Real forecasts on its screens have not been checked
yet, and no phone has been used.</li>
<li>Integration (Phase 10): the 14-step end-to-end check, from a camera image to a stored user report, passed twice in
a row in <strong>test mode</strong>: a test database, a forecaster trained on made-up data and a made-up report typed
by an automated test. On the real system, steps 1 to 11 were seen working (read-only). User reports stay closed on real
data until the ethics question below is answered.</li>
<li>A separate demonstration mode with clearly labelled <strong>synthetic</strong> data exists to show the waiting-time
screens. It is not a result.</li>
</ul>

<h2>6. Questions for the supervisor</h2>
<ol>
<li><strong>Ethics for waiting-time data.</strong> May I collect measured waiting times, from my own field timing or
from user reports in the app? This is the one thing that blocks waiting-time prediction.</li>
<li><strong>Is class-only forecasting acceptable</strong> for the FYP if waiting-time labels cannot be collected before
the deadline?</li>
<li><strong>Choosing the winner on the test period.</strong> Is it acceptable that the test period both chose the winner
and gives the reported score (stated as slightly optimistic), or should it be kept for reporting only?</li>
<li><strong>Camera images in the app.</strong> Is it acceptable to show LTA frames in which number plates may be
visible?</li>
<li><strong>Is the modest improvement over the baseline acceptable</strong>, with the limitations above stated in the
report?</li>
</ol>

<p class="foot">Source of every model figure: the single final evaluation run of 24 November 2026 (dataset sept_nov_v1,
version @VERSION@; files in ml/evaluation/results/sept_nov_v1). Speed was measured on the development laptop only.
Camera frames: LTA traffic images through data.gov.sg, under the Singapore Open Data Licence version 1.0. Figures from
test mode and from the demonstration are not results about traffic or model quality.</p>
</body></html>
"""

html = TEMPLATE
for key, value in VALUES.items():
    assert "@" + key + "@" in html, key
    html = html.replace("@" + key + "@", value)
assert "@" not in html.replace("@page", ""), "an unfilled placeholder is left"
OUT.write_text(html, encoding="utf-8")
print("wrote", OUT)
for key, value in VALUES.items():
    if key not in ("TABLE", "SVG", "LEGEND"):
        print(" ", key, "=", value)
