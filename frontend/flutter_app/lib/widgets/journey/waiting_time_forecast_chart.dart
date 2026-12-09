import 'dart:math' as math;

import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/level_timeline_chart.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

/// The four points of the time axis, in minutes from now: "Now", "+30",
/// "+60", "+120". They stand evenly spaced.
const List<int> kForecastChartHorizons = [0, 30, 60, 120];

/// What the chart plots: waiting minutes, or congestion levels when the API
/// gives no minutes at all.
enum ForecastChartMode { minutes, levels }

/// One drawn point of a leg.
@immutable
class ForecastChartPoint {
  const ForecastChartPoint({required this.y, required this.filled});

  /// Minutes mode: the API's minutes. Level mode: the row of the level
  /// (1 = Low to 4 = Severe). The row is a drawing position only; it is
  /// never printed as a number.
  final double y;

  /// A filled dot: the level the cameras measured at a checkpoint with
  /// cameras. Every other point is hollow (a model value or a copy).
  final bool filled;
}

/// One leg of the journey on the chart.
@immutable
class ForecastChartSeries {
  const ForecastChartSeries({
    required this.checkpointCode,
    required this.paired,
    required this.legend,
    required this.points,
    required this.tips,
  });

  final String checkpointCode;

  /// A checkpoint without cameras: its levels are copies of the paired
  /// Singapore checkpoint.
  final bool paired;

  /// The legend text of the leg.
  final String legend;

  /// One entry per point of [kForecastChartHorizons]; null = no point there
  /// (the line is broken, nothing is drawn across the gap).
  final List<ForecastChartPoint?> points;

  /// The tooltip line of the leg per point; null = the answer has nothing
  /// for this leg at this point.
  final List<String?> tips;

  /// False: the leg has no point at all, so no line is drawn.
  bool get hasLine => points.any((point) => point != null);
}

/// What the forecast chart shows, worked out from the two legs of
/// GET /journey/estimate (docs/ui_simplify_proposal.md, section 2.2.3).
///
/// It is a view of API fields. Nothing is added, averaged or converted: a
/// level is never turned into minutes and a missing value gives no point.
/// The word "measured" is used only for the level that the `measured` block
/// gives at a checkpoint with cameras, and only in level mode.
@immutable
class ForecastChartData {
  const ForecastChartData({
    required this.mode,
    required this.series,
    required this.emptyText,
    required this.forecastMadeAt,
    this.carsOnly = false,
  });

  /// With [now] given, a time in a tooltip that is not on today's Singapore
  /// date is printed with its day.
  factory ForecastChartData.fromLegs(
    List<JourneyLeg> legs, {
    required String travelMode,
    DateTime? now,
  }) {
    // The stored waits are car waits: a car value is never drawn for
    // another vehicle, whatever the answer holds.
    final isCar = travelMode == TravelModes.car;
    double? minutesOf(JourneyHorizon horizon) =>
        isCar ? horizon.predictedWaitMinutes : null;

    final hasMinutes = legs.any(
      (leg) => leg.horizons.any((h) => minutesOf(h) != null),
    );
    final mode = hasMinutes
        ? ForecastChartMode.minutes
        : ForecastChartMode.levels;

    String? emptyText;
    if (legs.every((leg) => leg.horizons.isEmpty)) {
      emptyText =
          legs.any((leg) => leg.forecastStatus == PredictionStatuses.stale)
          ? AppTexts.chartForecastStale
          : AppTexts.chartNoForecast;
    }

    DateTime? madeAt;
    for (final leg in legs) {
      if (!_isPaired(leg) && leg.forecastGeneratedAt != null) {
        madeAt = leg.forecastGeneratedAt;
        break;
      }
    }
    if (madeAt == null) {
      for (final leg in legs) {
        madeAt ??= leg.forecastGeneratedAt;
      }
    }

    return ForecastChartData(
      mode: mode,
      series: [
        for (final leg in legs)
          mode == ForecastChartMode.minutes
              ? _minutesSeries(leg, minutesOf)
              : _levelSeries(leg, now: now),
      ],
      emptyText: emptyText,
      forecastMadeAt: madeAt,
      carsOnly: !isCar,
    );
  }

  final ForecastChartMode mode;

  /// The legs in travel order (the order of the answer).
  final List<ForecastChartSeries> series;

  /// Non-null: no leg has a forecast. The chart area shows this text.
  final String? emptyText;

  /// When the forecast of the camera checkpoint was made.
  final DateTime? forecastMadeAt;

