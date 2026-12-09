// Planning tests: the four widgets of the Analytics tab
// (docs/ui_simplify_proposal.md, sections 2.3.1 to 2.3.5; tests FC-10 and
// FC-11): AnalyticsSummaryCard, WeeklyWaitingTimeChart, PeakHourBarChart
// and CheckpointComparisonChart. Texts are typed literally.
//
// MADEUP_SHAPE__journey_waits_* were written by hand in the shape of the
// contract: every value in them is MADE-UP, never a measured level, share
// or waiting time. A body changed by editedSample is MADE-UP as well. None
// of them is a project result.

import 'dart:math' as math;

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/widgets/journey/analytics_summary_card.dart';
import 'package:causeway_traffic/widgets/journey/checkpoint_comparison_chart.dart';
import 'package:causeway_traffic/widgets/journey/peak_hour_bar_chart.dart';
import 'package:causeway_traffic/widgets/journey/weekly_waiting_time_chart.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/samples.dart';

const Size _phone = Size(360, 740);
const Size _smallPhone = Size(320, 568);

const String _shareSubtitle =
    'Share of measured 5-minute periods at Heavy or Severe, Woodlands cameras';

// ---------------------------------------------------------------------
// MADE-UP variants of the two samples
// ---------------------------------------------------------------------

Map<String, dynamic> _map(Object? value) => value as Map<String, dynamic>;

List<dynamic> _items(Object? value) => value as List<dynamic>;

/// The figure of leg `leg` in group `group` of the list `list` ('daily',
/// 'day_parts').
Map<String, dynamic> _figure(
  Map<String, dynamic> body,
  String list,
  int group,
  int leg,
) => _map(_items(_map(_items(body[list])[group])['legs'])[leg]);

/// MADE-UP: the figure has no report at all.
void _noReports(Map<String, dynamic> figure) {
  figure['mean_wait_minutes'] = null;
  figure['min_wait_minutes'] = null;
  figure['max_wait_minutes'] = null;
  figure['observation_count'] = 0;
  figure['low_sample'] = true;
}

/// MADE-UP: the figure rests on `count` reports only.
void _few(Map<String, dynamic> figure, int count) {
  figure['observation_count'] = count;
  figure['low_sample'] = true;
}

/// MADE-UP: the same figures stamped as real data, so the counts read
/// "reports".
void _asReal(Map<String, dynamic> body) {
  body['data_source'] = 'real';
  body['observation_sources'] = ['field_timing', 'user_report'];
  body['notice'] = null;
}

/// MADE-UP: no rule gives a level (no serving forecaster).
void _noLevelRule(Map<String, dynamic> body) {
  final levels = _map(body['level_fallback']);
  levels['level_rule'] = {
    'rule': 'no_serving_forecaster',
    'serving_model_version': null,
    'training_data_source': null,
    'note':
        'No serving forecaster: no congestion level or score is given; '
        'the figures are counts only.',
  };
  levels['latest_bucket_at'] = null;
  for (final key in ['today', 'week']) {
    _map(levels[key])
      ..['high_or_severe_share'] = null
      ..['level_buckets'] = 0;
  }
  for (final key in ['daily', 'day_parts', 'checkpoint_comparison']) {
    for (final group in _items(levels[key])) {
      _map(group)
        ..['high_or_severe_share'] = null
        ..['level_buckets'] = 0;
    }
  }
  levels['busiest_period'] = {
    'band_code': null,
    'high_or_severe_share': null,
    'unavailable_reason': 'no_level_rule',
  };
}

/// MADE-UP: every band was measured and none has a period at Heavy or
/// Severe (share 0.0). The API then names no busiest band, with the reason
/// `no_high_or_severe_periods`.
void _noHeavyPeriods(Map<String, dynamic> body) {
  final levels = _map(body['level_fallback']);
  for (final band in _items(levels['day_parts'])) {
    _map(band)['high_or_severe_share'] = 0.0;
  }
  levels['busiest_period'] = {
    'band_code': null,
    'high_or_severe_share': null,
    'unavailable_reason': 'no_high_or_severe_periods',
  };
}

JourneyAnalytics _observed([void Function(Map<String, dynamic> body)? edit]) =>
    JourneyAnalytics.fromJson(
      editedSample(kJourneyWaitsObserved, edit ?? (_) {}),
    );

JourneyAnalytics _fallback([void Function(Map<String, dynamic> body)? edit]) =>
    JourneyAnalytics.fromJson(
      editedSample(kJourneyWaitsFallback, edit ?? (_) {}),
    );

/// MADE-UP gaps in the observed sample, stamped as real data:
///   - Sat 5 Dec: no report at BSI;
///   - Mon 7 Dec: 12 reports at Woodlands (few);
///   - band 12AM-5AM: no report at BSI; band 5AM-10AM: no report at Woodlands;
///   - band 9PM-12AM: 9 reports at Woodlands (few);
///   - comparison: KSAB without reports, BSI with 7 (few).
JourneyAnalytics _withGaps({bool real = true}) => _observed((body) {
  if (real) {
    _asReal(body);
  }
  _noReports(_figure(body, 'daily', 2, 1));
  _few(_figure(body, 'daily', 4, 0), 12);
  _noReports(_figure(body, 'day_parts', 0, 1));
  _noReports(_figure(body, 'day_parts', 1, 0));
  _few(_figure(body, 'day_parts', 4, 0), 9);
  final comparison = _items(body['checkpoint_comparison']);
  _noReports(_map(comparison[3]));
  _few(_map(comparison[2]), 7);
});

// ---------------------------------------------------------------------
// Pumping and reading
// ---------------------------------------------------------------------

/// Shows `child` in a scrolling page with the page padding of the screens
/// (16 dp), at 360 x 740 unless another size is given, with the font scale
/// `textScale` of the phone (1.0 unless given).
Future<void> _show(
  WidgetTester tester,
  Widget child, {
  Size size = _phone,
  Brightness brightness = Brightness.dark,
  double textScale = 1.0,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildAppTheme(brightness: brightness),
      debugShowCheckedModeBanner: false,
      builder: (context, page) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(textScale)),
        child: page!,
      ),
      home: Scaffold(
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: child,
        ),
      ),
    ),
  );
  await tester.pump(const Duration(milliseconds: 400));
}

/// The text of every Text on the page.
List<String> _texts(WidgetTester tester) => tester
    .widgetList<Text>(find.byType(Text))
    .map((t) => t.data ?? t.textSpan?.toPlainText() ?? '')
    .toList();

String _textOf(WidgetTester tester, String key) =>
    tester.widget<Text>(find.byKey(Key(key))).data!;

LineChartData _line(WidgetTester tester) =>
    tester.widget<LineChart>(find.byType(LineChart)).data;

BarChartData _bars(WidgetTester tester) =>
    tester.widget<BarChart>(find.byType(BarChart)).data;

/// The y values of every line, a gap written as null.
List<List<double?>> _lineValues(LineChartData data) => [
  for (final bar in data.lineBarsData)
    [for (final spot in bar.spots) spot.isNull() ? null : spot.y],
];

/// The heights of the bars, group by group.
List<List<double>> _rods(BarChartData data) => [
  for (final group in data.barGroups)
    [for (final rod in group.barRods) rod.toY],
];

/// What a touch on point `spot` of line `bar` shows.
String _lineTip(LineChartData data, int bar, int spot) {
  final line = data.lineBarsData[bar];
  final items = data.lineTouchData.touchTooltipData.getTooltipItems([
    LineBarSpot(line, bar, line.spots[spot]),
  ]);
  return items.single!.text;
}

/// What a touch on bar `rod` of group `group` shows.
String _barTip(BarChartData data, int group, int rod) {
  final g = data.barGroups[group];
  return data.barTouchData.touchTooltipData
      .getTooltipItem(g, group, g.barRods[rod], rod)!
      .text;
}

FlDotCirclePainter _dot(LineChartData data, int bar, int spot) {
  final line = data.lineBarsData[bar];
  return line.dotData.getDotPainter(line.spots[spot], 0, line, spot)
      as FlDotCirclePainter;
}

/// A figure in minutes of exactly zero, or a zero percentage: never shown
/// for a missing value.
final RegExp _zeroFigure = RegExp(r'(^|[^\d.,])0(\.0)?( min|%)');

