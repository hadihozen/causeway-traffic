// Planning tests: the bar chart of one analytics pair draws the API's
// values only (contract AN9-5, hard rule 6, traps T3 and T4, C9-19).
//
// SYNTHETIC_DEMO__* answers come from the demonstration API. Every answer
// changed with editedSample is MADE-UP. None of them is a project result.

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/features/analytics/analytics_chart.dart';
import 'package:causeway_traffic/models/analytics_models.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _scoreTitle =
    'Mean congestion score (0 to 100, a proxy, not a waiting time)';
const String _vehicleTitle =
    'Mean vehicles in view per 5-minute period (all camera regions of this '
    'pair added up)';

AnalyticsAnswer _answer(Map<String, dynamic> body) =>
    AnalyticsAnswer.fromJson(body);

List<dynamic> _figuresJson(Map<String, dynamic> body, int pair) =>
    ((body['pairs'] as List<dynamic>)[pair] as Map<String, dynamic>)['figures']
        as List<dynamic>;

/// The bar heights the chart should draw: for each figure, the API's value
/// of the measure, or no bar when the API gave null.
List<List<double>> _expectedRods(
  Map<String, dynamic> body,
  int pair,
  String measureKey,
) => [
  for (final figure in _figuresJson(body, pair))
    [
      if ((figure as Map<String, dynamic>)[measureKey] != null)
        (figure[measureKey] as num).toDouble(),
    ],
];

Future<void> _pumpChart(
  WidgetTester tester,
  PairAnalytics pair,
  String kind,
) async {
  setPhoneSize(tester);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildAppTheme(),
      home: Scaffold(
        body: SingleChildScrollView(
          child: AnalyticsChart(pair: pair, kind: kind),
        ),
      ),
    ),
  );
  await tester.pump(const Duration(milliseconds: 500));
}

BarChartData _data(WidgetTester tester) =>
    tester.widget<BarChart>(find.byType(BarChart)).data;

List<List<double>> _rods(WidgetTester tester) => [
  for (final group in _data(tester).barGroups)
    [for (final rod in group.barRods) rod.toY],
];

void main() {
  testWidgets('AN9-5 SYNTHETIC daily WOODLANDS SG_TO_MY: one group per figure '
      'in API order, the API scores as bars, none for a null', (tester) async {
    final body = sampleBody('SYNTHETIC_DEMO__analytics_daily');
    final answer = _answer(body);
    // Rule (contract AN9-5): a null value has NO rod, never a zero bar.
    await _pumpChart(tester, answer.pairs.first, answer.kind);

    expect(
      find.byKey(const Key('analytics.chart.WOODLANDS.SG_TO_MY')),
      findsOneWidget,
    );
    expect(find.text(_scoreTitle), findsOneWidget);
    expect(find.text(_vehicleTitle), findsNothing);
    final expected = _expectedRods(body, 0, 'mean_congestion_score');
    expect(expected.last, isEmpty, reason: 'the sample ends with a null day');
    expect(_rods(tester), expected);
    expect(
      [for (final group in _data(tester).barGroups) group.x],
      [0, 1, 2, 3, 4, 5, 6],
    );
    expect(_data(tester).maxY, 100);
    expect(
      _rods(tester).expand((rods) => rods).where((value) => value == 0),
      isEmpty,
    );
  });

  testWidgets('AN9-5 MADE-UP pair without scores: the mean vehicle counts '
      'as bars, none for a null', (tester) async {
    final body = editedSample('SYNTHETIC_DEMO__analytics_daily', (body) {
      for (final figure in _figuresJson(body, 0)) {
        (figure as Map<String, dynamic>)['mean_congestion_score'] = null;
      }
    });
    final answer = _answer(body);
    // Rule (contract AN9-5): no score in the pair -> the vehicle measure.
    await _pumpChart(tester, answer.pairs.first, answer.kind);

    expect(find.text(_vehicleTitle), findsOneWidget);
    expect(find.text(_scoreTitle), findsNothing);
    final expected = _expectedRods(body, 0, 'mean_vehicle_count');
    expect(expected.first, [10.815972222222221]);
    expect(expected.last, isEmpty);
    expect(_rods(tester), expected);
  });

  testWidgets('AN9-5 MADE-UP pair with every value null: groups without any '
      'bar', (tester) async {
    final body = editedSample('SYNTHETIC_DEMO__analytics_daily', (body) {
      for (final figure in _figuresJson(body, 0)) {
        (figure as Map<String, dynamic>)['mean_congestion_score'] = null;
        figure['mean_vehicle_count'] = null;
      }
    });
    final answer = _answer(body);
    // Rule (contract AN9-5, trap T4): nothing is drawn for null values.
    await _pumpChart(tester, answer.pairs.first, answer.kind);

    expect(_data(tester).barGroups, hasLength(7));
    expect(_rods(tester).every((rods) => rods.isEmpty), isTrue);
  });

  testWidgets('AN9-5 SYNTHETIC monthly: the first month with null values has '
      'no bar; labels from the API kind', (tester) async {
    final body = sampleBody('SYNTHETIC_DEMO__analytics_monthly');
    final answer = _answer(body);
    // Rule (contract AN9-5, TF9-6): bottom labels are
    // analyticsFigureLabel(answer.kind, key).
    await _pumpChart(tester, answer.pairs.first, answer.kind);

    expect(_rods(tester), _expectedRods(body, 0, 'mean_congestion_score'));
    expect(_rods(tester).first, isEmpty);
    for (final label in ['Aug 2026', 'Sep 2026', 'Oct 2026', 'Nov 2026']) {
      expect(find.text(label), findsOneWidget);
    }
  });

  testWidgets('AN9-5 SYNTHETIC weekly: four bars and the four week labels', (
    tester,
  ) async {
    final body = sampleBody('SYNTHETIC_DEMO__analytics_weekly');
    final answer = _answer(body);
    // Rule (contract AN9-5): one group per figure, in the API's order.
    await _pumpChart(tester, answer.pairs.first, answer.kind);

    expect(_rods(tester), _expectedRods(body, 0, 'mean_congestion_score'));
    for (final label in [
      'Week 2026-W44',
      'Week 2026-W45',
      'Week 2026-W46',
      'Week 2026-W47',
    ]) {
      expect(find.text(label), findsOneWidget);
    }
  });
}
