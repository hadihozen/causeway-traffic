import 'dart:math' as math;

import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

/// The vehicles counted per 5-minute period in one direction (contract
/// TR9-8). A missing or empty period is a gap in the line, never a drawn
/// value: the app does not fill in, smooth or join anything (hard rule 6).
class HistoryChart extends StatelessWidget {
  const HistoryChart({
    super.key,
    required this.history,
    this.windowStart,
    this.windowEnd,
  });

  final DirectionHistory history;

  /// The start of the API's window (TrafficHistory.windowStart). The x value
  /// of a point is the whole minutes from here to its period start. When
  /// null, the first period's start is used.
  final DateTime? windowStart;

  /// The end of the API's window (TrafficHistory.windowEnd), for the axis.
  final DateTime? windowEnd;

  /// The chart's points, built by the walk of TR9-8.
  static List<FlSpot> spotsOf(List<HistoryBucket> buckets, DateTime origin) {
    final spots = <FlSpot>[];
    bool lastIsGap() => spots.isNotEmpty && spots.last.isNull();
    for (var i = 0; i < buckets.length; i++) {
      final bucket = buckets[i];
      // (1) A period missing between this bucket and the previous one.
      if (i > 0 &&
          bucket.bucketStart != buckets[i - 1].bucketEnd &&
          !lastIsGap()) {
        spots.add(FlSpot.nullSpot);
      }
      // (2) This bucket: its count, or a gap when it has none.
      final counts = bucket.counts;
      if (counts != null) {
        final x = bucket.bucketStart.difference(origin).inMinutes.toDouble();
        spots.add(FlSpot(x, counts.total.toDouble()));
      } else if (!lastIsGap()) {
        spots.add(FlSpot.nullSpot);
      }
    }
    // No gap at the start or at the end of the line.
    while (spots.isNotEmpty && spots.first.isNull()) {
      spots.removeAt(0);
    }
    while (spots.isNotEmpty && spots.last.isNull()) {
      spots.removeLast();
    }
    return spots;
  }

  @override
  Widget build(BuildContext context) {
    final buckets = history.buckets;
    final origin =
        windowStart ??
        (buckets.isEmpty ? DateTime.utc(1970) : buckets.first.bucketStart);
    final end =
        windowEnd ?? (buckets.isEmpty ? origin : buckets.last.bucketEnd);
    final spots = spotsOf(buckets, origin);
    final lastX = math.max(1, end.difference(origin).inMinutes).toDouble();
    var highest = 0.0;
    for (final spot in spots) {
      if (spot.isNotNull() && spot.y > highest) {
        highest = spot.y;
      }
    }
    // Axis range only: room above the highest point, never a new value.
    final maxY = highest < 1 ? 1.0 : highest * 1.15;
    final tickEvery = math.max(1.0, (lastX / 3).roundToDouble());
    final color = Theme.of(context).colorScheme.primary;
    final labelStyle = Theme.of(context).textTheme.labelSmall;

    return SizedBox(
      key: const Key('history.chart'),
      height: 220,
      child: Padding(
        padding: const EdgeInsets.only(top: 8, right: 16),
        child: LineChart(
          LineChartData(
            minX: 0,
            maxX: lastX,
            minY: 0,
            maxY: maxY,
            lineTouchData: const LineTouchData(enabled: false),
            lineBarsData: [
              LineChartBarData(
                spots: spots,
                isCurved: false,
                color: color,
                barWidth: 2,
                dotData: const FlDotData(show: true),
              ),
            ],
            titlesData: FlTitlesData(
              topTitles: const AxisTitles(),
              rightTitles: const AxisTitles(),
              leftTitles: AxisTitles(
                axisNameWidget: Text('Vehicles in view', style: labelStyle),
                axisNameSize: 18,
                // maxIncluded false: the top of the axis (for example 12.6,
                // the room left above the highest point) is never printed
                // as if it were a count (integration note I9-4).
                sideTitles: const SideTitles(
                  showTitles: true,
                  reservedSize: 36,
                  maxIncluded: false,
                ),
              ),
              bottomTitles: AxisTitles(
                sideTitles: SideTitles(
                  showTitles: true,
                  reservedSize: 28,
                  interval: tickEvery,
                  maxIncluded: false,
                  getTitlesWidget: (value, meta) => SideTitleWidget(
                    meta: meta,
                    child: Text(
                      formatSgClock(
                        origin.add(Duration(minutes: value.round())),
                      ),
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
