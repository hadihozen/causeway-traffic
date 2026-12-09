// Planning tests: the Analytics tab, WaitingAnalyticsScreen
// (docs/ui_simplify_proposal.md, sections 2.0, 2.3 and 5.3; scenario S6 and
// the tests FC-10 and FC-11; the owner's scenarios O1 to O5 and O7, small
// screens, API disconnection, slow network, empty answers and dropdown
// changes). Texts are typed literally.
//
// MADEUP_SHAPE__journey_waits_* were written by hand in the shape of the
// contract: every value in them is MADE-UP, never a measured level, share
// or waiting time. A body changed by editedSample or journeyVariant is
// MADE-UP as well. None of them is a project result.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/features/analytics/waiting_analytics_screen.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/services/key_value_store.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/glass/glass_dropdown.dart';
import 'package:causeway_traffic/widgets/journey/about_figures_sheet.dart';
import 'package:causeway_traffic/widgets/journey/weekly_waiting_time_chart.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/demo_notice.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const Size _phone = Size(360, 740);
const Size _smallPhone = Size(320, 568);

const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';
const String _busyText =
    'The server cannot reach its database right now. Try again in a minute.';
const String _unreadableText = 'The server sent an answer the app cannot read.';
const String _ltaShort =
    'Traffic images: LTA DataMall / data.gov.sg (Singapore Open Data Licence '
    'version 1.0)';
const String _fallbackBasis =
    'Not enough waiting times recorded yet. Showing congestion levels from '
    'the cameras.';
const String _demoBasis = 'Generated demonstration waiting times, past 7 days';

/// HTTP 503: every analytics slot of the server is taken.
const AppError _busy = AppError(
  kind: AppErrorKind.api,
  code: 'database_unavailable',
  statusCode: 503,
);

/// A figure written in minutes.
final RegExp _minutesFigure = RegExp(r'\d(\.\d)? min\b');

/// A number with a percent sign.
final RegExp _percentFigure = RegExp(r'\d%');

/// A missing value shown as a zero figure.
final RegExp _zeroFigure = RegExp(r'(^|[^\d.,])0(\.0)?( min|%)');

// ---------------------------------------------------------------------
// MADE-UP answers
// ---------------------------------------------------------------------

Map<String, dynamic> _map(Object? value) => value as Map<String, dynamic>;

List<dynamic> _items(Object? value) => value as List<dynamic>;

/// A journey analytics sample, optionally retargeted to another journey
/// (MADE-UP, see journeyVariant) and then changed by `edit` (MADE-UP).
JourneyAnalytics _answer(
  String name, {
  String? crossing,
  String? direction,
  String? travelMode,
  void Function(Map<String, dynamic> body)? edit,
}) {
  final body = journeyVariant(
    name,
    crossing: crossing,
    direction: direction,
    travelMode: travelMode,
  );
  edit?.call(body);
  return JourneyAnalytics.fromJson(body);
}

Fetched<JourneyAnalytics> _live(JourneyAnalytics answer) =>
    live(answer, at: kJourneyNow);

/// MADE-UP: the same figures stamped as real data, so the counts read
/// "reports".
void _asReal(Map<String, dynamic> body) {
  body['data_source'] = 'real';
  body['observation_sources'] = ['field_timing', 'user_report'];
  body['notice'] = null;
}

/// MADE-UP: a figure without any report.
void _noReports(Map<String, dynamic> figure) {
  figure['mean_wait_minutes'] = null;
  figure['min_wait_minutes'] = null;
  figure['max_wait_minutes'] = null;
  figure['observation_count'] = 0;
  figure['low_sample'] = true;
}

/// MADE-UP: no rule gives a level (no serving forecaster), no camera
/// period and no waiting time: the answer of an empty database.
void _empty(Map<String, dynamic> body) {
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

// ---------------------------------------------------------------------
// Stubs, pumping and reading
// ---------------------------------------------------------------------

/// Stubs journey.analytics for every selection.
void _stub(TestApis apis, Future<Fetched<JourneyAnalytics>> Function() answer) {
  when(
    () => apis.journey.analytics(
      crossing: any(named: 'crossing'),
      direction: any(named: 'direction'),
      travelMode: any(named: 'travelMode'),
    ),
  ).thenAnswer((_) => answer());
}

/// Stubs journey.analytics for one selection (a later stub wins).
void _stubFor(
  TestApis apis, {
  required String crossing,
  required String direction,
  required String travelMode,
  required Future<Fetched<JourneyAnalytics>> Function() answer,
}) {
  when(
    () => apis.journey.analytics(
      crossing: crossing,
      direction: direction,
      travelMode: travelMode,
    ),
  ).thenAnswer((_) => answer());
}

/// How often journey.analytics was called for one selection.
int _calls(
  TestApis apis, {
  String crossing = 'CAUSEWAY',
  String direction = 'SG_TO_MY',
  String travelMode = 'car',
}) => verify(
  () => apis.journey.analytics(
    crossing: crossing,
    direction: direction,
    travelMode: travelMode,
  ),
).callCount;

/// How often journey.analytics was called at all.
int _allCalls(TestApis apis) => verify(
  () => apis.journey.analytics(
    crossing: any(named: 'crossing'),
    direction: any(named: 'direction'),
    travelMode: any(named: 'travelMode'),
  ),
).callCount;

Future<void> _frames(WidgetTester tester, [int count = 4]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

/// Pumps the screen at `size`. `stored` is the saved journey selection
/// ('vehicle|direction|crossing'); null: nothing is stored (first run).
Future<void> _pump(
  WidgetTester tester,
  TestApis apis, {
  Size size = _phone,
  String? stored,
  MemoryKeyValueStore? keyValues,
  FakeClock? clock,
  Widget screen = const WaitingAnalyticsScreen(),
  List<Override> extra = const [],
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  final store = keyValues ?? MemoryKeyValueStore();
  if (stored != null) {
    store.values[kJourneySelectionKey] = stored;
  }
  await pumpScreen(
    tester,
    screen: screen,
    location: AppRoutes.analytics,
    apis: apis,
    clock: clock ?? FakeClock(kJourneyNow),
    keyValues: store,
    extra: extra,
  );
  await _frames(tester, 3);
}

/// The app comes back to the front after it was in the background.
Future<void> _resumeApp(WidgetTester tester) async {
  for (final state in [
    AppLifecycleState.inactive,
    AppLifecycleState.hidden,
    AppLifecycleState.paused,
    AppLifecycleState.hidden,
    AppLifecycleState.inactive,
    AppLifecycleState.resumed,
  ]) {
    tester.binding.handleAppLifecycleStateChanged(state);
  }
  await _frames(tester, 3);
}

/// MADE-UP: the level fallback with `count` waiting times today, all at
/// Woodlands (mean 20.0 minutes), the latest at 13:40 today. Fewer than 30
/// in the week, so the basis stays the level block.
void _fewWaitsToday(Map<String, dynamic> body, {int count = 8}) {
  body['latest_observed_at'] = '2026-12-09T05:40:00Z';
  for (final key in ['today', 'week']) {
    final group = _map(body[key]);
    _map(_items(group['legs'])[0])
      ..['mean_wait_minutes'] = 20.0
      ..['min_wait_minutes'] = 12.0
      ..['max_wait_minutes'] = 31.0
      ..['observation_count'] = count
      ..['low_sample'] = true;
    group
      ..['combined_mean_wait_minutes'] = null
      ..['combined_unavailable_reason'] = 'one_side_missing'
      ..['min_wait_minutes'] = 12.0
      ..['max_wait_minutes'] = 31.0
      ..['observation_count'] = count
      ..['low_sample'] = true;
  }
}

/// MADE-UP: the same answer as it would be given on the next day (Thu 10
/// Dec 2026): the dates move by one day.
void _nextDay(Map<String, dynamic> body) {
  body['retrieved_at'] = '2026-12-10T01:00:00Z';
  body['daily_end_date'] = '2026-12-10';
  body['pattern_end_date'] = '2026-12-10';
  _map(body['level_fallback'])['latest_bucket_at'] = '2026-12-10T00:55:00Z';
}

Finder get _list => find.byType(Scrollable).first;

/// A widget that is built, visible or just outside the visible part of
/// the list.
Finder _key(String key) => find.byKey(Key(key), skipOffstage: false);

/// Scrolls the list until the widget with `key` is on screen.
Future<void> _reveal(WidgetTester tester, String key) async {
  await tester.scrollUntilVisible(find.byKey(Key(key)), 200, scrollable: _list);
  await _frames(tester, 2);
}

String _textOf(WidgetTester tester, String key) =>
    tester.widget<Text>(_key(key)).data!;

/// The texts under the widget with `key`.
List<String> _textsIn(WidgetTester tester, String key) => tester
    .widgetList<Text>(
      find.descendant(
        of: _key(key),
        matching: find.byType(Text, skipOffstage: false),
        skipOffstage: false,
      ),
    )
    .map((text) => text.data ?? text.textSpan?.toPlainText() ?? '')
    .toList();

/// Walks the whole list in steps smaller than the view, so every block is
/// built once, and returns every text seen and every exception thrown
/// (an overflow is an exception).
Future<({Set<String> texts, List<Object> errors})> _scan(
  WidgetTester tester,
) async {
  final texts = <String>{};
  final errors = <Object>[];
  final position = tester.state<ScrollableState>(_list).position;
  position.jumpTo(0);
  await tester.pump();
  for (var step = 0; step < 200; step++) {
    texts.addAll(
      tester
          .widgetList<Text>(find.byType(Text))
          .map((t) => t.data ?? t.textSpan?.toPlainText() ?? ''),
    );
    final Object? error = tester.takeException() as Object?;
    if (error != null) {
      errors.add(error);
    }
    if (position.pixels >= position.maxScrollExtent) {
      break;
    }
    position.jumpTo(
      (position.pixels + 250).clamp(0, position.maxScrollExtent).toDouble(),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
  }
  position.jumpTo(0);
  await tester.pump();
  return (texts: texts, errors: errors);
}

Future<void> _pullToRefresh(WidgetTester tester) async {
  await tester.fling(_list, const Offset(0, 400), 1000);
  await _frames(tester, 12);
}

/// Opens a dropdown of the "Change" sheet and taps one of its items.
Future<void> _choose(WidgetTester tester, String key, String text) async {
  await tester.tap(find.byKey(Key(key)));
  await _frames(tester, 5);
  await tester.tap(find.text(text).last);
  await _frames(tester, 5);
}

String _dropdownValue(WidgetTester tester, String key) =>
    tester.widget<GlassDropdown<String>>(find.byKey(Key(key))).value;

Future<void> _openChange(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('waits.change')));
  await _frames(tester, 5);
}

Future<void> _apply(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('journey.check')));
  await _frames(tester, 6);
}

ProviderContainer _container(WidgetTester tester) => ProviderScope.containerOf(
  tester.element(find.byType(WaitingAnalyticsScreen)),
);

/// A key-value store whose read does not end until the test ends it.
class _SlowStore implements KeyValueStore {
  final Completer<String?> read = Completer<String?>();

  @override
  Future<String?> getString(String key) => read.future;

  @override
  Future<void> setString(String key, String value) async {}

