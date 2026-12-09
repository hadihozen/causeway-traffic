// The weekly chart of the Analytics tab (docs/ui_simplify_proposal.md,
// section 2.3.2), and the small parts the three analytics charts share.
//
// Rules every chart here keeps:
//   - it draws the API's numbers as they are. The app adds nothing and
//     averages nothing; a percentage is the API share printed by
//     AppTexts.waitsPercent;
//   - a chart never mixes units: minutes in the basis `observed_waits`, the
//     share of measured camera periods in the basis `level_fallback`;
//   - a missing value has NO point and NO bar. A grey marker stands on the
//     axis instead, with the words "No reports" or "Not enough data". It is
//     never drawn as a zero;
//   - a share of exactly 0 is a real value. Its bar has no height, so a
//     mark of its own (a "0" above a short line in the bar colour) stands on
//     the axis and says its words when it is touched. It never looks like
//     the grey marker of a missing value;
//   - a figure that rests on few reports is hollow;
//   - a title with "Waiting Time" stands only above minutes.

import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

// ---------------------------------------------------------------------
// Parts shared by the analytics charts
// ---------------------------------------------------------------------

/// The unit of a minutes axis.
const String kWaitsMinutesUnit = 'min';

/// The unit of a share axis. The ticks carry the number only, so every
/// text with a number and a percent sign is a figure with its periods.
const String kWaitsPercentUnit = '%';

/// The height of the drawing area of a chart, with its axis labels.
const double kWaitsChartHeight = 176;

/// The colour of leg 1 and leg 2 (travel order) in the minutes charts.
Color waitsLegColor(int legIndex) =>
    legIndex == 0 ? AppAccents.blue : AppAccents.purple;

/// The colour of a share of periods at Heavy or Severe: the Heavy colour of
/// the theme.
Color waitsShareColor() => levelColor(CongestionLevels.high);

/// The grey of a missing value (the "unavailable" colour of the theme).
Color waitsMissingColor() => levelColor(null);

/// True when the answer holds demonstration data: every count then reads
/// "generated values", never "reports".
bool waitsIsSynthetic(JourneyAnalytics analytics) =>
    isSyntheticSource(analytics.dataSource);

/// True when the charts show minutes (the basis `observed_waits`).
bool waitsShowMinutes(JourneyAnalytics analytics) =>
    analytics.displayBasis == DisplayBases.observedWaits;

/// True when no rule gives a congestion level (no serving forecaster): the
/// level block then holds no share at all.
bool waitsNoLevelRule(JourneyAnalytics analytics) =>
    analytics.levelFallback.levelRule.rule == LevelRules.noServingForecaster;

/// The word of the hollow marks: 'few reports'; with demonstration data
/// 'few values'.
String waitsFewWord({required bool synthetic}) =>
    synthetic ? 'few values' : 'few reports';

/// The figure of the checkpoint `code` in a group. The API gives the two
/// legs in travel order; the code is matched so that a figure never stands
/// under another checkpoint's name. Null when the group has none.
WaitFigure? waitsFigureOf(JourneyWaitGroup group, String code) {
  for (final figure in group.legs) {
    if (figure.checkpointCode == code) {
      return figure;
    }
  }
  return null;
}

/// A share axis tick: the API scale 0 to 1 printed as a whole percent
/// without the sign ('50'). Formatting only.
String waitsShareTick(double share) =>
    formatPercent(share).replaceAll(kWaitsPercentUnit, '');

/// The scale of a minutes axis: the step between two ticks and the end of
/// the axis. The end is the first tick that is not below the largest value
/// drawn, so the top grid line carries a number and no point or bar stands
/// above it. This is a drawing scale only: no figure is changed. Without a
/// value (`largest` null) the axis runs from 0 to 1.
({double step, double max}) waitsMinutesScale(double? largest) {
  if (largest == null || !largest.isFinite || largest <= 0) {
    return (step: 1, max: 1);
  }
  // At most five steps, each a round number of minutes: 1, 2, 5, 10, 20,
  // 50, 100 and so on.
  var step = 1.0;
  var index = 0;
  const factors = <double>[2, 2.5, 2];
  while (largest > step * 5) {
    step *= factors[index % factors.length];
    index++;
  }
  final ticks = (largest / step).ceil();
  return (step: step, max: ticks * step);
}

