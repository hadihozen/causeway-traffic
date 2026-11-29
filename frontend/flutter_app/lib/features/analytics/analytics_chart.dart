// The bar chart of one analytics pair (contract AN9-5).
//
// One bar group per figure, in the API's order. A figure whose value is
// null has NO bar: an empty slot, never a zero bar (traps T3 and T4). The
// chart draws the API's numbers as they are; it adds nothing.

import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/models/analytics_models.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

/// At most this many labels under the bars, so long dates do not overlap.
const int _maxBottomLabels = 4;

class AnalyticsChart extends StatelessWidget {
  const AnalyticsChart({super.key, required this.pair, this.kind});

  final PairAnalytics pair;

  /// The answer's `kind` with underscores (for example 'peak_hours'), used
  /// for the labels under the bars. Null shows the figure keys as they are.
  final String? kind;

  /// True when the chart (and the figure rows) use the mean congestion
  /// score: when ANY figure of the pair has one. Otherwise the mean vehicle
  /// count is used (AN9-5).
  static bool usesScore(PairAnalytics pair) =>
      pair.figures.any((figure) => figure.meanCongestionScore != null);

  @override
  Widget build(BuildContext context) {
    final score = usesScore(pair);
    final values = [
      for (final figure in pair.figures)
        score ? figure.meanCongestionScore : figure.meanVehicleCount,
    ];
    final hasBar = values.any((value) => value != null);
    final color = Theme.of(context).colorScheme.primary;
    final count = pair.figures.length;
    final step = count <= _maxBottomLabels
        ? 1
        : (count / _maxBottomLabels).ceil();
    return Column(
      key: Key('analytics.chart.${pair.checkpointCode}.${pair.direction}'),
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          score
              ? 'Mean congestion score (0 to 100, a proxy, not a waiting time)'
              : 'Mean vehicles in view per 5-minute period (all camera '
                    'regions of this pair added up)',
          softWrap: true,
          style: Theme.of(context).textTheme.titleSmall,
        ),
        const SizedBox(height: 8),
        SizedBox(
          height: 200,
          child: BarChart(
            BarChartData(
              minY: 0,
              // The score is on a 0 to 100 scale. Without any bar the axis
              // needs some range to draw; no bar is drawn.
              maxY: score ? 100 : (hasBar ? null : 1),
              barTouchData: const BarTouchData(enabled: false),
              borderData: FlBorderData(show: false),
              barGroups: [
                for (var index = 0; index < count; index++)
                  BarChartGroupData(
                    x: index,
                    barRods: [
                      if (values[index] != null)
                        BarChartRodData(
                          toY: values[index]!,
                          color: color,
                          width: count > 12 ? 6 : 14,
                        ),
                    ],
                  ),
              ],
              titlesData: FlTitlesData(
                topTitles: const AxisTitles(),
                rightTitles: const AxisTitles(),
                leftTitles: const AxisTitles(
                  sideTitles: SideTitles(showTitles: true, reservedSize: 36),
                ),
                bottomTitles: AxisTitles(
                  sideTitles: SideTitles(
                    showTitles: true,
                    reservedSize: 28,
                    getTitlesWidget: (value, meta) =>
                        _bottomLabel(value, meta, step),
                  ),
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }

  Widget _bottomLabel(double value, TitleMeta meta, int step) {
    final index = value.round();
    if (index < 0 || index >= pair.figures.length || index % step != 0) {
      return const SizedBox.shrink();
    }
    final key = pair.figures[index].key;
    final label = kind == null ? key : analyticsFigureLabel(kind!, key);
    return SideTitleWidget(
      meta: meta,
      child: Text(label, style: const TextStyle(fontSize: 10)),
    );
  }
}
