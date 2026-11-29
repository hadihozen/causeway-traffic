// Live area: the history chart never draws a line across a missing or empty
// 5-minute period (contract TR9-8; test case T9L-19).
//
// Every history here is MADE-UP: the first bucket of the SYNTHETIC
// WOODLANDS history sample copied with invented times and counts.
import 'package:causeway_traffic/features/traffic/history_chart.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/samples.dart';

/// MADE-UP window start: 22 Nov 2026, 00:00 SGT.
final DateTime _start = DateTime.utc(2026, 11, 21, 16);

/// One MADE-UP bucket starting [minute] minutes after [_start], 5 minutes
/// long, with [total] vehicles (null: a bucket without counts).
Map<String, dynamic> _bucket(
  Map<String, dynamic> template,
  int minute,
  int? total,
) {
  final bucket = Map<String, dynamic>.of(template);
  final begin = _start.add(Duration(minutes: minute));
  bucket['bucket_start'] = begin.toIso8601String();
  bucket['bucket_end'] = begin
      .add(const Duration(minutes: 5))
      .toIso8601String();
  bucket['counts'] = total == null
      ? null
      : {
          'car': total,
          'motorcycle': 0,
          'bus': 0,
          'heavy_vehicle': 0,
          'total': total,
        };
  return bucket;
}

/// A MADE-UP direction history with the given (minute, total) buckets.
DirectionHistory _history(List<(int, int?)> buckets) {
  final body = sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h');
  final direction = (body['directions'] as List).first as Map<String, dynamic>;
  final template = Map<String, dynamic>.of(
    (direction['buckets'] as List).first as Map<String, dynamic>,
  );
  return DirectionHistory.fromJson({
    ...direction,
    'buckets': [for (final (m, t) in buckets) _bucket(template, m, t)],
  });
}

/// The spots the chart was given, as text: 'gap' for a nullSpot, else 'x,y'.
List<String> _drawnSpots(WidgetTester tester) {
  final chart = tester.widget<LineChart>(find.byType(LineChart));
  final bars = chart.data.lineBarsData;
  expect(bars, hasLength(1), reason: 'TR9-8: ONE LineChartBarData');
  return [
    for (final spot in bars.single.spots)
      spot.isNull() ? 'gap' : '${spot.x.toInt()},${spot.y.toInt()}',
  ];
}

Future<void> _pumpChart(WidgetTester tester, DirectionHistory history) async {
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: HistoryChart(
          history: history,
          windowStart: _start,
          windowEnd: _start.add(const Duration(hours: 1)),
        ),
      ),
    ),
  );
  await tester.pump();
}

void main() {
  testWidgets('T9L-19 a missing period between buckets is one gap '
      '(rule TR9-8)', (tester) async {
    // MADE-UP buckets at 00:00 (3), 00:05 (4) and 00:20 (6): 00:10 and
    // 00:15 are missing.
    final history = _history([(0, 3), (5, 4), (20, 6)]);
    // Rule (contract TR9-8): emit one nullSpot when bucketStart differs from
    // the previous bucketEnd; x = minutes from windowStart.
    await _pumpChart(tester, history);
    expect(find.byKey(const Key('history.chart')), findsOneWidget);
    expect(_drawnSpots(tester), ['0,3', '5,4', 'gap', '20,6']);
  });

  testWidgets('T9L-19 a bucket without counts is a gap, never a value '
      '(rule TR9-8)', (tester) async {
    // MADE-UP buckets at 00:00 (3), 00:05 (no counts) and 00:10 (6).
    final history = _history([(0, 3), (5, null), (10, 6)]);
    // Rule (contract TR9-8): counts null -> one nullSpot.
    await _pumpChart(tester, history);
    expect(_drawnSpots(tester), ['0,3', 'gap', '10,6']);
  });

  testWidgets('T9L-19 an empty bucket followed by a missing period gives '
      'one gap, never two in a row (rule TR9-8)', (tester) async {
    // MADE-UP buckets at 00:00 (3), 00:05 (no counts) and 00:20 (6).
    final history = _history([(0, 3), (5, null), (20, 6)]);
    // Rule (contract TR9-8): no nullSpot when the last spot is one already.
    await _pumpChart(tester, history);
    expect(_drawnSpots(tester), ['0,3', 'gap', '20,6']);
  });

  testWidgets('T9L-19 a missing period followed by a bucket without counts '
      'gives one gap, never two in a row (rule TR9-8)', (tester) async {
    // MADE-UP buckets at 00:00 (3), 00:10 (no counts, after the missing
    // 00:05 period) and 00:15 (6).
    final history = _history([(0, 3), (10, null), (15, 6)]);
    // Rule (contract TR9-8): step (2) adds no nullSpot after the one of
    // step (1).
    await _pumpChart(tester, history);
    expect(_drawnSpots(tester), ['0,3', 'gap', '15,6']);
  });

  testWidgets('T9L-19 a first bucket without counts leaves no gap at the '
      'start (rule TR9-8)', (tester) async {
    // MADE-UP buckets at 00:00 (no counts), 00:05 (4) and 00:10 (6).
    final history = _history([(0, null), (5, 4), (10, 6)]);
    // Rule (contract TR9-8): a nullSpot at the start of the list is removed.
    await _pumpChart(tester, history);
    expect(_drawnSpots(tester), ['5,4', '10,6']);
  });

  testWidgets('T9L-19 a last bucket without counts leaves no gap at the end '
      'and a zero count is drawn as 0 (rule TR9-8)', (tester) async {
    // MADE-UP buckets at 00:00 (0 vehicles), 00:05 (2), 00:10 (no counts).
    final history = _history([(0, 0), (5, 2), (10, null)]);
    // Rule (contract TR9-8): a nullSpot at the end is removed; a measured 0
    // is a real value, unlike a missing count.
    await _pumpChart(tester, history);
    expect(_drawnSpots(tester), ['0,0', '5,2']);
  });
}
