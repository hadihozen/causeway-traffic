// Planning tests: the analytics screen (contract 6.15, AN9-1 to AN9-7,
// SCR9-1, SCR9-3, SCR9-8, UI9-5, UI9-6, UI9-8; T9P-14 to T9P-22, T9P-24).
//
// EMPTY_TEST_DB__* answers come from the test-mode API on an empty test
// database (the same shapes the real database gives today: counts only, no
// serving forecaster) and SYNTHETIC_DEMO__* answers from the demonstration
// API. Every answer changed with editedSample is MADE-UP. None of them is a
// project result.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/features/analytics/analytics_screen.dart';
import 'package:causeway_traffic/models/analytics_models.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/demo_notice.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';
const String _demoNotice = 'Demonstration data - not real traffic';
const String _confidence =
    'Confidence: not rated. Analytics are counts of camera rows; each figure '
    'says how many rows and 5-minute periods it rests on.';
const String _scoreNote =
    'The congestion score is a proxy from 0 to 100 built from camera counts; '
    'it is never a waiting time.';
const String _waitNote =
    'Analytics show congestion from camera counts only; no waiting time is '
    'shown (not enough measured data yet).';
const String _ltaShort =
    'Traffic images: LTA DataMall / data.gov.sg (Singapore Open Data Licence '
    'version 1.0)';
const List<String> _pairKeys = [
  'analytics.pair.WOODLANDS.SG_TO_MY',
  'analytics.pair.WOODLANDS.MY_TO_SG',
  'analytics.pair.TUAS.SG_TO_MY',
  'analytics.pair.TUAS.MY_TO_SG',
];

/// A figure written in minutes: never shown by analytics (UI9-8).
final RegExp _minutesFigure = RegExp(r'\d(\.\d)? min\b');

AnalyticsAnswer _answer(String name) =>
    AnalyticsAnswer.fromJson(sampleBody(name));

AnalyticsAnswer _edited(
  String name,
  void Function(Map<String, dynamic>) edit,
) => AnalyticsAnswer.fromJson(editedSample(name, edit));

Future<void> _frames(WidgetTester tester, [int count = 4]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

/// Stubs analyticsApi.fetch for one kind (any checkpoint and direction).
void _stub(
  TestApis apis,
  AnalyticsKind kind,
  Future<Fetched<AnalyticsAnswer>> Function() answer,
) {
  when(
    () => apis.analytics.fetch(
      kind,
      checkpoint: any(named: 'checkpoint'),
      direction: any(named: 'direction'),
    ),
  ).thenAnswer((_) => answer());
}

Future<void> _pumpAnalytics(WidgetTester tester, TestApis apis) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: const AnalyticsScreen(),
    location: AppRoutes.settingsAdvancedAnalytics,
    apis: apis,
    clock: FakeClock(kTestNow),
  );
  await _frames(tester, 2);
}

/// Opens a dropdown and taps one of its menu items.
Future<void> _choose(WidgetTester tester, String key, String label) async {
  await tester.tap(find.byKey(Key(key)));
  await _frames(tester, 5);
  await tester.tap(find.text(label).last);
  await _frames(tester, 5);
}

Finder get _list => find.byType(Scrollable).first;

Future<void> _pullToRefresh(WidgetTester tester) async {
  await tester.fling(_list, const Offset(0, 400), 1000);
  await _frames(tester, 12);
}

Future<void> _reveal(WidgetTester tester, Finder finder) async {
  await tester.scrollUntilVisible(finder, 300, scrollable: _list);
  await _frames(tester, 1);
}

/// Walks the whole list in steps smaller than the viewport, so every child
/// is built once, and returns every Text and every pair card key seen (in
/// the order first seen).
Future<({List<String> texts, List<String> pairs})> _scan(
  WidgetTester tester,
) async {
  final texts = <String>[];
  final pairs = <String>[];
  final position = tester.state<ScrollableState>(_list).position;
  position.jumpTo(0);
  await tester.pump();
  for (var step = 0; step < 400; step++) {
    texts.addAll(
      tester.widgetList<Text>(find.byType(Text)).map((t) => t.data ?? ''),
    );
    for (final element
        in find
            .byWidgetPredicate(
              (w) =>
                  w.key is ValueKey<String> &&
                  (w.key! as ValueKey<String>).value.startsWith(
                    'analytics.pair.',
                  ),
            )
            .evaluate()) {
      final key = (element.widget.key! as ValueKey<String>).value;
      if (!pairs.contains(key)) pairs.add(key);
    }
    if (position.pixels >= position.maxScrollExtent) break;
    position.jumpTo(position.pixels + 400);
    await tester.pump();
  }
  return (texts: texts, pairs: pairs);
}

/// The texts under `within`, also those built just below the visible part
/// of the list (ListView builds a little ahead; finders skip that part by
/// default).
List<String> _textsUnder(WidgetTester tester, Finder within) => tester
    .widgetList<Text>(
      find.descendant(
        of: within,
        matching: find.byType(Text, skipOffstage: false),
        skipOffstage: false,
      ),
    )
    .map((text) => text.data ?? '')
    .toList();

/// A text that is built, visible or just below the visible part.
Finder _built(String text) => find.text(text, skipOffstage: false);

Finder _card(String key) => find.byKey(Key(key), skipOffstage: false);

Finder _row(String code, String direction, String key) => find.byKey(
  Key('analytics.figure.$code.$direction.$key'),
  skipOffstage: false,
);