/// The band the API names as the busiest for the basis of this answer;
/// null when it names none. The app picks no band. In the level block a
/// band whose Heavy or Severe share is 0 is not a busiest period (an older
/// server named the first band then): it counts as no band.
String? waitsBusiestBand(JourneyAnalytics analytics) {
  if (waitsShowMinutes(analytics)) {
    return analytics.busiestPeriod.bandCode;
  }
  final busiest = analytics.levelFallback.busiestPeriod;
  return busiest.highOrSevereShare == 0 ? null : busiest.bandCode;
}

/// Why the level block names no busiest band, in words: 'No levels yet',
/// 'No Heavy or Severe periods' or 'Not enough data'.
String waitsNoLevelBusiestWords(JourneyAnalytics analytics) {
  final busiest = analytics.levelFallback.busiestPeriod;
  if (busiest.unavailableReason == LevelBusiestReasons.noLevelRule ||
      waitsNoLevelRule(analytics)) {
    return AppTexts.waitsNoLevels;
  }
  if (busiest.unavailableReason == LevelBusiestReasons.noHighOrSeverePeriods ||
      (busiest.bandCode != null && busiest.highOrSevereShare == 0)) {
    return AppTexts.waitsNoHeavyPeriods;
  }
  return AppTexts.notEnoughData;
}

/// The card of one chart: a title, an optional sub-title, the chart and
/// the lines under it.
class WaitsChartCard extends StatelessWidget {
  const WaitsChartCard({
    super.key,
    required this.title,
    required this.titleKey,
    this.subtitle,
    required this.children,
  });

  final String title;
  final Key titleKey;
  final String? subtitle;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final sub = subtitle;
    return GlassCard(
      padding: const EdgeInsets.all(AppSpace.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(title, key: titleKey, softWrap: true, style: t.titleSmall),
          if (sub != null) Text(sub, softWrap: true, style: t.bodySmall),
          const SizedBox(height: AppSpace.sm),
          ...children,
        ],
      ),
    );
  }
}

/// The unit word above the value axis of a chart.
class WaitsAxisUnit extends StatelessWidget {
  const WaitsAxisUnit({super.key, required this.unit});

  final String unit;

  @override
  Widget build(BuildContext context) => Padding(
    // The unit stands above the column of the axis numbers.
    padding: const EdgeInsets.only(bottom: 6),
    child: Align(
      alignment: Alignment.centerLeft,
      child: SizedBox(
        width: 30,
        child: Text(
          unit,
          textAlign: TextAlign.end,
          style: Theme.of(context).textTheme.labelSmall,
          semanticsLabel: unit == kWaitsPercentUnit ? 'percent' : 'minutes',
        ),
      ),
    ),
  );
}

/// The grey marker of a missing value. It stands on the axis of a chart, in
/// place of a point or a bar, and says in words what is missing when it is
/// touched. It is never a value.
class WaitsMissingMarker extends StatelessWidget {
  const WaitsMissingMarker({super.key, required this.message});

  /// For example 'Fri 4 Dec: Not enough data (12 periods)'.
  final String message;

  @override
  Widget build(BuildContext context) => Tooltip(
    message: message,
    triggerMode: TooltipTriggerMode.tap,
    showDuration: const Duration(seconds: 4),
    child: SizedBox(
      width: 24,
      height: 18,
      child: Icon(Icons.block, size: 14, color: waitsMissingColor()),
    ),
  );
}

/// The mark of a value of exactly 0 (a share of 0, or an average of 0
/// minutes): a real value whose bar has no height. A "0" above a short line
/// in the bar colour stands on the axis where the bar would stand, and says
/// its words when it is touched ('Tue 8 Dec: 0% of 250 measured 5-minute
/// periods (of 288)'). It is not the grey marker of a missing value.
class WaitsZeroMarker extends StatelessWidget {
  const WaitsZeroMarker({super.key, required this.message, this.color});

  /// The tooltip of the bar this mark stands for.
  final String message;

  /// The colour of the line; null: the colour of the share bars.
  final Color? color;

  @override
  Widget build(BuildContext context) => Tooltip(
    message: message,
    triggerMode: TooltipTriggerMode.tap,
    showDuration: const Duration(seconds: 4),
    child: SizedBox(width: 24, height: 18, child: WaitsZeroSign(color: color)),
  );
}