  /// The vehicle is not the car: waiting times are not estimated for it.
  final bool carsOnly;

  /// "Waiting Time Forecast" stands only above minutes; above levels the
  /// title is "Congestion Forecast".
  String get title => mode == ForecastChartMode.minutes
      ? AppTexts.chartTitleMinutes
      : AppTexts.chartTitleLevels;

  /// The line under the title in level mode: why the chart has no minutes.
  /// For a vehicle other than the car it says that waiting times are
  /// estimated for cars only, as the cards and the total do.
  String? get subtitle => mode != ForecastChartMode.levels
      ? null
      : carsOnly
      ? AppTexts.chartCarsOnly
      : AppTexts.chartNoWaitEstimate;

  /// True when the chart has a filled dot (a measured level).
  bool get hasMeasuredPoint => series.any(
    (leg) => leg.points.any((point) => point != null && point.filled),
  );

  /// The tooltip of one point of the time axis: one line per leg.
  List<String> tipLines(int index) => [
    for (final leg in series)
      if (index >= 0 && index < leg.tips.length && leg.tips[index] != null)
        leg.tips[index]!,
  ];

  static bool _isPaired(JourneyLeg leg) =>
      leg.isPairedEstimate || !leg.hasCameraCoverage;

  static JourneyHorizon? _horizon(JourneyLeg leg, int minutes) {
    for (final horizon in leg.horizons) {
      if (horizon.horizonMinutes == minutes) {
        return horizon;
      }
    }
    return null;
  }

  static ForecastChartPoint? _levelPoint(String? level, {bool filled = false}) {
    final row = levelRank(level);
    return row == null ? null : ForecastChartPoint(y: row, filled: filled);
  }

  /// 'BSI, +30 (14:35): Heavy (estimate, copied from Woodlands)'. Without a
  /// named source the line says only that the level is an estimate.
  static String _copiedTip(
    JourneyLeg leg,
    int minutes,
    DateTime targetTime,
    String? level,
  ) {
    final shortName = checkpointShortLabel(leg.checkpointCode);
    final source = leg.sourceCheckpoint;
    if (source == null) {
      return AppTexts.chartTipEstimate(shortName, minutes, targetTime, level);
    }
    return AppTexts.chartTipCopied(
      shortName,
      minutes,
      targetTime,
      level,
      checkpointShortLabel(source),
    );
  }

  static ForecastChartSeries _levelSeries(JourneyLeg leg, {DateTime? now}) {
    final shortName = checkpointShortLabel(leg.checkpointCode);
    final paired = _isPaired(leg);
    final measured = leg.measured;
    final points = <ForecastChartPoint?>[];
    final tips = <String?>[];

    for (final minutes in kForecastChartHorizons) {
      final horizon = _horizon(leg, minutes);
      if (paired) {
        // Never a filled dot and never the word "measured": the "Now" value
        // is the copy the `measured` block carries.
        final level = minutes == 0
            ? (measured.congestionLevel ?? horizon?.congestionLevel)
            : horizon?.congestionLevel;
        final time = horizon?.targetTime ?? measured.observedAt;
        if (level == null || time == null) {
          points.add(null);
          tips.add(null);
        } else {
          points.add(_levelPoint(level));
          tips.add(_copiedTip(leg, minutes, time, level));
        }
        continue;
      }
      final measuredLevel = measured.congestionLevel;
      if (minutes == 0 && measuredLevel != null) {
        // The only filled dot of the chart: the level the cameras gave.
        points.add(_levelPoint(measuredLevel, filled: true));
        final observedAt = measured.observedAt;
        tips.add(
          observedAt == null
              ? AppTexts.chartTipMeasuredNoTime(shortName, measuredLevel)
              : AppTexts.chartTipMeasured(
                  shortName,
                  observedAt,
                  measuredLevel,
                  now: now,
                ),
        );
      } else if (horizon != null && horizon.congestionLevel != null) {
        // A level of the model: hollow, "(model)" now, "(forecast)" later.
        points.add(_levelPoint(horizon.congestionLevel));
        tips.add(
          AppTexts.chartTipLevel(
            shortName,
            minutes,
            horizon.targetTime,
            horizon.congestionLevel,
          ),
        );
      } else {
        points.add(null);
        tips.add(null);
      }
    }

    final source = leg.sourceCheckpoint;
    return ForecastChartSeries(
      checkpointCode: leg.checkpointCode,
      paired: paired,
      legend: !paired
          ? shortName
          : source == null
          ? AppTexts.chartLegendEstimate(shortName)
          : AppTexts.chartLegendCopied(shortName, checkpointShortLabel(source)),
      points: points,
      tips: tips,
    );
  }