  @override
  Future<void> remove(String key) async {}
}

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  // -------------------------------------------------------------------
  // The request and the shared selection
  // -------------------------------------------------------------------
  group('the request', () {
    testWidgets('no request before the stored selection is read: skeletons, '
        '"Change" is off; then exactly one request for the stored journey', (
      tester,
    ) async {
      final store = _SlowStore();
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsFallback,
            crossing: 'SECOND_LINK',
            direction: 'MY_TO_SG',
            travelMode: 'motorcycle',
          ),
        ),
      );
      await _pump(
        tester,
        apis,
        extra: [keyValueStoreProvider.overrideWithValue(store)],
      );

      // Rule (5.3): a screen sends no journey request while the selection
      // state is null. It shows its skeletons.
      verifyNever(
        () => apis.journey.analytics(
          crossing: any(named: 'crossing'),
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      );
      expect(find.byKey(const Key('waits.loading')), findsOneWidget);
      expect(find.byKey(const Key('journey.summary')), findsNothing);
      expect(
        tester
            .widget<TextButton>(find.byKey(const Key('waits.change')))
            .onPressed,
        isNull,
      );

      store.read.complete('motorcycle|MY_TO_SG|SECOND_LINK');
      await _frames(tester);

      expect(_allCalls(apis), 1);
      expect(
        _textOf(tester, 'journey.summary'),
        'Motorcycle, Malaysia to Singapore, KSAB and Tuas',
      );
      expect(find.byKey(const Key('waits.basis')), findsOneWidget);
    });

    testWidgets('first run (nothing stored): one request for Car, Singapore '
        'to Malaysia, Causeway; the app bar has the bell and the avatar', (
      tester,
    ) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      await _pump(tester, apis);

      // Rule (lead decision Q7): the fixed default selection.
      expect(_calls(apis), 1);
      expect(
        find.descendant(
          of: find.byType(AppBar),
          matching: find.text('Analytics'),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('nav.alerts')), findsOneWidget);
      expect(find.byKey(const Key('nav.settings')), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.selection')),
          matching: find.text('Car, Singapore to Malaysia, Woodlands and BSI'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.change')),
          matching: find.text('Change'),
        ),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('a pull to refresh asks again and keeps the figures while '
        'the request runs', (tester) async {
      final second = Completer<Fetched<JourneyAnalytics>>();
      var calls = 0;
      _stub(apis, () {
        calls++;
        return calls == 1
            ? Future.value(_live(_answer(kJourneyWaitsFallback)))
            : second.future;
      });
      await _pump(tester, apis);
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);

      await _pullToRefresh(tester);

      expect(calls, 2);
      // The figures stay; no skeleton replaces them.
      expect(find.byKey(const Key('waits.loading')), findsNothing);
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);

      second.complete(_live(_answer(kJourneyWaitsFallback)));
      await _frames(tester, 12);
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
    });
  });

  // -------------------------------------------------------------------
  // O1 to O4: the owner's four journeys
  // -------------------------------------------------------------------
  group('the four journeys', () {
    final journeys =
        <
          ({
            String id,
            String stored,
            String crossing,
            String direction,
            String mode,
            String summary,
            List<String> todayRows,
            List<String> legend,
            String cameras,
          })
        >[
          (
            id: 'O1 Car, Singapore to Malaysia, Woodlands and BSI',
            stored: 'car|SG_TO_MY|CAUSEWAY',
            crossing: 'CAUSEWAY',
            direction: 'SG_TO_MY',
            mode: 'car',
            summary: 'Car, Singapore to Malaysia, Woodlands and BSI',
            todayRows: ['waits.today.sg', 'waits.today.my'],
            legend: ['Woodlands', 'BSI'],
            cameras: 'Woodlands',
          ),
          (
            id: 'O2 Motorcycle, Malaysia to Singapore, Woodlands and BSI',
            stored: 'motorcycle|MY_TO_SG|CAUSEWAY',
            crossing: 'CAUSEWAY',
            direction: 'MY_TO_SG',
            mode: 'motorcycle',
            summary: 'Motorcycle, Malaysia to Singapore, BSI and Woodlands',
            todayRows: ['waits.today.my', 'waits.today.sg'],
            legend: ['BSI', 'Woodlands'],
            cameras: 'Woodlands',
          ),
          (
            id: 'O3 Car, Singapore to Malaysia, Tuas and KSAB',
            stored: 'car|SG_TO_MY|SECOND_LINK',
            crossing: 'SECOND_LINK',
            direction: 'SG_TO_MY',
            mode: 'car',
            summary: 'Car, Singapore to Malaysia, Tuas and KSAB',
            todayRows: ['waits.today.sg', 'waits.today.my'],
            legend: ['Tuas', 'KSAB'],
            cameras: 'Tuas',
          ),
          (
            id: 'O4 Motorcycle, Malaysia to Singapore, Tuas and KSAB',
            stored: 'motorcycle|MY_TO_SG|SECOND_LINK',
            crossing: 'SECOND_LINK',
            direction: 'MY_TO_SG',
            mode: 'motorcycle',
            summary: 'Motorcycle, Malaysia to Singapore, KSAB and Tuas',
            todayRows: ['waits.today.my', 'waits.today.sg'],
            legend: ['KSAB', 'Tuas'],
            cameras: 'Tuas',
          ),
        ];

    for (final journey in journeys) {
      testWidgets('${journey.id}: MADE-UP generated waiting times: the '
          'request, the selection line and the legs in travel order', (
        tester,
      ) async {
        _stubFor(
          apis,
          crossing: journey.crossing,
          direction: journey.direction,
          travelMode: journey.mode,
          answer: () async => _live(
            _answer(
              kJourneyWaitsObserved,
              crossing: journey.crossing,
              direction: journey.direction,
              travelMode: journey.mode,
            ),
          ),
        );
        await _pump(tester, apis, stored: journey.stored);

        // The request carries exactly the stored journey.
        expect(
          _calls(
            apis,
            crossing: journey.crossing,
            direction: journey.direction,
            travelMode: journey.mode,
          ),
          1,
        );
        // ... and no other journey was asked.
        verifyNever(
          () => apis.journey.analytics(
            crossing: any(named: 'crossing'),
            direction: any(named: 'direction'),
            travelMode: any(named: 'travelMode'),
          ),
        );
        expect(_textOf(tester, 'journey.summary'), journey.summary);
        expect(_textOf(tester, 'waits.basis'), _demoBasis);

        // The weekly legend names the two checkpoints of this journey, in
        // the travel order of the API answer.
        await _reveal(tester, 'waits.weekly.legend');
        expect(
          _textsIn(tester, 'waits.weekly.legend').take(2).toList(),
          journey.legend,
        );

        // Today: the checkpoint of the country you leave comes first.
        await _reveal(tester, 'waits.today.count');
        final tops = [
          for (final row in journey.todayRows)
            tester.getTopLeft(find.byKey(Key(row))).dy,
        ];
        expect(tops[0], lessThan(tops[1]));
        expect(_textsIn(tester, 'waits.today.sg').first, 'Singapore side');
        expect(_textsIn(tester, 'waits.today.my').first, 'Malaysian side');

        // The comparison keeps all four checkpoints.
        await _reveal(tester, 'waits.comparison.SECOND_LINK');
        for (final code in ['WOODLANDS', 'TUAS', 'JB_CIQ', 'SECOND_LINK']) {
          expect(_key('waits.comparison.$code'), findsOneWidget);
        }
        expect(tester.takeException(), isNull);
      });

      testWidgets('${journey.id}: MADE-UP camera fallback: the share is that '
          'of the ${journey.cameras} cameras, and no minutes are shown', (
        tester,
      ) async {
        _stubFor(
          apis,
          crossing: journey.crossing,
          direction: journey.direction,
          travelMode: journey.mode,
          answer: () async => _live(
            _answer(
              kJourneyWaitsFallback,
              crossing: journey.crossing,
              direction: journey.direction,
              travelMode: journey.mode,
            ),
          ),
        );
        await _pump(tester, apis, stored: journey.stored);

        expect(_textOf(tester, 'journey.summary'), journey.summary);
        expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
        final scan = await _scan(tester);
        expect(scan.errors, isEmpty);
        expect(
          scan.texts,
          contains(
            'Share of measured 5-minute periods at Heavy or Severe, '
            '${journey.cameras} cameras',
          ),
        );
        // No waiting time for any vehicle here: a car value never appears
        // for a motorcycle, and a level is never turned into minutes.
        expect(scan.texts.where(_minutesFigure.hasMatch), isEmpty);
        expect(scan.texts.where((t) => t.contains('Waiting Time')), isEmpty);
      });
    }
  });

  // -------------------------------------------------------------------
  // Dropdown changes: the "Change" sheet
  // -------------------------------------------------------------------
  group('the "Change" sheet', () {
    testWidgets('FC-10: the checkpoints change together; the selection '
        'changes only on "Apply"; then one request for the new journey and '
        'never the figures of the other one', (tester) async {
      final store = MemoryKeyValueStore();
      final tuas = Completer<Fetched<JourneyAnalytics>>();
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      _stubFor(
        apis,
        crossing: 'SECOND_LINK',
        direction: 'SG_TO_MY',
        travelMode: 'car',
        answer: () => tuas.future,
      );
      await _pump(tester, apis, keyValues: store);
      expect(_calls(apis), 1);

      await _openChange(tester);
      expect(find.byKey(const Key('waits.sheet')), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('journey.check')),
          matching: find.text('Apply'),
        ),
        findsOneWidget,
      );
      expect(_dropdownValue(tester, 'journey.sg'), 'WOODLANDS');
      expect(_dropdownValue(tester, 'journey.my'), 'JB_CIQ');

      // Rule (2.1): the two checkpoint dropdowns are one value.
      await _choose(tester, 'journey.sg', 'Tuas');
      expect(_dropdownValue(tester, 'journey.sg'), 'TUAS');
      expect(_dropdownValue(tester, 'journey.my'), 'SECOND_LINK');
      await _choose(tester, 'journey.my', 'BSI');
      expect(_dropdownValue(tester, 'journey.sg'), 'WOODLANDS');
      await _choose(tester, 'journey.my', 'KSAB');
      expect(_dropdownValue(tester, 'journey.sg'), 'TUAS');

      // Rule (2.1): the panel edits a draft. Nothing is asked or saved
      // before "Apply".
      expect(
        _container(tester).read(journeySelectionProvider)!.value,
        kDefaultJourneySelection,
      );
      expect(store.values, isEmpty);
      verifyNever(
        () => apis.journey.analytics(
          crossing: 'SECOND_LINK',
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      );

      await _apply(tester);

      // The sheet is gone, the selection is saved and the new journey is
      // asked exactly once.
      expect(find.byKey(const Key('waits.sheet')), findsNothing);
      expect(store.values[kJourneySelectionKey], 'car|SG_TO_MY|SECOND_LINK');
      expect(
        _calls(
          apis,
          crossing: 'SECOND_LINK',
          direction: 'SG_TO_MY',
          travelMode: 'car',
        ),
        1,
      );
      expect(
        _textOf(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Tuas and KSAB',
      );
      // Rule (2.0, selection rule): skeletons, never the figures of the
      // other journey.
      expect(find.byKey(const Key('waits.loading')), findsOneWidget);
      expect(find.byKey(const Key('waits.basis')), findsNothing);
      expect(find.byKey(const Key('waits.summary.today')), findsNothing);
      expect(find.byKey(const Key('waits.latest')), findsNothing);

      tuas.complete(
        _live(_answer(kJourneyWaitsFallback, crossing: 'SECOND_LINK')),
      );
      await _frames(tester);

      expect(find.byKey(const Key('waits.loading')), findsNothing);
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
      await _reveal(tester, 'waits.weekly.title');
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.weekly')),
          matching: find.text(
            'Share of measured 5-minute periods at Heavy or Severe, Tuas '
            'cameras',
          ),
        ),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('vehicle and direction: "Apply" asks for the chosen journey '
        '(O2)', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      _stubFor(
        apis,
        crossing: 'CAUSEWAY',
        direction: 'MY_TO_SG',
        travelMode: 'motorcycle',
        answer: () async => _live(
          _answer(
            kJourneyWaitsObserved,
            direction: 'MY_TO_SG',
            travelMode: 'motorcycle',
          ),
        ),
      );
      await _pump(tester, apis);

      await _openChange(tester);
      await _choose(tester, 'journey.mode', 'Motorcycle');
      await _choose(tester, 'journey.direction', 'Malaysia to Singapore');
      await _apply(tester);

      expect(_calls(apis, direction: 'MY_TO_SG', travelMode: 'motorcycle'), 1);
      expect(
        _textOf(tester, 'journey.summary'),
        'Motorcycle, Malaysia to Singapore, BSI and Woodlands',
      );
      expect(_textOf(tester, 'waits.basis'), _demoBasis);
    });

    testWidgets('"Apply" with an unchanged selection is not a dead button: '
        'it loads the data again', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      await _pump(tester, apis);
      expect(_calls(apis), 1);

      await _openChange(tester);
      await _apply(tester);

      expect(_calls(apis), 1, reason: 'one more request since the last count');
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
    });

    testWidgets('closing the sheet without "Apply" changes nothing', (
      tester,
    ) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      await _pump(tester, apis);
      expect(_calls(apis), 1);

      await _openChange(tester);
      await _choose(tester, 'journey.sg', 'Tuas');
      await tester.tapAt(const Offset(180, 40));
      await _frames(tester, 6);

      expect(find.byKey(const Key('waits.sheet')), findsNothing);
      verifyNever(
        () => apis.journey.analytics(
          crossing: any(named: 'crossing'),
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      );
      expect(
        _textOf(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Woodlands and BSI',
      );
    });

    testWidgets('the sheet fits a 320 x 568 phone', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      await _pump(tester, apis, size: _smallPhone);

      await _openChange(tester);

      expect(find.byKey(const Key('journey.check')), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

  // -------------------------------------------------------------------
  // Selection consistency (5.3)
  // -------------------------------------------------------------------
  group('selection consistency', () {
    testWidgets('the selection changed and the request failed: the error '
        'state, never the cards of the other crossing', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      _stubFor(
        apis,
        crossing: 'SECOND_LINK',
        direction: 'SG_TO_MY',
        travelMode: 'car',
        answer: () async => throw kNetworkError,
      );
      await _pump(tester, apis);
      expect(find.byKey(const Key('waits.summary.today')), findsOneWidget);

      await _openChange(tester);
      await _choose(tester, 'journey.sg', 'Tuas');
      await _apply(tester);

      // Rule (5.3): the Woodlands figures are not shown as "old data"
      // under a line that says Tuas.
      expect(find.byKey(const Key('waits.error')), findsOneWidget);
      expect(find.text(_networkText), findsOneWidget);
      expect(find.byKey(const Key('banner.old')), findsNothing);
      expect(find.byKey(const Key('waits.basis')), findsNothing);
      expect(find.byKey(const Key('waits.summary.today')), findsNothing);
      expect(
        _textOf(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Tuas and KSAB',
      );
    });

    testWidgets('an answer that echoes another selection is not shown', (
      tester,
    ) async {
      // MADE-UP fault: the answer is for the Second Link, the request was
      // for the Causeway.
      _stub(
        apis,
        () async =>
            _live(_answer(kJourneyWaitsFallback, crossing: 'SECOND_LINK')),
      );
      await _pump(tester, apis);

      expect(find.byKey(const Key('waits.error')), findsOneWidget);
      expect(find.text(_unreadableText), findsOneWidget);
      expect(find.byKey(const Key('waits.basis')), findsNothing);
      expect(find.byKey(const Key('waits.summary.today')), findsNothing);

      // The same for the other two echoed fields.
      for (final wrong in [
        _answer(kJourneyWaitsFallback, direction: 'MY_TO_SG'),
        _answer(kJourneyWaitsFallback, travelMode: 'bus'),
      ]) {
        _stub(apis, () async => _live(wrong));
        await tester.tap(find.byKey(const Key('state.retry')));
        await _frames(tester);
        expect(find.byKey(const Key('waits.error')), findsOneWidget);
        expect(find.byKey(const Key('waits.basis')), findsNothing);
      }
    });

    testWidgets('a late answer of the selection before is dropped', (
      tester,
    ) async {
      final causeway = Completer<Fetched<JourneyAnalytics>>();
      _stub(apis, () => causeway.future);
      _stubFor(
        apis,
        crossing: 'SECOND_LINK',
        direction: 'SG_TO_MY',
        travelMode: 'car',
        answer: () async =>
            _live(_answer(kJourneyWaitsObserved, crossing: 'SECOND_LINK')),
      );
      await _pump(tester, apis);
      expect(find.byKey(const Key('waits.loading')), findsOneWidget);

      // Another tab changes the shared selection while the first request
      // still runs.
      await _container(tester)
          .read(journeySelectionProvider.notifier)
          .set(
            const JourneySelection(
              travelMode: 'car',
              direction: 'SG_TO_MY',
              crossing: 'SECOND_LINK',
            ),
          );
      await _frames(tester);
      expect(_textOf(tester, 'waits.basis'), _demoBasis);

      causeway.complete(_live(_answer(kJourneyWaitsFallback)));
      await _frames(tester);

      // Rule (5.3): the result of the running load is dropped.
      expect(_textOf(tester, 'waits.basis'), _demoBasis);
      expect(
        _textOf(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Tuas and KSAB',
      );
      expect(find.byKey(const Key('waits.error')), findsNothing);
    });

    testWidgets('a hidden tab: a selection changed on another tab clears the '
        'figures at once and is loaded when the tab is shown again', (
      tester,
    ) async {
      final shown = ValueNotifier<bool>(true);
      addTearDown(shown.dispose);
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      _stubFor(
        apis,
        crossing: 'SECOND_LINK',
        direction: 'SG_TO_MY',
        travelMode: 'car',
        answer: () async =>
            _live(_answer(kJourneyWaitsFallback, crossing: 'SECOND_LINK')),
      );
      await _pump(
        tester,
        apis,
        // A tab of the bottom bar that is not selected has its tickers
        // switched off; this stands in for it.
        screen: ValueListenableBuilder<bool>(
          valueListenable: shown,
          builder: (context, on, child) =>
              TickerMode(enabled: on, child: child!),
          child: const WaitingAnalyticsScreen(),
        ),
      );
      expect(_calls(apis), 1);

      shown.value = false;
      await _frames(tester, 2);
      await _container(tester)
          .read(journeySelectionProvider.notifier)
          .set(
            const JourneySelection(
              travelMode: 'car',
              direction: 'SG_TO_MY',
              crossing: 'SECOND_LINK',
            ),
          );
      await _frames(tester, 2);

      // No answer of the other journey stays; no request while hidden.
      expect(_key('waits.basis'), findsNothing);
      verifyNever(
        () => apis.journey.analytics(
          crossing: 'SECOND_LINK',
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      );

      shown.value = true;
      await _frames(tester);

      expect(
        _calls(
          apis,
          crossing: 'SECOND_LINK',
          direction: 'SG_TO_MY',
          travelMode: 'car',
        ),
        1,
      );
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
      expect(
        _textOf(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Tuas and KSAB',
      );
    });
  });

  // -------------------------------------------------------------------
  // S6 and O7: analytics of the past 7 days, in both bases
  // -------------------------------------------------------------------
  group('S6 O7 level fallback (real data, no waiting times)', () {
    testWidgets('S6 O7 FC-11: the basis line, the congestion titles, every '
        'percentage with its periods, no minutes, no score', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      await _pump(tester, apis);

      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
      expectNoDemoNotice(tester);

      // The three summary cards.
      expect(_textsIn(tester, 'waits.summary.today'), [
        'Heavy/Severe today',
        '25%',
        'of 160 periods',
      ]);
      expect(_textsIn(tester, 'waits.summary.week'), [
        'Heavy/Severe, 7 days',
        '31%',
        'of 1,500 periods',
      ]);
      expect(_textsIn(tester, 'waits.summary.busiest'), [
        'Busiest period',
        '4PM-9PM',
        'Singapore time, past 28 days',
      ]);

      // Rule (2.0, title rule; FC-11): a congestion title above every
      // level figure.
      await _reveal(tester, 'waits.weekly.title');
      expect(
        _textOf(tester, 'waits.weekly.title'),
        'Heavy or Severe Congestion - Past 7 Days',
      );
      await _reveal(tester, 'waits.today.share');
      expect(_textOf(tester, 'waits.today.title'), "Today's Congestion");
      expect(
        _textOf(tester, 'waits.today.none'),
        'No waiting times recorded today.',
      );
      expect(
        _textOf(tester, 'waits.today.share'),
        'Heavy or Severe today: 25% of 160 measured 5-minute periods (of 169 '
        'so far)',
      );
      await _reveal(tester, 'waits.dayparts.caption');
      expect(_textOf(tester, 'waits.dayparts.title'), 'Peak Hours');
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Busiest period: 4PM-9PM',
      );
      await _reveal(tester, 'waits.comparison.noCameras');
      expect(
        _textOf(tester, 'waits.comparison.WOODLANDS.value'),
        '31% of 1,500 periods',
      );
      expect(
        _textOf(tester, 'waits.comparison.TUAS.value'),
        '12% of 1,480 periods',
      );
      expect(
        _textOf(tester, 'waits.comparison.noCameras'),
        'The Malaysian checkpoints have no cameras.',
      );

      // The footer: the latest camera period, the receive time, the
      // credits.
      await _reveal(tester, 'footer.attribution');
      expect(_textOf(tester, 'waits.latest'), 'Latest camera period 14:00.');
      expect(_textOf(tester, 'waits.updated'), 'Received 14:05');
      expect(_textsIn(tester, 'footer.attribution'), [_ltaShort]);

      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
      // No waiting time, no score, no "Waiting Time" title, no zero figure.
      expect(scan.texts.where(_minutesFigure.hasMatch), isEmpty);
      expect(scan.texts.where((t) => t.contains('Waiting Time')), isEmpty);
      expect(
        scan.texts.where((t) => t.toLowerCase().contains('score')),
        isEmpty,
      );
      expect(scan.texts.where(_zeroFigure.hasMatch), isEmpty);
      // Rule (FC-11): every percentage stands next to its number of
      // measured periods (the summary cards carry it in their small line,
      // checked above).
      final cardValues = {'25%', '31%'};
      for (final text in scan.texts.where(_percentFigure.hasMatch)) {
        if (!cardValues.contains(text)) {
          expect(text, contains('period'), reason: text);
        }
      }
      expect(scan.texts, contains('Not enough data'));
    });

    testWidgets('S6 O7: the weekly chart has seven days, a bar for each API '
        'share and "Not enough data" for the withheld one', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      await _pump(tester, apis);
      await _reveal(tester, 'waits.weekly.legend');

      final chart = tester.widget<BarChart>(
        find.descendant(
          of: find.byKey(const Key('waits.weekly')),
          matching: find.byType(BarChart),
        ),
      );
      final rods = [
        for (final group in chart.data.barGroups)
          [for (final rod in group.barRods) rod.toY],
      ];
      expect(rods, [
        [0.3],
        <double>[],
        [0.4201],
        [0.28],
        [0.3125],
        [0.2778],
        [0.25],
      ]);
      expect(
        find.byTooltip('Fri 4 Dec: Not enough data (12 periods)'),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.weekly')),
          matching: find.byType(LineChart),
        ),
        findsNothing,
      );
    });

    testWidgets('O5 MADE-UP a few waiting times below the limit: still the '
        'camera figures, and the footer gives both times', (tester) async {
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsFallback,
            edit: (body) => body['latest_observed_at'] = '2026-12-08T05:40:00Z',
          ),
        ),
      );
      await _pump(tester, apis);
      await _reveal(tester, 'waits.latest');

      expect(
        _textOf(tester, 'waits.latest'),
        'Latest camera period 14:00. Latest report 8 Dec, 13:40.',
      );
    });

    testWidgets('MADE-UP camera period of another day: the footer gives its '
        'day', (tester) async {
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsFallback,
            edit: (body) => _map(body['level_fallback'])['latest_bucket_at'] =
                '2026-12-07T09:00:00Z',
          ),
        ),
      );
      await _pump(tester, apis);
      await _reveal(tester, 'waits.latest');

      // An old period never reads as one of today.
      expect(
        _textOf(tester, 'waits.latest'),
        'Latest camera period 7 Dec, 17:00.',
      );
    });
  });

  group('S6 O7 observed waits (demonstration data)', () {
    testWidgets('S6 O7 FC-11: the basis line, "generated values" in place of '
        '"reports", three cards, today\'s rows, the latest value', (
      tester,
    ) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsObserved)));
      await _pump(tester, apis);

      expect(_textOf(tester, 'waits.basis'), _demoBasis);
      expect(_textsIn(tester, 'waits.summary.today'), [
        'Today, both sides',
        '34.5 min',
        'sum of 2 averages, 110 generated values',
      ]);
      expect(_textsIn(tester, 'waits.summary.week'), [
        '7 days, both sides',
        '37.0 min',
        'sum of 2 averages, 1,246 generated values',
      ]);
      expect(_textsIn(tester, 'waits.summary.busiest'), [
        'Busiest period',
        '4PM-9PM',
        'Singapore time, past 28 days',
      ]);

      await _reveal(tester, 'waits.weekly.legend');
      expect(
        _textOf(tester, 'waits.weekly.title'),
        'Average Waiting Time - Past 7 Days',
      );
      // Seven days, two lines.
      final chart = tester.widget<LineChart>(
        find.descendant(
          of: find.byKey(const Key('waits.weekly')),
          matching: find.byType(LineChart),
        ),
      );
      expect(chart.data.lineBarsData, hasLength(2));
      for (final line in chart.data.lineBarsData) {
        expect(line.spots, hasLength(7));
      }

      // Today's rows (2.3.3).
      await _reveal(tester, 'waits.today.count');
      expect(_textOf(tester, 'waits.today.title'), "Today's Waiting Time");
      expect(_textsIn(tester, 'waits.today.sg'), [
        'Singapore side',
        '21.0 min (56 generated values)',
      ]);
      expect(_textsIn(tester, 'waits.today.my'), [
        'Malaysian side',
        '13.5 min (54 generated values)',
      ]);
      expect(_textsIn(tester, 'waits.today.both'), [
        'Both sides',
        '34.5 min',
        'sum of the two averages',
      ]);
      // R4/R21: a generated value is never called a report, also not in
      // the labels of these two rows.
      expect(_textsIn(tester, 'waits.today.shortest'), [
        'Shortest single value',
        '4.0 min',
        'at one checkpoint',
      ]);
      expect(_textsIn(tester, 'waits.today.longest'), [
        'Longest single value',
        '61.0 min',
        'at one checkpoint',
      ]);
      expect(_textsIn(tester, 'waits.today.count'), [
        'Generated values',
        '110',
      ]);

      // Five bands.
      await _reveal(tester, 'waits.dayparts.caption');
      final bands = tester.widget<BarChart>(
        find.descendant(
          of: find.byKey(const Key('waits.dayparts')),
          matching: find.byType(BarChart),
        ),
      );
      expect(bands.data.barGroups, hasLength(5));
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Busiest period: 4PM-9PM',
      );

      // Four bars.
      await _reveal(tester, 'waits.comparison.caption');
      for (final code in ['WOODLANDS', 'TUAS', 'JB_CIQ', 'SECOND_LINK']) {
        expect(_key('waits.comparison.$code.bar'), findsOneWidget);
      }

      await _reveal(tester, 'footer.attribution');
      expect(
        _textOf(tester, 'waits.latest'),
        'Latest generated value 9 Dec, 13:40.',
      );
      expect(_textOf(tester, 'waits.updated'), 'Received 14:05');

      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
      // Rule (2.3, count words): the demonstration rows were generated,
      // not reported by anyone.
      expect(
        scan.texts.where((t) => RegExp(r'\breports\b').hasMatch(t)),
        isEmpty,
      );
      expect(scan.texts.where((t) => t == 'Reports'), isEmpty);
      // R4/R21: no text on the page calls a generated value a "report".
      expect(
        scan.texts.where(
          (t) => RegExp(r'\breports?\b', caseSensitive: false).hasMatch(t),
        ),
        isEmpty,
      );
      // One unit: no percentage in the basis observed_waits.
      expect(scan.texts.where(_percentFigure.hasMatch), isEmpty);
      expect(
        scan.texts.where((t) => t.toLowerCase().contains('score')),
        isEmpty,
      );
      // Never "average journey": the figure for both sides is a sum.
      expect(
        scan.texts.where((t) => t.toLowerCase().contains('journey time')),
        isEmpty,
      );
      expect(
        scan.texts.where((t) => t.toLowerCase().contains('average journey')),
        isEmpty,
      );
    });

    testWidgets('S6: the demonstration notice stays pinned while the list '
        'scrolls (360 x 640)', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsObserved)));
      await _pump(tester, apis, size: const Size(360, 640));

      await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: find.byKey(const Key('waits.about')),
      );
    });

    testWidgets('MADE-UP observed, real data: the counts read "reports" and '
        'no demonstration notice is shown', (tester) async {
      _stub(
        apis,
        () async => _live(_answer(kJourneyWaitsObserved, edit: _asReal)),
      );
      await _pump(tester, apis);

      expect(
        _textOf(tester, 'waits.basis'),
        'Reported waiting times, past 7 days',
      );
      expectNoDemoNotice(tester);
      expect(
        _textOf(tester, 'waits.summary.today.small'),
        'sum of 2 averages, 110 reports',
      );
      await _reveal(tester, 'waits.today.count');
      expect(_textsIn(tester, 'waits.today.count'), ['Reports', '110']);
      // With real data the two rows are reports.
      expect(_textsIn(tester, 'waits.today.shortest'), [
        'Shortest single report',
        '4.0 min',
        'at one checkpoint',
      ]);
      expect(_textsIn(tester, 'waits.today.longest'), [
        'Longest single report',
        '61.0 min',
        'at one checkpoint',
      ]);
      await _reveal(tester, 'waits.latest');
      expect(_textOf(tester, 'waits.latest'), 'Latest report 9 Dec, 13:40.');
      final scan = await _scan(tester);
      expect(scan.texts.where((t) => t.contains('generated')), isEmpty);
      expect(scan.texts.where((t) => t.contains('Generated')), isEmpty);
    });
  });

  // -------------------------------------------------------------------
  // FC-10: markers on the screen
  // -------------------------------------------------------------------
  group('FC-10 low-sample and missing markers', () {
    testWidgets('MADE-UP observed basis with gaps: the Today card and a '
        'summary card take their congestion form; one side missing reads '
        '"No reports yet"; the "Busiest" caption says why none is named', (
      tester,
    ) async {
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsObserved,
            edit: (body) {
              _asReal(body);
              // The week: the Malaysian side has few reports (12).
              final week = _map(body['week']);
              week['low_sample'] = true;
              _map(_items(week['legs'])[1])
                ..['observation_count'] = 12
                ..['low_sample'] = true;
              // No busiest band.
              body['busiest_period'] = {
                'band_code': null,
                'combined_mean_wait_minutes': null,
                'unavailable_reason': 'not_enough_observations',
              };
              // Today: reports at Woodlands only.
              final today = _map(body['today']);
              _noReports(_map(_items(today['legs'])[1]));
              today['combined_mean_wait_minutes'] = null;
              today['combined_unavailable_reason'] = 'one_side_missing';
              today['observation_count'] = 56;
              today['low_sample'] = true;
              // Sat 5 Dec: no report at BSI.
              final day = _map(_items(body['daily'])[2]);
              _noReports(_map(_items(day['legs'])[1]));
            },
          ),
        ),
      );
      await _pump(tester, apis);

      // Today has no figure for both sides: the congestion form, with its
      // number of periods (2.3, block rule).
      expect(_textsIn(tester, 'waits.summary.today'), [
        'Heavy/Severe today',
        '22%',
        'of 169 periods',
      ]);
      // The week rests on few reports: marked, with the count of the
      // checkpoint that has too few (R3), never the count of both sides
      // ("few reports (1,246)" was the old line).
      expect(_textsIn(tester, 'waits.summary.week'), [
        '7 days, both sides',
        '37.0 min',
        'few reports: BSI 12',
      ]);
      expect(_textsIn(tester, 'waits.summary.busiest'), [
        'Busiest period',
        'Not enough data',
      ]);

      await _reveal(tester, 'waits.weekly.legend');
      expect(find.byTooltip('Sat 5 Dec: BSI, No reports'), findsOneWidget);
      expect(_textsIn(tester, 'waits.weekly.legend'), contains('No reports'));

      // The Today card still lists the waiting times that exist.
      await _reveal(tester, 'waits.today.count');
      expect(_textOf(tester, 'waits.today.title'), "Today's Waiting Time");
      expect(_textsIn(tester, 'waits.today.sg'), [
        'Singapore side',
        '21.0 min (56 reports)',
      ]);
      expect(_textsIn(tester, 'waits.today.my'), [
        'Malaysian side',
        'No reports yet',
      ]);
      expect(_textsIn(tester, 'waits.today.both'), [
        'Both sides',
        'No reports yet',
      ]);
      expect(_textsIn(tester, 'waits.today.count'), ['Reports', '56']);

      await _reveal(tester, 'waits.dayparts.caption');
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Not enough reports to name a busiest period',
      );
      expect(_key('waits.dayparts.highlight'), findsNothing);

      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
      expect(scan.texts.where(_zeroFigure.hasMatch), isEmpty);
    });

    testWidgets('O5 MADE-UP observed basis, no waiting time today: the Today '
        'card shows today\'s congestion under a congestion title', (
      tester,
    ) async {
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsObserved,
            edit: (body) {
              final today = _map(body['today']);
              for (final leg in _items(today['legs'])) {
                _noReports(_map(leg));
              }
              today['combined_mean_wait_minutes'] = null;
              today['combined_unavailable_reason'] = 'no_observations';
              today['min_wait_minutes'] = null;
              today['max_wait_minutes'] = null;
              today['observation_count'] = 0;
              today['low_sample'] = true;
            },
          ),
        ),
      );
      await _pump(tester, apis);
      await _reveal(tester, 'waits.today.share');

      // Rule (FC-11): no title with "Waiting Time" above a level figure.
      expect(_textOf(tester, 'waits.today.title'), "Today's Congestion");
      expect(
        _textOf(tester, 'waits.today.none'),
        'No waiting times recorded today.',
      );
      expect(
        _textOf(tester, 'waits.today.share'),
        'Heavy or Severe today: 22% of 169 measured 5-minute periods (of 169 '
        'so far)',
      );
      expect(_key('waits.today.count'), findsNothing);
      // The other blocks stay in minutes.
      expect(
        _textOf(tester, 'waits.weekly.title'),
        'Average Waiting Time - Past 7 Days',
      );
    });
  });

  // -------------------------------------------------------------------
  // O5: insufficient data and empty answers
  // -------------------------------------------------------------------
  group('O5 insufficient data', () {
    testWidgets('O5 MADE-UP empty database (no waiting time, no level rule, '
        'no camera period): words everywhere, never 0', (tester) async {
      _stub(
        apis,
        () async => _live(_answer(kJourneyWaitsFallback, edit: _empty)),
      );
      await _pump(tester, apis);

      expect(
        _textOf(tester, 'waits.basis'),
        'No waiting times and no congestion levels available yet.',
      );
      expect(_textsIn(tester, 'waits.summary.today'), [
        'Heavy/Severe today',
        'No levels yet',
      ]);
      expect(_textsIn(tester, 'waits.summary.week'), [
        'Heavy/Severe, 7 days',
        'No levels yet',
      ]);
      expect(_textsIn(tester, 'waits.summary.busiest'), [
        'Busiest period',
        'No levels yet',
      ]);
      await _reveal(tester, 'waits.weekly.none');
      expect(_textOf(tester, 'waits.weekly.none'), 'No levels yet');
      await _reveal(tester, 'waits.today.share');
      expect(_textOf(tester, 'waits.today.share'), 'No levels yet');
      await _reveal(tester, 'waits.comparison.none');
      expect(_textOf(tester, 'waits.comparison.none'), 'No levels yet');
      await _reveal(tester, 'waits.latest');
      expect(_textOf(tester, 'waits.latest'), 'No camera period yet');

      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
      expect(find.byType(BarChart, skipOffstage: false), findsNothing);
      expect(find.byType(LineChart, skipOffstage: false), findsNothing);
      // Rule: a missing value is words, never 0, never a dash.
      expect(scan.texts.where(_minutesFigure.hasMatch), isEmpty);
      expect(scan.texts.where(_percentFigure.hasMatch), isEmpty);
      expect(scan.texts.where((t) => t.trim() == '0'), isEmpty);
      expect(scan.texts.where((t) => t.trim() == '-'), isEmpty);
      expect(scan.texts.where((t) => t.contains('0 periods')), isEmpty);
      expectNoDemoNotice(tester);
    });

    testWidgets('O5 MADE-UP too few measured periods: "Not enough data" with '
        'the number of periods, never 0%', (tester) async {
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsFallback,
            edit: (body) {
              final levels = _map(body['level_fallback']);
              for (final key in ['today', 'week']) {
                _map(levels[key])
                  ..['high_or_severe_share'] = null
                  ..['level_buckets'] = 12;
              }
              for (final key in ['daily', 'day_parts']) {
                for (final group in _items(levels[key])) {
                  _map(group)
                    ..['high_or_severe_share'] = null
                    ..['level_buckets'] = 12;
                }
              }
              for (final group in _items(levels['checkpoint_comparison'])) {
                _map(group)
                  ..['high_or_severe_share'] = null
                  ..['level_buckets'] = 12;
              }
              levels['busiest_period'] = {
                'band_code': null,
                'high_or_severe_share': null,
                'unavailable_reason': 'not_enough_data',
              };
            },
          ),
        ),
      );
      await _pump(tester, apis);

      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
      expect(_textsIn(tester, 'waits.summary.today'), [
        'Heavy/Severe today',
        'Not enough data',
        '12 periods',
      ]);
      expect(_textsIn(tester, 'waits.summary.busiest'), [
        'Busiest period',
        'Not enough data',
      ]);
      await _reveal(tester, 'waits.weekly.legend');
      final chart = tester.widget<BarChart>(
        find.descendant(
          of: find.byKey(const Key('waits.weekly')),
          matching: find.byType(BarChart),
        ),
      );
      // No bar at all: never a zero bar for a missing share.
      expect(chart.data.barGroups.expand((group) => group.barRods), isEmpty);
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.weekly')),
          matching: find.byType(WaitsMissingMarker),
        ),
        findsNWidgets(7),
      );
      await _reveal(tester, 'waits.today.share');
      expect(
        _textOf(tester, 'waits.today.share'),
        'Heavy or Severe today: Not enough data (12 periods)',
      );
      await _reveal(tester, 'waits.comparison.noCameras');
      expect(
        _textOf(tester, 'waits.comparison.WOODLANDS.value'),
        'Not enough data (12 periods)',
      );
      expect(_key('waits.comparison.WOODLANDS.bar'), findsNothing);

      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
      expect(scan.texts.where(_percentFigure.hasMatch), isEmpty);
      expect(scan.texts.where(_minutesFigure.hasMatch), isEmpty);
    });
  });

  group('O5 no level rule with waiting times (closing pass)', () {
    testWidgets('MADE-UP no level rule and 8 reports today: the basis line '
        'does not say that there are no waiting times, and the footer has '
        'two sentences', (tester) async {
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsFallback,
            edit: (body) {
              _empty(body);
              _fewWaitsToday(body);
            },
          ),
        ),
      );
      await _pump(tester, apis);

      // Before: 'No waiting times and no congestion levels available yet.'
      // above a Today card with '8 reports today' and '20.0 min'.
      expect(
        _textOf(tester, 'waits.basis'),
        'Not enough waiting times recorded yet. No congestion levels '
        'available yet.',
      );
      expect(_textsIn(tester, 'waits.summary.today'), [
        'Heavy/Severe today',
        'No levels yet',
      ]);
      await _reveal(tester, 'waits.today.share');
      expect(_textOf(tester, 'waits.today.title'), 'Today');
      expect(
        _textOf(tester, 'waits.today.few'),
        '8 reports today. Too few in the past 7 days to show waiting-time '
        'charts.',
      );
      expect(_textsIn(tester, 'waits.today.sg'), [
        'Singapore side',
        '20.0 min (8 reports)',
        'few reports (8)',
      ]);
      expect(_textOf(tester, 'waits.today.share'), 'No levels yet');
      // Before: 'No camera period yet Latest report 9 Dec, 13:40.'
      await _reveal(tester, 'waits.latest');
      expect(
        _textOf(tester, 'waits.latest'),
        'No camera period yet. Latest report 9 Dec, 13:40.',
      );

      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
      // No text of the page says that there are no waiting times.
      expect(
        scan.texts.where(
          (t) =>
              t.contains('No waiting times') ||
              t.contains('No waiting time ') ||
              t == 'No reports yet.',
        ),
        isEmpty,
      );
      expect(scan.texts.where(_percentFigure.hasMatch), isEmpty);
    });

    testWidgets('MADE-UP no level rule, no report in the 7 days but a latest '
        'one in the pattern window (28 Nov): still not "No waiting times"', (
      tester,
    ) async {
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsFallback,
            edit: (body) {
              _empty(body);
              body['latest_observed_at'] = '2026-11-28T05:40:00Z';
            },
          ),
        ),
      );
      await _pump(tester, apis);

      expect(
        _textOf(tester, 'waits.basis'),
        'Not enough waiting times recorded yet. No congestion levels '
        'available yet.',
      );
      await _reveal(tester, 'waits.latest');
      expect(
        _textOf(tester, 'waits.latest'),
        'No camera period yet. Latest report 28 Nov, 13:40.',
      );
    });
  });

  // -------------------------------------------------------------------
  // After the review of 9 December 2026 (R2/R17, R3, R19, R22, R5/R20)
  // -------------------------------------------------------------------
  group('R2 R17 level fallback with waiting times today', () {
    testWidgets('MADE-UP 8 reports today, basis still the level block: the '
        'Today card says how many there are and shows the API figure of '
        'each checkpoint with its count and its mark, then the level row; '
        'it never says that nothing was recorded', (tester) async {
      _stub(
        apis,
        () async => _live(_answer(kJourneyWaitsFallback, edit: _fewWaitsToday)),
      );
      await _pump(tester, apis);

      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
      // The summary card keeps its congestion form (no figure for both
      // sides).
      expect(_textsIn(tester, 'waits.summary.today'), [
        'Heavy/Severe today',
        '25%',
        'of 160 periods',
      ]);

      await _reveal(tester, 'waits.today.share');
      // The card holds minutes and a congestion row: a neutral title, no
      // "Waiting Time" above a level and no "Congestion" above minutes.
      expect(_textOf(tester, 'waits.today.title'), 'Today');
      expect(_key('waits.today.none'), findsNothing);
      expect(
        _textOf(tester, 'waits.today.few'),
        '8 reports today. Too few in the past 7 days to show waiting-time '
        'charts.',
      );
      // The API's figure of each checkpoint, with its count and the mark
      // of few reports. The app adds nothing: no figure for both sides.
      expect(_textsIn(tester, 'waits.today.sg'), [
        'Singapore side',
        '20.0 min (8 reports)',
        'few reports (8)',
      ]);
      expect(_textsIn(tester, 'waits.today.my'), [
        'Malaysian side',
        'No reports yet',
      ]);
      expect(_key('waits.today.both'), findsNothing);
      expect(_key('waits.today.shortest'), findsNothing);
      expect(_key('waits.today.count'), findsNothing);
      expect(
        _textOf(tester, 'waits.today.share'),
        'Heavy or Severe today: 25% of 160 measured 5-minute periods (of 169 '
        'so far)',
      );

      // The card and the footer no longer contradict each other.
      await _reveal(tester, 'waits.latest');
      expect(
        _textOf(tester, 'waits.latest'),
        'Latest camera period 14:00. Latest report 9 Dec, 13:40.',
      );
      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
      expect(
        scan.texts.where((t) => t.contains('No waiting times recorded')),
        isEmpty,
      );
      expect(scan.texts.where((t) => t.contains('Waiting Time')), isEmpty);
      expect(scan.texts.where(_zeroFigure.hasMatch), isEmpty);
    });

    testWidgets('MADE-UP the same with demonstration data: "generated '
        'values", never "reports"', (tester) async {
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsFallback,
            edit: (body) {
              _fewWaitsToday(body, count: 1);
              body['data_source'] = 'synthetic';
              body['observation_sources'] = ['synthetic'];
              body['notice'] = 'Demonstration data - not real traffic';
            },
          ),
        ),
      );
      await _pump(tester, apis);
      await _reveal(tester, 'waits.today.share');

      expect(
        _textOf(tester, 'waits.today.few'),
        '1 generated value today. Too few in the past 7 days to show '
        'waiting-time charts.',
      );
      expect(_textsIn(tester, 'waits.today.sg'), [
        'Singapore side',
        '20.0 min (1 generated value)',
        'few values (1)',
      ]);
      expect(_textsIn(tester, 'waits.today.my'), [
        'Malaysian side',
        'No values yet',
      ]);
      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
      expect(
        scan.texts.where(
          (t) => RegExp(r'\breports?\b', caseSensitive: false).hasMatch(t),
        ),
        isEmpty,
      );
    });
  });

  group('R3 the mark of few reports on the Today card', () {
    testWidgets('MADE-UP 300 reports at Woodlands and 4 at BSI: the row for '
        'both sides names BSI and its 4, never "few reports (304)"', (
      tester,
    ) async {
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsObserved,
            edit: (body) {
              _asReal(body);
              final today = _map(body['today']);
              final legs = _items(today['legs']);
              _map(legs[0])
                ..['observation_count'] = 300
                ..['low_sample'] = false;
              _map(legs[1])
                ..['observation_count'] = 4
                ..['low_sample'] = true;
              today
                ..['observation_count'] = 304
                ..['low_sample'] = true;
            },
          ),
        ),
      );
      await _pump(tester, apis);

      expect(_textsIn(tester, 'waits.summary.today'), [
        'Today, both sides',
        '34.5 min',
        'few reports: BSI 4',
      ]);
      await _reveal(tester, 'waits.today.count');
      expect(_textsIn(tester, 'waits.today.sg'), [
        'Singapore side',
        '21.0 min (300 reports)',
      ]);
      expect(_textsIn(tester, 'waits.today.my'), [
        'Malaysian side',
        '13.5 min (4 reports)',
        'few reports (4)',
      ]);
      expect(_textsIn(tester, 'waits.today.both'), [
        'Both sides',
        '34.5 min',
        'sum of the two averages, few reports: BSI 4',
      ]);
      // The count of both sides stands only in its own row.
      expect(_textsIn(tester, 'waits.today.count'), ['Reports', '304']);
      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
      expect(scan.texts.where((t) => t.contains('few reports (304)')), isEmpty);
    });
  });

  group('R19 no band with a Heavy or Severe period', () {
    testWidgets('MADE-UP reason no_high_or_severe_periods: the card and the '
        'caption say "No Heavy or Severe periods"; no band is marked', (
      tester,
    ) async {
      _stub(
        apis,
        () async => _live(
          _answer(
            kJourneyWaitsFallback,
            edit: (body) {
              final levels = _map(body['level_fallback']);
              for (final band in _items(levels['day_parts'])) {
                _map(band)['high_or_severe_share'] = 0.0;
              }
              levels['busiest_period'] = {
                'band_code': null,
                'high_or_severe_share': null,
                'unavailable_reason': 'no_high_or_severe_periods',
              };
            },
          ),
        ),
      );
      await _pump(tester, apis);

      expect(_textsIn(tester, 'waits.summary.busiest'), [
        'Busiest period',
        'No Heavy or Severe periods',
      ]);
      await _reveal(tester, 'waits.dayparts.caption');
      expect(
        _textOf(tester, 'waits.dayparts.busiest'),
        'Busiest period: No Heavy or Severe periods',
      );
      expect(_key('waits.dayparts.highlight'), findsNothing);
      // Five measured bands at 0: each has its zero mark, none is blank
      // and none carries the grey marker of missing data.
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.dayparts')),
          matching: find.byType(WaitsZeroMarker),
        ),
        findsNWidgets(5),
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.dayparts')),
          matching: find.byType(WaitsMissingMarker),
        ),
        findsNothing,
      );
      expect(
        find.byTooltip(
          '12AM-5AM: 0% of 1,100 measured 5-minute periods (of 1,680)',
        ),
        findsOneWidget,
      );
      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
    });
  });

  group('R22 the "Change" sheet follows the shared selection', () {
    testWidgets('the selection changes elsewhere while the sheet is open: '
        'the draft is reset to it, and "Apply" does not write back the '
        'journey the sheet was opened with', (tester) async {
      const other = JourneySelection(
        travelMode: 'motorcycle',
        direction: 'SG_TO_MY',
        crossing: 'SECOND_LINK',
      );
      final store = MemoryKeyValueStore();
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      _stubFor(
        apis,
        crossing: 'SECOND_LINK',
        direction: 'SG_TO_MY',
        travelMode: 'motorcycle',
        answer: () async => _live(
          _answer(
            kJourneyWaitsFallback,
            crossing: 'SECOND_LINK',
            travelMode: 'motorcycle',
          ),
        ),
      );
      await _pump(tester, apis, keyValues: store);

      await _openChange(tester);
      expect(_dropdownValue(tester, 'journey.sg'), 'WOODLANDS');
      expect(_dropdownValue(tester, 'journey.mode'), 'car');
      // The user starts a draft of his own.
      await _choose(tester, 'journey.direction', 'Malaysia to Singapore');

      // Another tab changes the shared selection (the bottom bar stays
      // usable while the sheet is open).
      await _container(tester)
          .read(journeySelectionProvider.notifier)
          .set(other);
      await _frames(tester, 4);

      // Contract 2.1: the draft is reset to the new value.
      expect(find.byKey(const Key('waits.sheet')), findsOneWidget);
      expect(_dropdownValue(tester, 'journey.sg'), 'TUAS');
      expect(_dropdownValue(tester, 'journey.my'), 'SECOND_LINK');
      expect(_dropdownValue(tester, 'journey.mode'), 'motorcycle');
      expect(_dropdownValue(tester, 'journey.direction'), 'SG_TO_MY');

      await _apply(tester);

      // "Apply" on the untouched sheet keeps the newer selection.
      expect(find.byKey(const Key('waits.sheet')), findsNothing);
      expect(
        store.values[kJourneySelectionKey],
        'motorcycle|SG_TO_MY|SECOND_LINK',
      );
      expect(_container(tester).read(journeySelectionProvider)!.value, other);
      expect(
        _textOf(tester, 'journey.summary'),
        'Motorcycle, Singapore to Malaysia, Tuas and KSAB',
      );
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
      expect(tester.takeException(), isNull);
    });
  });

  group('R5 R20 an answer that is old or of another day', () {
    const otherDayLine = 'These figures are for Wed 9 Dec, not for today.';

    /// The screen under a switch that stands in for the tab of the bottom
    /// bar (a tab that is not selected has its tickers switched off).
    Widget underTab(ValueNotifier<bool> shown) => ValueListenableBuilder<bool>(
      valueListenable: shown,
      builder: (context, on, child) => TickerMode(enabled: on, child: child!),
      child: const WaitingAnalyticsScreen(),
    );

    Future<void> leaveAndReturn(
      WidgetTester tester,
      ValueNotifier<bool> shown,
    ) async {
      shown.value = false;
      await _frames(tester, 2);
      shown.value = true;
      await _frames(tester, 3);
    }

    testWidgets('the tab is shown again: no request while the answer is at '
        'most 5 minutes old; one request when it is older, and the figures '
        'stay while it runs', (tester) async {
      final shown = ValueNotifier<bool>(true);
      addTearDown(shown.dispose);
      final clock = FakeClock(kJourneyNow);
      final second = Completer<Fetched<JourneyAnalytics>>();
      var calls = 0;
      _stub(apis, () {
        calls++;
        return calls == 1
            ? Future.value(_live(_answer(kJourneyWaitsFallback)))
            : second.future;
      });
      await _pump(tester, apis, clock: clock, screen: underTab(shown));
      expect(calls, 1);

      // At once, and after exactly 5 minutes: nothing is asked (no refresh
      // timer, and no request on every tab change).
      await leaveAndReturn(tester, shown);
      expect(calls, 1);
      clock.advance(const Duration(minutes: 5));
      await leaveAndReturn(tester, shown);
      expect(calls, 1);

      // Older than 5 minutes: asked again, once.
      clock.advance(const Duration(seconds: 1));
      await leaveAndReturn(tester, shown);
      expect(calls, 2);
      // The figures stay; no skeleton replaces them; same day: no day mark.
      expect(find.byKey(const Key('waits.loading')), findsNothing);
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
      expect(_key('waits.otherDay'), findsNothing);
      // One request at a time: showing the tab again starts no second one.
      await leaveAndReturn(tester, shown);
      expect(calls, 2);

      second.complete(live(_answer(kJourneyWaitsFallback), at: clock.nowUtc()));
      await _frames(tester);
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
      await _reveal(tester, 'waits.updated');
      expect(_textOf(tester, 'waits.updated'), 'Received 14:10');
      // The new answer is fresh: nothing more is asked.
      await leaveAndReturn(tester, shown);
      expect(calls, 2);
    });

    testWidgets('the app resumes on the next Singapore day: one request; '
        'until its answer arrives the page names the day of its figures in '
        'place of "today"; the new answer brings "Today" back', (tester) async {
      final clock = FakeClock(kJourneyNow);
      final second = Completer<Fetched<JourneyAnalytics>>();
      var calls = 0;
      _stub(apis, () {
        calls++;
        return calls == 1
            ? Future.value(_live(_answer(kJourneyWaitsFallback)))
            : second.future;
      });
      await _pump(tester, apis, clock: clock);
      expect(calls, 1);
      expect(
        _textOf(tester, 'waits.summary.today.label'),
        'Heavy/Severe today',
      );
      expect(_key('waits.otherDay'), findsNothing);

      // Resumed two minutes later, same day: nothing is asked.
      clock.advance(const Duration(minutes: 2));
      await _resumeApp(tester);
      expect(calls, 1);

      // Thu 10 Dec 2026, 09:00 SGT: the app was left in memory overnight.
      clock.now = DateTime.utc(2026, 12, 10, 1);
      await _resumeApp(tester);
      expect(calls, 2);

      // The answer of 9 Dec is still on screen while the request runs.
      // Nothing of it stands under "today".
      expect(
        find.descendant(
          of: _key('waits.otherDay'),
          matching: find.text(otherDayLine),
        ),
        findsOneWidget,
      );
      expect(_textsIn(tester, 'waits.summary.today'), [
        'Heavy/Severe, Wed 9 Dec',
        '25%',
        'of 160 periods',
      ]);
      await _reveal(tester, 'waits.today.share');
      expect(_textOf(tester, 'waits.today.title'), 'Congestion, Wed 9 Dec');
      expect(
        _textOf(tester, 'waits.today.none'),
        'No waiting times recorded on Wed 9 Dec.',
      );
      expect(
        _textOf(tester, 'waits.today.share'),
        'Heavy or Severe on Wed 9 Dec: 25% of 160 measured 5-minute periods '
        '(of 169)',
      );
      await _reveal(tester, 'waits.updated');
      expect(
        _textOf(tester, 'waits.latest'),
        'Latest camera period 9 Dec, 14:00.',
      );
      expect(_textOf(tester, 'waits.updated'), 'Received Wed 9 Dec 14:05');
      final before = await _scan(tester);
      expect(before.errors, isEmpty);
      expect(
        before.texts.where(
          (t) => t.toLowerCase().contains('today') && t != otherDayLine,
        ),
        isEmpty,
      );

      // The answer of the new day arrives.
      second.complete(
        live(
          _answer(kJourneyWaitsFallback, edit: _nextDay),
          at: clock.nowUtc(),
        ),
      );
      await _frames(tester);
      expect(_key('waits.otherDay'), findsNothing);
      expect(
        _textOf(tester, 'waits.summary.today.label'),
        'Heavy/Severe today',
      );
      await _reveal(tester, 'waits.today.share');
      expect(_textOf(tester, 'waits.today.title'), "Today's Congestion");
      await _reveal(tester, 'waits.updated');
      expect(_textOf(tester, 'waits.latest'), 'Latest camera period 08:55.');
      expect(_textOf(tester, 'waits.updated'), 'Received 09:00');
      // Fresh: resuming again asks nothing.
      await _resumeApp(tester);
      expect(calls, 2);
    });

    testWidgets('MADE-UP observed basis of another day: the minutes cards '
        'and the Today card name the day', (tester) async {
      // The clock of the phone is Thu 10 Dec; the answer is of Wed 9 Dec.
      _stub(apis, () async => _live(_answer(kJourneyWaitsObserved)));
      await _pump(
        tester,
        apis,
        clock: FakeClock(DateTime.utc(2026, 12, 10, 1)),
      );

      expect(
        find.descendant(
          of: _key('waits.otherDay'),
          matching: find.text(otherDayLine),
        ),
        findsOneWidget,
      );
      expect(_textsIn(tester, 'waits.summary.today'), [
        'Wed 9 Dec, both sides',
        '34.5 min',
        'sum of 2 averages, 110 generated values',
      ]);
      await _reveal(tester, 'waits.today.count');
      expect(_textOf(tester, 'waits.today.title'), 'Waiting Time, Wed 9 Dec');
      final scan = await _scan(tester);
      expect(scan.errors, isEmpty);
      expect(
        scan.texts.where(
          (t) => t.toLowerCase().contains('today') && t != otherDayLine,
        ),
        isEmpty,
      );
    });

    testWidgets('resumed while the tab is hidden: nothing is asked until the '
        'tab is shown again', (tester) async {
      final shown = ValueNotifier<bool>(true);
      addTearDown(shown.dispose);
      final clock = FakeClock(kJourneyNow);
      var calls = 0;
      _stub(apis, () async {
        calls++;
        return calls == 1
            ? _live(_answer(kJourneyWaitsFallback))
            : live(
                _answer(kJourneyWaitsFallback, edit: _nextDay),
                at: clock.nowUtc(),
              );
      });
      await _pump(tester, apis, clock: clock, screen: underTab(shown));
      expect(calls, 1);

      shown.value = false;
      await _frames(tester, 2);
      clock.now = DateTime.utc(2026, 12, 10, 1);
      await _resumeApp(tester);
      expect(calls, 1);

      shown.value = true;
      await _frames(tester);
      expect(calls, 2);
      expect(_key('waits.otherDay'), findsNothing);
      expect(
        _textOf(tester, 'waits.summary.today.label'),
        'Heavy/Severe today',
      );
    });

    testWidgets('the request of the next day fails (no connection): the '
        'figures stay, marked as old data and with their day', (tester) async {
      final clock = FakeClock(kJourneyNow);
      var calls = 0;
      _stub(apis, () async {
        calls++;
        if (calls == 1) {
          return _live(_answer(kJourneyWaitsFallback));
        }
        throw kNetworkError;
      });
      await _pump(tester, apis, clock: clock);

      clock.now = DateTime.utc(2026, 12, 10, 1);
      await _resumeApp(tester);
      await _frames(tester);

      expect(calls, 2);
      expect(find.byKey(const Key('banner.old')), findsOneWidget);
      expect(
        find.descendant(
          of: _key('waits.otherDay'),
          matching: find.text(otherDayLine),
        ),
        findsOneWidget,
      );
      expect(
        _textOf(tester, 'waits.summary.today.label'),
        'Heavy/Severe, Wed 9 Dec',
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('the page stays open and untouched across 00:00 Singapore '
        'time: at midnight its figures get their day and the answer of the '
        'new day is asked once; nothing is asked on a schedule after that', (
      tester,
    ) async {
      // Wed 9 Dec 2026, 23:59:30 SGT.
      final clock = FakeClock(DateTime.utc(2026, 12, 9, 15, 59, 30));
      final second = Completer<Fetched<JourneyAnalytics>>();
      var calls = 0;
      _stub(apis, () {
        calls++;
        return calls == 1
            ? Future.value(
                live(_answer(kJourneyWaitsFallback), at: clock.nowUtc()),
              )
            : second.future;
      });
      await _pump(tester, apis, clock: clock);
      expect(calls, 1);
      expect(_key('waits.otherDay'), findsNothing);
      expect(
        _textOf(tester, 'waits.summary.today.label'),
        'Heavy/Severe today',
      );

      // 23:59:50: still the same day; nothing happens.
      clock.advance(const Duration(seconds: 20));
      await tester.pump(const Duration(seconds: 20));
      expect(calls, 1);
      expect(_key('waits.otherDay'), findsNothing);

      // Thu 10 Dec, 00:00:00 SGT. No tap, no tab change, no resume.
      clock.now = DateTime.utc(2026, 12, 9, 16);
      await tester.pump(const Duration(seconds: 10));
      await _frames(tester, 2);
      expect(calls, 2);
      // While the request runs, the figures of 9 Dec carry their day.
      expect(
        find.descendant(
          of: _key('waits.otherDay'),
          matching: find.text(otherDayLine),
        ),
        findsOneWidget,
      );
      expect(
        _textOf(tester, 'waits.summary.today.label'),
        'Heavy/Severe, Wed 9 Dec',
      );
      final between = await _scan(tester);
      expect(between.errors, isEmpty);
      expect(
        between.texts.where(
          (t) => t.toLowerCase().contains('today') && t != otherDayLine,
        ),
        isEmpty,
      );

      // The answer of the new day arrives: "today" is back.
      second.complete(
        live(
          _answer(kJourneyWaitsFallback, edit: _nextDay),
          at: clock.nowUtc(),
        ),
      );
      await _frames(tester);
      expect(_key('waits.otherDay'), findsNothing);
      expect(
        _textOf(tester, 'waits.summary.today.label'),
        'Heavy/Severe today',
      );

      // Six hours later, still open: the timer waits for the next midnight
      // and asks nothing on the way.
      clock.advance(const Duration(hours: 6));
      await tester.pump(const Duration(hours: 6));
      expect(calls, 2);
      expect(_key('waits.otherDay'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('midnight passes while the tab is hidden or the app is in '
        'the background: nothing is asked then; one request on return', (
      tester,
    ) async {
      final shown = ValueNotifier<bool>(true);
      addTearDown(shown.dispose);
      // Wed 9 Dec 2026, 23:59:30 SGT.
      final clock = FakeClock(DateTime.utc(2026, 12, 9, 15, 59, 30));
      var calls = 0;
      _stub(apis, () async {
        calls++;
        return calls == 1
            ? live(_answer(kJourneyWaitsFallback), at: clock.nowUtc())
            : live(
                _answer(kJourneyWaitsFallback, edit: _nextDay),
                at: clock.nowUtc(),
              );
      });
      await _pump(tester, apis, clock: clock, screen: underTab(shown));
      expect(calls, 1);

      // The app goes to the background before midnight; the tab is the
      // one on screen.
      for (final state in [
        AppLifecycleState.inactive,
        AppLifecycleState.hidden,
        AppLifecycleState.paused,
      ]) {
        tester.binding.handleAppLifecycleStateChanged(state);
      }
      await _frames(tester, 2);
      // Thu 10 Dec, 00:01 SGT, in the background: no timer runs.
      clock.now = DateTime.utc(2026, 12, 9, 16, 1);
      await tester.pump(const Duration(minutes: 2));
      expect(calls, 1);

      // The app returns: one request, and "today" is right.
      for (final state in [
        AppLifecycleState.hidden,
        AppLifecycleState.inactive,
        AppLifecycleState.resumed,
      ]) {
        tester.binding.handleAppLifecycleStateChanged(state);
      }
      await _frames(tester);
      expect(calls, 2);
      expect(_key('waits.otherDay'), findsNothing);
      expect(
        _textOf(tester, 'waits.summary.today.label'),
        'Heavy/Severe today',
      );

      // Another tab is chosen and the next midnight passes (Fri 11 Dec,
      // 00:01 SGT): no timer runs for a hidden tab, nothing is asked.
      shown.value = false;
      await _frames(tester, 2);
      clock.now = DateTime.utc(2026, 12, 10, 16, 1);
      await tester.pump(const Duration(hours: 25));
      expect(calls, 2);

      // The tab is shown again: one request.
      shown.value = true;
      await _frames(tester);
      expect(calls, 3);
      expect(tester.takeException(), isNull);
    });

    test('the day of an answer: null on its own Singapore date, the day '
        'otherwise; the date turns at 00:00 Singapore time', () {
      final answer = _answer(kJourneyWaitsFallback);
      // 9 Dec, 23:59 SGT and 10 Dec, 00:00 SGT.
      expect(
        waitsAnswerOtherDay(answer, DateTime.utc(2026, 12, 9, 15, 59)),
        isNull,
      );
      expect(
        waitsAnswerOtherDay(answer, DateTime.utc(2026, 12, 9, 16)),
        'Wed 9 Dec',
      );
      // 9 Dec, 00:00 SGT and 8 Dec, 23:59 SGT (a phone clock that is
      // behind): also another day.
      expect(
        waitsAnswerOtherDay(answer, DateTime.utc(2026, 12, 8, 16)),
        isNull,
      );
      expect(
        waitsAnswerOtherDay(answer, DateTime.utc(2026, 12, 8, 15, 59)),
        'Wed 9 Dec',
      );
      // MADE-UP: a daily_end_date the app cannot read: the Singapore date
      // of retrieved_at decides.
      final unreadable = _answer(
        kJourneyWaitsFallback,
        edit: (body) => body['daily_end_date'] = 'MADEUP',
      );
      expect(waitsAnswerOtherDay(unreadable, kJourneyNow), isNull);
      expect(
        waitsAnswerOtherDay(unreadable, DateTime.utc(2026, 12, 10, 1)),
        'Wed 9 Dec',
      );
    });
  });

  // -------------------------------------------------------------------
  // States: slow network, API disconnection, server busy, old data
  // -------------------------------------------------------------------
  group('states', () {
    testWidgets('slow network: skeletons and no text that looks like data; '
        'the selection line and "About these figures" stay usable', (
      tester,
    ) async {
      final pending = Completer<Fetched<JourneyAnalytics>>();
      _stub(apis, () => pending.future);
      await _pump(tester, apis);

      expect(find.byKey(const Key('waits.loading')), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.loading')),
          matching: find.byType(SkeletonBox),
        ),
        findsWidgets,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.loading')),
          matching: find.byType(Text),
        ),
        findsNothing,
      );
      for (final key in [
        'waits.basis',
        'waits.summary.today',
        'waits.weekly',
        'waits.today',
        'waits.dayparts',
        'waits.comparison',
        'waits.latest',
        'waits.updated',
        'waits.error',
      ]) {
        expect(_key(key), findsNothing, reason: key);
      }
      final texts = tester
          .widgetList<Text>(find.byType(Text, skipOffstage: false))
          .map((t) => t.data ?? '')
          .where((t) => t != _ltaShort)
          .toList();
      expect(texts.where((t) => RegExp(r'\d').hasMatch(t)), isEmpty);
      expect(
        tester
            .widget<TextButton>(find.byKey(const Key('waits.change')))
            .onPressed,
        isNotNull,
      );
      expect(find.byKey(const Key('waits.about')), findsOneWidget);
      expectNoDemoNotice(tester);

      pending.complete(_live(_answer(kJourneyWaitsObserved)));
      await _frames(tester);
      expect(find.byKey(const Key('waits.loading')), findsNothing);
      expect(_textOf(tester, 'waits.basis'), _demoBasis);
    });

    testWidgets('API disconnection: the error state with "Try again"; the '
        'button asks again', (tester) async {
      var calls = 0;
      _stub(apis, () async {
        calls++;
        if (calls == 1) {
          throw kNetworkError;
        }
        return _live(_answer(kJourneyWaitsFallback));
      });
      await _pump(tester, apis);

      expect(find.byKey(const Key('waits.error')), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('waits.error')),
          matching: find.text(_networkText),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('state.retry')),
          matching: find.text('Try again'),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('waits.basis')), findsNothing);
      expect(find.byKey(const Key('waits.latest')), findsNothing);
      // The selection line and the About button are still there.
      expect(find.byKey(const Key('waits.change')), findsOneWidget);
      expect(find.byKey(const Key('waits.about')), findsOneWidget);
      expectNoDemoNotice(tester);

      await tester.tap(find.byKey(const Key('state.retry')));
      await _frames(tester);

      expect(calls, 2);
      expect(find.byKey(const Key('waits.error')), findsNothing);
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
    });

    testWidgets('"Try again" shows the skeletons while it asks again', (
      tester,
    ) async {
      final second = Completer<Fetched<JourneyAnalytics>>();
      var calls = 0;
      _stub(apis, () {
        calls++;
        return calls == 1 ? Future.error(kNetworkError) : second.future;
      });
      await _pump(tester, apis);
      expect(find.byKey(const Key('waits.error')), findsOneWidget);

      await tester.tap(find.byKey(const Key('state.retry')));
      await _frames(tester, 2);

      expect(find.byKey(const Key('waits.error')), findsNothing);
      expect(find.byKey(const Key('waits.loading')), findsOneWidget);
      second.complete(_live(_answer(kJourneyWaitsFallback)));
      await _frames(tester);
      expect(find.byKey(const Key('waits.loading')), findsNothing);
    });

    testWidgets('server busy (HTTP 503) with nothing to show: the analytics '
        'message and "Try again"', (tester) async {
      _stub(apis, () async => throw _busy);
      await _pump(tester, apis);

      expect(find.byKey(const Key('waits.error')), findsOneWidget);
      expect(find.text(_busyText), findsOneWidget);
      expect(find.byKey(const Key('state.retry')), findsOneWidget);
      expect(find.byKey(const Key('waits.basis')), findsNothing);
    });

    testWidgets('server busy (HTTP 503) on a pull: the answer of the same '
        'selection stays, marked as old data', (tester) async {
      var calls = 0;
      _stub(apis, () async {
        calls++;
        if (calls == 1) {
          return _live(_answer(kJourneyWaitsObserved));
        }
        throw _busy;
      });
      await _pump(tester, apis);
      expect(find.byKey(const Key('banner.old')), findsNothing);

      await _pullToRefresh(tester);

      expect(calls, 2);
      expect(
        find.descendant(
          of: find.byKey(const Key('banner.old')),
          matching: find.text(
            'Old data: the waiting-time analytics. The latest request '
            'failed, so this is the last answer received, at 9 Dec 2026, '
            '14:05 SGT. It is not current.',
          ),
        ),
        findsOneWidget,
      );
      expect(_textOf(tester, 'waits.basis'), _demoBasis);
      // Demonstration data is still on the screen: the notice stays.
      final notice = expectDemoNoticePinned(tester);
      expectInsideListBelowNotice(
        tester,
        find.byKey(const Key('banner.old')),
        notice,
      );
    });

    testWidgets('a saved answer of the same selection: the old-data banner '
        'and the old receive time with its day', (tester) async {
      _stub(
        apis,
        () async => old(_answer(kJourneyWaitsFallback), at: kJourneyNow),
      );
      await _pump(tester, apis);

      expect(find.byKey(const Key('banner.old')), findsOneWidget);
      expect(_textOf(tester, 'waits.basis'), _fallbackBasis);
      await _reveal(tester, 'waits.updated');
      expect(
        _textOf(tester, 'waits.updated'),
        'Received: 9 Dec 2026, 14:05 SGT (old data)',
      );
    });

    testWidgets('a pull that fails with HTTP 404 drops the answer and shows '
        'the error', (tester) async {
      var calls = 0;
      _stub(apis, () async {
        calls++;
        if (calls == 1) {
          return _live(_answer(kJourneyWaitsObserved));
        }
        throw const AppError(
          kind: AppErrorKind.api,
          code: 'not_found',
          statusCode: 404,
        );
      });
      await _pump(tester, apis);
      expectDemoNoticePinned(tester);

      await _pullToRefresh(tester);

      expect(find.byKey(const Key('waits.error')), findsOneWidget);
      expect(find.byKey(const Key('waits.basis')), findsNothing);
      // No demonstration data is on the screen any more.
      expectNoDemoNotice(tester);
    });
  });

  // -------------------------------------------------------------------
  // "About these figures"
  // -------------------------------------------------------------------
  group('"About these figures"', () {
    testWidgets('real data: the sheet opens with the report limit of the '
        'API answer and without the demonstration paragraph', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      await _pump(tester, apis);
      await _reveal(tester, 'waits.about');

      await tester.tap(find.byKey(const Key('waits.about')));
      await _frames(tester, 6);

      expect(find.byKey(const Key('about.sheet')), findsOneWidget);
      // The sheet is the Analytics one, with the API's min_observations
      // (statement A6 prints it) and without the demonstration paragraph.
      final sheet = tester.widget<AboutFiguresSheet>(
        find.byType(AboutFiguresSheet),
      );
      expect(sheet.topic, AboutTopic.analytics);
      expect(sheet.minObservations, 30);
      expect(sheet.demo, isFalse);
      expect(
        sheet.statements.map((statement) => statement.$1),
        isNot(contains('A8')),
      );
      expect(
        sheet.statements.firstWhere((statement) => statement.$1 == 'A6').$3,
        contains("Fewer than 30 is marked as 'few reports'."),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('demonstration data: the sheet has the demonstration '
        'paragraph', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsObserved)));
      await _pump(tester, apis);
      await _reveal(tester, 'waits.about');

      await tester.tap(find.byKey(const Key('waits.about')));
      await _frames(tester, 6);

      expect(find.byKey(const Key('about.sheet')), findsOneWidget);
      expect(
        tester.widget<AboutFiguresSheet>(find.byType(AboutFiguresSheet)).demo,
        isTrue,
      );
      await tester.scrollUntilVisible(
        find.byKey(const Key('about.A8')),
        120,
        scrollable: find.descendant(
          of: find.byKey(const Key('about.sheet')),
          matching: find.byType(Scrollable),
        ),
      );
      expect(find.byKey(const Key('about.A8')), findsOneWidget);
    });

    testWidgets('R4 R21 demonstration data: the analytics statements A6 and '
        'A7 speak of generated values; no generated value is called a '
        'report', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsObserved)));
      await _pump(tester, apis);
      await _reveal(tester, 'waits.about');
      await tester.tap(find.byKey(const Key('waits.about')));
      await _frames(tester, 6);

      final statements = {
        for (final statement
            in tester
                .widget<AboutFiguresSheet>(find.byType(AboutFiguresSheet))
                .statements)
          statement.$1: statement,
      };
      final a6 = statements['A6']!;
      expect(a6.$2, 'Generated values');
      expect(a6.$3, contains('generated waiting times'));
      expect(a6.$3, contains('how many generated values it rests on'));
      expect(a6.$3, contains("Fewer than 30 is marked as 'few values'."));
      expect(a6.$3, contains('single values at one checkpoint'));
      expect(statements['A7']!.$2, 'No values');
      final report = RegExp(r'\breports?\b', caseSensitive: false);
      for (final id in ['A6', 'A7']) {
        expect(
          '${statements[id]!.$2}. ${statements[id]!.$3}',
          isNot(matches(report)),
        );
      }
    });

    testWidgets('R3 real data: A6 says when a figure for both sides is '
        'marked', (tester) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsFallback)));
      await _pump(tester, apis);
      await _reveal(tester, 'waits.about');
      await tester.tap(find.byKey(const Key('waits.about')));
      await _frames(tester, 6);

      final a6 = tester
          .widget<AboutFiguresSheet>(find.byType(AboutFiguresSheet))
          .statements
          .firstWhere((statement) => statement.$1 == 'A6');
      expect(a6.$2, 'Reports');
      expect(
        a6.$3,
        contains(
          'A figure for both sides is marked when either checkpoint has '
          'fewer than 30.',
        ),
      );
      expect(a6.$3, contains('single reports at one checkpoint'));
    });
  });

  // -------------------------------------------------------------------
  // Small screens
  // -------------------------------------------------------------------
  group('FC-10 small screens: no overflow', () {
    final answers = <String, JourneyAnalytics Function()>{
      'S6 O7 level fallback': () => _answer(kJourneyWaitsFallback),
      'S6 O7 observed waits': () => _answer(kJourneyWaitsObserved),
      'O4 observed waits, Motorcycle, Malaysia to Singapore, Tuas and KSAB':
          () => _answer(
            kJourneyWaitsObserved,
            crossing: 'SECOND_LINK',
            direction: 'MY_TO_SG',
            travelMode: 'motorcycle',
          ),
      'O5 empty database': () => _answer(kJourneyWaitsFallback, edit: _empty),
    };
    for (final size in [_phone, _smallPhone]) {
      final name = '${size.width.round()} x ${size.height.round()}';
      for (final entry in answers.entries) {
        testWidgets('${entry.key} at $name', (tester) async {
          final answer = entry.value();
          _stub(apis, () async => _live(answer));
          await _pump(
            tester,
            apis,
            size: size,
            stored:
                '${answer.travelMode}|${answer.direction}|${answer.crossing}',
          );

          expect(find.byKey(const Key('waits.basis')), findsOneWidget);
          expect(tester.takeException(), isNull);
          final scan = await _scan(tester);
          expect(scan.errors, isEmpty);
        });
      }

      testWidgets('loading and error states at $name', (tester) async {
        final pending = Completer<Fetched<JourneyAnalytics>>();
        _stub(apis, () => pending.future);
        await _pump(tester, apis, size: size);
        expect(find.byKey(const Key('waits.loading')), findsOneWidget);
        expect(tester.takeException(), isNull);

        pending.completeError(kNetworkError);
        await _frames(tester);
        expect(find.byKey(const Key('waits.error')), findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }

    testWidgets('at 320 dp the three summary cards stand in two rows', (
      tester,
    ) async {
      _stub(apis, () async => _live(_answer(kJourneyWaitsObserved)));
      await _pump(tester, apis, size: _smallPhone);

      double top(String key) => tester.getTopLeft(_key(key)).dy;
      expect(top('waits.summary.week'), top('waits.summary.today'));
      expect(
        top('waits.summary.busiest'),
        greaterThan(top('waits.summary.today')),
      );
    });
  });
}