/// The drawing of [WaitsZeroMarker], also used in the legend. The number
/// is in the text colour (a level colour fails contrast as text); the line
/// has the colour of the bars ([color]; null: the colour of the share
/// bars).
///
/// The sign is a mark of a fixed size, like the icon of the grey marker:
/// its "0" does not grow with the font size of the phone, so the mark
/// always stands inside its slot of 18 dp (12 dp of number, 3 dp of line).
/// Its words (the tooltip, the legend entry and the label under it) follow
/// the font size of the phone.
class WaitsZeroSign extends StatelessWidget {
  const WaitsZeroSign({super.key, this.color});

  final Color? color;

  @override
  Widget build(BuildContext context) => FittedBox(
    // The mark is never cut and never pushed out of its slot: a slot
    // smaller than the mark draws it smaller as a whole.
    fit: BoxFit.scaleDown,
    alignment: Alignment.bottomCenter,
    child: Column(
      mainAxisSize: MainAxisSize.min,
      mainAxisAlignment: MainAxisAlignment.end,
      children: [
        Text(
          '0',
          textScaler: TextScaler.noScaling,
          style: Theme.of(context).textTheme.labelSmall?.copyWith(
            fontSize: 10,
            height: 1.2,
            fontWeight: FontWeight.w700,
            color: AppPalette.of(context).text,
          ),
        ),
        Container(
          width: 14,
          height: 3,
          decoration: BoxDecoration(
            color: color ?? waitsShareColor(),
            borderRadius: BorderRadius.circular(1.5),
          ),
        ),
      ],
    ),
  );
}

/// One label under a chart: an optional marker (grey for a missing value,
/// the zero mark for a value of 0), then the label (a day or a band, on
/// one or two lines). [highlight] marks the busiest band.
class WaitsAxisLabel extends StatelessWidget {
  const WaitsAxisLabel({
    super.key,
    required this.label,
    this.missing,
    this.zero,
    this.zeroColor,
    this.highlight = false,
    this.maxWidth,
  });

  final String label;

  /// The words of the grey marker; null: nothing is missing, no marker.
  final String? missing;

  /// The words of the zero mark; null: the value is not 0. A missing value
  /// is never 0: [missing] wins.
  final String? zero;

  /// The colour of the line of the zero mark; null: the colour of the
  /// share bars.
  final Color? zeroColor;
  final bool highlight;

  /// The room of one label on the axis. A label that is wider is scaled
  /// down to it: it is never cut and never runs into its neighbour.
  final double? maxWidth;

  @override
  Widget build(BuildContext context) {
    final style = Theme.of(context).textTheme.labelSmall?.copyWith(
      fontSize: 10,
      height: 1.2,
      fontWeight: highlight ? FontWeight.w700 : null,
      color: highlight ? AppPalette.of(context).text : null,
    );
    final words = missing;
    final nought = zero;
    final text = Text(label, textAlign: TextAlign.center, style: style);
    final column = Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        // The slot of the marker is always there, so the labels stay in
        // one line.
        SizedBox(
          height: 18,
          child: words != null
              ? WaitsMissingMarker(message: words)
              : nought != null
              ? WaitsZeroMarker(message: nought, color: zeroColor)
              : null,
        ),
        if (highlight)
          DecoratedBox(
            decoration: BoxDecoration(
              color: AppAccents.blue.withValues(alpha: 0.22),
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: AppAccents.blue),
            ),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
              child: text,
            ),
          )
        else
          text,
      ],
    );
    final width = maxWidth;
    if (width == null || !width.isFinite || width <= 0) {
      return column;
    }
    return SizedBox(
      width: width,
      child: FittedBox(fit: BoxFit.scaleDown, child: column),
    );
  }
}

/// The room of one label under a chart with `count` equal columns, from
/// the length of the axis, with a small gap to the next label.
double waitsLabelRoom(TitleMeta meta, int count) =>
    count <= 0 ? meta.parentAxisSize : meta.parentAxisSize / count - 2;

/// How one legend entry is drawn.
enum WaitsLegendMark { line, bar, hollow, missing, zero }

/// One entry of a chart legend: a mark and its words.
class WaitsLegendItem extends StatelessWidget {
  const WaitsLegendItem({
    super.key,
    required this.mark,
    required this.text,
    this.color,
  });

  final WaitsLegendMark mark;
  final String text;