  static ForecastChartSeries _minutesSeries(
    JourneyLeg leg,
    double? Function(JourneyHorizon) minutesOf,
  ) {
    final shortName = checkpointShortLabel(leg.checkpointCode);
    final paired = _isPaired(leg);
    final points = <ForecastChartPoint?>[];
    final tips = <String?>[];

    for (final minutes in kForecastChartHorizons) {
      final horizon = _horizon(leg, minutes);
      if (horizon == null) {
        points.add(null);
        tips.add(null);
        continue;
      }
      final wait = minutesOf(horizon);
      // Every point is a model estimate, also the "Now" point: hollow.
      points.add(
        wait == null ? null : ForecastChartPoint(y: wait, filled: false),
      );
      if (wait == null && paired) {
        tips.add(
          _copiedTip(leg, minutes, horizon.targetTime, horizon.congestionLevel),
        );
      } else {
        tips.add(
          AppTexts.chartTipMinutes(
            shortName,
            minutes,
            horizon.targetTime,
            minutes: wait,
            lower: wait == null ? null : horizon.waitLowerMinutes,
            upper: wait == null ? null : horizon.waitUpperMinutes,
            level: horizon.congestionLevel,
          ),
        );
      }
    }

    return ForecastChartSeries(
      checkpointCode: leg.checkpointCode,
      paired: paired,
      legend: points.any((point) => point != null)
          ? shortName
          : AppTexts.chartLegendNoEstimate(shortName),
      points: points,
      tips: tips,
    );
  }
}

/// The forecast chart of Home (docs/ui_simplify_proposal.md, 2.2.3): both
/// checkpoints of the journey now and at +30, +60 and +120 minutes.
///
/// Minutes mode (the API gives minutes for at least one point): one line
/// per leg that has minutes; every point is hollow and every segment is
/// dashed, because every point is a model estimate. Level mode (no minutes
/// at all): the four level rows; the only filled dot is the level the
/// cameras measured at the camera checkpoint.
///
/// The legs differ by colour and stroke, not by dash: the camera leg is a
/// thin line drawn on top, the leg without cameras a wide translucent line
/// under it, so it stays visible when both have the same level.
///
/// Keys: `home.chart` on the card and, inside it, `.title`, `.sub`, `.plot`,
/// `.empty`, `.legend.<CODE>`, `.legend.measured`, `.legend.forecast`,
/// `.note` and `.made`.
class WaitingTimeForecastChart extends StatelessWidget {
  const WaitingTimeForecastChart({
    super.key,
    required this.legs,
    required this.travelMode,
    this.now,
    this.plotHeight = 132,
  });

  /// The two legs of the estimate answer, in travel order.
  final List<JourneyLeg> legs;

  /// The vehicle of the selection. Minutes are drawn for the car only.
  final String travelMode;

  /// The current time. With it, "Forecast made" and a measured time that
  /// are not on today's Singapore date are printed with their day
  /// ("Forecast made 6 Dec, 09:12"), so an old forecast never reads as one
  /// of today.
  final DateTime? now;

  /// The height of the plot at the normal text size. With a larger system
  /// font the plot grows by what the time axis needs more.
  final double plotHeight;

  /// The axis words follow the system font size up to this factor only. A
  /// larger factor would not leave room for the plot on a phone; the words
  /// stay whole and on one line at every size.
  static const double maxAxisTextScale = 1.3;

  /// The gap between an axis label and the plot (fl_chart's own default).
  static const double _axisGap = 8;

  static Color _legColor(ForecastChartSeries leg) =>
      leg.paired ? AppAccents.purple.withValues(alpha: 0.45) : AppAccents.blue;