bool _selectorsEnabled(WidgetTester tester) {
  final kind = tester.widget<DropdownButton<AnalyticsKind>>(
    find.byKey(const Key('analytics.kind')),
  );
  final checkpoint = tester.widget<DropdownButton<String?>>(
    find.byKey(const Key('analytics.checkpoint')),
  );
  final direction = tester.widget<DropdownButton<String?>>(
    find.byKey(const Key('analytics.direction')),
  );
  final states = {
    kind.onChanged != null,
    checkpoint.onChanged != null,
    direction.onChanged != null,
  };
  expect(states, hasLength(1), reason: 'the three selectors agree');
  return states.single;
}

BarChartData _chartData(WidgetTester tester, String code, String direction) =>
    tester
        .widget<BarChart>(
          find.descendant(
            of: find.byKey(
              Key('analytics.chart.$code.$direction'),
              skipOffstage: false,
            ),
            matching: find.byType(BarChart, skipOffstage: false),
            skipOffstage: false,
          ),
        )
        .data;

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  testWidgets('UI simplification 2.5: the screen is the page Advanced '
      'analytics at /settings/advanced-analytics; it keeps its selectors', (
    tester,
  ) async {
    expect(AppRoutes.settingsAdvancedAnalytics, '/settings/advanced-analytics');
    await _pumpAnalytics(tester, apis);

    // Rule (2.5): the title only changes. "Analytics" alone is the title of
    // the new waiting-time tab.
    expect(
      find.descendant(
        of: find.byType(AppBar),
        matching: find.text('Advanced analytics'),
      ),
      findsOneWidget,
    );
    expect(find.text('Analytics'), findsNothing);
    for (final key in const [
      'analytics.kind',
      'analytics.checkpoint',
      'analytics.direction',
    ]) {
      expect(find.byKey(Key(key)), findsOneWidget, reason: key);
    }
  });

  group('requests', () {
    testWidgets('T9P-14: on open one daily request with no checkpoint and no '
        'direction; selectors disabled and a pull starts nothing while it '
        'runs; Weekly asks again', (tester) async {
      final daily = Completer<Fetched<AnalyticsAnswer>>();
      _stub(apis, AnalyticsKind.daily, () => daily.future);
      await _pumpAnalytics(tester, apis);

      verify(
        () => apis.analytics.fetch(
          AnalyticsKind.daily,
          checkpoint: null,
          direction: null,
        ),
      ).called(1);
      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expect(_selectorsEnabled(tester), isFalse);
      // Rule (contract AN9-2, F9-10): while a request runs, a pull returns
      // the running request and starts nothing new.
      await _pullToRefresh(tester);
      verifyNever(
        () => apis.analytics.fetch(
          any(),
          checkpoint: any(named: 'checkpoint'),
          direction: any(named: 'direction'),
        ),
      );

      daily.complete(live(_answer('SYNTHETIC_DEMO__analytics_daily')));
      await _frames(tester);
      expect(_selectorsEnabled(tester), isTrue);
      expect(_built('Mean congestion score: 32.4 of 100'), findsOneWidget);

      final weekly = Completer<Fetched<AnalyticsAnswer>>();
      _stub(apis, AnalyticsKind.weekly, () => weekly.future);
      await _choose(tester, 'analytics.kind', 'Weekly');
      verify(
        () => apis.analytics.fetch(
          AnalyticsKind.weekly,
          checkpoint: null,
          direction: null,
        ),
      ).called(1);
      // A selector change is a new request: the daily figures are gone.
      expect(_built('Mean congestion score: 32.4 of 100'), findsNothing);
      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expect(_selectorsEnabled(tester), isFalse);
      await _pullToRefresh(tester);
      verifyNever(
        () => apis.analytics.fetch(
          any(),
          checkpoint: any(named: 'checkpoint'),
          direction: any(named: 'direction'),
        ),
      );
      weekly.complete(live(_answer('SYNTHETIC_DEMO__analytics_weekly')));
      await _frames(tester);
      expect(find.text('Week 2026-W44'), findsWidgets);
    });

    testWidgets('AN9-1: the selector labels and values', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => live(_answer('EMPTY_TEST_DB__analytics_daily')),
      );
      // Rule (contract AN9-1, MD9-8): kind labels, checkpoint and direction
      // choices.
      await _pumpAnalytics(tester, apis);

      final kind = tester.widget<DropdownButton<AnalyticsKind>>(
        find.byKey(const Key('analytics.kind')),
      );
      expect(kind.value, AnalyticsKind.daily);
      expect(
        [for (final i in kind.items!) (i.child as Text).data],
        [
          'Daily',
          'Weekly',
          'Monthly',
          'Peak hours',
          'Checkpoint comparison',
          'Weather impact',
          'Holiday impact',
        ],
      );
      final checkpoint = tester.widget<DropdownButton<String?>>(
        find.byKey(const Key('analytics.checkpoint')),
      );
      expect(
        [for (final i in checkpoint.items!) i.value],
        [null, 'WOODLANDS', 'TUAS', 'JB_CIQ', 'SECOND_LINK'],
      );
      expect(
        [for (final i in checkpoint.items!) (i.child as Text).data],
        [
          'All camera checkpoints',
          'Woodlands (Singapore)',
          'Tuas (Singapore)',
          'Johor Bahru CIQ (BSI)',
          'Sultan Abu Bakar Complex (KSAB)',
        ],
      );
      final direction = tester.widget<DropdownButton<String?>>(
        find.byKey(const Key('analytics.direction')),
      );
      expect(
        [for (final i in direction.items!) (i.child as Text).data],
        ['Both directions', 'Singapore to Malaysia', 'Malaysia to Singapore'],
      );
      expect(
        [for (final i in direction.items!) i.value],
        [null, 'SG_TO_MY', 'MY_TO_SG'],
      );
    });

    testWidgets('AN9-1: checkpoint comparison sends no checkpoint and '
        'disables the checkpoint selector', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async =>
            live(_answer('SYNTHETIC_DEMO__analytics_daily_JB_CIQ_SG_TO_MY')),
      );
      _stub(
        apis,
        AnalyticsKind.checkpointComparison,
        () async =>
            live(_answer('SYNTHETIC_DEMO__analytics_checkpoint_comparison')),
      );
      await _pumpAnalytics(tester, apis);
      await _choose(tester, 'analytics.checkpoint', 'Johor Bahru CIQ (BSI)');
      verify(
        () => apis.analytics.fetch(
          AnalyticsKind.daily,
          checkpoint: 'JB_CIQ',
          direction: null,
        ),
      ).called(1);
      // Rule (contract AN9-1): forced to null and disabled for
      // checkpointComparison.
      await _choose(tester, 'analytics.kind', 'Checkpoint comparison');

      verify(
        () => apis.analytics.fetch(
          AnalyticsKind.checkpointComparison,
          checkpoint: null,
          direction: null,
        ),
      ).called(1);
      final checkpoint = tester.widget<DropdownButton<String?>>(
        find.byKey(const Key('analytics.checkpoint')),
      );
      expect(checkpoint.value, isNull);
      expect(checkpoint.onChanged, isNull);
    });
  });

  group('answers', () {
    testWidgets('T9P-15 EMPTY daily: the no-serving-forecaster note, the '
        'counts-only states, the notes, no banner', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => live(_answer('EMPTY_TEST_DB__analytics_daily')),
      );
      // Rule (contract AN9-3, AN9-4, SC9-5, UI9-5, UI9-6): the real-data
      // state today is shown as normal information.
      await _pumpAnalytics(tester, apis);

      expect(
        tester.widget<Text>(find.byKey(const Key('analytics.levelRule'))).data,
        'No serving forecaster: no congestion level or score is given; the '
        'figures are counts only.',
      );
      expect(
        tester.widget<Text>(find.byKey(const Key('analytics.dates'))).data,
        'Dates: 16 Nov 2026 to 22 Nov 2026 (Singapore dates)',
      );
      expect(find.text('Received: 22 Nov 2026, 00:30 SGT'), findsOneWidget);
      expect(find.text(_scoreNote), findsOneWidget);
      expect(find.text(_waitNote), findsOneWidget);
      expect(find.text('One figure per Singapore calendar date.'), findsOne);
      expect(find.byKey(const Key('banner.demo')), findsNothing);
      expect(find.text(_demoNotice), findsNothing);
      expect(find.byKey(const Key('state.error')), findsNothing);
      expect(_textsUnder(tester, _card(_pairKeyWoodlandsSg)), [
        'Woodlands Checkpoint - Singapore to Malaysia',
        'No confirmed camera region yet, so there is nothing to count.',
        _confidence,
        'No figures for these dates.',
      ]);
      final scan = await _scan(tester);
      expect(scan.pairs, _pairKeys);
      expect(scan.texts.where((t) => t.startsWith('Mean')), isEmpty);
      expect(scan.texts.where((t) => t.startsWith('Levels:')), isEmpty);
      expect(find.byKey(const Key('state.empty')), findsNothing);
    });

    testWidgets('T9P-16 SYNTHETIC daily: banner, chart, figure rows and the '
        'minimum-rule null (no rod)', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => live(_answer('SYNTHETIC_DEMO__analytics_daily')),
      );
      // Rule (contract AN9-5, AN9-6, UI9-6): API values only; a null value
      // has no bar.
      await _pumpAnalytics(tester, apis);

      expect(
        find.descendant(
          of: find.byKey(const Key('banner.demo')),
          matching: find.text(_demoNotice),
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const Key('analytics.chart.WOODLANDS.SG_TO_MY')),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('analytics.chart.WOODLANDS.SG_TO_MY')),
          matching: find.text(
            'Mean congestion score (0 to 100, a proxy, not a waiting time)',
          ),
        ),
        findsOneWidget,
      );
      expect(_textsUnder(tester, _row('WOODLANDS', 'SG_TO_MY', '2026-11-16')), [
        '16 Nov 2026',
        'Mean congestion score: 32.4 of 100',
        'Rows: 288; 5-minute periods: 288 (288 complete); days: 1',
        'Levels: low 48%, moderate 35%, high 13%, severe 3%',
        'Dates: 16 Nov 2026 to 16 Nov 2026',
      ]);
      expect(_textsUnder(tester, _row('WOODLANDS', 'SG_TO_MY', '2026-11-22')), [
        '22 Nov 2026',
        'No score: 5 periods with a level, 30 needed',
        'Rows: 5; 5-minute periods: 5 (5 complete); days: 1',
        'Dates: 22 Nov 2026 to 22 Nov 2026',
      ]);
      final groups = _chartData(tester, 'WOODLANDS', 'SG_TO_MY').barGroups;
      expect(groups, hasLength(7));
      expect(groups[6].barRods, isEmpty);
      expect(groups[0].barRods.single.toY, 32.422401016862786);
    });

    testWidgets('T9P-17 SYNTHETIC and EMPTY peak hours: the API order of the '
        'peak hours and the measure', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => live(_answer('EMPTY_TEST_DB__analytics_daily')),
      );
      _stub(
        apis,
        AnalyticsKind.peakHours,
        () async => live(_answer('SYNTHETIC_DEMO__analytics_peak_hours')),
      );
      await _pumpAnalytics(tester, apis);
      // Rule (contract AN9-4): 'Peak hours: HH:00, ...' in the API's order.
      await _choose(tester, 'analytics.kind', 'Peak hours');

      final card = _card(_pairKeyWoodlandsSg);
      final cardTexts = _textsUnder(tester, card);
      expect(cardTexts.sublist(0, 4), [
        'Woodlands Checkpoint - Singapore to Malaysia',
        'Peak hours ranked by mean congestion score',
        'Peak hours (SGT): 18:00, 19:00, 17:00, 20:00, 16:00, 21:00',
        _confidence,
      ]);
      expect(_textsUnder(tester, _row('WOODLANDS', 'SG_TO_MY', '00')), [
        '00:00 SGT',
        'Mean congestion score: 13.3 of 100',
        'Rows: 329; 5-minute periods: 329 (329 complete); days: 28',
        'Levels: low 97%, moderate 3%, high 0%, severe 0%',
        'Dates: 26 Oct 2026 to 22 Nov 2026',
      ]);

      _stub(
        apis,
        AnalyticsKind.peakHours,
        () async => live(_answer('EMPTY_TEST_DB__analytics_peak_hours')),
      );
      await _choose(tester, 'analytics.kind', 'Daily');
      await _choose(tester, 'analytics.kind', 'Peak hours');
      expect(_textsUnder(tester, _card(_pairKeyWoodlandsSg)), [
        'Woodlands Checkpoint - Singapore to Malaysia',
        'No confirmed camera region yet, so there is nothing to count.',
        'Peak hours ranked by mean vehicle count',
        'Peak hours: no hour has enough data yet.',
        _confidence,
        'No figures for these dates.',
      ]);
    });

    testWidgets('T9P-18 SYNTHETIC JB_CIQ SG_TO_MY: the paired label with '
        'WOODLANDS', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async =>
            live(_answer('SYNTHETIC_DEMO__analytics_daily_JB_CIQ_SG_TO_MY')),
      );
      await _pumpAnalytics(tester, apis);
      await _choose(tester, 'analytics.checkpoint', 'Johor Bahru CIQ (BSI)');
      // Rule (contract AN9-4, hard rule 6): a paired pair is labelled.
      await _choose(tester, 'analytics.direction', 'Singapore to Malaysia');

      verify(
        () => apis.analytics.fetch(
          AnalyticsKind.daily,
          checkpoint: 'JB_CIQ',
          direction: 'SG_TO_MY',
        ),
      ).called(1);
      final card = _card('analytics.pair.JB_CIQ.SG_TO_MY');
      expect(_textsUnder(tester, card).sublist(0, 2), [
        'Bangunan Sultan Iskandar (Johor Bahru CIQ) - Singapore to Malaysia',
        'Paired estimate copied from WOODLANDS (Singapore side); no camera at '
            'this checkpoint',
      ]);
    });

    testWidgets('T9P-19 AN9-7: weather impact credits Open-Meteo, holiday '
        'impact the holiday sources, daily only LTA', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => live(_answer('SYNTHETIC_DEMO__analytics_daily')),
      );
      _stub(
        apis,
        AnalyticsKind.weatherImpact,
        () async => live(_answer('SYNTHETIC_DEMO__analytics_weather_impact')),
      );
      _stub(
        apis,
        AnalyticsKind.holidayImpact,
        () async => live(_answer('SYNTHETIC_DEMO__analytics_holiday_impact')),
      );
      final footer = find.byKey(const Key('footer.attribution'));
      await _pumpAnalytics(tester, apis);
      await _reveal(tester, footer);
      expect(_textsUnder(tester, footer), [_ltaShort]);
      tester.state<ScrollableState>(_list).position.jumpTo(0);
      await _frames(tester, 1);
      // Rule (contract AN9-7, hard rule 6): data attributions per kind.
      await _choose(tester, 'analytics.kind', 'Weather impact');

      expect(_built('Weather area: Singapore'), findsWidgets);
      await _reveal(tester, footer);
      expect(_textsUnder(tester, footer), [
        _ltaShort,
        'Weather data by Open-Meteo.com (CC BY 4.0)',
      ]);
      tester.state<ScrollableState>(_list).position.jumpTo(0);
      await _frames(tester, 1);
      await _choose(tester, 'analytics.kind', 'Holiday impact');
      await _reveal(tester, footer);
      expect(_textsUnder(tester, footer), [
        _ltaShort,
        'Public holidays: Nager.Date and the holidays library (MIT licence)',
      ]);
    });

    testWidgets('T9P-24 MADE-UP daily figure: the score is withheld on '
        'level_buckets and the level_unavailable reason is listed', (
      tester,
    ) async {
      final answer = _edited('SYNTHETIC_DEMO__analytics_daily', (body) {
        final figure = _figure(body, 0, 0);
        figure['complete_buckets'] = 288;
        figure['level_buckets'] = 12;
        figure['mean_congestion_score'] = null;
        figure['level_counts'] = null;
        figure['level_shares'] = null;
        figure['level_unavailable'] = {'regions_changed': 276};
      });
      _stub(apis, AnalyticsKind.daily, () async => live(answer));
      // Rule (contract AN9-6, H2): the score measure explains a null with
      // level_buckets, never with complete_buckets.
      await _pumpAnalytics(tester, apis);

      expect(_textsUnder(tester, _row('WOODLANDS', 'SG_TO_MY', '2026-11-16')), [
        '16 Nov 2026',
        'No score: 12 periods with a level, 30 needed',
        'No level for 276 periods: the camera regions changed',
        'Rows: 288; 5-minute periods: 288 (288 complete); days: 1',
        'Dates: 16 Nov 2026 to 16 Nov 2026',
      ]);
      // The withheld score has no bar; the other days keep theirs.
      final groups = _chartData(tester, 'WOODLANDS', 'SG_TO_MY').barGroups;
      expect(groups[0].barRods, isEmpty);
      expect(groups[1].barRods, hasLength(1));
      final scan = await _scan(tester);
      expect(
        scan.texts.where((t) => t.startsWith('Not enough data: 288')),
        isEmpty,
      );
    });

    testWidgets('AN9-5, AN9-6 MADE-UP pair without any score: the vehicle '
        'measure, its minimum-rule null and its chart', (tester) async {
      final answer = _edited('SYNTHETIC_DEMO__analytics_daily', (body) {
        final figures =
            ((body['pairs'] as List<dynamic>)[0]
                    as Map<String, dynamic>)['figures']
                as List<dynamic>;
        for (final figure in figures) {
          (figure as Map<String, dynamic>)['mean_congestion_score'] = null;
        }
      });
      _stub(apis, AnalyticsKind.daily, () async => live(answer));
      // Rule (contract AN9-5, AN9-6): no score in the pair -> mean vehicle
      // count; a null mean says how many complete periods there were.
      await _pumpAnalytics(tester, apis);

      expect(
        find.descendant(
          of: find.byKey(const Key('analytics.chart.WOODLANDS.SG_TO_MY')),
          matching: find.text(
            'Mean vehicles in view per 5-minute period (all camera regions '
            'of this pair added up)',
          ),
        ),
        findsOneWidget,
      );
      expect(
        _textsUnder(tester, _row('WOODLANDS', 'SG_TO_MY', '2026-11-16'))[1],
        'Mean vehicles in view per 5-minute period (all camera regions added '
        'up): 10.8',
      );
      expect(
        _textsUnder(tester, _row('WOODLANDS', 'SG_TO_MY', '2026-11-22'))[1],
        'Not enough data: 5 complete 5-minute periods, 30 needed',
      );
      final groups = _chartData(tester, 'WOODLANDS', 'SG_TO_MY').barGroups;
      expect(groups[0].barRods.single.toY, 10.815972222222221);
      expect(groups[6].barRods, isEmpty);
    });

    testWidgets('AN9-3 MADE-UP answer with no pairs: the empty text', (
      tester,
    ) async {
      final answer = _edited('EMPTY_TEST_DB__analytics_daily', (body) {
        body['pairs'] = <dynamic>[];
      });
      _stub(apis, AnalyticsKind.daily, () async => live(answer));
      // Rule (contract AN9-3): pairs empty -> EmptyState.
      await _pumpAnalytics(tester, apis);

      expect(
        find.descendant(
          of: find.byKey(const Key('state.empty')),
          matching: find.text('No checkpoint pairs in this answer.'),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('analytics.levelRule')), findsOneWidget);
    });

    testWidgets('UI9-6 MADE-UP real answer with a notice: the banner shows the '
        'notice', (tester) async {
      final answer = _edited('EMPTY_TEST_DB__analytics_daily', (body) {
        body['notice'] = 'madeup_notice';
      });
      _stub(apis, AnalyticsKind.daily, () async => live(answer));
      // Rule (contract AN9-3, UI9-6): a non-null notice shows the banner.
      await _pumpAnalytics(tester, apis);

      expect(
        find.descendant(
          of: find.byKey(const Key('banner.demo')),
          matching: find.text('madeup_notice'),
        ),
        findsOneWidget,
      );
    });

    testWidgets('T9P-21 UI9-8 SYNTHETIC daily: no text anywhere shows a '
        'figure in minutes', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => live(_answer('SYNTHETIC_DEMO__analytics_daily')),
      );
      await _pumpAnalytics(tester, apis);
      // Rule (contract UI9-8): analytics never show minutes.
      final scan = await _scan(tester);

      expect(scan.pairs, _pairKeys);
      expect(scan.texts, contains('Mean congestion score: 32.4 of 100'));
      expect(scan.texts.where(_minutesFigure.hasMatch), isEmpty);
    });
  });

  group('the seven views', () {
    final views =
        <
          AnalyticsKind,
          ({String sample, String key, List<String> row, String dates})
        >{
          AnalyticsKind.daily: (
            sample: 'SYNTHETIC_DEMO__analytics_daily',
            key: '2026-11-16',
            dates: 'Dates: 16 Nov 2026 to 22 Nov 2026 (Singapore dates)',
            row: [
              '16 Nov 2026',
              'Mean congestion score: 32.4 of 100',
              'Rows: 288; 5-minute periods: 288 (288 complete); days: 1',
              'Levels: low 48%, moderate 35%, high 13%, severe 3%',
              'Dates: 16 Nov 2026 to 16 Nov 2026',
            ],
          ),
          AnalyticsKind.weekly: (
            sample: 'SYNTHETIC_DEMO__analytics_weekly',
            key: '2026-W44',
            dates: 'Dates: 26 Oct 2026 to 22 Nov 2026 (Singapore dates)',
            row: [
              'Week 2026-W44',
              'Mean congestion score: 33.7 of 100',
              'Rows: 2016; 5-minute periods: 2016 (2016 complete); days: 7',
              'Levels: low 50%, moderate 31%, high 15%, severe 5%',
              'Dates: 26 Oct 2026 to 1 Nov 2026',
            ],
          ),
          AnalyticsKind.monthly: (
            sample: 'SYNTHETIC_DEMO__analytics_monthly',
            key: '2026-08',
            dates: 'Dates: 22 Aug 2026 to 22 Nov 2026 (Singapore dates)',
            row: [
              'Aug 2026',
              'No score: 0 periods with a level, 30 needed',
              'Rows: 0; 5-minute periods: 0 (0 complete); days: 0',
              'Dates: 22 Aug 2026 to 31 Aug 2026',
            ],
          ),
          AnalyticsKind.peakHours: (
            sample: 'SYNTHETIC_DEMO__analytics_peak_hours',
            key: '00',
            dates: 'Dates: 26 Oct 2026 to 22 Nov 2026 (Singapore dates)',
            row: [
              '00:00 SGT',
              'Mean congestion score: 13.3 of 100',
              'Rows: 329; 5-minute periods: 329 (329 complete); days: 28',
              'Levels: low 97%, moderate 3%, high 0%, severe 0%',
              'Dates: 26 Oct 2026 to 22 Nov 2026',
            ],
          ),
          AnalyticsKind.checkpointComparison: (
            sample: 'SYNTHETIC_DEMO__analytics_checkpoint_comparison',
            key: 'all',
            dates: 'Dates: 26 Oct 2026 to 22 Nov 2026 (Singapore dates)',
            row: [
              'All dates',
              'Mean congestion score: 33.6 of 100',
              'Rows: 7781; 5-minute periods: 7781 (7781 complete); days: 28',
              'Levels: low 50%, moderate 30%, high 14%, severe 5%',
              'Dates: 26 Oct 2026 to 22 Nov 2026',
            ],
          ),
          AnalyticsKind.weatherImpact: (
            sample: 'SYNTHETIC_DEMO__analytics_weather_impact',
            key: 'rain',
            dates: 'Dates: 26 Oct 2026 to 22 Nov 2026 (Singapore dates)',
            row: [
              'Rain',
              'No score: 0 periods with a level, 30 needed',
              'Rows: 0; 5-minute periods: 0 (0 complete); days: 0',
              'Dates: 26 Oct 2026 to 22 Nov 2026',
            ],
          ),
          AnalyticsKind.holidayImpact: (
            sample: 'SYNTHETIC_DEMO__analytics_holiday_impact',
            key: 'public_holiday',
            dates: 'Dates: 22 Aug 2026 to 22 Nov 2026 (Singapore dates)',
            row: [
              'Public holiday',
              'Mean congestion score: 34.0 of 100',
              'Rows: 576; 5-minute periods: 576 (576 complete); days: 2',
              'Levels: low 49%, moderate 30%, high 14%, severe 7%',
              'Dates: 22 Aug 2026 to 22 Nov 2026',
            ],
          ),
        };

    for (final entry in views.entries) {
      final kind = entry.key;
      final view = entry.value;
      testWidgets('AN9-3 to AN9-6 SYNTHETIC ${kind.label}: the request, the '
          'header, four pairs in API order and the first row', (tester) async {
        _stub(
          apis,
          AnalyticsKind.daily,
          () async => live(_answer('SYNTHETIC_DEMO__analytics_daily')),
        );
        _stub(apis, kind, () async => live(_answer(view.sample)));
        await _pumpAnalytics(tester, apis);
        // Rule (contract AN9-2 to AN9-6): each kind is its own request; the
        // figures are the API's, labelled with the API's kind.
        if (kind != AnalyticsKind.daily) {
          await _choose(tester, 'analytics.kind', kind.label);
        }

        verify(
          () => apis.analytics.fetch(kind, checkpoint: null, direction: null),
        ).called(1);
        expect(
          tester.widget<Text>(find.byKey(const Key('analytics.dates'))).data,
          view.dates,
        );
        expect(
          find.text(sampleBody(view.sample)['grouping_note'] as String),
          findsOneWidget,
        );
        expect(
          _textsUnder(tester, _row('WOODLANDS', 'SG_TO_MY', view.key)),
          view.row,
        );
        final scan = await _scan(tester);
        expect(scan.pairs, _pairKeys);
        expect(scan.texts.where(_minutesFigure.hasMatch), isEmpty);
      });
    }
  });

  group('errors and old answers', () {
    testWidgets('T9P-20: an error with nothing to show is ErrorState; Try '
        'again asks again', (tester) async {
      var calls = 0;
      _stub(apis, AnalyticsKind.daily, () async {
        calls++;
        if (calls == 1) throw kNetworkError;
        return live(_answer('EMPTY_TEST_DB__analytics_daily'));
      });
      await _pumpAnalytics(tester, apis);
      expect(
        find.descendant(
          of: find.byKey(const Key('state.error')),
          matching: find.text(_networkText),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('analytics.dates')), findsNothing);
      // Rule (contract SCR9-2): ErrorState(onRetry: <reload>).
      await tester.tap(find.byKey(const Key('state.retry')));
      await _frames(tester);

      expect(calls, 2);
      expect(find.byKey(const Key('state.error')), findsNothing);
      expect(find.byKey(const Key('analytics.levelRule')), findsOneWidget);
    });

    testWidgets('T9P-20: an old answer shows the old-data banner and the old '
        'receive time', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => old(_answer('SYNTHETIC_DEMO__analytics_daily')),
      );
      // Rule (contract SCR9-3, UI9-7, CA9-3): an old answer is never shown
      // as current.
      await _pumpAnalytics(tester, apis);

      expect(
        find.descendant(
          of: find.byKey(const Key('banner.old')),
          matching: find.text(
            'Old data: analytics. The latest request failed, so this is the '
            'last answer received, at 22 Nov 2026, 00:30 SGT. It is not '
            'current.',
          ),
        ),
        findsOneWidget,
      );
      expect(
        find.text('Received: 22 Nov 2026, 00:30 SGT (old data)'),
        findsOneWidget,
      );
      expect(find.text('Received: 22 Nov 2026, 00:30 SGT'), findsNothing);
      expect(find.byKey(const Key('banner.demo')), findsOneWidget);
    });

    testWidgets('SCR9-8: a failed pull keeps the same request\'s answer '
        'marked old with its own time; a 404 drops it', (tester) async {
      var calls = 0;
      _stub(apis, AnalyticsKind.daily, () async {
        calls++;
        if (calls == 1) {
          return live(
            _answer('SYNTHETIC_DEMO__analytics_daily'),
            at: DateTime.utc(2026, 11, 21, 16, 25),
          );
        }
        if (calls == 2) throw kNetworkError;
        throw const AppError(
          kind: AppErrorKind.api,
          code: 'not_found',
          statusCode: 404,
        );
      });
      await _pumpAnalytics(tester, apis);
      expect(find.text('Received: 22 Nov 2026, 00:25 SGT'), findsOneWidget);
      // Rule (contract SCR9-8 case 1): allowsOldAnswer and the same request
      // -> the previous answer, marked old, with its own receive time.
      await _pullToRefresh(tester);

      expect(calls, 2);
      expect(
        find.text(
          'Old data: analytics. The latest request failed, so this is the '
          'last answer received, at 22 Nov 2026, 00:25 SGT. It is not '
          'current.',
        ),
        findsOneWidget,
      );
      expect(
        find.text('Received: 22 Nov 2026, 00:25 SGT (old data)'),
        findsOneWidget,
      );
      expect(_built('Mean congestion score: 32.4 of 100'), findsOneWidget);

      // Rule (contract SCR9-8 case 2): an error without allowsOldAnswer
      // drops the figures.
      await _pullToRefresh(tester);
      expect(calls, 3);
      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expect(find.text('Not found.'), findsOneWidget);
      expect(_built('Mean congestion score: 32.4 of 100'), findsNothing);
      expect(find.byKey(const Key('banner.old')), findsNothing);
      expect(find.byKey(const Key('banner.demo')), findsNothing);
    });

    testWidgets('T9P-22: a failed new request (Weekly) shows the error and '
        'none of the earlier daily figures', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => live(_answer('SYNTHETIC_DEMO__analytics_daily')),
      );
      _stub(
        apis,
        AnalyticsKind.weekly,
        () => Future<Fetched<AnalyticsAnswer>>.error(kNetworkError),
      );
      await _pumpAnalytics(tester, apis);
      expect(_built('Mean congestion score: 32.4 of 100'), findsOneWidget);
      // Rule (contract SCR9-1, SCR9-8): data of another kind is never kept.
      await _choose(tester, 'analytics.kind', 'Weekly');

      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expect(find.text(_networkText), findsOneWidget);
      expect(_built('Mean congestion score: 32.4 of 100'), findsNothing);
      expect(find.byKey(const Key('analytics.dates')), findsNothing);
      expect(find.byKey(const Key('banner.old')), findsNothing);
      expect(find.byKey(const Key('banner.demo')), findsNothing);
      expect(_selectorsEnabled(tester), isTrue);
      await tester.tap(find.byKey(const Key('state.retry')));
      await _frames(tester);
      verify(
        () => apis.analytics.fetch(
          AnalyticsKind.weekly,
          checkpoint: null,
          direction: null,
        ),
      ).called(2);
    });
  });

  // The demonstration notice is fixed under the title bar (UI9-6 as changed
  // on 25 November 2026; rules PIN-1 and PIN-2 of that contract).
  group('the pinned demonstration notice (PIN-1)', () {
    final footer = find.byKey(const Key('footer.attribution'));

    testWidgets('PIN-A1 SYNTHETIC daily: the notice stays under the title bar '
        'while the list is scrolled to its end and back', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => live(_answer('SYNTHETIC_DEMO__analytics_daily')),
      );
      await _pumpAnalytics(tester, apis);

      // Rule PIN-1: pinned at every scroll position, exactly once.
      final notice = await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: footer,
      );
      // At the end of the list figures of a pair card are in view.
      await scrollListToEnd(tester);
      expect(
        isInListView(tester, findKeyStartingWith('analytics.pair.'), notice),
        isTrue,
      );
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-A2 EMPTY (real) daily: no notice at the top and none at '
        'the end of the list', (tester) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => live(_answer('EMPTY_TEST_DB__analytics_daily')),
      );
      await _pumpAnalytics(tester, apis);

      // Rule (hard rule 4): the notice is never shown for real data.
      expect(find.byKey(const Key('analytics.dates')), findsOneWidget);
      expectNoDemoNotice(tester);
      await scrollListToEnd(tester);
      expect(footer, findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-A3 a selector change: no notice while the new answer '
        'loads; it is back when the new SYNTHETIC answer is shown', (
      tester,
    ) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () async => live(_answer('SYNTHETIC_DEMO__analytics_daily')),
      );
      final weekly = Completer<Fetched<AnalyticsAnswer>>();
      _stub(apis, AnalyticsKind.weekly, () => weekly.future);
      await _pumpAnalytics(tester, apis);
      expectDemoNoticePinned(tester);

      await _choose(tester, 'analytics.kind', 'Weekly');

      // Rule PIN-1: the figures were removed at once, so the notice is too.
      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expect(find.byKey(const Key('analytics.dates')), findsNothing);
      expectNoDemoNotice(tester);

      weekly.complete(live(_answer('SYNTHETIC_DEMO__analytics_weekly')));
      await _frames(tester);
      expect(find.byKey(const Key('analytics.dates')), findsOneWidget);
      expectDemoNoticePinned(tester);
    });

    testWidgets('PIN-A4 a failed pull keeps the SYNTHETIC answer as old: the '
        'notice is pinned and the old-data banner is in the list below it', (
      tester,
    ) async {
      var calls = 0;
      _stub(apis, AnalyticsKind.daily, () async {
        calls++;
        if (calls == 1) return live(_answer('SYNTHETIC_DEMO__analytics_daily'));
        throw kNetworkError;
      });
      await _pumpAnalytics(tester, apis);
      expectDemoNoticePinned(tester);

      await _pullToRefresh(tester);

      expect(calls, 2);
      final notice = expectDemoNoticePinned(tester);
      final oldBanner = find.byKey(const Key('banner.old'));
      expect(oldBanner, findsOneWidget);
      expectInsideListBelowNotice(tester, oldBanner, notice);
      await scrollListToEnd(tester);
      // The amber banner still scrolls away, as before; the notice does not.
      expect(isInListView(tester, oldBanner, notice), isFalse);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-A5 a SYNTHETIC answer that is dropped (the pull answers '
        '404): the error state shows no notice', (tester) async {
      var calls = 0;
      _stub(apis, AnalyticsKind.daily, () async {
        calls++;
        if (calls == 1) return live(_answer('SYNTHETIC_DEMO__analytics_daily'));
        throw const AppError(
          kind: AppErrorKind.api,
          code: 'not_found',
          statusCode: 404,
        );
      });
      await _pumpAnalytics(tester, apis);
      expectDemoNoticePinned(tester);

      await _pullToRefresh(tester);

      expect(calls, 2);
      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-A5 an error with nothing to show: no notice', (
      tester,
    ) async {
      _stub(
        apis,
        AnalyticsKind.daily,
        () => Future<Fetched<AnalyticsAnswer>>.error(kNetworkError),
      );
      await _pumpAnalytics(tester, apis);

      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-A6 a MADE-UP notice text of the API is shown inside the '
        'pinned notice', (tester) async {
      final answer = _edited('EMPTY_TEST_DB__analytics_daily', (body) {
        body['notice'] = 'madeup_notice';
      });
      _stub(apis, AnalyticsKind.daily, () async => live(answer));
      await _pumpAnalytics(tester, apis);

      // Rule PIN-2 (unchanged rule AN9-3): a notice that is not null shows
      // the banner with the API's text.
      final notice = expectDemoNoticePinned(tester, text: 'madeup_notice');
      await scrollListToEnd(tester);
      expect(expectDemoNoticePinned(tester, text: 'madeup_notice'), notice);
    });

    // PIN-A7 was added by the fix step of 25 November 2026 (two reviews:
    // "loading with kept data" had no test on this screen).
    testWidgets('PIN-A7 a pull to refresh is running (no answer yet) and the '
        'SYNTHETIC figures are kept: the notice stays pinned, also at the '
        'end of the list', (tester) async {
      var calls = 0;
      final pending = Completer<Fetched<AnalyticsAnswer>>();
      _stub(apis, AnalyticsKind.daily, () {
        calls++;
        if (calls == 1) {
          return Future.value(live(_answer('SYNTHETIC_DEMO__analytics_daily')));
        }
        return pending.future;
      });
      await _pumpAnalytics(tester, apis);
      final notice = expectDemoNoticePinned(tester);

      await _pullToRefresh(tester);

      // Rule PIN-1 (contract table 1.2): the same request runs again, the
      // figures stay until the answer comes, so the notice stays too.
      expect(calls, 2);
      expect(find.byKey(const Key('analytics.dates')), findsOneWidget);
      expect(find.byKey(const Key('state.loading')), findsNothing);
      expect(expectDemoNoticePinned(tester), notice);
      await scrollListToEnd(tester);
      expect(footer, findsOneWidget);
      expect(expectDemoNoticePinned(tester), notice);

      pending.complete(live(_answer('SYNTHETIC_DEMO__analytics_daily')));
      await _frames(tester, 12);
      expect(calls, 2);
      expect(expectDemoNoticePinned(tester), notice);
    });
  });
}

const String _pairKeyWoodlandsSg = 'analytics.pair.WOODLANDS.SG_TO_MY';

Map<String, dynamic> _figure(Map<String, dynamic> body, int pair, int figure) =>
    (((body['pairs'] as List<dynamic>)[pair] as Map<String, dynamic>)['figures']
            as List<dynamic>)[figure]
        as Map<String, dynamic>;