  /// The colour of a line, a bar or a hollow mark, or of the line of the
  /// zero mark.
  final Color? color;

  @override
  Widget build(BuildContext context) {
    final c = color ?? AppPalette.of(context).textMuted;
    final Widget sign = switch (mark) {
      WaitsLegendMark.line => Container(width: 18, height: 3, color: c),
      WaitsLegendMark.bar => Container(width: 10, height: 10, color: c),
      WaitsLegendMark.hollow => Container(
        width: 10,
        height: 10,
        decoration: BoxDecoration(
          border: Border.all(color: c, width: 2),
          borderRadius: BorderRadius.circular(2),
        ),
      ),
      WaitsLegendMark.missing => Icon(
        Icons.block,
        size: 14,
        color: waitsMissingColor(),
      ),
      // The line keeps the colour of the share bars unless one is given.
      WaitsLegendMark.zero => SizedBox(
        width: 14,
        height: 18,
        child: WaitsZeroSign(color: color),
      ),
    };
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        sign,
        const SizedBox(width: 6),
        Flexible(
          child: Text(
            text,
            softWrap: true,
            style: Theme.of(context).textTheme.bodySmall,
          ),
        ),
      ],
    );
  }
}

/// The legend under a chart.
class WaitsLegend extends StatelessWidget {
  const WaitsLegend({super.key, required this.items});

  final List<WaitsLegendItem> items;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: AppSpace.sm),
    child: Wrap(spacing: AppSpace.lg, runSpacing: AppSpace.xs, children: items),
  );
}

/// The text of a touch tooltip of a chart.
TextStyle waitsTipStyle(BuildContext context) =>
    TextStyle(color: AppPalette.of(context).text, fontSize: 12);

/// The value axis of a minutes chart: a tick every `step` minutes (see
/// [waitsMinutesScale]). The end of the axis is a tick, so the top grid
/// line carries its number.
AxisTitles waitsMinutesAxis(BuildContext context, {required double step}) =>
    AxisTitles(
      sideTitles: SideTitles(
        showTitles: true,
        reservedSize: 34,
        interval: step,
        getTitlesWidget: (value, meta) => SideTitleWidget(
          meta: meta,
          space: 4,
          child: Text(
            meta.formattedValue,
            style: Theme.of(context).textTheme.labelSmall,
          ),
        ),
      ),
    );

/// The value axis of a share chart: 0 to 100, in steps of 25.
AxisTitles waitsShareAxis(BuildContext context) => AxisTitles(
  sideTitles: SideTitles(
    showTitles: true,
    reservedSize: 34,
    interval: 0.25,
    getTitlesWidget: (value, meta) => SideTitleWidget(
      meta: meta,
      space: 4,
      child: Text(
        waitsShareTick(value),
        style: Theme.of(context).textTheme.labelSmall,
      ),
    ),
  ),
);

/// The grid of a chart: thin horizontal lines only.
FlGridData waitsGrid(BuildContext context, {double? interval}) => FlGridData(
  drawVerticalLine: false,
  horizontalInterval: interval,
  getDrawingHorizontalLine: (_) =>
      FlLine(color: AppPalette.of(context).glassBorder, strokeWidth: 1),
);

// ---------------------------------------------------------------------
// The weekly chart
// ---------------------------------------------------------------------

/// The past seven days of one journey (key `waits.weekly`, title
/// `waits.weekly.title`).
///
/// Basis `observed_waits`: a line chart of the average waiting time, one
/// line per checkpoint. A day without reports has no point; a point that
/// rests on few reports is hollow.
///
/// Basis `level_fallback`: one bar per day, the share of the MEASURED
/// 5-minute camera periods at Heavy or Severe. A day with too few measured
/// periods has no bar. The title then says "Congestion", never "Waiting
/// Time".
class WeeklyWaitingTimeChart extends StatelessWidget {
  const WeeklyWaitingTimeChart({super.key, required this.analytics});

  final JourneyAnalytics analytics;

  /// The title of the chart for this answer.
  static String titleOf(JourneyAnalytics analytics) =>
      waitsShowMinutes(analytics)
      ? AppTexts.waitsWeeklyTitle
      : AppTexts.waitsWeeklyLevelTitle;