  @override
  Widget build(BuildContext context) {
    final data = ForecastChartData.fromLegs(
      legs,
      travelMode: travelMode,
      now: now,
    );
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    final muted = t.bodySmall?.copyWith(color: p.textMuted);
    final subtitle = data.subtitle;
    final emptyText = data.emptyText;
    final madeAt = data.forecastMadeAt;

    return GlassCard(
      key: const Key('home.chart'),
      padding: const EdgeInsets.all(AppSpace.md),
      margin: EdgeInsets.zero,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            data.title,
            key: const Key('home.chart.title'),
            softWrap: true,
            style: t.titleSmall,
          ),
          if (subtitle != null)
            Text(
              subtitle,
              key: const Key('home.chart.sub'),
              softWrap: true,
              style: muted,
            ),
          const SizedBox(height: AppSpace.sm),
          if (emptyText != null)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: AppSpace.lg),
              child: Center(
                child: Text(
                  emptyText,
                  key: const Key('home.chart.empty'),
                  softWrap: true,
                  textAlign: TextAlign.center,
                  style: t.bodyMedium,
                ),
              ),
            )
          else ...[
            Semantics(
              label: _semanticsLabel(data),
              child: _plot(context, data),
            ),
            const SizedBox(height: AppSpace.sm),
            _Legend(data: data),
          ],
          if (emptyText == null && data.mode == ForecastChartMode.minutes)
            Text(
              AppTexts.chartMinutesNote,
              key: const Key('home.chart.note'),
              softWrap: true,
              style: muted,
            ),
          if (madeAt != null)
            Text(
              AppTexts.forecastMade(madeAt, now: now),
              key: const Key('home.chart.made'),
              softWrap: true,
              style: muted,
            ),
        ],
      ),
    );
  }

  /// The whole chart in words, for a screen reader: every tooltip line.
  static String _semanticsLabel(ForecastChartData data) {
    final lines = <String>[
      for (var i = 0; i < kForecastChartHorizons.length; i++)
        ...data.tipLines(i),
    ];
    return '${data.title}. ${lines.join('. ')}';
  }

  /// A round top of the minutes axis above the largest value, and the step
  /// of its grid lines. This places the drawing only.
  static (double, double) _minutesAxis(ForecastChartData data) {
    var largest = 0.0;
    for (final leg in data.series) {
      for (final point in leg.points) {
        if (point != null) {
          largest = math.max(largest, point.y);
        }
      }
    }
    var step = 1.0;
    for (final candidate in const [1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0]) {
      step = candidate;
      if (largest / candidate <= 4) {
        break;
      }
    }
    if (largest / step > 4) {
      step = (largest / 4).ceilToDouble();
    }
    final top = math.max(step, ((largest / step).floor() + 1) * step);
    return (top, step);
  }

  /// The four level words of the level axis, from the lowest row up.
  static final List<String> _levelWords = [
    levelLabel(CongestionLevels.low),
    levelLabel(CongestionLevels.moderate),
    levelLabel(CongestionLevels.high),
    levelLabel(CongestionLevels.severe),
  ];

  /// The size of [text] on one line in [style] with [scaler].
  static Size _textSize(String text, TextStyle? style, TextScaler scaler) {
    final painter = TextPainter(
      text: TextSpan(text: text, style: style),
      textDirection: TextDirection.ltr,
      textScaler: scaler,
      maxLines: 1,
    )..layout();
    final size = painter.size;
    painter.dispose();
    return size;
  }

  /// The plot with its axes. The axes are sized for the font size in use:
  /// the column of the level words (or of the minute ticks) is as wide as
  /// its widest label and the time axis as high as its text, so no axis
  /// word is broken, cut or drawn over another one. The font size of the
  /// axes follows the system setting up to [maxAxisTextScale].
  Widget _plot(BuildContext context, ForecastChartData data) {
    final scaler = MediaQuery.textScalerOf(context)
        .clamp(maxScaleFactor: maxAxisTextScale);
    final labelStyle = Theme.of(context).textTheme.labelSmall;
    final levels = data.mode == ForecastChartMode.levels;
    final (minutesTop, _) = levels ? (4.5, 1.0) : _minutesAxis(data);

    var widest = 0.0;
    for (final label
        in levels ? _levelWords : [minutesTop.round().toString()]) {
      widest = math.max(widest, _textSize(label, labelStyle, scaler).width);
    }
    final lineHeight = _textSize(
      AppTexts.chartAxis(0),
      labelStyle,
      scaler,
    ).height;
    // At the normal font size these are the sizes the chart always had: 64
    // (levels) or 30 (minutes) for the left column and 24 for the time axis.
    final leftSize = math.max(
      levels ? 64.0 : 30.0,
      (widest + _axisGap + 1).ceilToDouble(),
    );
    final bottomSize = math.max(24.0, (lineHeight + _axisGap).ceilToDouble());
    // The top tick of the minutes axis stands on the upper edge of the
    // drawing, so half of it lies above. At the normal font size the gap
    // above the plot holds that half; a larger font gets the rest here.
    final topPad = levels
        ? 0.0
        : math.max(0.0, (lineHeight / 2 - AppSpace.sm).ceilToDouble());

    return SizedBox(
      key: const Key('home.chart.plot'),
      // The drawing area keeps its height; what the axes need more with a
      // larger font is added.
      height: plotHeight + (bottomSize - 24) + topPad,
      child: Padding(
        padding: EdgeInsets.only(top: topPad),
        child: MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: scaler),
          child: Builder(
            builder: (context) => LineChart(
              _chartData(
                context,
                data,
                leftSize: leftSize,
                bottomSize: bottomSize,
                axisNameSize: scaler.scale(14),
              ),
            ),
          ),
        ),
      ),
    );
  }

  /// One label of an axis: one line, never broken in a word and never cut.
  /// Where it is wider than [maxWidth] it is drawn smaller.
  static Widget _axisLabel(
    String text,
    TextStyle? style, {
    required double maxWidth,
    Alignment alignment = Alignment.center,
  }) => text.isEmpty
      ? const SizedBox.shrink()
      : ConstrainedBox(
          constraints: BoxConstraints(maxWidth: maxWidth),
          child: FittedBox(
            fit: BoxFit.scaleDown,
            alignment: alignment,
            child: Text(text, maxLines: 1, softWrap: false, style: style),
          ),
        );

  LineChartData _chartData(
    BuildContext context,
    ForecastChartData data, {
    required double leftSize,
    required double bottomSize,
    required double axisNameSize,
  }) {
    final p = AppPalette.of(context);
    final labelStyle = Theme.of(context).textTheme.labelSmall;
    final levels = data.mode == ForecastChartMode.levels;
    final (minutesTop, minutesStep) = levels ? (4.5, 1.0) : _minutesAxis(data);
    final minY = levels ? 0.5 : 0.0;
    final maxY = levels ? 4.5 : minutesTop;

    // Only the four whole rows carry a level word (the axis ends at 0.5 and
    // 4.5). No number stands on the level axis.
    String levelRow(double v) =>
        (v - v.round()).abs() > 0.01 || v.round() < 1 || v.round() > 4
        ? ''
        : _levelWords[v.round() - 1];

    // The leg without cameras is drawn first, so the camera leg lies on top.
    final drawn = [
      ...data.series.where((leg) => leg.paired && leg.hasLine),
      ...data.series.where((leg) => !leg.paired && leg.hasLine),
    ];
    final bars = <LineChartBarData>[
      for (final leg in drawn)
        LineChartBarData(
          spots: [
            for (var i = 0; i < leg.points.length; i++)
              leg.points[i] == null
                  ? FlSpot.nullSpot
                  : FlSpot(i.toDouble(), leg.points[i]!.y),
          ],
          color: _legColor(leg),
          barWidth: leg.paired ? 6 : 2,
          isCurved: false,
          isStrokeCapRound: false,
          dashArray: leg.paired ? const [9, 6] : const [6, 5],
          dotData: FlDotData(
            show: true,
            getDotPainter: (spot, _, _, _) {
              final point = leg.points[spot.x.round()];
              final filled = point != null && point.filled;
              final colour = leg.paired ? AppAccents.purple : AppAccents.blue;
              return FlDotCirclePainter(
                radius: filled ? 5 : 4,
                color: filled ? colour : p.surface,
                strokeColor: colour,
                strokeWidth: 2,
              );
            },
          ),
        ),
      // An unseen line with a spot at every point of the time axis, so a
      // touch finds every point, also one where no leg has a value. It
      // carries the tooltip.
      LineChartBarData(
        spots: [
          for (var i = 0; i < kForecastChartHorizons.length; i++)
            FlSpot(i.toDouble(), minY),
        ],
        color: Colors.transparent,
        barWidth: 0,
        dotData: const FlDotData(show: false),
      ),
    ];
    final touchBar = bars.length - 1;

    return LineChartData(
      minX: -0.25,
      maxX: kForecastChartHorizons.length - 1 + 0.25,
      minY: minY,
      maxY: maxY,
      gridData: FlGridData(
        drawVerticalLine: false,
        horizontalInterval: minutesStep,
        getDrawingHorizontalLine: (_) =>
            FlLine(color: p.glassBorder, strokeWidth: 1),
      ),
      borderData: FlBorderData(show: false),
      lineTouchData: LineTouchData(
        touchSpotThreshold: 28,
        getTouchedSpotIndicator: (bar, indexes) => [
          for (final _ in indexes)
            TouchedSpotIndicatorData(
              FlLine(color: p.textMuted.withValues(alpha: 0.5), strokeWidth: 1),
              const FlDotData(show: false),
            ),
        ],
        touchTooltipData: LineTouchTooltipData(
          getTooltipColor: (_) => p.surface,
          tooltipBorder: BorderSide(color: p.glassBorder),
          maxContentWidth: 250,
          fitInsideHorizontally: true,
          fitInsideVertically: true,
          // One tooltip for the touched point, with a line for each leg.
          getTooltipItems: (spots) => [
            for (final spot in spots)
              spot.barIndex == touchBar
                  ? LineTooltipItem(
                      data.tipLines(spot.x.round()).join('\n'),
                      TextStyle(color: p.text, fontSize: 12),
                      textAlign: TextAlign.left,
                    )
                  : null,
          ],
        ),
      ),
      lineBarsData: bars,
      titlesData: FlTitlesData(
        topTitles: const AxisTitles(),
        rightTitles: const AxisTitles(),
        leftTitles: AxisTitles(
          axisNameWidget: levels
              ? null
              : Text('min', maxLines: 1, softWrap: false, style: labelStyle),
          axisNameSize: axisNameSize,
          sideTitles: SideTitles(
            showTitles: true,
            reservedSize: leftSize,
            interval: minutesStep,
            getTitlesWidget: (v, meta) => SideTitleWidget(
              meta: meta,
              space: _axisGap,
              child: _axisLabel(
                levels ? levelRow(v) : v.round().toString(),
                labelStyle,
                maxWidth: leftSize - _axisGap,
                alignment: Alignment.centerRight,
              ),
            ),
          ),
        ),
        bottomTitles: AxisTitles(
          sideTitles: SideTitles(
            showTitles: true,
            reservedSize: bottomSize,
            interval: 1,
            minIncluded: false,
            maxIncluded: false,
            getTitlesWidget: (v, meta) {
              final index = v.round();
              if ((v - index).abs() > 0.01 ||
                  index < 0 ||
                  index >= kForecastChartHorizons.length) {
                return const SizedBox.shrink();
              }
              // The label is centred under its point. The room it has is
              // twice the way to the nearer end of the axis, so "+120"
              // never runs out of the plot at the right.
              final toEdge = math.min(
                meta.axisPosition,
                meta.parentAxisSize - meta.axisPosition,
              );
              return SideTitleWidget(
                meta: meta,
                space: _axisGap,
                child: _axisLabel(
                  AppTexts.chartAxis(kForecastChartHorizons[index]),
                  labelStyle,
                  maxWidth: math.max(1, 2 * toEdge),
                ),
              );
            },
          ),
        ),
      ),
    );
  }
}

