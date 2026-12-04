import 'dart:math' as math;

import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

/// The congestion level on a 1-4 scale (LOW..SEVERE); null = no level.
/// Only places an API level on the axis, it never makes one up.
double? levelRank(String? level) => switch (level) {
  'LOW' => 1,
  'MODERATE' => 2,
  'HIGH' => 3,
  'SEVERE' => 4,
  _ => null,
};

/// Measured levels (solid line) followed by forecast levels (dashed line
/// with hollow points), with a "now" marker between them. A period with no
/// level is a gap, never a drawn value (hard rule 6).
class LevelTimelineChart extends StatelessWidget {
  const LevelTimelineChart({
    super.key,
    required this.observed,
    required this.forecast,
    required this.now,
    this.height = 200,
  });

  /// Stored 5-minute periods (oldest first).
  final List<HistoryBucket> observed;

  /// Forecast steps (observation steps are skipped).
  final List<HorizonPrediction> forecast;

  final DateTime now;
  final double height;

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    final labelStyle = Theme.of(context).textTheme.labelSmall;

    final future = forecast.where((h) => !h.isObservation).toList()
      ..sort((a, b) => a.targetTime.compareTo(b.targetTime));
    final times = <DateTime>[
      ...observed.map((b) => b.bucketStart),
      ...future.map((h) => h.targetTime),
      now,
    ];
    final origin = times.reduce((a, b) => a.isBefore(b) ? a : b);
    final end = times.reduce((a, b) => a.isAfter(b) ? a : b);
    double x(DateTime t) => t.difference(origin).inMinutes.toDouble();

    final observedSpots = <FlSpot>[];
    for (final b in observed) {
      final r = levelRank(b.congestionLevel);
      if (r == null) {
        if (observedSpots.isNotEmpty && !observedSpots.last.isNull()) {
          observedSpots.add(FlSpot.nullSpot);
        }
      } else {
        observedSpots.add(FlSpot(x(b.bucketStart), r));
      }
    }
    while (observedSpots.isNotEmpty && observedSpots.last.isNull()) {
      observedSpots.removeLast();
    }
    final forecastSpots = <FlSpot>[
      for (final h in future)
        if (levelRank(h.congestionLevel) != null)
          FlSpot(x(h.targetTime), levelRank(h.congestionLevel)!),
    ];
    // The dashed line starts at the last measured point, so the eye reads
    // one story; that point is the API's own measured value.
    if (forecastSpots.isNotEmpty && observedSpots.isNotEmpty) {
      forecastSpots.insert(0, observedSpots.last);
    }

    final maxX = math.max(1.0, x(end));
    final nowX = x(now);
    final interval = math.max(1.0, (maxX / 4).roundToDouble());

    // Only the four whole steps carry a word (the axis ends at 0.5 and 4.5).
    String yLabel(double v) => (v - v.round()).abs() > 0.01
        ? ''
        : switch (v.round()) {
            1 => levelLabel('LOW'),
            2 => levelLabel('MODERATE'),
            3 => levelLabel('HIGH'),
            4 => levelLabel('SEVERE'),
            _ => '',
          };

    return Semantics(
      label:
          'Chart of congestion level: ${observed.length} measured periods '
          'and ${future.length} forecast steps.',
      child: SizedBox(
        key: const Key('levelTimeline.chart'),
        height: height,
        child: LineChart(
          LineChartData(
            minX: 0,
            maxX: maxX,
            minY: 0.5,
            maxY: 4.5,
            gridData: FlGridData(
              drawVerticalLine: false,
              horizontalInterval: 1,
              getDrawingHorizontalLine: (_) =>
                  FlLine(color: p.glassBorder, strokeWidth: 1),
            ),
            borderData: FlBorderData(show: false),
            extraLinesData: ExtraLinesData(
              verticalLines: [
                VerticalLine(
                  x: nowX,
                  color: AppAccents.cyan.withValues(alpha: 0.7),
                  strokeWidth: 1.5,
                  dashArray: [4, 4],
                  label: VerticalLineLabel(
                    show: true,
                    alignment: Alignment.topRight,
                    style: labelStyle?.copyWith(
                      color: Theme.of(context).brightness == Brightness.dark
                          ? AppAccents.cyan
                          : AppAccents.blue,
                      fontWeight: FontWeight.w600,
                    ),
                    labelResolver: (_) => 'Now',
                  ),
                ),
              ],
            ),
            lineTouchData: LineTouchData(
              touchTooltipData: LineTouchTooltipData(
                getTooltipColor: (_) => p.surface,
                getTooltipItems: (spots) => [
                  for (final s in spots)
                    LineTooltipItem(
                      '${s.barIndex == 0 ? 'Measured' : 'Forecast'} '
                      '${formatSgClock(origin.add(Duration(minutes: s.x.round())))}\n'
                      '${yLabel(s.y)}',
                      TextStyle(color: p.text, fontSize: 12),
                    ),
                ],
              ),
            ),
            lineBarsData: [
              LineChartBarData(
                spots: observedSpots,
                color: AppAccents.blue,
                barWidth: 2.5,
                isCurved: false,
                dotData: const FlDotData(show: false),
                belowBarData: BarAreaData(
                  show: true,
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    colors: [
                      AppAccents.blue.withValues(alpha: 0.30),
                      AppAccents.blue.withValues(alpha: 0),
                    ],
                  ),
                ),
              ),
              LineChartBarData(
                spots: forecastSpots,
                color: AppAccents.purple,
                barWidth: 2.5,
                dashArray: [6, 5],
                dotData: FlDotData(
                  show: true,
                  getDotPainter: (spot, _, _, _) => FlDotCirclePainter(
                    radius: 4,
                    color: p.surface,
                    strokeColor: AppAccents.purple,
                    strokeWidth: 2,
                  ),
                ),
              ),
            ],
            titlesData: FlTitlesData(
              topTitles: const AxisTitles(),
              rightTitles: const AxisTitles(),
              leftTitles: AxisTitles(
                sideTitles: SideTitles(
                  showTitles: true,
                  reservedSize: 64,
                  interval: 1,
                  getTitlesWidget: (v, meta) => SideTitleWidget(
                    meta: meta,
                    child: Text(yLabel(v), style: labelStyle),
                  ),
                ),
              ),
              bottomTitles: AxisTitles(
                sideTitles: SideTitles(
                  showTitles: true,
                  reservedSize: 26,
                  interval: interval,
                  // The end of the axis is not a tick: its label would be
                  // cut off at the right edge.
                  maxIncluded: false,
                  getTitlesWidget: (v, meta) => SideTitleWidget(
                    meta: meta,
                    child: Text(
                      formatSgClock(origin.add(Duration(minutes: v.round()))),
                      style: labelStyle,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// The legend under the chart: what the two lines mean.
class LevelTimelineLegend extends StatelessWidget {
  const LevelTimelineLegend({super.key});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme.bodySmall;
    Widget item(Color c, String text, {bool dashed = false}) => Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: 18,
          height: 3,
          decoration: BoxDecoration(
            color: dashed ? null : c,
            border: dashed ? Border(top: BorderSide(color: c, width: 3)) : null,
          ),
        ),
        const SizedBox(width: 6),
        Text(text, style: t),
      ],
    );
    return Wrap(
      spacing: 16,
      runSpacing: 4,
      children: [
        item(AppAccents.blue, 'Measured by cameras'),
        item(AppAccents.purple, 'Forecast (estimate)', dashed: true),
      ],
    );
  }
}