  /// What a touch on the point of day `dayIndex` and leg `legIndex` says
  /// (basis `observed_waits`): 'Tue 8 Dec: Woodlands 21.0 min (96
  /// reports)', or 'Tue 8 Dec: Woodlands, No reports'.
  static String observedTip(
    JourneyAnalytics analytics,
    int dayIndex,
    int legIndex,
  ) {
    final group = analytics.daily[dayIndex];
    final code = analytics.legs[legIndex].checkpointCode;
    final figure = waitsFigureOf(group, code);
    return AppTexts.waitsTipObserved(
      AppTexts.apiDay(group.groupKey),
      checkpointShortLabel(code),
      minutes: figure?.meanWaitMinutes,
      observationCount: figure?.observationCount ?? 0,
      lowSample: figure?.lowSample ?? true,
      synthetic: waitsIsSynthetic(analytics),
    );
  }

  /// What a touch on the bar or the marker of day `dayIndex` says (basis
  /// `level_fallback`): 'Tue 8 Dec: 25% of 160 measured 5-minute periods
  /// (of 288)', or 'Fri 4 Dec: Not enough data (12 periods)'.
  static String shareTip(JourneyAnalytics analytics, int dayIndex) {
    final group = analytics.levelFallback.daily[dayIndex];
    return AppTexts.waitsTipShare(
      AppTexts.apiDay(group.groupKey),
      share: group.highOrSevereShare,
      levelBuckets: group.levelBuckets,
      windowBuckets: group.windowBuckets,
    );
  }

  /// The words of the grey marker of day `dayIndex` in the basis
  /// `observed_waits`: one line per checkpoint without reports on that
  /// day. Null when both checkpoints have reports.
  static String? observedMissing(JourneyAnalytics analytics, int dayIndex) {
    final lines = <String>[
      for (var leg = 0; leg < analytics.legs.length; leg++)
        if (_mean(analytics, dayIndex, leg) == null)
          observedTip(analytics, dayIndex, leg),
    ];
    return lines.isEmpty ? null : lines.join('\n');
  }

  static double? _mean(JourneyAnalytics analytics, int dayIndex, int legIndex) {
    return waitsFigureOf(
      analytics.daily[dayIndex],
      analytics.legs[legIndex].checkpointCode,
    )?.meanWaitMinutes;
  }

  @override
  Widget build(BuildContext context) {
    final minutes = waitsShowMinutes(analytics);
    final source = checkpointShortLabel(
      analytics.levelFallback.sourceCheckpoint,
    );
    return WaitsChartCard(
      title: titleOf(analytics),
      titleKey: const Key('waits.weekly.title'),
      subtitle: minutes ? null : AppTexts.waitsShareSubtitle(source),
      children: minutes ? _observed(context) : _fallback(context),
    );
  }

  // ---------------------------------------------------------- minutes