/// The legend under the chart: one entry per leg and, in level mode, what a
/// filled and a hollow dot mean.
class _Legend extends StatelessWidget {
  const _Legend({required this.data});

  final ForecastChartData data;

  @override
  Widget build(BuildContext context) {
    final style = Theme.of(context).textTheme.bodySmall;
    final p = AppPalette.of(context);

    Widget entry(String id, Widget? mark, String text) => Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (mark != null) ...[mark, const SizedBox(width: 6)],
        Flexible(
          child: Text(
            text,
            key: Key('home.chart.legend.$id'),
            softWrap: true,
            style: style,
          ),
        ),
      ],
    );

    Widget line(ForecastChartSeries leg) => Container(
      width: 18,
      height: leg.paired ? 6 : 2,
      color: WaitingTimeForecastChart._legColor(leg),
    );

    Widget dot({required bool filled}) => Container(
      width: 10,
      height: 10,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: filled ? AppAccents.blue : p.surface,
        border: Border.all(color: AppAccents.blue, width: 2),
      ),
    );

    return Wrap(
      spacing: AppSpace.lg,
      runSpacing: AppSpace.xs,
      children: [
        for (final leg in data.series)
          entry(leg.checkpointCode, leg.hasLine ? line(leg) : null, leg.legend),
        if (data.mode == ForecastChartMode.levels) ...[
          // "Measured" only while the chart has a measured (filled) dot.
          if (data.hasMeasuredPoint)
            entry('measured', dot(filled: true), AppTexts.chartLegendMeasured),
          entry('forecast', dot(filled: false), AppTexts.chartLegendForecast),
        ],
      ],
    );
  }
}