void main() {
  // -------------------------------------------------------------------
  // Summary cards (2.3.1)
  // -------------------------------------------------------------------
  group('AnalyticsSummaryData', () {
    test('FC-11 O7 observed, demonstration data: minutes, "sum of 2 '
        'averages" and "generated values"', () {
      final answer = _observed();
      final today = AnalyticsSummaryData.today(answer);
      expect(today.label, 'Today, both sides');
      expect(today.value, '34.5 min');
      expect(today.small, 'sum of 2 averages, 110 generated values');
      expect(today.muted, isFalse);
      expect(today.isMinutes, isTrue);

      final week = AnalyticsSummaryData.week(answer);
      expect(week.label, '7 days, both sides');
      expect(week.value, '37.0 min');
      expect(week.small, 'sum of 2 averages, 1,246 generated values');
      expect(week.isMinutes, isTrue);

      final busiest = AnalyticsSummaryData.busiest(answer);
      expect(busiest.label, 'Busiest period');
      expect(busiest.value, '4PM-9PM');
      expect(busiest.small, 'Singapore time, past 28 days');
      expect(busiest.isMinutes, isFalse);
    });

    test('FC-11 MADE-UP observed, real data: the counts read "reports"', () {
      final answer = _observed(_asReal);
      expect(
        AnalyticsSummaryData.today(answer).small,
        'sum of 2 averages, 110 reports',
      );
      expect(
        AnalyticsSummaryData.week(answer).small,
        'sum of 2 averages, 1,246 reports',
      );
    });

    test('FC-10 R3 MADE-UP low sample: the mark names the checkpoint that has '
        'too few with ITS count, never the count of both sides together', () {
      // MADE-UP: `sg` and `my` waiting times today at the two checkpoints.
      // The group count is both together; the group is low when either
      // side is below the limit of 30 (the API rule).
      void Function(Map<String, dynamic>) counts(int sg, int my) => (body) {
        final today = _map(body['today']);
        final legs = _items(today['legs']);
        _map(legs[0])
          ..['observation_count'] = sg
          ..['low_sample'] = sg < 30;
        _map(legs[1])
          ..['observation_count'] = my
          ..['low_sample'] = my < 30;
        today
          ..['observation_count'] = sg + my
          ..['low_sample'] = sg < 30 || my < 30;
      };

      // 300 + 4: the old line read "few reports (304)". 304 is not few;
      // the 4 at BSI is what makes the figure weak.
      final oneSide = AnalyticsSummaryData.today(
        _observed((body) {
          _asReal(body);
          counts(300, 4)(body);
        }),
      );
      expect(oneSide.value, '34.5 min');
      expect(oneSide.small, 'few reports: BSI 4');
      expect(oneSide.small, isNot(contains('304')));
      expect(oneSide.muted, isTrue);

      // 20 + 20: both sides are below the limit; 40 is never printed.
      final bothSides = AnalyticsSummaryData.today(
        _observed((body) {
          _asReal(body);
          counts(20, 20)(body);
        }),
      );
      expect(bothSides.small, 'few reports: Woodlands 20, BSI 20');
      expect(bothSides.small, isNot(contains('40')));
      expect(bothSides.muted, isTrue);

      // Demonstration data: "values", never "reports".
      final demo = AnalyticsSummaryData.today(_observed(counts(300, 4)));
      expect(demo.small, 'few values: BSI 4');
      expect(demo.muted, isTrue);

      // The same rule for the week card.
      final week = AnalyticsSummaryData.week(
        _observed((body) {
          _asReal(body);
          final group = _map(body['week']);
          _map(_items(group['legs'])[0])
            ..['observation_count'] = 12
            ..['low_sample'] = true;
          group['low_sample'] = true;
        }),
      );
      expect(week.small, 'few reports: Woodlands 12');

      // A group marked low without a low checkpoint (not an answer the API
      // gives): the words alone, never a number that is not few.
      final noLeg = AnalyticsSummaryData.today(
        _observed((body) {
          _asReal(body);
          _map(body['today'])['low_sample'] = true;
        }),
      );
      expect(noLeg.small, 'few reports');
      expect(noLeg.muted, isTrue);
    });

    test('R5 an answer of another day: the label names the day in place of '
        '"today"', () {
      final observed = AnalyticsSummaryData.today(
        _observed(),
        otherDay: 'Tue 8 Dec',
      );
      expect(observed.label, 'Tue 8 Dec, both sides');
      expect(observed.value, '34.5 min');
      final fallback = AnalyticsSummaryData.today(
        _fallback(),
        otherDay: 'Tue 8 Dec',
      );
      expect(fallback.label, 'Heavy/Severe, Tue 8 Dec');
      expect(fallback.label.toLowerCase(), isNot(contains('today')));
    });

    test('O5 MADE-UP observed basis without a combined figure: the card '
        'takes its congestion form, with the number of periods', () {
      final answer = _observed((body) {
        _map(body['today'])
          ..['combined_mean_wait_minutes'] = null
          ..['combined_unavailable_reason'] = 'one_side_missing';
      });
      final today = AnalyticsSummaryData.today(answer);
      // Rule (2.3, block rule): a summary card whose combined figure is
      // null shows the fallback card of the same group.
      expect(today.label, 'Heavy/Severe today');
      expect(today.value, '22%');
      expect(today.small, 'of 169 periods');
      expect(today.isMinutes, isFalse);
      // The week still has its figure.
      expect(AnalyticsSummaryData.week(answer).value, '37.0 min');
    });

    test('FC-11 O7 fallback, real data: a percentage with its periods, never '
        'minutes', () {
      final answer = _fallback();
      final today = AnalyticsSummaryData.today(answer);
      expect(today.label, 'Heavy/Severe today');
      expect(today.value, '25%');
      expect(today.small, 'of 160 periods');
      expect(today.isMinutes, isFalse);

      final week = AnalyticsSummaryData.week(answer);
      expect(week.label, 'Heavy/Severe, 7 days');
      expect(week.value, '31%');
      expect(week.small, 'of 1,500 periods');

      final busiest = AnalyticsSummaryData.busiest(answer);
      expect(busiest.value, '4PM-9PM');
    });

    test('O5 MADE-UP share withheld: "Not enough data" and "12 periods", '
        'never 0%', () {
      final answer = _fallback((body) {
        _map(_map(body['level_fallback'])['today'])
          ..['high_or_severe_share'] = null
          ..['level_buckets'] = 12;
      });
      final today = AnalyticsSummaryData.today(answer);
      expect(today.value, 'Not enough data');
      expect(today.small, '12 periods');
      expect(today.muted, isTrue);
    });

    test('O5 no busiest band: "Not enough data"; without a level rule "No '
        'levels yet"', () {
      // The fallback sample has no observed busiest band; its basis is the
      // level block, which names one. Remove it.
      final noBand = _fallback((body) {
        _map(body['level_fallback'])['busiest_period'] = {
          'band_code': null,
          'high_or_severe_share': null,
          'unavailable_reason': 'not_enough_data',
        };
      });
      expect(AnalyticsSummaryData.busiest(noBand).value, 'Not enough data');
      expect(AnalyticsSummaryData.busiest(noBand).small, isNull);

      final observedNoBand = _observed((body) {
        body['busiest_period'] = {
          'band_code': null,
          'combined_mean_wait_minutes': null,
          'unavailable_reason': 'not_enough_observations',
        };
      });
      // Rule: in the basis observed_waits the band of the level block is
      // not used (a chart and a card never mix units).
      expect(
        AnalyticsSummaryData.busiest(observedNoBand).value,
        'Not enough data',
      );

      // R19 MADE-UP: bands were measured and none has a Heavy or Severe
      // share above 0: the API names no band and gives the reason
      // no_high_or_severe_periods. The card says so; it is not "Not enough
      // data".
      final noHeavy = _fallback(_noHeavyPeriods);
      expect(
        AnalyticsSummaryData.busiest(noHeavy).value,
        'No Heavy or Severe periods',
      );
      expect(AnalyticsSummaryData.busiest(noHeavy).small, isNull);
      expect(AnalyticsSummaryData.busiest(noHeavy).muted, isTrue);
      // An older server named the first band with a share of 0: no band
      // is shown for it either.
      final zeroBand = _fallback((body) {
        _noHeavyPeriods(body);
        _map(body['level_fallback'])['busiest_period'] = {
          'band_code': '00_05',
          'high_or_severe_share': 0.0,
          'unavailable_reason': null,
        };
      });
      expect(
        AnalyticsSummaryData.busiest(zeroBand).value,
        'No Heavy or Severe periods',
      );

      final noRule = _fallback(_noLevelRule);
      expect(AnalyticsSummaryData.busiest(noRule).value, 'No levels yet');
      expect(AnalyticsSummaryData.today(noRule).value, 'No levels yet');
      expect(AnalyticsSummaryData.today(noRule).small, isNull);
      expect(AnalyticsSummaryData.week(noRule).value, 'No levels yet');
    });
  });

  group('AnalyticsSummaryCard', () {
    for (final brightness in Brightness.values) {
      testWidgets('FC-10 ${brightness.name} theme: label, value and small '
          'line; a figure on few reports is muted', (tester) async {
        await _show(
          tester,
          const Column(
            children: [
              AnalyticsSummaryCard(
                keyPrefix: 'card.a',
                data: AnalyticsSummaryData(
                  label: 'Today, both sides',
                  value: '34.5 min',
                  small: 'few reports: BSI 12',
                  muted: true,
                  isMinutes: true,
                ),
              ),
              AnalyticsSummaryCard(
                keyPrefix: 'card.b',
                data: AnalyticsSummaryData(
                  label: '7 days, both sides',
                  value: '37.0 min',
                  small: null,
                  muted: false,
                  isMinutes: true,
                ),
              ),
            ],
          ),
          brightness: brightness,
        );

        expect(find.byKey(const Key('card.a')), findsOneWidget);
        expect(_textOf(tester, 'card.a.label'), 'Today, both sides');
        expect(_textOf(tester, 'card.a.value'), '34.5 min');
        expect(_textOf(tester, 'card.a.small'), 'few reports: BSI 12');
        expect(find.byKey(const Key('card.b.small')), findsNothing);
        final palette = brightness == Brightness.dark
            ? AppPalette.dark
            : AppPalette.light;
        final muted = tester.widget<Text>(
          find.byKey(const Key('card.a.value')),
        );
        final plain = tester.widget<Text>(
          find.byKey(const Key('card.b.value')),
        );
        expect(muted.style!.color, palette.textMuted);
        expect(plain.style!.color, isNot(palette.textMuted));
        expect(tester.takeException(), isNull);
      });
    }

    test('a value that is words is marked as words; a figure or a band is '
        'not', () {
      // MADE-UP variants: no band with a Heavy or Severe period; no level
      // rule; today with too few measured periods.
      final quiet = _fallback(_noHeavyPeriods);
      final noRule = _fallback(_noLevelRule);
      final fewPeriods = _fallback((body) {
        _map(_map(body['level_fallback'])['today'])
          ..['high_or_severe_share'] = null
          ..['level_buckets'] = 12;
      });
      final words = {
        AnalyticsSummaryData.busiest(quiet): 'No Heavy or Severe periods',
        AnalyticsSummaryData.busiest(noRule): 'No levels yet',
        AnalyticsSummaryData.today(noRule): 'No levels yet',
        AnalyticsSummaryData.week(noRule): 'No levels yet',
        AnalyticsSummaryData.today(fewPeriods): 'Not enough data',
      };
      for (final entry in words.entries) {
        expect(entry.key.value, entry.value);
        expect(entry.key.isWords, isTrue, reason: entry.value);
        expect(entry.key.isMinutes, isFalse, reason: entry.value);
      }
      for (final data in [
        AnalyticsSummaryData.today(_observed()),
        AnalyticsSummaryData.week(_observed()),
        AnalyticsSummaryData.busiest(_observed()),
        AnalyticsSummaryData.today(_fallback()),
        AnalyticsSummaryData.week(_fallback()),
        AnalyticsSummaryData.busiest(_fallback()),
      ]) {
        expect(data.isWords, isFalse, reason: data.value);
      }
    });

    testWidgets('a value that is words wraps in its card and is not scaled '
        'down; a figure stays on one line', (tester) async {
      await _show(
        tester,
        AnalyticsSummaryRow(analytics: _fallback(_noHeavyPeriods)),
      );
      expect(tester.takeException(), isNull);
      final words = find.byKey(const Key('waits.summary.busiest.value'));
      expect(tester.widget<Text>(words).data, 'No Heavy or Severe periods');
      expect(tester.widget<Text>(words).softWrap, isTrue);
      expect(tester.widget<Text>(words).maxLines, isNull);
      expect(
        find.ancestor(of: words, matching: find.byType(FittedBox)),
        findsNothing,
      );
      // The words are as wide as their card allows, not wider.
      final card = tester.getRect(
        find.byKey(const Key('waits.summary.busiest')),
      );
      final drawn = tester.getRect(words);
      expect(drawn.left, greaterThanOrEqualTo(card.left));
      expect(drawn.right, lessThanOrEqualTo(card.right));
      // A percentage keeps its one line.
      final figure = find.byKey(const Key('waits.summary.today.value'));
      expect(tester.widget<Text>(figure).maxLines, 1);
      expect(
        find.ancestor(of: figure, matching: find.byType(FittedBox)),
        findsOneWidget,
      );
    });

    testWidgets('FC-10 the row: three cards side by side at 360 dp, two rows '
        'at 320 dp, no overflow', (tester) async {
      await _show(tester, AnalyticsSummaryRow(analytics: _observed()));
      double top(String key) => tester.getTopLeft(find.byKey(Key(key))).dy;
      expect(top('waits.summary.week'), top('waits.summary.today'));
      expect(top('waits.summary.busiest'), top('waits.summary.today'));
      expect(tester.takeException(), isNull);

      await _show(
        tester,
        AnalyticsSummaryRow(analytics: _observed()),
        size: _smallPhone,
      );
      expect(top('waits.summary.week'), top('waits.summary.today'));
      expect(
        top('waits.summary.busiest'),
        greaterThan(top('waits.summary.today')),
      );
      expect(tester.takeException(), isNull);
    });
  });

  // -------------------------------------------------------------------
  // Weekly chart (2.3.2)
  // -------------------------------------------------------------------
  group('WeeklyWaitingTimeChart', () {
    testWidgets('FC-11 O7 observed: the minutes title, two lines with the '
        'API means of seven days, the tooltip with its count', (tester) async {
      final body = sampleBody(kJourneyWaitsObserved);
      await _show(tester, WeeklyWaitingTimeChart(analytics: _observed()));

      expect(
        _textOf(tester, 'waits.weekly.title'),
        'Average Waiting Time - Past 7 Days',
      );
      expect(find.byType(BarChart), findsNothing);
      final data = _line(tester);
      // Rule: the chart draws the API's numbers as they are.
      expect(_lineValues(data), [
        for (var leg = 0; leg < 2; leg++)
          [
            for (var day = 0; day < 7; day++)
              (_figure(body, 'daily', day, leg)['mean_wait_minutes'] as num)
                  .toDouble(),
          ],
      ]);
      expect(
        [for (final spot in data.lineBarsData.first.spots) spot.x],
        [0, 1, 2, 3, 4, 5, 6],
      );
      expect(data.minY, 0);
      // L6: the axis ends at a tick at or above the largest mean, so the
      // top grid line is labelled and no point stands above it.
      final largest = _lineValues(data)
          .expand((line) => line)
          .whereType<double>()
          .reduce(math.max);
      final step = data.titlesData.leftTitles.sideTitles.interval!;
      expect(data.maxY, greaterThanOrEqualTo(largest));
      expect(data.maxY - largest, lessThan(step));
      expect(data.maxY / step, (data.maxY / step).roundToDouble());
      expect(data.gridData.horizontalInterval, step);
      expect(data.titlesData.leftTitles.sideTitles.maxIncluded, isTrue);
      expect(_texts(tester), contains(data.maxY.toStringAsFixed(0)));
      expect(
        _lineTip(data, 0, 5),
        'Tue 8 Dec: Woodlands 21.0 min (96 generated values)',
      );
      expect(
        _lineTip(data, 1, 0),
        'Thu 3 Dec: BSI 13.0 min (93 generated values)',
      );
      // Every point rests on enough values: all dots are filled.
      for (var day = 0; day < 7; day++) {
        expect(_dot(data, 0, day).strokeWidth, 0);
        expect(_dot(data, 0, day).color, data.lineBarsData.first.color);
      }
      final legend = _texts(tester);
      expect(legend, containsAll(['Woodlands', 'BSI', 'min']));
      expect(legend, isNot(contains('No values')));
      expect(legend, isNot(contains('few values')));
      expect(find.byType(WaitsMissingMarker), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('FC-10 MADE-UP gaps: a day without reports has no point but '
        'a grey marker with "No reports"; a point on few reports is hollow', (
      tester,
    ) async {
      await _show(tester, WeeklyWaitingTimeChart(analytics: _withGaps()));

      final data = _line(tester);
      final values = _lineValues(data);
      // Rule (2.3.2): a day whose leg has no report has NO point.
      expect(values[1][2], isNull);
      expect(values[0][2], 26.0);
      // Never a zero in place of a missing value.
      expect(values.expand((line) => line), isNot(contains(0)));
      // The grey marker on the axis says what is missing.
      expect(find.byType(WaitsMissingMarker), findsOneWidget);
      expect(find.byTooltip('Sat 5 Dec: BSI, No reports'), findsOneWidget);
      final marker = tester.widget<Icon>(
        find.descendant(
          of: find.byType(WaitsMissingMarker),
          matching: find.byType(Icon),
        ),
      );
      expect(marker.color, levelColor(null));

      // Rule (2.3.2): a point with low_sample is hollow and its tooltip
      // adds "few reports (n)".
      final hollow = _dot(data, 0, 4);
      expect(hollow.strokeWidth, 2);
      expect(hollow.strokeColor, data.lineBarsData.first.color);
      expect(hollow.color, isNot(data.lineBarsData.first.color));
      expect(_dot(data, 0, 3).strokeWidth, 0);
      expect(
        _lineTip(data, 0, 4),
        'Mon 7 Dec: Woodlands 21.5 min (12 reports), few reports (12)',
      );
      expect(_texts(tester), containsAll(['few reports', 'No reports']));
      expect(tester.takeException(), isNull);
    });

    testWidgets('FC-10 MADE-UP gaps, demonstration data: the words are '
        '"No values" and "few values"', (tester) async {
      await _show(
        tester,
        WeeklyWaitingTimeChart(analytics: _withGaps(real: false)),
      );
      expect(find.byTooltip('Sat 5 Dec: BSI, No values'), findsOneWidget);
      expect(
        _lineTip(_line(tester), 0, 4),
        'Mon 7 Dec: Woodlands 21.5 min (12 generated values), few values (12)',
      );
      final texts = _texts(tester);
      expect(texts, containsAll(['few values', 'No values']));
      expect(texts.where((t) => t.contains('report')), isEmpty);
    });

    testWidgets('O5 MADE-UP one side without any report: its line has no '
        'point and the legend says so', (tester) async {
      final answer = _observed((body) {
        _asReal(body);
        for (var day = 0; day < 7; day++) {
          _noReports(_figure(body, 'daily', day, 1));
        }
      });
      await _show(tester, WeeklyWaitingTimeChart(analytics: answer));

      final values = _lineValues(_line(tester));
      expect(values[1], everyElement(isNull));
      expect(values[0], everyElement(isNotNull));
      expect(_texts(tester), contains('BSI: No reports'));
      expect(find.byType(WaitsMissingMarker), findsNWidgets(7));
      expect(_texts(tester).where(_zeroFigure.hasMatch), isEmpty);
      expect(tester.takeException(), isNull);
    });

    testWidgets('FC-11 O7 fallback: the congestion title, one bar per day '
        'with the API share, the tooltip with both period counts', (
      tester,
    ) async {
      final body = sampleBody(kJourneyWaitsFallback);
      await _show(tester, WeeklyWaitingTimeChart(analytics: _fallback()));

      // Rule (2.0, title rule): no "Waiting Time" above a level figure.
      expect(
        _textOf(tester, 'waits.weekly.title'),
        'Heavy or Severe Congestion - Past 7 Days',
      );
      expect(_texts(tester).where((t) => t.contains('Waiting Time')), isEmpty);
      expect(find.text(_shareSubtitle), findsOneWidget);
      expect(find.byType(LineChart), findsNothing);

      final data = _bars(tester);
      final daily = _items(_map(body['level_fallback'])['daily']);
      // Rule: the API share is drawn as it is; a withheld share has NO bar.
      expect(_rods(data), [
        for (final day in daily)
          [
            if (_map(day)['high_or_severe_share'] != null)
              (_map(day)['high_or_severe_share'] as num).toDouble(),
          ],
      ]);
      expect(_rods(data)[1], isEmpty, reason: '4 Dec has 12 periods only');
      expect(data.minY, 0);
      expect(data.maxY, 1);
      for (final group in data.barGroups) {
        for (final rod in group.barRods) {
          expect(rod.color, levelColor('HIGH'));
        }
      }
      // Rule (2.3.2): the tooltip gives the share, the measured periods
      // and the periods of the window. The app works out no coverage.
      expect(
        _barTip(data, 0, 0),
        'Thu 3 Dec: 30% of 280 measured 5-minute periods (of 288)',
      );
      expect(
        _barTip(data, 6, 0),
        'Wed 9 Dec: 25% of 160 measured 5-minute periods (of 169)',
      );
      // The day with too few periods: a grey marker and the words.
      expect(find.byType(WaitsMissingMarker), findsOneWidget);
      expect(
        find.byTooltip('Fri 4 Dec: Not enough data (12 periods)'),
        findsOneWidget,
      );
      final texts = _texts(tester);
      expect(texts, contains('Not enough data'));
      // The axis ticks carry no percent sign: a number with a percent sign
      // is always a figure with its periods.
      expect(texts.where((t) => RegExp(r'\d%').hasMatch(t)), isEmpty);
      expect(texts, containsAll(['0', '25', '50', '75', '100', '%']));
      expect(texts.where((t) => t.contains(' min')), isEmpty);
      expect(tester.takeException(), isNull);
    });

    testWidgets('FC-10 the marker says its words when it is touched', (
      tester,
    ) async {
      await _show(tester, WeeklyWaitingTimeChart(analytics: _fallback()));
      expect(
        find.text('Fri 4 Dec: Not enough data (12 periods)'),
        findsNothing,
      );

      await tester.tap(find.byType(WaitsMissingMarker));
      await tester.pump(const Duration(milliseconds: 300));

      expect(
        find.text('Fri 4 Dec: Not enough data (12 periods)'),
        findsOneWidget,
      );
      // Let the tooltip go, so no timer is left.
      await tester.pump(const Duration(seconds: 5));
      await tester.pump(const Duration(seconds: 1));
    });

    testWidgets('L6 MADE-UP means between 6 and 9 minutes: the axis runs to '
        '10 and its top grid line is labelled', (tester) async {
      // MADE-UP: the case seen on the emulator. The axis used to end at
      // the largest value, so only 0 and 5 were labelled and the lines ran
      // above the last labelled grid line.
      const means = [6.0, 7.5, 8.0, 9.0, 6.5, 7.0, 8.5];
      await _show(
        tester,
        WeeklyWaitingTimeChart(
          analytics: _observed((body) {
            for (var day = 0; day < 7; day++) {
              for (var leg = 0; leg < 2; leg++) {
                _figure(body, 'daily', day, leg)['mean_wait_minutes'] =
                    means[(day + leg) % 7];
              }
            }
          }),
        ),
      );
      final data = _line(tester);
      expect(data.maxY, 10);
      expect(data.titlesData.leftTitles.sideTitles.interval, 2);
      expect(data.gridData.horizontalInterval, 2);
      // The drawn values are still the API's.
      expect(_lineValues(data)[0], means);
      expect(_texts(tester), containsAll(['0', '2', '4', '6', '8', '10']));
      expect(tester.takeException(), isNull);
    });

    test('L6 the scale of a minutes axis: the first tick at or above the '
        'largest value, at most five steps', () {
      expect(waitsMinutesScale(9), (step: 2.0, max: 10.0));
      expect(waitsMinutesScale(6), (step: 2.0, max: 6.0));
      expect(waitsMinutesScale(3.2), (step: 1.0, max: 4.0));
      expect(waitsMinutesScale(28), (step: 10.0, max: 30.0));
      expect(waitsMinutesScale(37), (step: 10.0, max: 40.0));
      expect(waitsMinutesScale(61), (step: 20.0, max: 80.0));
      expect(waitsMinutesScale(120.5), (step: 50.0, max: 150.0));
      // A value on a tick stays on the top line.
      expect(waitsMinutesScale(10), (step: 2.0, max: 10.0));
      // Nothing to draw, or a mean of 0.0: the axis still has a range.
      expect(waitsMinutesScale(null), (step: 1.0, max: 1.0));
      expect(waitsMinutesScale(0), (step: 1.0, max: 1.0));
      for (final largest in [
        0.4,
        1.0,
        4.9,
        5.0,
        9.9,
        19.0,
        44.4,
        99.0,
        730.0,
      ]) {
        final scale = waitsMinutesScale(largest);
        expect(scale.max, greaterThanOrEqualTo(largest), reason: '$largest');
        expect(scale.max - largest, lessThan(scale.step), reason: '$largest');
        expect(
          scale.max / scale.step,
          lessThanOrEqualTo(5),
          reason: '$largest',
        );
      }
    });

    testWidgets('R6 MADE-UP share of 0: the day keeps the API value, has a '
        'zero mark of its own on the axis and says its words when touched; '
        'the day without enough data keeps the grey marker', (tester) async {
      await _show(
        tester,
        WeeklyWaitingTimeChart(
          analytics: _fallback((body) {
            // MADE-UP: Sat 5 Dec was measured (250 periods) and no period
            // was at Heavy or Severe. Fri 4 Dec stays withheld (12).
            _map(_items(_map(body['level_fallback'])['daily'])[2])
              ..['high_or_severe_share'] = 0.0
              ..['level_buckets'] = 250
              ..['window_buckets'] = 288;
          }),
        ),
      );
      const zeroWords =
          'Sat 5 Dec: 0% of 250 measured 5-minute periods (of 288)';
      const missingWords = 'Fri 4 Dec: Not enough data (12 periods)';

      // The API value is not changed: the rod is 0.0, the missing day has
      // no rod.
      final data = _bars(tester);
      expect(_rods(data)[2], [0.0]);
      expect(_rods(data)[1], isEmpty);
      expect(_barTip(data, 2, 0), zeroWords);

      // One zero mark and one grey marker, and they differ.
      expect(find.byType(WaitsZeroMarker), findsOneWidget);
      expect(find.byType(WaitsMissingMarker), findsOneWidget);
      expect(find.byTooltip(zeroWords), findsOneWidget);
      expect(find.byTooltip(missingWords), findsOneWidget);
      expect(
        find.descendant(
          of: find.byType(WaitsZeroMarker),
          matching: find.byIcon(Icons.block),
        ),
        findsNothing,
      );
      expect(
        find.descendant(
          of: find.byType(WaitsZeroMarker),
          matching: find.text('0'),
        ),
        findsOneWidget,
      );
      // The mark is visible: it has a size, and it stands under the bars
      // of its own day (between the labels of 4 Dec and 6 Dec).
      final mark = tester.getRect(find.byType(WaitsZeroMarker));
      expect(mark.width, greaterThan(0));
      expect(mark.height, greaterThan(0));
      final missing = tester.getRect(find.byType(WaitsMissingMarker));
      expect(mark.center.dx, greaterThan(missing.center.dx));
      expect(mark.center.dy, moreOrLessEquals(missing.center.dy, epsilon: 1));

      // A real touch: the words with the number of measured periods.
      expect(find.text(zeroWords), findsNothing);
      await tester.tap(find.byType(WaitsZeroMarker));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text(zeroWords), findsOneWidget);
      await tester.pump(const Duration(seconds: 5));
      await tester.pump(const Duration(seconds: 1));

      // The legend names both marks in words; a percentage never stands
      // without its measured periods.
      final texts = _texts(tester);
      expect(
        texts,
        containsAll(['No period at Heavy or Severe', 'Not enough data']),
      );
      expect(texts.where((t) => RegExp(r'\d%').hasMatch(t)), isEmpty);
      expect(tester.takeException(), isNull);
    });

    testWidgets('R6 MADE-UP a quiet week (every share 0): seven zero marks, '
        'no grey marker, never an empty plot without words', (tester) async {
      await _show(
        tester,
        WeeklyWaitingTimeChart(
          analytics: _fallback((body) {
            for (final day in _items(_map(body['level_fallback'])['daily'])) {
              _map(day)
                ..['high_or_severe_share'] = 0.0
                ..['level_buckets'] = 250;
            }
          }),
        ),
      );
      expect(find.byType(WaitsZeroMarker), findsNWidgets(7));
      expect(find.byType(WaitsMissingMarker), findsNothing);
      expect(_texts(tester), contains('No period at Heavy or Severe'));
      expect(_texts(tester), isNot(contains('Not enough data')));
      expect(tester.takeException(), isNull);
    });

    testWidgets('O5 MADE-UP no level rule: "No levels yet", no chart, no '
        'zero', (tester) async {
      await _show(
        tester,
        WeeklyWaitingTimeChart(analytics: _fallback(_noLevelRule)),
      );
      expect(_textOf(tester, 'waits.weekly.none'), 'No levels yet');
      expect(find.byType(BarChart), findsNothing);
      expect(find.byType(LineChart), findsNothing);
      expect(_texts(tester).where(_zeroFigure.hasMatch), isEmpty);
      expect(tester.takeException(), isNull);
    });

    test('the day labels: the month on the first day and when it changes', () {
      const keys = ['2026-11-29', '2026-11-30', '2026-12-01', '2026-12-02'];
      expect(WeeklyWaitingTimeChart.dayLabel(keys, 0), 'Sun\n29 Nov');
      expect(WeeklyWaitingTimeChart.dayLabel(keys, 1), 'Mon\n30');
      expect(WeeklyWaitingTimeChart.dayLabel(keys, 2), 'Tue\n1 Dec');
      expect(WeeklyWaitingTimeChart.dayLabel(keys, 3), 'Wed\n2');
      // A text that is not a date is shown as it is.
      expect(WeeklyWaitingTimeChart.dayLabel(const ['soon'], 0), 'soon');
    });
  });

  // -------------------------------------------------------------------
  // Day-part chart (2.3.5)
  // -------------------------------------------------------------------
  group('PeakHourBarChart', () {
    testWidgets('O7 observed: five bands with two bars each, the API means, '
        'the band the API names is marked', (tester) async {
      final body = sampleBody(kJourneyWaitsObserved);
      await _show(tester, PeakHourBarChart(analytics: _observed()));

      expect(_textOf(tester, 'waits.dayparts.title'), 'Peak Hours');
      final data = _bars(tester);
      expect(_rods(data), [
        for (var band = 0; band < 5; band++)
          [
            for (var leg = 0; leg < 2; leg++)
              (_figure(body, 'day_parts', band, leg)['mean_wait_minutes']
                      as num)
                  .toDouble(),
          ],
      ]);
      expect(
        _barTip(data, 3, 0),
        '4PM-9PM: Woodlands 28.0 min (295 generated values)',
      );
      expect(
        _barTip(data, 3, 1),
        '4PM-9PM: BSI 16.0 min (288 generated values)',
      );
      final texts = _texts(tester);
      // R28: the owner's 12-hour labels, on two lines under the bars.
      expect(
        texts,
        containsAll([
          '12AM-\n5AM',
          '5AM-\n10AM',
          '10AM-\n4PM',
          '4PM-\n9PM',
          '9PM-\n12AM',
        ]),
      );
      // L6: the axis ends at a tick at or above the tallest bar.
      final tallest = _rods(data).expand((band) => band).reduce(math.max);
      final step = data.titlesData.leftTitles.sideTitles.interval!;
      expect(data.maxY, greaterThanOrEqualTo(tallest));
      expect(data.maxY - tallest, lessThan(step));
      expect(data.gridData.horizontalInterval, step);
      expect(texts, contains(data.maxY.toStringAsFixed(0)));
      // Rule (2.3.5): the band named by busiest_period.band_code is
      // highlighted. The app does not pick the tallest bar.
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.dayparts.highlight')),
          matching: find.text('4PM-\n9PM'),
        ),
        findsOneWidget,
      );
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Busiest period: 4PM-9PM',
      );
      expect(
        _textOf(tester, 'waits.dayparts.caption'),
        'Singapore time, past 28 days',
      );
      expect(find.byType(WaitsMissingMarker), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('FC-10 MADE-UP gaps: a leg without reports has no bar and '
        '"No reports"; a bar on few reports is hollow; each tooltip names '
        'its own checkpoint', (tester) async {
      await _show(tester, PeakHourBarChart(analytics: _withGaps()));

      final data = _bars(tester);
      final rods = _rods(data);
      // Rule (2.3.5): a leg with count 0 in a band has NO bar.
      expect(rods[0], [9.5], reason: '12AM-5AM: Woodlands only');
      expect(rods[1], [16.5], reason: '5AM-10AM: BSI only');
      expect(rods.expand((band) => band), isNot(contains(0)));
      // The one bar left in a band keeps its own name and colour.
      expect(_barTip(data, 0, 0), '12AM-5AM: Woodlands 9.5 min (290 reports)');
      expect(_barTip(data, 1, 0), '5AM-10AM: BSI 16.5 min (285 reports)');
      expect(data.barGroups[0].barRods.single.color, waitsLegColor(0));
      expect(data.barGroups[1].barRods.single.color, waitsLegColor(1));
      expect(find.byType(WaitsMissingMarker), findsNWidgets(2));
      expect(find.byTooltip('12AM-5AM: BSI, No reports'), findsOneWidget);
      expect(find.byTooltip('5AM-10AM: Woodlands, No reports'), findsOneWidget);

      // Rule (2.3.5): a bar with low_sample is hollow.
      final hollow = data.barGroups[4].barRods[0];
      expect(hollow.color, Colors.transparent);
      expect(hollow.borderSide.width, 2);
      expect(hollow.borderSide.color, waitsLegColor(0));
      final solid = data.barGroups[4].barRods[1];
      expect(solid.color, waitsLegColor(1));
      expect(
        _barTip(data, 4, 0),
        '9PM-12AM: Woodlands 15.0 min (9 reports), few reports (9)',
      );
      expect(_texts(tester), containsAll(['few reports', 'No reports']));
      expect(tester.takeException(), isNull);
    });

    testWidgets('FC-10 no busiest band: the caption says why, and no band is '
        'marked', (tester) async {
      void noBand(Map<String, dynamic> body) {
        body['busiest_period'] = {
          'band_code': null,
          'combined_mean_wait_minutes': null,
          'unavailable_reason': 'not_enough_observations',
        };
      }

      await _show(
        tester,
        PeakHourBarChart(
          analytics: _observed((body) {
            _asReal(body);
            noBand(body);
          }),
        ),
      );
      // Rule (2.3.5): this explains why the tallest bar and the "Busiest"
      // card can differ.
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Not enough reports to name a busiest period',
      );
      expect(find.byKey(const Key('waits.dayparts.highlight')), findsNothing);

      await _show(tester, PeakHourBarChart(analytics: _observed(noBand)));
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Not enough values to name a busiest period',
      );
    });

    testWidgets('FC-11 O7 fallback: one bar per band with the API share, the '
        'tooltip with its periods, the band of the level block is marked', (
      tester,
    ) async {
      final body = sampleBody(kJourneyWaitsFallback);
      await _show(tester, PeakHourBarChart(analytics: _fallback()));

      final data = _bars(tester);
      expect(_rods(data), [
        for (final band in _items(_map(body['level_fallback'])['day_parts']))
          [(_map(band)['high_or_severe_share'] as num).toDouble()],
      ]);
      expect(data.maxY, 1);
      expect(
        _barTip(data, 3, 0),
        '4PM-9PM: 62% of 1,200 measured 5-minute periods (of 1,620)',
      );
      expect(find.text(_shareSubtitle), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.dayparts.highlight')),
          matching: find.text('4PM-\n9PM'),
        ),
        findsOneWidget,
      );
      expect(_textOf(tester, 'waits.dayparts.title'), 'Peak Hours');
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Busiest period: 4PM-9PM',
      );
      final texts = _texts(tester);
      expect(texts.where((t) => t.contains('Waiting Time')), isEmpty);
      expect(texts.where((t) => t.contains(' min')), isEmpty);
      expect(texts.where((t) => RegExp(r'\d%').hasMatch(t)), isEmpty);
      expect(tester.takeException(), isNull);
    });

    testWidgets('O5 MADE-UP fallback: a withheld share has no bar and "Not '
        'enough data"; without a busiest band the caption says so', (
      tester,
    ) async {
      await _show(
        tester,
        PeakHourBarChart(
          analytics: _fallback((body) {
            final levels = _map(body['level_fallback']);
            _map(_items(levels['day_parts'])[2])
              ..['high_or_severe_share'] = null
              ..['level_buckets'] = 12;
            levels['busiest_period'] = {
              'band_code': null,
              'high_or_severe_share': null,
              'unavailable_reason': 'not_enough_data',
            };
          }),
        ),
      );
      final data = _bars(tester);
      expect(_rods(data)[2], isEmpty);
      expect(
        find.byTooltip('10AM-4PM: Not enough data (12 periods)'),
        findsOneWidget,
      );
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Busiest period: Not enough data',
      );
      expect(find.byKey(const Key('waits.dayparts.highlight')), findsNothing);

      await _show(tester, PeakHourBarChart(analytics: _fallback(_noLevelRule)));
      expect(_textOf(tester, 'waits.dayparts.none'), 'No levels yet');
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Busiest period: No levels yet',
      );
      expect(find.byType(BarChart), findsNothing);
      expect(_texts(tester).where(_zeroFigure.hasMatch), isEmpty);
    });
  });

  group('PeakHourBarChart after the review', () {
    test('R28 the label under the bars is the band label with one line '
        'break', () {
      expect(PeakHourBarChart.axisLabel('00_05'), '12AM-\n5AM');
      expect(PeakHourBarChart.axisLabel('21_24'), '9PM-\n12AM');
      // A code the app does not know is shown as it is.
      expect(PeakHourBarChart.axisLabel('MADEUP'), 'MADEUP');
    });

    for (final size in [_phone, _smallPhone]) {
      for (final basis in ['observed', 'fallback']) {
        testWidgets('R28 $basis at ${size.width.round()} dp: five labels on '
            'two lines, none cut, none running into the next', (tester) async {
          await _show(
            tester,
            PeakHourBarChart(
              analytics: basis == 'observed' ? _observed() : _fallback(),
            ),
            size: size,
          );
          expect(tester.takeException(), isNull);
          final labels = find.byType(WaitsAxisLabel);
          expect(labels, findsNWidgets(5));
          final rects = [
            for (var i = 0; i < 5; i++) tester.getRect(labels.at(i)),
          ]..sort((a, b) => a.left.compareTo(b.left));
          final card = tester.getRect(find.byType(PeakHourBarChart));
          for (var i = 0; i < 5; i++) {
            // Inside the card, and not over the next label.
            expect(rects[i].left, greaterThanOrEqualTo(card.left));
            expect(rects[i].right, lessThanOrEqualTo(card.right));
            if (i > 0) {
              expect(
                rects[i].left,
                greaterThanOrEqualTo(rects[i - 1].right),
                reason: 'label $i runs into label ${i - 1}',
              );
            }
          }
          // Each label keeps its whole text: two lines, no ellipsis, and
          // the text lies inside the room of its label.
          for (final element
              in find
                  .descendant(of: labels, matching: find.byType(Text))
                  .evaluate()) {
            final text = element.widget as Text;
            if (text.data == '0') {
              continue;
            }
            expect(text.data, contains('-\n'));
            expect(text.overflow, isNot(TextOverflow.ellipsis));
            expect(text.maxLines, isNull);
            final paragraph = element.renderObject! as RenderParagraph;
            expect(paragraph.didExceedMaxLines, isFalse);
            final box = MatrixUtils.transformRect(
              paragraph.getTransformTo(null),
              Offset.zero & paragraph.size,
            );
            final room = rects.firstWhere((rect) => rect.contains(box.center));
            expect(box.left, greaterThanOrEqualTo(room.left - 0.01));
            expect(box.right, lessThanOrEqualTo(room.right + 0.01));
          }
          // The labels stand inside the height kept for them: nothing is
          // drawn over the caption under the chart.
          final chart = tester.getRect(
            find.byKey(const Key('waits.dayparts.chart')),
          );
          for (final rect in rects) {
            expect(rect.bottom, lessThanOrEqualTo(chart.bottom + 0.01));
          }
        });
      }
    }

    testWidgets('R6 MADE-UP share of 0 in a band: the zero mark with its '
        'words, different from the grey marker of a withheld band', (
      tester,
    ) async {
      await _show(
        tester,
        PeakHourBarChart(
          analytics: _fallback((body) {
            final bands = _items(_map(body['level_fallback'])['day_parts']);
            // MADE-UP: 12AM-5AM measured, nothing at Heavy or Severe;
            // 10AM-4PM withheld.
            _map(bands[0])
              ..['high_or_severe_share'] = 0.0
              ..['level_buckets'] = 1400
              ..['window_buckets'] = 1680;
            _map(bands[2])
              ..['high_or_severe_share'] = null
              ..['level_buckets'] = 12;
          }),
        ),
      );
      const zeroWords =
          '12AM-5AM: 0% of 1,400 measured 5-minute periods (of 1,680)';
      final data = _bars(tester);
      expect(_rods(data)[0], [0.0]);
      expect(_rods(data)[2], isEmpty);
      expect(find.byType(WaitsZeroMarker), findsOneWidget);
      expect(find.byType(WaitsMissingMarker), findsOneWidget);
      expect(find.byTooltip(zeroWords), findsOneWidget);
      expect(
        find.byTooltip('10AM-4PM: Not enough data (12 periods)'),
        findsOneWidget,
      );
      // The zero mark stands left of the grey marker (band 1 and band 3).
      expect(
        tester.getRect(find.byType(WaitsZeroMarker)).center.dx,
        lessThan(tester.getRect(find.byType(WaitsMissingMarker)).center.dx),
      );

      expect(find.text(zeroWords), findsNothing);
      await tester.tap(find.byType(WaitsZeroMarker));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text(zeroWords), findsOneWidget);
      await tester.pump(const Duration(seconds: 5));
      await tester.pump(const Duration(seconds: 1));

      final texts = _texts(tester);
      expect(
        texts,
        containsAll(['No period at Heavy or Severe', 'Not enough data']),
      );
      expect(texts.where((t) => RegExp(r'\d%').hasMatch(t)), isEmpty);
      expect(tester.takeException(), isNull);
    });

    testWidgets('R6 MADE-UP average of 0.0 min in a band (minutes chart): '
        'the bar keeps the API value and the zero mark says its words; the '
        'grey marker stays for a checkpoint without reports', (tester) async {
      // MADE-UP, stamped as real data:
      //   12AM-5AM: Woodlands averages 0.0 min over 31 reports;
      //   5AM-10AM: both checkpoints average 0.0 min;
      //   10AM-4PM: no report at Woodlands, BSI averages 0.0 min (4, few).
      final analytics = _observed((body) {
        _asReal(body);
        void zero(Map<String, dynamic> figure, int count) {
          figure
            ..['mean_wait_minutes'] = 0.0
            ..['min_wait_minutes'] = 0.0
            ..['max_wait_minutes'] = 0.0
            ..['observation_count'] = count;
        }

        zero(_figure(body, 'day_parts', 0, 0), 31);
        zero(_figure(body, 'day_parts', 1, 0), 40);
        zero(_figure(body, 'day_parts', 1, 1), 35);
        _noReports(_figure(body, 'day_parts', 2, 0));
        zero(_figure(body, 'day_parts', 2, 1), 4);
        _map(_figure(body, 'day_parts', 2, 1))['low_sample'] = true;
      });
      await _show(tester, PeakHourBarChart(analytics: analytics));

      // The API values are drawn as they are: a bar of height 0 is not
      // drawn up, and a leg without reports has no bar.
      final rods = _rods(_bars(tester));
      expect(rods[0], [0.0, 7.0]);
      expect(rods[1], [0.0, 0.0]);
      expect(rods[2], [0.0]);

      const first = '12AM-5AM: Woodlands 0.0 min (31 reports)';
      const second =
          '5AM-10AM: Woodlands 0.0 min (40 reports)\n'
          '5AM-10AM: BSI 0.0 min (35 reports)';
      const third =
          '10AM-4PM: Woodlands, No reports\n'
          '10AM-4PM: BSI 0.0 min (4 reports), few reports (4)';
      expect(PeakHourBarChart.observedZero(analytics, 0), first);
      expect(PeakHourBarChart.observedZero(analytics, 1), second);
      expect(PeakHourBarChart.observedZero(analytics, 3), isNull);
      expect(PeakHourBarChart.observedMarkerWords(analytics, 2), third);
      expect(PeakHourBarChart.observedMarkerWords(analytics, 0), isNull);

      // Two zero marks (bands 1 and 2); band 3 has ONE place for a marker:
      // the grey one, which also says the 0.0 of the other checkpoint.
      expect(find.byType(WaitsZeroMarker), findsNWidgets(2));
      expect(find.byType(WaitsMissingMarker), findsOneWidget);
      expect(find.byTooltip(first), findsOneWidget);
      expect(find.byTooltip(second), findsOneWidget);
      expect(find.byTooltip(third), findsOneWidget);
      // The line of the mark: the colour of the one checkpoint at 0; a
      // neutral colour when both are at 0. Never the colour of a level.
      final marks = tester
          .widgetList<WaitsZeroMarker>(find.byType(WaitsZeroMarker))
          .toList();
      expect(marks[0].color, waitsLegColor(0));
      expect(marks[1].color, isNot(waitsLegColor(0)));
      expect(marks[1].color, isNot(waitsLegColor(1)));
      expect(marks.map((mark) => mark.color), isNot(contains(null)));

      // A touch on the mark shows the words of the bar that has no height.
      expect(find.text(first), findsNothing);
      await tester.tap(find.byType(WaitsZeroMarker).first);
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text(first), findsOneWidget);
      await tester.pump(const Duration(seconds: 5));
      await tester.pump(const Duration(seconds: 1));

      final texts = _texts(tester);
      expect(texts, containsAll(['Average of 0 min', 'No reports']));
      expect(texts, isNot(contains('No period at Heavy or Severe')));
      expect(tester.takeException(), isNull);
    });

    for (final textScale in const [1.3, 2.0]) {
      testWidgets('R6 MADE-UP font scale $textScale of the phone: the zero '
          'marks of both fallback charts, of the minutes chart and of the '
          'legends do not overflow their slots', (tester) async {
        // MADE-UP: every day and every band at a share of 0; in the
        // minutes chart two bands with an average of 0.0 min.
        void quiet(Map<String, dynamic> body) {
          _noHeavyPeriods(body);
          for (final day in _items(_map(body['level_fallback'])['daily'])) {
            _map(day)
              ..['high_or_severe_share'] = 0.0
              ..['level_buckets'] = 250;
          }
        }

        void zeroMinutes(Map<String, dynamic> body) {
          for (final (band, leg) in [(0, 0), (1, 0), (1, 1)]) {
            _figure(body, 'day_parts', band, leg)
              ..['mean_wait_minutes'] = 0.0
              ..['min_wait_minutes'] = 0.0
              ..['max_wait_minutes'] = 0.0;
          }
        }

        await _show(
          tester,
          Column(
            children: [
              WeeklyWaitingTimeChart(analytics: _fallback(quiet)),
              PeakHourBarChart(analytics: _fallback(quiet)),
              PeakHourBarChart(analytics: _observed(zeroMinutes)),
            ],
          ),
          size: const Size(360, 1600),
          textScale: textScale,
        );
        // Before: "A RenderFlex overflowed by 1.00 pixels on the bottom" on
        // every mark at 1.3, by 9 px at 2.0.
        expect(tester.takeException(), isNull);
        // 7 days, 5 bands, 2 bands of the minutes chart; 3 legend entries.
        expect(find.byType(WaitsZeroMarker), findsNWidgets(14));
        expect(find.byType(WaitsZeroSign), findsNWidgets(17));
        // The number of the mark has a fixed size (like the icon of the
        // grey marker); the words of the legend follow the font scale.
        for (final number in tester.widgetList<Text>(
          find.descendant(
            of: find.byType(WaitsZeroSign),
            matching: find.text('0'),
          ),
        )) {
          expect(number.textScaler, TextScaler.noScaling);
        }
        final legend = tester.renderObject<RenderParagraph>(
          find.text('No period at Heavy or Severe').first,
        );
        expect(legend.textScaler, TextScaler.linear(textScale));
      });
    }

    testWidgets('R6 the minutes chart of the samples has no zero mark and no '
        'legend entry for it', (tester) async {
      await _show(tester, PeakHourBarChart(analytics: _observed()));
      expect(find.byType(WaitsZeroMarker), findsNothing);
      expect(_texts(tester), isNot(contains('Average of 0 min')));
      for (var band = 0; band < 5; band++) {
        expect(PeakHourBarChart.observedZero(_observed(), band), isNull);
      }
    });

    testWidgets('R19 MADE-UP no band with a Heavy or Severe share above 0: '
        'the caption says "No Heavy or Severe periods" and no band is '
        'marked', (tester) async {
      await _show(
        tester,
        PeakHourBarChart(analytics: _fallback(_noHeavyPeriods)),
      );
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Busiest period: No Heavy or Severe periods',
      );
      expect(find.byKey(const Key('waits.dayparts.highlight')), findsNothing);
      // Every band is a measured 0: five zero marks, no grey marker.
      expect(find.byType(WaitsZeroMarker), findsNWidgets(5));
      expect(find.byType(WaitsMissingMarker), findsNothing);
      expect(tester.takeException(), isNull);

      // An older server: the first band named with a share of 0. It is
      // not marked and not named as the busiest period.
      await _show(
        tester,
        PeakHourBarChart(
          analytics: _fallback((body) {
            _noHeavyPeriods(body);
            _map(body['level_fallback'])['busiest_period'] = {
              'band_code': '00_05',
              'high_or_severe_share': 0.0,
              'unavailable_reason': null,
            };
          }),
        ),
      );
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Busiest period: No Heavy or Severe periods',
      );
      expect(find.byKey(const Key('waits.dayparts.highlight')), findsNothing);
    });
  });

  // -------------------------------------------------------------------
  // Checkpoint comparison (2.3.4)
  // -------------------------------------------------------------------
  group('CheckpointComparisonChart', () {
    double barWidth(WidgetTester tester, String code) =>
        tester.getSize(find.byKey(Key('waits.comparison.$code.bar'))).width;

    testWidgets('O7 observed: four bars in the API order, each with its mean '
        'and its count', (tester) async {
      await _show(tester, CheckpointComparisonChart(analytics: _observed()));

      expect(
        _textOf(tester, 'waits.comparison.title'),
        'Checkpoint Comparison',
      );
      expect(
        _textOf(tester, 'waits.comparison.WOODLANDS.value'),
        '22.5 min (636 generated values)',
      );
      expect(
        _textOf(tester, 'waits.comparison.TUAS.value'),
        '15.5 min (628 generated values)',
      );
      expect(
        _textOf(tester, 'waits.comparison.JB_CIQ.value'),
        '14.5 min (610 generated values)',
      );
      expect(
        _textOf(tester, 'waits.comparison.SECOND_LINK.value'),
        '10.0 min (602 generated values)',
      );
      // The API order: WOODLANDS, TUAS, JB_CIQ, SECOND_LINK.
      final tops = [
        for (final code in ['WOODLANDS', 'TUAS', 'JB_CIQ', 'SECOND_LINK'])
          tester.getTopLeft(find.byKey(Key('waits.comparison.$code'))).dy,
      ];
      expect(tops, [...tops]..sort());
      expect(
        _texts(tester),
        containsAll(['Woodlands', 'Tuas', 'BSI', 'KSAB', 'Past 7 days']),
      );
      // The longest bar is the largest mean; a smaller mean is shorter.
      final widths = [
        for (final code in ['WOODLANDS', 'TUAS', 'JB_CIQ', 'SECOND_LINK'])
          barWidth(tester, code),
      ];
      expect(widths[0], greaterThan(widths[1]));
      expect(widths[1], greaterThan(widths[2]));
      expect(widths[2], greaterThan(widths[3]));
      expect(find.byKey(const Key('waits.comparison.noCameras')), findsNothing);
      expect(
        find.byTooltip(
          'Past 7 days: Woodlands 22.5 min (636 generated values)',
        ),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('FC-10 MADE-UP gaps: a checkpoint without reports has no bar '
        'and reads "No reports"; a bar on few reports is hollow', (
      tester,
    ) async {
      await _show(tester, CheckpointComparisonChart(analytics: _withGaps()));

      // Rule (2.3.4): 0 reports: no bar, "No reports".
      expect(
        _textOf(tester, 'waits.comparison.SECOND_LINK.value'),
        'No reports',
      );
      expect(
        find.byKey(const Key('waits.comparison.SECOND_LINK.bar')),
        findsNothing,
      );
      expect(find.byTooltip('Past 7 days: KSAB, No reports'), findsOneWidget);
      // Rule (2.3.4): a bar with low_sample is hollow.
      expect(
        _textOf(tester, 'waits.comparison.JB_CIQ.value'),
        '14.5 min, few reports (7)',
      );
      BoxDecoration decoration(String code) =>
          tester
                  .widget<Container>(
                    find.byKey(Key('waits.comparison.$code.bar')),
                  )
                  .decoration!
              as BoxDecoration;
      expect(decoration('JB_CIQ').color, isNull);
      expect(decoration('JB_CIQ').border, isNotNull);
      expect(decoration('WOODLANDS').color, isNotNull);
      expect(decoration('WOODLANDS').border, isNull);
      expect(_texts(tester), contains('few reports'));
      expect(_texts(tester).where(_zeroFigure.hasMatch), isEmpty);
      expect(tester.takeException(), isNull);
    });

    testWidgets('MADE-UP mean of 0.0 minutes: a real value keeps a thin bar; '
        'only a missing value has none', (tester) async {
      await _show(
        tester,
        CheckpointComparisonChart(
          analytics: _observed((body) {
            _map(_items(body['checkpoint_comparison'])[1])
              ..['mean_wait_minutes'] = 0.0
              ..['min_wait_minutes'] = 0.0
              ..['max_wait_minutes'] = 0.0;
          }),
        ),
      );
      expect(
        _textOf(tester, 'waits.comparison.TUAS.value'),
        '0.0 min (628 generated values)',
      );
      expect(barWidth(tester, 'TUAS'), greaterThan(0));
    });

    testWidgets('FC-11 O7 fallback: two bars, each percentage with its '
        'periods, and the camera caption', (tester) async {
      await _show(tester, CheckpointComparisonChart(analytics: _fallback()));

      expect(
        _textOf(tester, 'waits.comparison.WOODLANDS.value'),
        '31% of 1,500 periods',
      );
      expect(
        _textOf(tester, 'waits.comparison.TUAS.value'),
        '12% of 1,480 periods',
      );
      expect(find.byKey(const Key('waits.comparison.JB_CIQ')), findsNothing);
      expect(
        find.byKey(const Key('waits.comparison.SECOND_LINK')),
        findsNothing,
      );
      expect(
        _textOf(tester, 'waits.comparison.noCameras'),
        'The Malaysian checkpoints have no cameras.',
      );
      expect(
        find.text(
          'Share of measured 5-minute periods at Heavy or Severe, Woodlands '
          'and Tuas cameras',
        ),
        findsOneWidget,
      );
      expect(
        find.byTooltip(
          'Woodlands: 31% of 1,500 measured 5-minute periods (of 1,897)',
        ),
        findsOneWidget,
      );
      // The length of a bar is the API share of the full width.
      final full = tester
          .getSize(find.byKey(const Key('waits.comparison.WOODLANDS')))
          .width;
      expect(barWidth(tester, 'WOODLANDS'), moreOrLessEquals(full * 0.31));
      expect(barWidth(tester, 'TUAS'), moreOrLessEquals(full * 0.12));
      final texts = _texts(tester);
      expect(texts.where((t) => t.contains(' min')), isEmpty);
      // Every percentage stands next to its number of measured periods.
      for (final text in texts.where((t) => RegExp(r'\d%').hasMatch(t))) {
        expect(text, contains('periods'));
      }
      expect(tester.takeException(), isNull);
    });

    testWidgets('O5 MADE-UP fallback: a withheld share has no bar and "Not '
        'enough data (12 periods)"; no level rule: "No levels yet"', (
      tester,
    ) async {
      await _show(
        tester,
        CheckpointComparisonChart(
          analytics: _fallback((body) {
            final levels = _map(body['level_fallback']);
            _map(_items(levels['checkpoint_comparison'])[1])
              ..['high_or_severe_share'] = null
              ..['level_buckets'] = 12;
          }),
        ),
      );
      expect(
        _textOf(tester, 'waits.comparison.TUAS.value'),
        'Not enough data (12 periods)',
      );
      expect(find.byKey(const Key('waits.comparison.TUAS.bar')), findsNothing);
      expect(
        find.byKey(const Key('waits.comparison.WOODLANDS.bar')),
        findsOneWidget,
      );

      await _show(
        tester,
        CheckpointComparisonChart(analytics: _fallback(_noLevelRule)),
      );
      expect(_textOf(tester, 'waits.comparison.none'), 'No levels yet');
      expect(_texts(tester).where(_zeroFigure.hasMatch), isEmpty);
    });
  });

  // -------------------------------------------------------------------
  // Small screens
  // -------------------------------------------------------------------
  group('FC-10 no overflow', () {
    final cases = <String, JourneyAnalytics Function()>{
      'observed': _observed,
      'observed with gaps': _withGaps,
      'fallback': _fallback,
      'fallback without a level rule': () => _fallback(_noLevelRule),
    };
    for (final size in [_phone, _smallPhone]) {
      for (final entry in cases.entries) {
        testWidgets('${entry.key} at ${size.width.round()} x '
            '${size.height.round()}', (tester) async {
          final answer = entry.value();
          await _show(
            tester,
            Column(
              children: [
                AnalyticsSummaryRow(analytics: answer),
                WeeklyWaitingTimeChart(analytics: answer),
                PeakHourBarChart(analytics: answer),
                CheckpointComparisonChart(analytics: answer),
              ],
            ),
            size: size,
          );
          expect(tester.takeException(), isNull);
        });
      }
    }
  });
}