  List<Widget> _observed(BuildContext context) {
    final p = AppPalette.of(context);
    final synthetic = waitsIsSynthetic(analytics);
    final days = analytics.daily;
    final legCount = analytics.legs.length;

    final bars = <LineChartBarData>[];
    // The largest mean drawn; null while there is no point.
    double? largest;
    var anyHollow = false;
    var anyMissing = false;
    final legHasPoint = <bool>[];
    for (var leg = 0; leg < legCount; leg++) {
      final code = analytics.legs[leg].checkpointCode;
      final color = waitsLegColor(leg);
      final spots = <FlSpot>[];
      var hasPoint = false;
      for (var day = 0; day < days.length; day++) {
        final figure = waitsFigureOf(days[day], code);
        final mean = figure?.meanWaitMinutes;
        if (mean == null) {
          // No report on this day: a gap in the line, never a zero.
          spots.add(FlSpot.nullSpot);
          anyMissing = true;
        } else {
          spots.add(FlSpot(day.toDouble(), mean));
          hasPoint = true;
          if (largest == null || mean > largest) {
            largest = mean;
          }
          if (figure!.lowSample) {
            anyHollow = true;
          }
        }
      }
      legHasPoint.add(hasPoint);
      bars.add(
        LineChartBarData(
          spots: spots,
          color: color,
          barWidth: 2.5,
          isCurved: false,
          dotData: FlDotData(
            show: true,
            getDotPainter: (spot, _, _, _) {
              final figure = waitsFigureOf(days[spot.x.round()], code);
              final hollow = figure?.lowSample ?? true;
              return FlDotCirclePainter(
                radius: 4,
                color: hollow ? p.surface : color,
                strokeColor: color,
                strokeWidth: hollow ? 2 : 0,
              );
            },
          ),
        ),
      );
    }

    // The axis ends at a tick at or above the largest mean: the top grid
    // line is labelled and no point stands above it.
    final scale = waitsMinutesScale(largest);
    final chart = LineChart(
      LineChartData(
        // Half a step of room on both sides, so the first and the last
        // point are not cut by the edge.
        minX: -0.5,
        maxX: days.length - 0.5,
        minY: 0,
        maxY: scale.max,
        gridData: waitsGrid(context, interval: scale.step),
        borderData: FlBorderData(show: false),
        lineTouchData: LineTouchData(
          touchTooltipData: LineTouchTooltipData(
            getTooltipColor: (_) => p.surface,
            maxContentWidth: 220,
            fitInsideHorizontally: true,
            fitInsideVertically: true,
            getTooltipItems: (spots) => [
              for (final spot in spots)
                LineTooltipItem(
                  observedTip(analytics, spot.x.round(), spot.barIndex),
                  waitsTipStyle(context),
                ),
            ],
          ),
        ),
        lineBarsData: bars,
        titlesData: FlTitlesData(
          topTitles: const AxisTitles(),
          rightTitles: const AxisTitles(),
          leftTitles: waitsMinutesAxis(context, step: scale.step),
          bottomTitles: AxisTitles(
            sideTitles: SideTitles(
              showTitles: true,
              reservedSize: 54,
              interval: 1,
              minIncluded: false,
              maxIncluded: false,
              getTitlesWidget: (value, meta) =>
                  _dayLabel(value, meta, observedMissing, null),
            ),
          ),
        ),
      ),
    );

    return [
      const WaitsAxisUnit(unit: kWaitsMinutesUnit),
      Semantics(
        label: [
          for (var day = 0; day < days.length; day++)
            for (var leg = 0; leg < legCount; leg++)
              observedTip(analytics, day, leg),
        ].join('. '),
        child: ExcludeSemantics(
          child: SizedBox(
            key: const Key('waits.weekly.chart'),
            height: kWaitsChartHeight,
            child: chart,
          ),
        ),
      ),
      WaitsLegend(
        key: const Key('waits.weekly.legend'),
        items: [
          for (var leg = 0; leg < legCount; leg++)
            WaitsLegendItem(
              mark: WaitsLegendMark.line,
              color: waitsLegColor(leg),
              text: legHasPoint[leg]
                  ? checkpointShortLabel(analytics.legs[leg].checkpointCode)
                  : '${checkpointShortLabel(analytics.legs[leg].checkpointCode)}: '
                        '${AppTexts.waitsNone(synthetic: synthetic)}',
            ),
          if (anyHollow)
            WaitsLegendItem(
              mark: WaitsLegendMark.hollow,
              text: waitsFewWord(synthetic: synthetic),
            ),
          if (anyMissing)
            WaitsLegendItem(
              mark: WaitsLegendMark.missing,
              text: AppTexts.waitsNone(synthetic: synthetic),
            ),
        ],
      ),
    ];
  }

  // ----------------------------------------------------------- shares

  List<Widget> _fallback(BuildContext context) {
    if (waitsNoLevelRule(analytics)) {
      // No rule gives a level: there is no share to draw.
      return [
        Text(
          AppTexts.waitsNoLevels,
          key: const Key('waits.weekly.none'),
          softWrap: true,
        ),
      ];
    }
    final p = AppPalette.of(context);
    final days = analytics.levelFallback.daily;
    final anyMissing = days.any((day) => day.highOrSevereShare == null);
    final anyZero = days.any((day) => day.highOrSevereShare == 0);

    final chart = BarChart(
      BarChartData(
        // Every day gets the same room, with or without a bar.
        alignment: BarChartAlignment.spaceAround,
        minY: 0,
        // The API share runs from 0 to 1; the axis prints it as 0 to 100.
        maxY: 1,
        gridData: waitsGrid(context, interval: 0.25),
        borderData: FlBorderData(show: false),
        barTouchData: BarTouchData(
          touchTooltipData: BarTouchTooltipData(
            getTooltipColor: (_) => p.surface,
            maxContentWidth: 220,
            fitInsideHorizontally: true,
            fitInsideVertically: true,
            getTooltipItem: (group, _, _, _) => BarTooltipItem(
              shareTip(analytics, group.x),
              waitsTipStyle(context),
            ),
          ),
        ),
        barGroups: [
          for (var day = 0; day < days.length; day++)
            BarChartGroupData(
              x: day,
              barRods: [
                // Too few measured periods: NO bar, never a zero bar. A
                // real share of 0 keeps the API value: its bar has no
                // height, and the zero mark stands on the axis.
                if (days[day].highOrSevereShare != null)
                  BarChartRodData(
                    toY: days[day].highOrSevereShare!,
                    color: waitsShareColor(),
                    width: 14,
                    borderRadius: BorderRadius.circular(3),
                  ),
              ],
            ),
        ],
        titlesData: FlTitlesData(
          topTitles: const AxisTitles(),
          rightTitles: const AxisTitles(),
          leftTitles: waitsShareAxis(context),
          bottomTitles: AxisTitles(
            sideTitles: SideTitles(
              showTitles: true,
              reservedSize: 54,
              getTitlesWidget: (value, meta) => _dayLabel(
                value,
                meta,
                (analytics, day) =>
                    analytics.levelFallback.daily[day].highOrSevereShare == null
                    ? shareTip(analytics, day)
                    : null,
                (analytics, day) =>
                    analytics.levelFallback.daily[day].highOrSevereShare == 0
                    ? shareTip(analytics, day)
                    : null,
              ),
            ),
          ),
        ),
      ),
    );

    return [
      const WaitsAxisUnit(unit: kWaitsPercentUnit),
      Semantics(
        label: [
          for (var day = 0; day < days.length; day++) shareTip(analytics, day),
        ].join('. '),
        child: ExcludeSemantics(
          child: SizedBox(
            key: const Key('waits.weekly.chart'),
            height: kWaitsChartHeight,
            child: chart,
          ),
        ),
      ),
      if (anyMissing || anyZero)
        WaitsLegend(
          key: const Key('waits.weekly.legend'),
          items: [
            if (anyZero)
              const WaitsLegendItem(
                mark: WaitsLegendMark.zero,
                text: AppTexts.waitsZeroShareLegend,
              ),
            if (anyMissing)
              const WaitsLegendItem(
                mark: WaitsLegendMark.missing,
                text: AppTexts.notEnoughData,
              ),
          ],
        ),
    ];
  }

  /// The label of one day under the chart: the weekday above the date
  /// ('Thu' above '3 Dec'), with the grey marker when `missing` gives words
  /// for that day and the zero mark when `zero` does. The month is printed
  /// for the first day and when it changes; the other days show the day
  /// number only, so seven labels fit a narrow phone.
  Widget _dayLabel(
    double value,
    TitleMeta meta,
    String? Function(JourneyAnalytics analytics, int dayIndex) missing,
    String? Function(JourneyAnalytics analytics, int dayIndex)? zero,
  ) {
    final index = value.round();
    final keys = dayKeys(analytics);
    if (index < 0 || index >= keys.length || (value - index).abs() > 0.01) {
      return const SizedBox.shrink();
    }
    return SideTitleWidget(
      meta: meta,
      space: 2,
      child: WaitsAxisLabel(
        label: dayLabel(keys, index),
        missing: missing(analytics, index),
        zero: zero?.call(analytics, index),
        maxWidth: waitsLabelRoom(meta, keys.length),
      ),
    );
  }

  /// The API dates of the seven days of the chart, oldest first.
  static List<String> dayKeys(JourneyAnalytics analytics) => [
    if (waitsShowMinutes(analytics))
      for (final group in analytics.daily) group.groupKey
    else
      for (final group in analytics.levelFallback.daily) group.groupKey,
  ];

  /// The two-line label of day `index`: 'Thu' above '3 Dec', or 'Fri'
  /// above '4'. Formatting of the API date only.
  static String dayLabel(List<String> keys, int index) {
    final words = AppTexts.apiDay(keys[index]).split(' ');
    if (words.length != 3) {
      // Not a date the app can read: shown as it is.
      return keys[index];
    }
    final before = index == 0
        ? const <String>[]
        : AppTexts.apiDay(keys[index - 1]).split(' ');
    final sameMonth = before.length == 3 && before[2] == words[2];
    return sameMonth
        ? '${words[0]}\n${words[1]}'
        : '${words[0]}\n${words[1]} ${words[2]}';
  }
}
