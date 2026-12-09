// Live area: the new Home (docs/ui_simplify_proposal.md, sections 2.0, 2.2,
// 5.3): the estimated waiting time of one journey. Tests FB-10 to FB-18 of
// section 6.3, the scenarios S1 to S5, and the owner's scenarios O1 to O6
// on Home:
//   O1 Car, Singapore to Malaysia, Woodlands and BSI.
//   O2 Motorcycle, Malaysia to Singapore, Woodlands and BSI.
//   O3 Car, Singapore to Malaysia, Tuas and KSAB.
//   O4 Motorcycle, Malaysia to Singapore, Tuas and KSAB.
//   O5 insufficient data (words, never 0 and never an invented number).
//   O6 the forecast horizons now, +30, +60 and +120.
// and the owner's other points: small screens (360 x 740 and 320 x 568),
// API disconnection, slow network, empty database, dropdown changes and
// navigation.
//
// The acceptance test FB-16 of the first screen is in
// test/live/home_first_screen_test.dart (it loads the app's real font).
//
// The old Home tests moved to test/live/overview_screen_test.dart with the
// page "All checkpoints".
//
// Inputs: MADEUP_SHAPE = hand-written journey answers in the shape of the
// contract (every value in them is MADE-UP; "real" and "demo" in their names
// say only which data_source they carry); a variant or an edit of one is
// MADE-UP too; SYNTHETIC = an answer of the demonstration API (used for the
// alert check only). None of them is a project result.
import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/services/key_value_store.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/journey/checkpoint_waiting_card.dart';
import 'package:causeway_traffic/widgets/journey/waiting_time_forecast_chart.dart';
import 'package:causeway_traffic/widgets/journey/weather_holiday_summary.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/demo_notice.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

/// The stored selections of the owner's scenarios O1 to O4.
const String _o1 = 'car|SG_TO_MY|CAUSEWAY';
const String _o2 = 'motorcycle|MY_TO_SG|CAUSEWAY';
const String _o3 = 'car|SG_TO_MY|SECOND_LINK';
const String _o4 = 'motorcycle|MY_TO_SG|SECOND_LINK';

const String _synPredictions = 'SYNTHETIC_DEMO__predictions_current';

const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';
const String _oldEstimateText =
    'Old data: the waiting-time estimates. The latest request failed, so this '
    'is the last answer received, at 9 Dec 2026, 14:05 SGT. It is not '
    'current.';

/// MADE-UP: the error the API client gives for a 404 `not_found` answer.
const AppError _notFound = AppError(
  kind: AppErrorKind.api,
  code: 'not_found',
  statusCode: 404,
  message: 'Not found.',
);

/// MADE-UP alert settings: the waiting-time alert on at 1 minute.
const NotificationSettings _waitAtOneMinute = NotificationSettings(
  highCongestionEnabled: false,
  waitThresholdEnabled: true,
  waitThresholdMinutes: 1,
  weatherEnabled: false,
  holidaySurgeEnabled: false,
  updatedAt: null,
);

/// The four level words. None may stand on a screen that has no answer yet.
const List<String> _levelWords = ['Low', 'Moderate', 'Heavy', 'Severe'];

/// A figure in minutes, for example '16.6 min'.
final RegExp _minutesFigure = RegExp(r'\d+(\.\d+)?\s*min\b');

void _setView(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

/// Lets the mocked futures complete (no pumpAndSettle: a pending call keeps
/// a placeholder moving, TST9-8).
Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump();
  }
}

/// Frames of 100 ms: they end a page change, a menu or a sheet.
Future<void> _frames(WidgetTester tester, [int count = 6]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Finder _key(String key) => find.byKey(Key(key));

Finder _in(String key, Finder matching) =>
    find.descendant(of: _key(key), matching: matching);

/// The text of the Text widget with [key].
String _text(WidgetTester tester, String key) {
  final text = tester.widget<Text>(_key(key));
  return text.data ?? text.textSpan?.toPlainText() ?? '';
}

/// The text of every Text widget under [scope].
List<String> _textsIn(WidgetTester tester, Finder scope) => [
  for (final text in tester.widgetList<Text>(
    find.descendant(of: scope, matching: find.byType(Text)),
  ))
    text.data ?? text.textSpan?.toPlainText() ?? '',
];

/// Every text of the Home screen (title bar, list and chart axis).
List<String> _homeTexts(WidgetTester tester) =>
    _textsIn(tester, find.byType(HomeScreen));

/// Hard rules 1 and 2: no figure in minutes, and no zero or dash standing
/// in for a missing value, in [texts].
void _expectNoMinutesAndNoZero(List<String> texts) {
  expect(texts, isNotEmpty);
  for (final text in texts) {
    expect(_minutesFigure.hasMatch(text), isFalse, reason: text);
    expect(
      text.trim(),
      isNot(anyOf('0', '0.0', '-', '—', '0 min', '0.0 min', '0%')),
    );
  }
}

/// Opens the dropdown [key] and chooses the item [text].
Future<void> _choose(WidgetTester tester, String key, String text) async {
  await tester.ensureVisible(_key(key));
  await tester.pump();
  await tester.tap(_key(key));
  await _frames(tester);
  await tester.tap(find.text(text).last);
  await _frames(tester);
}

Future<void> _tap(WidgetTester tester, String key) async {
  await tester.ensureVisible(_key(key));
  await tester.pump();
  await tester.tap(_key(key));
  await tester.pump();
}

/// Pull to refresh on Home and let the indicator finish.
Future<void> _pullToRefresh(WidgetTester tester) async {
  final position = listPosition(tester);
  if (position.pixels != 0) {
    position.jumpTo(0);
    await tester.pump();
  }
  await tester.fling(_key('home.refresh'), const Offset(0, 500), 1000);
  await tester.pump();
  await tester.pump(const Duration(seconds: 1));
  await _settle(tester);
  await tester.pump(const Duration(seconds: 1));
  await _settle(tester);
}

/// The drawn data of the chart on stage.
LineChartData _chart(WidgetTester tester) =>
    tester.widget<LineChart>(find.byType(LineChart)).data;

/// The tooltip of the chart for the point [index] of the time axis (0 =
/// now, 1 = +30, 2 = +60, 3 = +120), as a touch at that point gives it.
String _tooltip(WidgetTester tester, int index) {
  final data = _chart(tester);
  final bars = data.lineBarsData;
  final touched = <LineBarSpot>[
    for (var b = 0; b < bars.length; b++)
      if (!bars[b].spots[index].isNull())
        LineBarSpot(bars[b], b, bars[b].spots[index]),
  ];
  final items = data.lineTouchData.touchTooltipData.getTooltipItems(touched);
  expect(items.length, touched.length);
  return items.whereType<LineTooltipItem>().map((item) => item.text).join('\n');
}

/// The visible lines of the chart (the last bar is the unseen touch line).
List<LineChartBarData> _lines(WidgetTester tester) {
  final bars = _chart(tester).lineBarsData;
  expect(bars.last.color, Colors.transparent);
  return bars.sublist(0, bars.length - 1);
}

/// True when the dot of [bar] at [index] is a filled dot.
bool _dotIsFilled(LineChartBarData bar, int index) {
  final painter = bar.dotData.getDotPainter(
    bar.spots[index],
    0,
    bar,
    index,
  ) as FlDotCirclePainter;
  return painter.color == painter.strokeColor;
}

/// A key-value store whose read does not answer until the test lets it.
class _SlowStore implements KeyValueStore {
  final Completer<String?> read = Completer<String?>();
  final Map<String, String> written = {};

  @override
  Future<String?> getString(String key) => read.future;

  @override
  Future<void> setString(String key, String value) async {
    written[key] = value;
  }

  @override
  Future<void> remove(String key) async {
    written.remove(key);
  }
}

/// Home as a tab that can be hidden, the way the shell hides a tab that is
/// not selected (TickerMode off, off stage, still alive).
class _HideableHome extends StatelessWidget {
  const _HideableHome(this.visible);

  final ValueNotifier<bool> visible;

  @override
  Widget build(BuildContext context) => ValueListenableBuilder<bool>(
    valueListenable: visible,
    builder: (context, shown, child) => TickerMode(
      enabled: shown,
      child: Offstage(offstage: !shown, child: child),
    ),
    child: const HomeScreen(),
  );
}

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  late FakeClock clock;
  setUp(() {
    apis = TestApis();
    clock = FakeClock(kJourneyNow);
  });

  /// GET /journey/estimate answers with the MADE-UP sample [name],
  /// retargeted to the journey that was asked for and then changed by
  /// [edit]. It is received at the clock's time.
  void answerEstimate(
    String name, {
    bool isOld = false,
    void Function(Map<String, dynamic> body)? edit,
  }) {
    when(
      () => apis.journey.estimate(
        crossing: any(named: 'crossing'),
        direction: any(named: 'direction'),
        travelMode: any(named: 'travelMode'),
      ),
    ).thenAnswer((invocation) async {
      final body = journeyVariant(
        name,
        crossing: invocation.namedArguments[#crossing] as String,
        direction: invocation.namedArguments[#direction] as String,
        travelMode: invocation.namedArguments[#travelMode] as String,
      );
      edit?.call(body);
      final data = JourneyEstimate.fromJson(body);
      return isOld ? old(data, at: clock.now) : live(data, at: clock.now);
    });
  }

  void failEstimate(AppError error) {
    when(
      () => apis.journey.estimate(
        crossing: any(named: 'crossing'),
        direction: any(named: 'direction'),
        travelMode: any(named: 'travelMode'),
      ),
    ).thenAnswer((_) => Future.error(error));
  }

  void answerContext(
    String name, {
    bool isOld = false,
    void Function(Map<String, dynamic> body)? edit,
  }) {
    when(() => apis.journey.context()).thenAnswer((_) async {
      final body = editedSample(name, edit ?? (_) {});
      final data = JourneyContext.fromJson(body);
      return isOld ? old(data, at: clock.now) : live(data, at: clock.now);
    });
  }

  void failContext(AppError error) {
    when(() => apis.journey.context()).thenAnswer((_) => Future.error(error));
  }

  void answerPredictions({bool isOld = false}) {
    final data = PredictionsCurrent.fromJson(sampleBody(_synPredictions));
    when(() => apis.predictions.current())
        .thenAnswer((_) async => isOld ? old(data) : live(data));
  }

  void answerReal() {
    answerEstimate(kJourneyEstimateReal);
    answerContext(kJourneyContextReal);
  }

  void answerDemo() {
    answerEstimate(kJourneyEstimateDemo);
    answerContext(kJourneyContextDemo);
  }

  /// How often the estimate was requested for one journey since the last
  /// check.
  void verifyEstimate(
    String crossing,
    String direction,
    String travelMode, {
    int times = 1,
  }) {
    verify(
      () => apis.journey.estimate(
        crossing: crossing,
        direction: direction,
        travelMode: travelMode,
      ),
    ).called(times);
  }

  void verifyNoEstimate() {
    verifyNever(
      () => apis.journey.estimate(
        crossing: any(named: 'crossing'),
        direction: any(named: 'direction'),
        travelMode: any(named: 'travelMode'),
      ),
    );
  }

  /// Pumps Home alone at 360 x 740 with [stored] as the saved selection
  /// (null = a first run, nothing stored).
  Future<MemoryKeyValueStore> pumpHome(
    WidgetTester tester, {
    Size size = const Size(360, 740),
    String? stored = _o1,
    FakeLocalNotifier? notifier,
    List<Override> extra = const [],
    Widget screen = const HomeScreen(),
  }) async {
    _setView(tester, size);
    final store = MemoryKeyValueStore();
    if (stored != null) {
      store.values[kJourneySelectionKey] = stored;
    }
    await pumpScreen(
      tester,
      screen: screen,
      location: AppRoutes.home,
      apis: apis,
      clock: clock,
      notifier: notifier,
      keyValues: store,
      extra: extra,
    );
    await _settle(tester);
    return store;
  }

  ProviderContainer containerOf(WidgetTester tester) =>
      ProviderScope.containerOf(
        tester.element(find.byType(HomeScreen, skipOffstage: false)),
      );

  // -------------------------------------------------------------------
  // The owner's scenarios O1 to O4 and the contract's S1 to S4.
  // -------------------------------------------------------------------
  group('journeys (S1 to S4, O1 to O4)', () {
    testWidgets('S1 O1 real data, Car, Singapore to Malaysia, Woodlands and '
        'BSI: level pills, "Measured" only on Woodlands, the total not '
        'available, the chart of levels, no demo notice', (tester) async {
      answerReal();
      await pumpHome(tester);

      expect(
        _text(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Woodlands and BSI',
      );
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');

      // The Singapore card: the measured level as a large pill.
      const sg = 'home.leg.WOODLANDS';
      expect(_text(tester, '$sg.title'), 'Woodlands (Singapore)');
      expect(tester.widget(_key('$sg.figure')), isA<LevelFigure>());
      expect(_in('$sg.figure', find.text('Heavy')), findsOneWidget);
      expect(_in('$sg.badge', find.text('Measured')), findsOneWidget);
      expect(_text(tester, '$sg.sub'), 'Wait: no estimate yet');
      expect(_text(tester, '$sg.time'), 'Level measured 14:02');

      // The Malaysian card: the copied level, an estimate. Never "Measured".
      const my = 'home.leg.JB_CIQ';
      expect(_text(tester, '$my.title'), 'Johor Bahru CIQ (BSI)');
      expect(tester.widget(_key('$my.figure')), isA<LevelFigure>());
      expect(_in('$my.figure', find.text('Heavy')), findsOneWidget);
      expect(_in('$my.badge', find.text('Estimate')), findsOneWidget);
      expect(_text(tester, '$my.sub'), 'No estimate yet');
      expect(_text(tester, '$my.time'), 'From Woodlands 14:02');
      for (final text in _textsIn(tester, _key(my))) {
        expect(text.toLowerCase().contains('measured'), isFalse, reason: text);
      }
      // Travel order: the Singapore card is on the left.
      expect(
        tester.getTopLeft(_key(sg)).dx,
        lessThan(tester.getTopLeft(_key(my)).dx),
      );

      // The total: words and the reason, never a number.
      expect(find.text('Total Estimated Waiting Time'), findsOneWidget);
      expect(_text(tester, 'home.total.value'), 'Not available');
      expect(
        _text(tester, 'home.total.reason'),
        'No waiting-time estimate for the Malaysian side yet.',
      );

      // Title rule: above levels the chart is "Congestion Forecast".
      expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
      expect(_text(tester, 'home.chart.sub'), 'No waiting-time estimate yet');
      expect(find.text('Waiting Time Forecast'), findsNothing);
      expect(_key('home.chart.note'), findsNothing);
      expect(_text(tester, 'home.chart.made'), 'Forecast made 14:03');

      expect(_text(tester, 'home.updated'), 'Received 14:05');
      expectNoDemoNotice(tester);
      expect(_key('banner.old'), findsNothing);
      // No minutes exist in this answer: none is shown, and no zero.
      _expectNoMinutesAndNoZero(_homeTexts(tester));
      expect(find.textContaining('journey time'), findsNothing);
      expect(find.textContaining('score'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('S2 O1 demonstration data, the same journey: minutes on '
        'Woodlands as a model estimate with the measured time, a level on '
        'BSI, the total not available, the chart of minutes with one line, '
        'the demo notice pinned', (tester) async {
      answerDemo();
      await pumpHome(tester);

      const sg = 'home.leg.WOODLANDS';
      // MADE-UP value of the sample, shown as the API gave it.
      expect(_text(tester, '$sg.figure'), '16.6 min');
      expect(tester.widget(_key('$sg.badge')), isA<LevelChip>());
      expect(_in('$sg.badge', find.text('Congestion: Heavy')), findsOneWidget);
      expect(
        _text(tester, '$sg.sub'),
        'Model estimate, confidence: Unavailable',
      );
      expect(_text(tester, '$sg.time'), 'Level measured 14:02');
      // The range is not on the card.
      expect(_in(sg, find.textContaining('8.7')), findsNothing);

      const my = 'home.leg.JB_CIQ';
      expect(tester.widget(_key('$my.figure')), isA<LevelFigure>());
      expect(_in('$my.figure', find.text('Heavy')), findsOneWidget);
      expect(_in('$my.badge', find.text('Estimate')), findsOneWidget);
      expect(_text(tester, '$my.sub'), 'No estimate yet');
      expect(_text(tester, '$my.time'), 'From Woodlands 14:02');
      _expectNoMinutesAndNoZero(_textsIn(tester, _key(my)));

      // D1: the Malaysian side has no minutes, so no total.
      expect(_text(tester, 'home.total.value'), 'Not available');
      expect(
        _text(tester, 'home.total.reason'),
        'No waiting-time estimate for the Malaysian side yet.',
      );

      expect(_text(tester, 'home.chart.title'), 'Waiting Time Forecast');
      expect(_key('home.chart.sub'), findsNothing);
      expect(_lines(tester), hasLength(1));
      expect(_text(tester, 'home.chart.legend.WOODLANDS'), 'Woodlands');
      expect(_text(tester, 'home.chart.legend.JB_CIQ'), 'BSI: no estimate');
      expect(_key('home.chart.legend.measured'), findsNothing);
      expect(_key('home.chart.legend.forecast'), findsNothing);
      expect(_text(tester, 'home.chart.note'), 'Minutes are model estimates.');

      expectDemoNoticePinned(tester);
      expect(tester.takeException(), isNull);
    });

    testWidgets('S3 S4 O2 Motorcycle, Malaysia to Singapore, Woodlands and '
        'BSI: the Malaysian card is on the left, no minutes anywhere on the '
        'demonstration sample, "estimated for cars only"', (tester) async {
      answerDemo();
      await pumpHome(tester, stored: _o2);

      expect(
        _text(tester, 'journey.summary'),
        'Motorcycle, Malaysia to Singapore, BSI and Woodlands',
      );
      verifyEstimate('CAUSEWAY', 'MY_TO_SG', 'motorcycle');
      const sg = 'home.leg.WOODLANDS';
      const my = 'home.leg.JB_CIQ';
      // Travel order: the checkpoint of the country you leave comes first.
      expect(
        tester.getTopLeft(_key(my)).dx,
        lessThan(tester.getTopLeft(_key(sg)).dx),
      );
      expect(tester.widget(_key('$sg.figure')), isA<LevelFigure>());
      expect(_in('$sg.badge', find.text('Measured')), findsOneWidget);
      expect(_text(tester, '$sg.sub'), 'Wait: estimated for cars only');
      expect(_text(tester, '$sg.time'), 'Level measured 14:02');
      expect(_in('$my.badge', find.text('Estimate')), findsOneWidget);
      expect(_text(tester, '$my.sub'), 'No estimate yet');
      expect(_text(tester, '$my.time'), 'From Woodlands 14:02');

      expect(_text(tester, 'home.total.value'), 'Not available');
      expect(
        _text(tester, 'home.total.reason'),
        'Waiting times are estimated for cars only.',
      );
      // No minutes at all: the chart shows levels under a level title.
      expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
      expect(find.text('Waiting Time Forecast'), findsNothing);
      _expectNoMinutesAndNoZero(_homeTexts(tester));
      expectDemoNoticePinned(tester);
      expect(tester.takeException(), isNull);
    });

    testWidgets('O3 Car, Singapore to Malaysia, Tuas and KSAB: the request '
        'and both cards are those of the second crossing (demonstration and '
        'real data)', (tester) async {
      answerDemo();
      await pumpHome(tester, stored: _o3);

      expect(
        _text(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Tuas and KSAB',
      );
      verifyEstimate('SECOND_LINK', 'SG_TO_MY', 'car');
      const sg = 'home.leg.TUAS';
      const my = 'home.leg.SECOND_LINK';
      expect(_text(tester, '$sg.title'), 'Tuas (Singapore)');
      expect(_text(tester, '$sg.figure'), '16.6 min');
      expect(
        _text(tester, '$sg.sub'),
        'Model estimate, confidence: Unavailable',
      );
      expect(_text(tester, '$my.title'), 'Sultan Abu Bakar Complex (KSAB)');
      expect(_in('$my.badge', find.text('Estimate')), findsOneWidget);
      expect(_text(tester, '$my.time'), 'From Tuas 14:02');
      expect(
        tester.getTopLeft(_key(sg)).dx,
        lessThan(tester.getTopLeft(_key(my)).dx),
      );
      expect(_key('home.leg.WOODLANDS'), findsNothing);
      expect(_key('home.leg.JB_CIQ'), findsNothing);
      expect(_text(tester, 'home.chart.legend.TUAS'), 'Tuas');
      expect(
        _text(tester, 'home.chart.legend.SECOND_LINK'),
        'KSAB: no estimate',
      );
      expect(tester.takeException(), isNull);

      // The same journey on real data: levels only.
      answerReal();
      await _pullToRefresh(tester);
      expect(tester.widget(_key('$sg.figure')), isA<LevelFigure>());
      expect(_in('$sg.badge', find.text('Measured')), findsOneWidget);
      expect(
        _text(tester, 'home.chart.legend.SECOND_LINK'),
        'KSAB (estimate, copied from Tuas)',
      );
      expect(_tooltip(tester, 0), contains('Tuas, measured 14:02: Heavy'));
      expect(
        _tooltip(tester, 0),
        contains('KSAB, now: Heavy (estimate, copied from Tuas)'),
      );
      expectNoDemoNotice(tester);
      expect(tester.takeException(), isNull);
    });

    testWidgets('O4 S4 Motorcycle, Malaysia to Singapore, Tuas and KSAB: KSAB '
        'on the left, no minutes, "estimated for cars only"', (tester) async {
      answerDemo();
      await pumpHome(tester, stored: _o4);

      expect(
        _text(tester, 'journey.summary'),
        'Motorcycle, Malaysia to Singapore, KSAB and Tuas',
      );
      verifyEstimate('SECOND_LINK', 'MY_TO_SG', 'motorcycle');
      const sg = 'home.leg.TUAS';
      const my = 'home.leg.SECOND_LINK';
      expect(
        tester.getTopLeft(_key(my)).dx,
        lessThan(tester.getTopLeft(_key(sg)).dx),
      );
      expect(_text(tester, '$sg.sub'), 'Wait: estimated for cars only');
      expect(_in('$sg.badge', find.text('Measured')), findsOneWidget);
      expect(_text(tester, '$my.time'), 'From Tuas 14:02');
      for (final text in _textsIn(tester, _key(my))) {
        expect(text.toLowerCase().contains('measured'), isFalse, reason: text);
      }
      expect(
        _text(tester, 'home.total.reason'),
        'Waiting times are estimated for cars only.',
      );
      expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
      _expectNoMinutesAndNoZero(_homeTexts(tester));
      expect(tester.takeException(), isNull);
    });

    testWidgets('S4 Bus: a car value is never shown for another vehicle, '
        'also when a MADE-UP wrong answer carries car minutes and a total', (
      tester,
    ) async {
      // MADE-UP wrong answer: it echoes "bus" but keeps the car minutes of
      // the demonstration sample and gives a total. The app must not show
      // them.
      when(
        () => apis.journey.estimate(
          crossing: any(named: 'crossing'),
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      ).thenAnswer((_) async {
        final body = editedSample(kJourneyEstimateDemo, (b) {
          b['travel_mode'] = 'bus';
          final total = (b['totals'] as List)[0] as Map<String, dynamic>;
          total['total_wait_minutes'] = 38.2;
          total['total_unavailable_reason'] = null;
        });
        return live(JourneyEstimate.fromJson(body), at: clock.now);
      });
      answerContext(kJourneyContextDemo);
      await pumpHome(tester, stored: 'bus|SG_TO_MY|CAUSEWAY');

      expect(
        _text(tester, 'journey.summary'),
        'Bus, Singapore to Malaysia, Woodlands and BSI',
      );
      const sg = 'home.leg.WOODLANDS';
      expect(tester.widget(_key('$sg.figure')), isA<LevelFigure>());
      expect(_text(tester, '$sg.sub'), 'Wait: estimated for cars only');
      expect(_text(tester, 'home.total.value'), 'Not available');
      expect(
        _text(tester, 'home.total.reason'),
        'Waiting times are estimated for cars only.',
      );
      expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
      expect(find.textContaining('16.6'), findsNothing);
      expect(find.textContaining('38.2'), findsNothing);
      _expectNoMinutesAndNoZero(_homeTexts(tester));
      for (var i = 0; i < 4; i++) {
        expect(_minutesFigure.hasMatch(_tooltip(tester, i)), isFalse);
      }
    });

    for (final sample in const [kJourneyEstimateReal, kJourneyEstimateDemo]) {
      final data = sample == kJourneyEstimateReal
          ? 'real data, levels only'
          : 'demonstration data, minutes';
      testWidgets('S1 a provisional measured level (MADE-UP, $data): the '
          'provisional label stands on the Woodlands card, both cards are '
          'laid out side by side and nothing overflows', (tester) async {
        // MADE-UP: the measured level of every leg comes from provisional
        // detector thresholds.
        answerEstimate(
          sample,
          edit: (body) {
            for (final leg in body['legs'] as List) {
              ((leg as Map<String, dynamic>)['measured']
                      as Map<String, dynamic>)['level_is_provisional'] =
                  true;
            }
          },
        );
        answerContext(kJourneyContextReal);
        await pumpHome(tester);

        // The two cards stand in a row of equal height. The label must not
        // break that row (it did while it was built with a LayoutBuilder).
        expect(tester.takeException(), isNull);
        const sg = 'home.leg.WOODLANDS';
        const my = 'home.leg.JB_CIQ';
        expect(
          _in(
            '$sg.provisional',
            find.text(
              'Provisional level (from provisional detector thresholds)',
            ),
          ),
          findsOneWidget,
        );
        final left = tester.getRect(_key(sg));
        final right = tester.getRect(_key(my));
        expect(left.right, lessThan(right.left));
        expect(left.height, greaterThan(100));
        expect(left.height, right.height);
        // The sub line and the time of the measurement stay on the card.
        expect(_key('$sg.sub'), findsOneWidget);
        expect(_text(tester, '$sg.time'), 'Level measured 14:02');
        expect(_text(tester, '$my.time'), 'From Woodlands 14:02');
        // The total and the chart follow the cards.
        expect(_key('home.total'), findsOneWidget);
        expect(_key('home.chart'), findsOneWidget);

        await scrollListToEnd(tester);
        expect(tester.takeException(), isNull);
      });
    }
  });

  // -------------------------------------------------------------------
  // Dropdown changes and the selection rule (S3, FB-17).
  // -------------------------------------------------------------------
  group('dropdown changes and the selection rule (S3, FB-17)', () {
    /// What Home shows while the dropdowns differ from the journey that was
    /// last checked (review findings R0, R11, R27, L1): one line of words in
    /// place of the cards, the total and the chart. No figure of the other
    /// journey stays: no minutes, no level word, no chart, no "Received".
    void expectPendingHint(WidgetTester tester) {
      expect(
        _text(tester, 'home.pendingSelection'),
        'Press Check Waiting Time to see this journey.',
      );
      expect(find.byType(CheckpointWaitingCard), findsNothing);
      expect(_key('home.total'), findsNothing);
      expect(_key('home.chart'), findsNothing);
      expect(find.byType(LineChart), findsNothing);
      expect(find.text('Total Estimated Waiting Time'), findsNothing);
      expect(find.text('Waiting Time Forecast'), findsNothing);
      expect(find.text('Congestion Forecast'), findsNothing);
      // Nothing is loading and nothing failed for the journey in the
      // dropdowns: no skeleton, no error panel.
      expect(_key('home.loading'), findsNothing);
      expect(_key('home.estimateError'), findsNothing);
      // The time the hidden answer was received is not shown either.
      expect(_key('home.updated'), findsNothing);
      for (final text in _homeTexts(tester)) {
        expect(_minutesFigure.hasMatch(text), isFalse, reason: text);
        expect(text, isNot(contains('Model estimate')), reason: text);
        expect(text, isNot(contains('measured')), reason: text);
      }
      for (final word in _levelWords) {
        expect(find.text(word), findsNothing, reason: word);
      }
    }

    testWidgets('S3 dropdown change: choosing Tuas sets KSAB, the request '
        'uses the other crossing only after "Check Waiting Time", and the '
        'Woodlands figures are gone', (tester) async {
      answerDemo();
      final store = await pumpHome(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      expect(_key('home.leg.WOODLANDS'), findsOneWidget);

      await _tap(tester, 'journey.change');
      await _settle(tester);
      expect(_key('journey.summary'), findsNothing);
      // "Change" alone changes nothing: the dropdowns show the journey of
      // the figures, so the figures stay.
      expect(_key('home.leg.WOODLANDS'), findsOneWidget);
      expect(_key('home.pendingSelection'), findsNothing);
      await _choose(tester, 'journey.sg', 'Tuas');
      // The two checkpoint dropdowns are one value, the crossing.
      expect(_in('journey.my', find.text('KSAB')), findsOneWidget);
      expect(_in('journey.sg', find.text('Tuas')), findsOneWidget);
      // The draft is not the selection yet: nothing was requested or saved.
      verifyNoEstimate();
      expect(store.values[kJourneySelectionKey], _o1);
      // CHANGED after the review (R0, R11, R27, L1; this test pinned the
      // opposite before): the Woodlands answer does not stay on the screen
      // under dropdowns that read Tuas and KSAB. One line says what to do.
      expect(_key('home.leg.WOODLANDS'), findsNothing);
      expect(_key('home.leg.JB_CIQ'), findsNothing);
      expectPendingHint(tester);

      await _tap(tester, 'journey.check');
      await _settle(tester);
      verifyEstimate('SECOND_LINK', 'SG_TO_MY', 'car');
      expect(store.values[kJourneySelectionKey], _o3);
      // Folded again, with the new journey.
      expect(
        _text(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Tuas and KSAB',
      );
      expect(_key('journey.mode'), findsNothing);
      expect(_key('home.leg.TUAS'), findsOneWidget);
      expect(_key('home.leg.SECOND_LINK'), findsOneWidget);
      expect(_key('home.leg.WOODLANDS'), findsNothing);
      expect(_key('home.leg.JB_CIQ'), findsNothing);
      expect(_key('home.pendingSelection'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('R0 L1 the vehicle is changed in the dropdowns and the '
        'button is not pressed: no car minutes stay under "Motorcycle" or '
        '"Bus"; set back to "Car" the answer returns without a request', (
      tester,
    ) async {
      // The demonstration estimate (car minutes) with the real context, so
      // the estimate is the only demonstration answer on the screen.
      answerEstimate(kJourneyEstimateDemo);
      answerContext(kJourneyContextReal);
      final store = await pumpHome(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
      expect(_text(tester, 'home.chart.title'), 'Waiting Time Forecast');
      expect(_text(tester, 'home.updated'), 'Received 14:05');
      expectDemoNoticePinned(tester);

      await _tap(tester, 'journey.change');
      await _settle(tester);
      for (final vehicle in const ['Motorcycle', 'Bus']) {
        await _choose(tester, 'journey.mode', vehicle);
        expect(_in('journey.mode', find.text(vehicle)), findsOneWidget);

        // Rule (car values never appear for motorcycle or bus): nothing of
        // the car answer is left under the panel that reads another
        // vehicle.
        expectPendingHint(tester);
        expect(find.textContaining('16.6'), findsNothing);
        // The demonstration notice follows what is shown: no demonstration
        // figure is on the screen now.
        expectNoDemoNotice(tester);
        // Nothing was requested or saved for the draft.
        verifyNoEstimate();
        expect(store.values[kJourneySelectionKey], _o1);
      }

      // Back to the vehicle of the journey that was checked: its answer is
      // shown again, with its notice, and no request was needed.
      await _choose(tester, 'journey.mode', 'Car');
      expect(_key('home.pendingSelection'), findsNothing);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
      expect(_key('home.total'), findsOneWidget);
      expect(_text(tester, 'home.chart.title'), 'Waiting Time Forecast');
      expect(_text(tester, 'home.updated'), 'Received 14:05');
      expectDemoNoticePinned(tester);
      verifyNoEstimate();
      expect(tester.takeException(), isNull);
    });

    testWidgets('R11 the direction is changed in the dropdowns and the '
        'button is not pressed: the figures of the other direction are not '
        'shown; the press loads the new direction', (tester) async {
      answerDemo();
      final store = await pumpHome(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      expect(_key('home.leg.WOODLANDS'), findsOneWidget);

      await _tap(tester, 'journey.change');
      await _settle(tester);
      await _choose(tester, 'journey.direction', 'Malaysia to Singapore');
      expect(
        _in('journey.direction', find.text('Malaysia to Singapore')),
        findsOneWidget,
      );
      // The cards do not name the direction: the Singapore-to-Malaysia
      // figures must not stand under "Malaysia to Singapore".
      expectPendingHint(tester);
      verifyNoEstimate();
      expect(store.values[kJourneySelectionKey], _o1);

      await _tap(tester, 'journey.check');
      await _settle(tester);
      verifyEstimate('CAUSEWAY', 'MY_TO_SG', 'car');
      expect(store.values[kJourneySelectionKey], 'car|MY_TO_SG|CAUSEWAY');
      expect(_key('home.pendingSelection'), findsNothing);
      // Travel order of the new direction: the Malaysian card first.
      expect(
        tester.getTopLeft(_key('home.leg.JB_CIQ')).dx,
        lessThan(tester.getTopLeft(_key('home.leg.WOODLANDS')).dx),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('R27 a first run (nothing stored, the panel is open from '
        'the start): choosing another vehicle hides the default car answer '
        'until the button is pressed', (tester) async {
      answerDemo();
      final store = await pumpHome(tester, stored: null);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      // The default journey stands in the dropdowns and its answer below.
      expect(_key('journey.mode'), findsOneWidget);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
      expect(_key('home.pendingSelection'), findsNothing);

      await _choose(tester, 'journey.mode', 'Motorcycle');
      expectPendingHint(tester);
      expect(find.textContaining('16.6'), findsNothing);
      verifyNoEstimate();
      expect(store.values[kJourneySelectionKey], isNull);

      await _tap(tester, 'journey.check');
      await _settle(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'motorcycle');
      expect(
        store.values[kJourneySelectionKey],
        'motorcycle|SG_TO_MY|CAUSEWAY',
      );
      expect(_key('home.pendingSelection'), findsNothing);
      // The motorcycle answer: no minutes, the cars-only words.
      expect(_text(tester, 'home.leg.WOODLANDS.sub'), contains('cars only'));
      expect(find.textContaining('16.6'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('R0 the banners follow what is shown: the old-data banner '
        'of the checked journey does not stand under dropdowns that read '
        'another journey', (tester) async {
      // MADE-UP: the last answer is a saved one (the request failed).
      answerEstimate(kJourneyEstimateDemo, isOld: true);
      answerContext(kJourneyContextReal);
      await pumpHome(tester);
      expect(find.text(_oldEstimateText), findsOneWidget);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');

      await _tap(tester, 'journey.change');
      await _settle(tester);
      await _choose(tester, 'journey.mode', 'Motorcycle');
      expectPendingHint(tester);
      // The banner belongs to the estimate, which is not on the screen.
      expect(find.text(_oldEstimateText), findsNothing);
      expect(_key('banner.old'), findsNothing);
      expectNoDemoNotice(tester);

      await _choose(tester, 'journey.mode', 'Car');
      expect(find.text(_oldEstimateText), findsOneWidget);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
      expect(tester.takeException(), isNull);
    });

    testWidgets('R0 an error of the checked journey is not shown as the '
        'error of the journey in the dropdowns', (tester) async {
      failEstimate(kNetworkError);
      answerContext(kJourneyContextReal);
      await pumpHome(tester);
      expect(_key('home.estimateError'), findsOneWidget);

      await _tap(tester, 'journey.change');
      await _settle(tester);
      // The same journey in the dropdowns: the error still belongs to it.
      expect(_key('home.estimateError'), findsOneWidget);
      await _choose(tester, 'journey.sg', 'Tuas');
      expectPendingHint(tester);
      expect(find.text(_networkText), findsNothing);

      await _choose(tester, 'journey.sg', 'Woodlands');
      expect(_key('home.pendingSelection'), findsNothing);
      expect(_key('home.estimateError'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('R0 the refresh of the checked journey runs on under a '
        'changed draft, and stays hidden until the draft is set back', (
      tester,
    ) async {
      answerDemo();
      await pumpHome(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');

      await _tap(tester, 'journey.change');
      await _settle(tester);
      await _choose(tester, 'journey.mode', 'Bus');
      expectPendingHint(tester);

      // The refresh timer of the tests is one hour. The draft is never
      // requested; the checked journey is refreshed.
      clock.advance(const Duration(hours: 1));
      await tester.pump(const Duration(hours: 1));
      await _settle(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      expectPendingHint(tester);
      expect(_in('journey.mode', find.text('Bus')), findsOneWidget);

      await _choose(tester, 'journey.mode', 'Car');
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
      // The answer of the refresh, with its own time.
      expect(_text(tester, 'home.updated'), 'Received 15:05');
      expect(tester.takeException(), isNull);
    });

    testWidgets('S3 dropdown change: choosing BSI sets Woodlands again, and '
        'the vehicle and the direction go into the request', (tester) async {
      answerDemo();
      await pumpHome(tester, stored: _o3);
      verifyEstimate('SECOND_LINK', 'SG_TO_MY', 'car');

      await _tap(tester, 'journey.change');
      await _settle(tester);
      await _choose(tester, 'journey.my', 'BSI');
      expect(_in('journey.sg', find.text('Woodlands')), findsOneWidget);
      await _choose(tester, 'journey.mode', 'Motorcycle');
      await _choose(tester, 'journey.direction', 'Malaysia to Singapore');
      await _tap(tester, 'journey.check');
      await _settle(tester);

      verifyEstimate('CAUSEWAY', 'MY_TO_SG', 'motorcycle');
      expect(
        _text(tester, 'journey.summary'),
        'Motorcycle, Malaysia to Singapore, BSI and Woodlands',
      );
      expect(_key('home.leg.TUAS'), findsNothing);
      expect(_text(tester, 'home.leg.WOODLANDS.sub'), contains('cars only'));
      expect(tester.takeException(), isNull);
    });

    testWidgets('FB-17 the selection changed and the request failed: the '
        'error state, never the cards of the other crossing, also not as old '
        'data', (tester) async {
      answerDemo();
      await pumpHome(tester);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');

      // MADE-UP: the server stops answering before the selection changes.
      failEstimate(kNetworkError);
      await _tap(tester, 'journey.change');
      await _settle(tester);
      await _choose(tester, 'journey.sg', 'Tuas');
      await _tap(tester, 'journey.check');
      await _settle(tester);

      expect(_key('home.estimateError'), findsOneWidget);
      expect(
        _in('home.estimateError', find.text(_networkText)),
        findsOneWidget,
      );
      expect(_in('home.estimateError', find.text('Try again')), findsOneWidget);
      // Nothing of the Causeway answer is left under the Tuas selection.
      expect(
        _text(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Tuas and KSAB',
      );
      expect(find.byType(CheckpointWaitingCard), findsNothing);
      expect(find.textContaining('16.6'), findsNothing);
      expect(_key('home.total'), findsNothing);
      expect(_key('home.chart'), findsNothing);
      expect(_key('banner.old'), findsNothing);
      expect(_key('home.updated'), findsNothing);
    });

    testWidgets('FB-17 an answer whose echoed selection differs is not '
        'shown', (tester) async {
      // MADE-UP wrong answer: the Causeway body for every request.
      when(
        () => apis.journey.estimate(
          crossing: any(named: 'crossing'),
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      ).thenAnswer(
        (_) async =>
            live(journeyEstimateSample(kJourneyEstimateDemo), at: clock.now),
      );
      answerContext(kJourneyContextDemo);
      await pumpHome(tester, stored: _o3);

      verifyEstimate('SECOND_LINK', 'SG_TO_MY', 'car');
      expect(_key('home.estimateError'), findsOneWidget);
      expect(
        find.text('The server sent an answer the app cannot read.'),
        findsOneWidget,
      );
      expect(find.byType(CheckpointWaitingCard), findsNothing);
      expect(find.textContaining('16.6'), findsNothing);
      expect(_key('home.loading'), findsNothing);
    });

    testWidgets('FB-17 the selection changes while a request runs: the '
        'answer of the first journey is dropped and one more load follows', (
      tester,
    ) async {
      final first = Completer<Fetched<JourneyEstimate>>();
      when(
        () => apis.journey.estimate(
          crossing: 'CAUSEWAY',
          direction: 'SG_TO_MY',
          travelMode: 'car',
        ),
      ).thenAnswer((_) => first.future);
      when(
        () => apis.journey.estimate(
          crossing: 'SECOND_LINK',
          direction: 'SG_TO_MY',
          travelMode: 'car',
        ),
      ).thenAnswer(
        (_) async => live(
          JourneyEstimate.fromJson(
            journeyVariant(kJourneyEstimateDemo, crossing: 'SECOND_LINK'),
          ),
          at: clock.now,
        ),
      );
      answerContext(kJourneyContextDemo);
      await pumpHome(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      expect(_key('home.loading'), findsOneWidget);

      // Another tab changes the shared selection while the request runs.
      await containerOf(tester)
          .read(journeySelectionProvider.notifier)
          .set(
            const JourneySelection(
              travelMode: 'car',
              direction: 'SG_TO_MY',
              crossing: 'SECOND_LINK',
            ),
          );
      await _settle(tester);
      expect(_key('home.loading'), findsOneWidget);
      expect(find.byType(CheckpointWaitingCard), findsNothing);

      first.complete(
        live(journeyEstimateSample(kJourneyEstimateDemo), at: clock.now),
      );
      await _settle(tester);
      verifyEstimate('SECOND_LINK', 'SG_TO_MY', 'car');
      expect(_key('home.leg.TUAS'), findsOneWidget);
      expect(_key('home.leg.WOODLANDS'), findsNothing);
      expect(_key('home.leg.JB_CIQ'), findsNothing);
      expect(
        _text(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Tuas and KSAB',
      );
    });

    testWidgets('FB-17 the selection changed on another tab while Home was '
        'hidden: no request while hidden, and the new journey when Home is '
        'shown again', (tester) async {
      answerDemo();
      final visible = ValueNotifier<bool>(true);
      addTearDown(visible.dispose);
      await pumpHome(tester, screen: _HideableHome(visible));
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      expect(_key('home.leg.WOODLANDS'), findsOneWidget);

      visible.value = false;
      await _settle(tester);
      await containerOf(tester)
          .read(journeySelectionProvider.notifier)
          .set(
            const JourneySelection(
              travelMode: 'motorcycle',
              direction: 'MY_TO_SG',
              crossing: 'SECOND_LINK',
            ),
          );
      await _settle(tester);
      await tester.pump(const Duration(seconds: 5));
      // A hidden tab sends nothing.
      verifyNoEstimate();

      visible.value = true;
      await _settle(tester);
      verifyEstimate('SECOND_LINK', 'MY_TO_SG', 'motorcycle');
      verifyNoEstimate();
      expect(
        _text(tester, 'journey.summary'),
        'Motorcycle, Malaysia to Singapore, KSAB and Tuas',
      );
      expect(_key('home.leg.TUAS'), findsOneWidget);
      expect(_key('home.leg.SECOND_LINK'), findsOneWidget);
      expect(_key('home.leg.WOODLANDS'), findsNothing);
      expect(find.textContaining('16.6'), findsNothing);
    });

    testWidgets('a first run (nothing stored): no request before the store '
        'has been read, then the expanded panel with the default journey; '
        '"Check Waiting Time" stores the selection and folds the panel', (
      tester,
    ) async {
      answerDemo();
      answerPredictions();
      final slow = _SlowStore();
      await pumpHome(
        tester,
        stored: null,
        extra: [keyValueStoreProvider.overrideWithValue(slow)],
      );

      // The stored selection is not read yet: placeholders, no request.
      expect(tester.widget(_key('home.selection')), isA<SkeletonBox>());
      expect(_key('home.loading'), findsOneWidget);
      verifyNoEstimate();
      verifyNever(() => apis.journey.context());
      verifyNever(() => apis.predictions.current());
      verifyNever(() => apis.traffic.current());
      _expectNoMinutesAndNoZero(_homeTexts(tester));

      slow.read.complete(null);
      await _settle(tester);
      // Nothing was stored: the default journey, the panel expanded.
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      verify(() => apis.journey.context()).called(1);
      verify(() => apis.predictions.current()).called(1);
      for (final key in [
        'journey.mode',
        'journey.direction',
        'journey.sg',
        'journey.my',
        'journey.check',
      ]) {
        expect(_key(key), findsOneWidget, reason: key);
      }
      expect(_key('journey.summary'), findsNothing);
      expect(
        _in('journey.check', find.text('Check Waiting Time')),
        findsOneWidget,
      );
      expect(slow.written, isEmpty);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');

      // Never dead: with the unchanged draft it loads again and folds.
      await _tap(tester, 'journey.check');
      await _settle(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      expect(slow.written[kJourneySelectionKey], _o1);
      expect(
        _text(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Woodlands and BSI',
      );
      expect(_key('journey.mode'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('while the estimate loads the button is disabled and shows a '
        'spinner; it is enabled again when the answer is there', (
      tester,
    ) async {
      final answer = Completer<Fetched<JourneyEstimate>>();
      when(
        () => apis.journey.estimate(
          crossing: any(named: 'crossing'),
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      ).thenAnswer((_) => answer.future);
      answerContext(kJourneyContextReal);
      await pumpHome(tester, stored: null);

      expect(_key('journey.check.busy'), findsOneWidget);
      expect(
        tester.widget<FilledButton>(_key('journey.check')).onPressed,
        isNull,
      );
      answer.complete(
        live(journeyEstimateSample(kJourneyEstimateReal), at: clock.now),
      );
      await _settle(tester);
      expect(_key('journey.check.busy'), findsNothing);
      expect(
        tester.widget<FilledButton>(_key('journey.check')).onPressed,
        isNotNull,
      );
    });
  });

  // -------------------------------------------------------------------
  // O5, O6 and the states of S5.
  // -------------------------------------------------------------------
  group('missing data, horizons and failures (O5, O6, S5)', () {
    /// MADE-UP: an answer of a server that has nothing for this journey: no
    /// measured level, no forecast and no model.
    void emptyEstimate(Map<String, dynamic> body) {
      body['serving_model'] = null;
      for (final leg in (body['legs'] as List).cast<Map<String, dynamic>>()) {
        final measured = leg['measured'] as Map<String, dynamic>;
        measured['congestion_level'] = null;
        measured['level_is_provisional'] = false;
        measured['level_unavailable_reason'] = 'no_recent_data';
        measured['observed_at'] = null;
        leg['forecast_status'] = 'no_forecast_yet';
        leg['forecast_generated_at'] = null;
        leg['forecast_age_seconds'] = null;
        leg['horizons'] = <Object>[];
      }
      for (final total
          in (body['totals'] as List).cast<Map<String, dynamic>>()) {
        total['total_wait_minutes'] = null;
        total['total_unavailable_reason'] = 'leg_unavailable';
      }
    }

    /// MADE-UP: no weather row and no loaded calendar.
    void emptyContext(Map<String, dynamic> body) {
      for (final holiday
          in (body['holidays'] as List).cast<Map<String, dynamic>>()) {
        holiday['is_public_holiday'] = null;
        holiday['holiday_names'] = <Object>[];
        holiday['sources'] = <Object>[];
        holiday['is_school_holiday'] = null;
        holiday['school_holiday_names'] = <Object>[];
      }
    }

    testWidgets('O5 insufficient data, empty database: every missing value is '
        'words ("No data", "Not available", "No forecast yet.", "not '
        'available", "not loaded"), never 0 and never an invented number', (
      tester,
    ) async {
      answerEstimate(kJourneyEstimateReal, edit: emptyEstimate);
      answerContext(kJourneyContextDemo, edit: emptyContext);
      await pumpHome(tester);

      for (final leg in ['home.leg.WOODLANDS', 'home.leg.JB_CIQ']) {
        expect(_text(tester, '$leg.figure'), 'No data', reason: leg);
        expect(_key('$leg.badge'), findsNothing, reason: leg);
        expect(
          _text(tester, '$leg.sub'),
          'No level: no recent camera data',
          reason: leg,
        );
        expect(_text(tester, '$leg.time'), 'No recent camera data');
      }
      expect(find.byType(LevelFigure), findsNothing);
      expect(_text(tester, 'home.total.value'), 'Not available');
      expect(
        _text(tester, 'home.total.reason'),
        'A checkpoint has no current forecast.',
      );
      expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
      expect(_text(tester, 'home.chart.empty'), 'No forecast yet.');
      expect(find.byType(LineChart), findsNothing);
      expect(_key('home.chart.made'), findsNothing);
      expect(
        _text(tester, 'home.context.weather.SG'),
        'Singapore weather: not available',
      );
      expect(
        _text(tester, 'home.context.weather.JB'),
        'Johor Bahru weather: not available',
      );
      expect(
        _text(tester, 'home.context.holiday.SG'),
        'Holiday calendar not loaded (Singapore)',
      );
      expect(
        _text(tester, 'home.context.holiday.MY'),
        'Holiday calendar not loaded (Johor)',
      );
      expect(find.text('No public holiday today'), findsNothing);
      expect(
        _text(tester, 'home.context.school.SG'),
        'School calendar not loaded (Singapore)',
      );
      _expectNoMinutesAndNoZero(_homeTexts(tester));
      for (final word in _levelWords) {
        expect(find.text(word), findsNothing, reason: word);
      }
      expect(tester.takeException(), isNull);
    });

    testWidgets('O5 real data today: "No estimate yet" and "Wait: no estimate '
        'yet" stand where minutes are missing, and the total is "Not '
        'available"', (tester) async {
      answerReal();
      await pumpHome(tester);

      expect(find.text('Wait: no estimate yet'), findsOneWidget);
      expect(find.text('No estimate yet'), findsOneWidget);
      expect(find.text('Not available'), findsOneWidget);
      expect(find.text('No waiting-time estimate yet'), findsOneWidget);
      _expectNoMinutesAndNoZero(_homeTexts(tester));
    });

    testWidgets('O6 the forecast horizons now, +30, +60 and +120 on '
        'demonstration data: four points of minutes, each a hollow model '
        'estimate with its range in the tooltip', (tester) async {
      answerDemo();
      await pumpHome(tester);

      for (final label in ['Now', '+30', '+60', '+120']) {
        expect(_in('home.chart.plot', find.text(label)), findsOneWidget);
      }
      final line = _lines(tester).single;
      // MADE-UP values of the sample, drawn as the API gave them.
      expect([for (final spot in line.spots) spot.y], [16.6, 18.0, 22.4, 25.1]);
      expect([for (final spot in line.spots) spot.x], [0, 1, 2, 3]);
      // Every point is a model estimate: hollow dots, dashed segments.
      expect(line.dashArray, isNotNull);
      for (var i = 0; i < 4; i++) {
        expect(_dotIsFilled(line, i), isFalse, reason: 'point $i');
      }
      expect(
        _tooltip(tester, 0),
        'Woodlands, now: 16.6 min (model estimate, range 8.7 to 24.5), '
        'Moderate\n'
        'BSI, now: Moderate (estimate, copied from Woodlands)',
      );
      expect(
        _tooltip(tester, 1),
        'Woodlands, +30 (14:25): 18.0 min (model estimate, range 9.5 to '
        '26.5), Moderate\n'
        'BSI, +30 (14:25): Moderate (estimate, copied from Woodlands)',
      );
      expect(
        _tooltip(tester, 2),
        'Woodlands, +60 (14:55): 22.4 min (model estimate, range 12.0 to '
        '32.8), Heavy\n'
        'BSI, +60 (14:55): Heavy (estimate, copied from Woodlands)',
      );
      expect(
        _tooltip(tester, 3),
        'Woodlands, +120 (15:55): 25.1 min (model estimate, range 13.9 to '
        '36.3), Heavy\n'
        'BSI, +120 (15:55): Heavy (estimate, copied from Woodlands)',
      );
      // No "measured" in minutes mode.
      for (var i = 0; i < 4; i++) {
        expect(_tooltip(tester, i).toLowerCase(), isNot(contains('measured')));
      }
      // A touch on the chart shows the tooltip without an error.
      await tester.ensureVisible(_key('home.chart.plot'));
      await tester.pump();
      await tester.tapAt(tester.getCenter(_key('home.chart.plot')));
      await tester.pump();
      expect(tester.takeException(), isNull);
    });

    testWidgets('O6 the forecast horizons now, +30, +60 and +120 on real '
        'data: the measured level now (the only filled dot) and three '
        'forecast levels, both checkpoints at every point', (tester) async {
      answerReal();
      await pumpHome(tester);

      for (final label in ['Now', '+30', '+60', '+120']) {
        expect(_in('home.chart.plot', find.text(label)), findsOneWidget);
      }
      // Four named rows, no number on the level axis.
      for (final word in _levelWords) {
        expect(_in('home.chart.plot', find.text(word)), findsOneWidget);
      }
      final lines = _lines(tester);
      expect(lines, hasLength(2));
      // The leg without cameras is drawn first, wide; the camera leg on top.
      final my = lines[0];
      final sg = lines[1];
      expect(my.barWidth, 6);
      expect(sg.barWidth, 2);
      // Equal levels: both legs are in the chart at every point.
      expect([for (final spot in sg.spots) spot.y], [3, 3, 2, 2]);
      expect([for (final spot in my.spots) spot.y], [3, 3, 2, 2]);
      expect(_dotIsFilled(sg, 0), isTrue);
      for (var i = 1; i < 4; i++) {
        expect(_dotIsFilled(sg, i), isFalse, reason: 'Woodlands point $i');
      }
      for (var i = 0; i < 4; i++) {
        expect(_dotIsFilled(my, i), isFalse, reason: 'BSI point $i');
      }
      expect(
        _tooltip(tester, 0),
        'Woodlands, measured 14:02: Heavy\n'
        'BSI, now: Heavy (estimate, copied from Woodlands)',
      );
      expect(
        _tooltip(tester, 1),
        'Woodlands, +30 (14:25): Heavy (forecast)\n'
        'BSI, +30 (14:25): Heavy (estimate, copied from Woodlands)',
      );
      expect(
        _tooltip(tester, 2),
        'Woodlands, +60 (14:55): Moderate (forecast)\n'
        'BSI, +60 (14:55): Moderate (estimate, copied from Woodlands)',
      );
      expect(
        _tooltip(tester, 3),
        'Woodlands, +120 (15:55): Moderate (forecast)\n'
        'BSI, +120 (15:55): Moderate (estimate, copied from Woodlands)',
      );
      expect(_text(tester, 'home.chart.legend.WOODLANDS'), 'Woodlands');
      expect(
        _text(tester, 'home.chart.legend.JB_CIQ'),
        'BSI (estimate, copied from Woodlands)',
      );
      expect(_text(tester, 'home.chart.legend.measured'), 'Measured');
      expect(_text(tester, 'home.chart.legend.forecast'), 'Forecast');
    });

    testWidgets('S5 API disconnection: the error panel with "Try again", the '
        'panel still usable, the context line in words; "Try again" loads', (
      tester,
    ) async {
      failEstimate(kNetworkError);
      failContext(kNetworkError);
      when(() => apis.predictions.current())
          .thenAnswer((_) => Future.error(kNetworkError));
      await pumpHome(tester);

      expect(_key('home.estimateError'), findsOneWidget);
      expect(
        _in('home.estimateError', find.text(_networkText)),
        findsOneWidget,
      );
      expect(_in('home.estimateError', find.text('Try again')), findsOneWidget);
      expect(find.byType(CheckpointWaitingCard), findsNothing);
      expect(_key('home.total'), findsNothing);
      expect(_key('home.chart'), findsNothing);
      expect(_key('home.loading'), findsNothing);
      expect(
        _text(tester, 'home.contextError'),
        'Weather and holidays: not available',
      );
      // A failed predictions call shows nothing: one error text only.
      expect(find.text(_networkText), findsOneWidget);
      expectNoDemoNotice(tester);
      _expectNoMinutesAndNoZero(_homeTexts(tester));
      // The rest of the screen is still there and usable.
      expect(
        _in('home.heading', find.text('Where are you heading?')),
        findsOneWidget,
      );
      for (final key in [
        'journey.summary',
        'journey.change',
        'home.openMap',
        'home.openPredictions',
        'home.openOverview',
        'home.about',
        'footer.attribution',
      ]) {
        expect(_key(key), findsOneWidget, reason: key);
      }
      await _tap(tester, 'journey.change');
      await _settle(tester);
      expect(_key('journey.mode'), findsOneWidget);
      expect(_key('journey.check'), findsOneWidget);

      // The server is back: "Try again" is not a dead button.
      answerReal();
      await _tap(tester, 'state.retry');
      await _settle(tester);
      expect(_key('home.estimateError'), findsNothing);
      expect(_key('home.leg.WOODLANDS'), findsOneWidget);
      expect(_key('home.context'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('S5 a failed refresh keeps the answer of the same selection '
        'as old data: the old-data banner and the old values with their own '
        'time', (tester) async {
      answerDemo();
      await pumpHome(tester);
      expect(_key('banner.old'), findsNothing);

      // MADE-UP: the server stops answering 7 minutes later (14:12).
      failEstimate(kNetworkError);
      failContext(kNetworkError);
      clock.advance(const Duration(minutes: 7));
      await _pullToRefresh(tester);

      expect(find.text(_oldEstimateText), findsOneWidget);
      expect(
        find.text(
          'Old data: weather and holidays. The latest request failed, so this '
          'is the last answer received, at 9 Dec 2026, 14:05 SGT. It is not '
          'current.',
        ),
        findsOneWidget,
      );
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
      expect(_text(tester, 'home.leg.WOODLANDS.time'), 'Level measured 14:02');
      // The receive time stays that of the answer shown, not of the failure.
      expect(_text(tester, 'home.updated'), 'Received 14:05');
      expect(_text(tester, 'home.clock'), 'Wed 9 Dec, 14:12');
      expect(_key('home.estimateError'), findsNothing);
      // Old demonstration data is still demonstration data.
      expectDemoNoticePinned(tester);
    });

    testWidgets('S5 a saved answer at the first load (the request failed): '
        'the old-data banner', (tester) async {
      answerEstimate(kJourneyEstimateReal, isOld: true);
      answerContext(kJourneyContextReal);
      await pumpHome(tester);

      expect(find.text(_oldEstimateText), findsOneWidget);
      expect(_key('home.leg.WOODLANDS'), findsOneWidget);
      expect(_key('home.estimateError'), findsNothing);
    });

    testWidgets('S5 a refresh failing with a 404 drops the earlier figures '
        'and shows the error (no old answer is allowed)', (tester) async {
      answerDemo();
      await pumpHome(tester);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');

      failEstimate(_notFound);
      await _pullToRefresh(tester);

      expect(_key('home.estimateError'), findsOneWidget);
      expect(find.text('Not found.'), findsOneWidget);
      expect(find.textContaining('16.6'), findsNothing);
      expect(_key('banner.old'), findsNothing);
    });

    testWidgets('S5 an old forecast: the card shows the measured level only '
        'and the chart reads "The forecast is out of date."', (tester) async {
      // MADE-UP: both forecasts marked stale, without horizons.
      answerEstimate(
        kJourneyEstimateDemo,
        edit: (body) {
          for (final leg
              in (body['legs'] as List).cast<Map<String, dynamic>>()) {
            leg['forecast_status'] = 'stale';
            leg['horizons'] = <Object>[];
          }
          for (final total
              in (body['totals'] as List).cast<Map<String, dynamic>>()) {
            total['total_unavailable_reason'] = 'leg_unavailable';
          }
        },
      );
      answerContext(kJourneyContextDemo);
      await pumpHome(tester);

      const sg = 'home.leg.WOODLANDS';
      expect(tester.widget(_key('$sg.figure')), isA<LevelFigure>());
      expect(_in('$sg.figure', find.text('Heavy')), findsOneWidget);
      expect(_in('$sg.badge', find.text('Measured')), findsOneWidget);
      expect(_text(tester, '$sg.time'), 'Level measured 14:02');
      expect(_text(tester, 'home.chart.empty'), 'The forecast is out of date.');
      expect(find.byType(LineChart), findsNothing);
      expect(
        _text(tester, 'home.total.reason'),
        'A checkpoint has no current forecast.',
      );
      // The forecast of the sample was made today at 14:03: the time alone.
      expect(_text(tester, 'home.chart.made'), 'Forecast made 14:03');
      _expectNoMinutesAndNoZero(_homeTexts(tester));
    });

    testWidgets('R7 R15 an old forecast from another day: "Forecast made" '
        'carries the day, so it never reads as a time of today', (
      tester,
    ) async {
      // MADE-UP: the forecast worker stopped on Sun 6 Dec at 09:12 SGT
      // (01:12 UTC); the API still answers on Wed 9 Dec at 14:05 and marks
      // the forecast stale, with its own time.
      answerEstimate(
        kJourneyEstimateReal,
        edit: (body) {
          for (final leg
              in (body['legs'] as List).cast<Map<String, dynamic>>()) {
            leg['forecast_status'] = 'stale';
            leg['forecast_generated_at'] = '2026-12-06T01:12:00Z';
            leg['forecast_age_seconds'] = 276780;
            leg['horizons'] = <Object>[];
          }
        },
      );
      answerContext(kJourneyContextReal);
      await pumpHome(tester);

      expect(_text(tester, 'home.clock'), 'Wed 9 Dec, 14:05');
      expect(_text(tester, 'home.chart.empty'), 'The forecast is out of date.');
      expect(_text(tester, 'home.chart.made'), 'Forecast made 6 Dec, 09:12');
      expect(find.text('Forecast made 09:12'), findsNothing);
      // The measured level of today keeps its time alone.
      expect(_text(tester, 'home.leg.WOODLANDS.time'), 'Level measured 14:02');
    });

    testWidgets('R7 a forecast made late on the day before (23:50) is named '
        'with its day after midnight, also when it is not marked stale', (
      tester,
    ) async {
      // MADE-UP: the clock reads Thu 10 Dec 00:04 SGT; the forecast was
      // made on Wed 9 Dec at 23:50 SGT and the level measured at 23:58.
      clock.now = DateTime.utc(2026, 12, 9, 16, 4);
      answerEstimate(
        kJourneyEstimateReal,
        edit: (body) {
          for (final leg
              in (body['legs'] as List).cast<Map<String, dynamic>>()) {
            leg['forecast_generated_at'] = '2026-12-09T15:50:00Z';
            (leg['measured'] as Map<String, dynamic>)['observed_at'] =
                '2026-12-09T15:58:00Z';
          }
        },
      );
      answerContext(
        kJourneyContextReal,
        edit: (body) {
          for (final w
              in (body['weather'] as List).cast<Map<String, dynamic>>()) {
            w['valid_at'] = '2026-12-09T15:45:00Z';
          }
        },
      );
      await pumpHome(tester);

      expect(_text(tester, 'home.clock'), 'Thu 10 Dec, 00:04');
      expect(_text(tester, 'home.chart.made'), 'Forecast made 9 Dec, 23:50');
      expect(
        _text(tester, 'home.leg.WOODLANDS.time'),
        'Level measured 9 Dec, 23:58',
      );
      expect(
        _text(tester, 'home.leg.JB_CIQ.time'),
        'From Woodlands 9 Dec, 23:58',
      );
      // The tooltip of the measured point names the day as well.
      expect(_tooltip(tester, 0), contains('Woodlands, measured 9 Dec, 23:58'));
      // The valid time of the weather values.
      expect(
        _text(tester, 'home.context.weather.SG'),
        contains('(9 Dec, 23:45)'),
      );
      // The answer itself was received today: the time alone.
      expect(_text(tester, 'home.updated'), 'Received 00:04');
      for (final text in _homeTexts(tester)) {
        if (text.contains('23:58')) {
          expect(text, contains('9 Dec, 23:58'), reason: text);
        }
        expect(text, isNot('Forecast made 23:50'), reason: text);
      }
    });

    testWidgets('slow network: placeholders in place of every block and no '
        'text that looks like data', (tester) async {
      // No call is answered: the estimate, the context and the predictions
      // stay pending.
      await pumpHome(tester);

      expect(_key('home.loading'), findsOneWidget);
      expect(_in('home.loading', find.byType(SkeletonBox)), findsNWidgets(4));
      expect(_key('home.context.loading'), findsOneWidget);
      expect(find.byType(CheckpointWaitingCard), findsNothing);
      expect(_key('home.total'), findsNothing);
      expect(_key('home.chart'), findsNothing);
      expect(_key('home.estimateError'), findsNothing);
      expect(_key('home.updated'), findsNothing);
      final texts = _homeTexts(tester);
      _expectNoMinutesAndNoZero(texts);
      for (final text in texts) {
        for (final word in [
          ..._levelWords,
          'Not available',
          'No data',
          'Measured',
          'Estimate',
          '°C',
        ]) {
          expect(text.contains(word), isFalse, reason: '$word in "$text"');
        }
      }
      expectNoDemoNotice(tester);
      // The selection is known, so the panel is usable while loading.
      expect(
        _text(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Woodlands and BSI',
      );
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      verify(() => apis.journey.context()).called(1);
      verify(() => apis.predictions.current()).called(1);
      expect(tester.takeException(), isNull);
    });
  });

  // -------------------------------------------------------------------
  // Requests, alerts, banners, credits (FB-12, FB-13, FB-18).
  // -------------------------------------------------------------------
  group('requests, alerts and banners (FB-12, FB-13, FB-18)', () {
    testWidgets('FB-12 Home calls the estimate, the context and the '
        'predictions once per load and per pull, and never GET '
        '/traffic/current or the planner', (tester) async {
      answerDemo();
      answerPredictions();
      await pumpHome(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      verify(() => apis.journey.context()).called(1);
      verify(() => apis.predictions.current()).called(1);

      await _pullToRefresh(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      verify(() => apis.journey.context()).called(1);
      verify(() => apis.predictions.current()).called(1);

      verifyNever(() => apis.traffic.current());
      verifyNever(() => apis.traffic.checkpoints());
      verifyNever(() => apis.planner.recommend(any()));
      verifyNever(() => apis.journey.plan(any()));
      verifyNever(
        () => apis.journey.analytics(
          crossing: any(named: 'crossing'),
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      );
      // The predictions answer is not displayed.
      expect(find.textContaining('Forecasting model'), findsNothing);
    });

    testWidgets('FB-13 the alert check runs after the first load without any '
        'tap (rule NT9-5)', (tester) async {
      answerDemo();
      answerPredictions();
      when(() => apis.users.getNotificationSettings())
          .thenAnswer((_) async => _waitAtOneMinute);
      final notifier = FakeLocalNotifier(permitted: true);
      await pumpHome(tester, notifier: notifier);

      // Rule (contract NT9-5): EMPTY preferences watch every pair.
      expect(notifier.shown.map((s) => s.title).toList(), [
        'Long wait: Woodlands Checkpoint',
        'Long wait: Tuas Checkpoint',
      ]);
      expect(notifier.shown.first.payload, '/checkpoint/WOODLANDS');
      expect(
        notifier.shown.first.body.endsWith(
          ' Demonstration data - not real traffic.',
        ),
        isTrue,
      );
      expect(notifier.requestCount, 0);
      verify(() => apis.users.getNotificationSettings()).called(1);
    });

    testWidgets('FB-13 a failed predictions call shows nothing and raises no '
        'alert; the cards stay', (tester) async {
      answerDemo();
      when(() => apis.predictions.current())
          .thenAnswer((_) => Future.error(kNetworkError));
      when(() => apis.users.getNotificationSettings())
          .thenAnswer((_) async => _waitAtOneMinute);
      final notifier = FakeLocalNotifier(permitted: true);
      await pumpHome(tester, notifier: notifier);

      expect(notifier.shown, isEmpty);
      expect(_key('state.error'), findsNothing);
      expect(find.text(_networkText), findsNothing);
      expect(find.textContaining('could not be loaded'), findsNothing);
      expect(_key('banner.old'), findsNothing);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
    });

    testWidgets('FB-13 old predictions raise no alert (rule NT9-5) and no '
        'banner: they are not displayed', (tester) async {
      answerDemo();
      answerPredictions(isOld: true);
      when(() => apis.users.getNotificationSettings())
          .thenAnswer((_) async => _waitAtOneMinute);
      final notifier = FakeLocalNotifier(permitted: true);
      await pumpHome(tester, notifier: notifier);

      expect(notifier.shown, isEmpty);
      expect(_key('banner.old'), findsNothing);
    });

    testWidgets('FB-13 a failed settings load is retried at the next refresh '
        '(rule PV9-3, NT9-5)', (tester) async {
      answerDemo();
      answerPredictions();
      var calls = 0;
      when(() => apis.users.getNotificationSettings()).thenAnswer((_) async {
        calls++;
        if (calls == 1) {
          throw kNetworkError;
        }
        return _waitAtOneMinute;
      });
      final notifier = FakeLocalNotifier(permitted: true);
      await pumpHome(tester, notifier: notifier);
      expect(notifier.shown, isEmpty);
      expect(calls, 1);

      await _pullToRefresh(tester);
      expect(calls, 2);
      expect(notifier.shown, isNotEmpty);
      expect(notifier.shown.first.title, 'Long wait: Woodlands Checkpoint');
    });

    testWidgets('FB-18 after a pause of more than two refresh intervals the '
        'estimate shown is marked as updating until the refresh ends', (
      tester,
    ) async {
      answerDemo();
      await pumpHome(tester);
      expect(_key('banner.updating'), findsNothing);

      // MADE-UP: the app is in the background for 3 hours (more than twice
      // the refresh interval of the tests, 1 hour), and the refresh that
      // starts on return has no answer yet.
      final answer = Completer<Fetched<JourneyEstimate>>();
      when(
        () => apis.journey.estimate(
          crossing: any(named: 'crossing'),
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      ).thenAnswer((_) => answer.future);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      clock.advance(const Duration(hours: 3));
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _settle(tester);

      // Rule (hard rule 6, SCR9-9): the figures from 3 hours ago are never
      // shown as current while the refresh runs.
      expect(
        find.text(
          'Updating: the waiting-time estimates. The answer shown was '
          'received at 9 Dec 2026, 14:05 SGT, so it may not be current.',
        ),
        findsOneWidget,
      );
      expect(_key('banner.old'), findsNothing);
      expect(_text(tester, 'home.updated'), 'Received 14:05');

      answer.complete(
        live(journeyEstimateSample(kJourneyEstimateDemo), at: clock.now),
      );
      await _settle(tester);
      expect(_key('banner.updating'), findsNothing);
      expect(_text(tester, 'home.updated'), 'Received 17:05');
    });

    testWidgets('FB-18 a short pause (less than twice the interval) adds no '
        'updating mark', (tester) async {
      answerDemo();
      await pumpHome(tester);
      final answer = Completer<Fetched<JourneyEstimate>>();
      when(
        () => apis.journey.estimate(
          crossing: any(named: 'crossing'),
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      ).thenAnswer((_) => answer.future);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      clock.advance(const Duration(minutes: 90));
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _settle(tester);
      expect(_key('banner.updating'), findsNothing);
      answer.complete(
        live(journeyEstimateSample(kJourneyEstimateDemo), at: clock.now),
      );
      await _settle(tester);
    });

    testWidgets('FB-18 the credits footer is on Home; the weather credit is '
        'there only while a weather value is shown', (tester) async {
      const lta =
          'Traffic images: LTA DataMall / data.gov.sg (Singapore Open Data '
          'Licence version 1.0)';
      const holidays =
          'Public holidays: Nager.Date and the holidays library (MIT licence)';
      const weather = 'Weather data by Open-Meteo.com (CC BY 4.0)';
      Finder credit(String text) =>
          _in('footer.attribution', find.textContaining(text));

      // Real sample: both areas have values.
      answerReal();
      await pumpHome(tester);
      expect(credit(lta), findsOneWidget);
      expect(credit(holidays), findsOneWidget);
      expect(credit(weather), findsOneWidget);

      // Demonstration sample: no weather row, so no value and no credit.
      answerDemo();
      await _pullToRefresh(tester);
      expect(find.textContaining('°C'), findsNothing);
      expect(credit(lta), findsOneWidget);
      expect(credit(holidays), findsOneWidget);
      expect(find.textContaining(weather), findsNothing);

      // MADE-UP: one old weather value is still a value on the screen.
      answerContext(
        kJourneyContextDemo,
        edit: (body) {
          final sg = (body['weather'] as List)[0] as Map<String, dynamic>;
          sg['status'] = 'stale';
          sg['valid_at'] = '2026-12-09T03:10:00Z';
          sg['age_seconds'] = 10500;
          sg['temperature_c'] = 29.5;
          sg['weather_code'] = 3;
          sg['condition'] = 'cloudy';
          sg['source'] = 'open_meteo';
        },
      );
      await _pullToRefresh(tester);
      expect(credit(weather), findsOneWidget);

      // The context failed with nothing kept: no weather, no credit.
      failContext(_notFound);
      await _pullToRefresh(tester);
      expect(_key('home.contextError'), findsOneWidget);
      expect(find.textContaining(weather), findsNothing);
      expect(credit(lta), findsOneWidget);
    });

    testWidgets('R16 after a long pause the weather and holiday line of '
        'yesterday is not shown as current while its refresh runs', (
      tester,
    ) async {
      answerReal();
      await pumpHome(tester);
      expect(
        _text(tester, 'home.context.holiday.none'),
        'No public holiday today',
      );
      expect(_key('home.context.weather.SG'), findsOneWidget);
      expect(find.textContaining('Open-Meteo'), findsOneWidget);

      // MADE-UP: the app is in the background from Wed 9 Dec 14:05 to
      // Thu 10 Dec 08:05 (18 hours, more than twice the refresh interval of
      // the tests), and GET /journey/context has no answer yet on return.
      // The estimate answers at once.
      final answer = Completer<Fetched<JourneyContext>>();
      when(() => apis.journey.context()).thenAnswer((_) => answer.future);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      clock.advance(const Duration(hours: 18));
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _settle(tester);

      // Rule (SCR9-9, the same as for the estimate): yesterday's "No
      // public holiday today" and yesterday's weather do not stand as
      // today's. The placeholder of the line stands in their place.
      expect(_text(tester, 'home.clock'), 'Thu 10 Dec, 08:05');
      expect(_key('home.context'), findsNothing);
      expect(find.text('No public holiday today'), findsNothing);
      expect(find.textContaining('°C'), findsNothing);
      expect(_key('home.context.loading'), findsOneWidget);
      expect(_key('home.contextError'), findsNothing);
      // No weather value on the screen: no weather credit.
      expect(find.textContaining('Open-Meteo'), findsNothing);
      // The estimate was refreshed and is current.
      expect(_key('banner.updating'), findsNothing);
      expect(_text(tester, 'home.updated'), 'Received 08:05');

      // MADE-UP answer of the new day: a public holiday in Singapore.
      final today = JourneyContext.fromJson(
        editedSample(kJourneyContextReal, (body) {
          final sg = (body['holidays'] as List)[0] as Map<String, dynamic>;
          sg['is_public_holiday'] = true;
          sg['holiday_names'] = ['MADE-UP Day'];
        }),
      );
      answer.complete(live(today, at: clock.now));
      await _settle(tester);
      expect(_key('home.context.loading'), findsNothing);
      expect(_key('home.context'), findsOneWidget);
      expect(find.text('No public holiday today'), findsNothing);
      expect(
        _text(tester, 'home.context.holiday.SG'),
        'Public holiday in Singapore: MADE-UP Day',
      );
    });

    testWidgets('R16 the refresh after a long pause fails: the line returns '
        'as old data with its banner and day, never unmarked', (tester) async {
      answerReal();
      await pumpHome(tester);

      final answer = Completer<Fetched<JourneyContext>>();
      when(() => apis.journey.context()).thenAnswer((_) => answer.future);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      clock.advance(const Duration(hours: 18));
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _settle(tester);
      expect(_key('home.context'), findsNothing);
      expect(_key('home.context.loading'), findsOneWidget);

      answer.completeError(kNetworkError);
      await _settle(tester);
      // The saved answer is shown again, under the old-data banner that
      // names the day it was received.
      expect(_key('home.context'), findsOneWidget);
      expect(
        find.text(
          'Old data: weather and holidays. The latest request failed, so '
          'this is the last answer received, at 9 Dec 2026, 14:05 SGT. It is '
          'not current.',
        ),
        findsOneWidget,
      );
      // Its weather time is of yesterday and says so.
      expect(
        _text(tester, 'home.context.weather.SG'),
        contains('(9 Dec, 13:45)'),
      );
    });

    testWidgets('R16 a short pause (less than twice the interval) keeps the '
        'weather and holiday line while its refresh runs', (tester) async {
      answerReal();
      await pumpHome(tester);
      final answer = Completer<Fetched<JourneyContext>>();
      when(() => apis.journey.context()).thenAnswer((_) => answer.future);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      clock.advance(const Duration(minutes: 90));
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _settle(tester);
      expect(_key('home.context'), findsOneWidget);
      expect(_key('home.context.loading'), findsNothing);
      answer.complete(
        live(journeyContextSample(kJourneyContextReal), at: clock.now),
      );
      await _settle(tester);
      expect(_key('home.context'), findsOneWidget);
    });

    testWidgets('R14 the clock line ticks: it shows the new minute at the '
        'change of the minute, without any refresh', (tester) async {
      // MADE-UP: the screen opens at 14:05:50 Singapore time.
      clock.now = kJourneyNow.add(const Duration(seconds: 50));
      answerReal();
      await pumpHome(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      expect(_text(tester, 'home.clock'), 'Wed 9 Dec, 14:05');

      // Nine seconds later it is still 14:05.
      clock.advance(const Duration(seconds: 9));
      await tester.pump(const Duration(seconds: 9));
      expect(_text(tester, 'home.clock'), 'Wed 9 Dec, 14:05');

      // At 14:06:00 the line changes. No request was sent for it (the
      // refresh timer of the tests is one hour).
      clock.advance(const Duration(seconds: 1));
      await tester.pump(const Duration(seconds: 1));
      expect(_text(tester, 'home.clock'), 'Wed 9 Dec, 14:06');
      verifyNoEstimate();

      // And at every following minute.
      for (final minute in const ['14:07', '14:08', '14:09']) {
        clock.advance(const Duration(minutes: 1));
        await tester.pump(const Duration(minutes: 1));
        expect(_text(tester, 'home.clock'), 'Wed 9 Dec, $minute');
      }
      verifyNoEstimate();
      expect(tester.takeException(), isNull);
    });

    testWidgets('R14 the clock line changes the day at midnight Singapore '
        'time, and times of the old day then carry their day', (tester) async {
      // MADE-UP: 23:59:30 SGT on Wed 9 Dec (15:59:30 UTC); the level was
      // measured at 23:58 and the forecast made at 23:57.
      clock.now = DateTime.utc(2026, 12, 9, 15, 59, 30);
      answerEstimate(
        kJourneyEstimateReal,
        edit: (body) {
          for (final leg
              in (body['legs'] as List).cast<Map<String, dynamic>>()) {
            leg['forecast_generated_at'] = '2026-12-09T15:57:00Z';
            (leg['measured'] as Map<String, dynamic>)['observed_at'] =
                '2026-12-09T15:58:00Z';
          }
        },
      );
      answerContext(kJourneyContextReal);
      await pumpHome(tester);
      expect(_text(tester, 'home.clock'), 'Wed 9 Dec, 23:59');
      expect(_text(tester, 'home.leg.WOODLANDS.time'), 'Level measured 23:58');
      expect(_text(tester, 'home.chart.made'), 'Forecast made 23:57');
      expect(_text(tester, 'home.updated'), 'Received 23:59');
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
      verify(() => apis.journey.context()).called(1);

      clock.advance(const Duration(seconds: 30));
      await tester.pump(const Duration(seconds: 30));
      expect(_text(tester, 'home.clock'), 'Thu 10 Dec, 00:00');
      // The same answer is still shown; its times are now of yesterday.
      expect(
        _text(tester, 'home.leg.WOODLANDS.time'),
        'Level measured 9 Dec, 23:58',
      );
      expect(_text(tester, 'home.chart.made'), 'Forecast made 9 Dec, 23:57');
      expect(_text(tester, 'home.updated'), 'Received 9 Dec, 23:59');
      // The tick sent no request.
      verifyNoEstimate();
      verifyNever(() => apis.journey.context());
    });

    testWidgets('R14 the clock timer stops while Home is hidden or the app '
        'is in the background, and the line is right at once on return', (
      tester,
    ) async {
      clock.now = kJourneyNow.add(const Duration(seconds: 50));
      answerReal();
      final visible = ValueNotifier<bool>(true);
      addTearDown(visible.dispose);
      await pumpHome(tester, screen: _HideableHome(visible));
      String clockLine() => tester
          .widget<Text>(
            find.byKey(const Key('home.clock'), skipOffstage: false),
          )
          .data!;
      expect(clockLine(), 'Wed 9 Dec, 14:05');

      // Another tab is shown: Home is hidden. Three minutes pass.
      visible.value = false;
      await tester.pump();
      clock.advance(const Duration(minutes: 3));
      await tester.pump(const Duration(minutes: 3));
      // No timer ran: the hidden screen was not rebuilt.
      expect(clockLine(), 'Wed 9 Dec, 14:05');

      visible.value = true;
      await _settle(tester);
      expect(clockLine(), 'Wed 9 Dec, 14:08');
      // The timer runs again.
      clock.advance(const Duration(seconds: 10));
      await tester.pump(const Duration(seconds: 10));
      expect(clockLine(), 'Wed 9 Dec, 14:09');

      // The app goes to the background for two minutes.
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      clock.advance(const Duration(minutes: 2));
      await tester.pump(const Duration(minutes: 2));
      expect(clockLine(), 'Wed 9 Dec, 14:09');
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _settle(tester);
      expect(clockLine(), 'Wed 9 Dec, 14:11');
    });

    testWidgets('the title bar shows the app name, the date and time in '
        'Singapore time, the bell and the avatar', (tester) async {
      answerReal();
      await pumpHome(tester);

      expect(
        find.descendant(
          of: find.byType(AppBar),
          matching: find.text('Causeway Traffic'),
        ),
        findsOneWidget,
      );
      expect(_text(tester, 'home.clock'), 'Wed 9 Dec, 14:05');
      expect(find.byType(AppTopActions), findsOneWidget);
      expect(_key('nav.alerts'), findsOneWidget);
      expect(_key('nav.settings'), findsOneWidget);
      // The greeting of the old Home is gone.
      expect(_key('home.header'), findsNothing);
      expect(find.textContaining('Good '), findsNothing);
      expect(
        _in('home.heading', find.text('Where are you heading?')),
        findsOneWidget,
      );
      expect(
        _in(
          'home.heading',
          find.text('Check estimated checkpoint waiting times.'),
        ),
        findsOneWidget,
      );
    });
  });

  // -------------------------------------------------------------------
  // The weather and holiday line (FB-11).
  // -------------------------------------------------------------------
  group('the weather and holiday line (FB-11)', () {
    Future<void> pumpLine(WidgetTester tester, JourneyContext data) async {
      _setView(tester, const Size(360, 740));
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: Padding(
              padding: const EdgeInsets.all(16),
              child: WeatherHolidaySummary(data: data),
            ),
          ),
        ),
      );
    }

    JourneyContext edited(void Function(Map<String, dynamic> body) edit) =>
        JourneyContext.fromJson(editedSample(kJourneyContextReal, edit));

    Map<String, dynamic> weather(Map<String, dynamic> body, int i) =>
        (body['weather'] as List)[i] as Map<String, dynamic>;

    Map<String, dynamic> holiday(Map<String, dynamic> body, int i) =>
        (body['holidays'] as List)[i] as Map<String, dynamic>;

    testWidgets('FB-11 weather with status ok: the place, the values and the '
        'valid time on every item; no public holiday; school holidays', (
      tester,
    ) async {
      await pumpLine(tester, journeyContextSample(kJourneyContextReal));

      // MADE-UP values of the sample.
      expect(
        _text(tester, 'home.context.weather.SG'),
        'Singapore 31 °C, rain (13:45)',
      );
      expect(
        _text(tester, 'home.context.weather.JB'),
        'Johor Bahru 30 °C, cloudy (13:45)',
      );
      expect(
        _text(tester, 'home.context.holiday.none'),
        'No public holiday today',
      );
      expect(
        _text(tester, 'home.context.school'),
        'School holidays: Singapore, Johor',
      );
      // Facts of the day only: no sentence about an effect on traffic.
      for (final text in _textsIn(tester, _key('home.context'))) {
        for (final word in ['traffic', 'expect', 'busier', 'longer', 'delay']) {
          expect(text.toLowerCase().contains(word), isFalse, reason: text);
        }
        expect(text.contains('Malaysia'), isFalse, reason: text);
      }
      expect(tester.takeException(), isNull);
    });

    testWidgets('FB-11 weather with status stale: the "old:" form with the '
        'day, in the muted style', (tester) async {
      // MADE-UP: the Singapore value is two days old.
      final data = edited((body) {
        weather(body, 0)
          ..['status'] = 'stale'
          ..['valid_at'] = '2026-12-07T05:10:00Z'
          ..['age_seconds'] = 176100;
      });
      await pumpLine(tester, data);

      expect(
        _text(tester, 'home.context.weather.SG'),
        'Singapore 31 °C, rain (old: Mon 7 Dec 13:10)',
      );
      final context = tester.element(_key('home.context'));
      final muted = AppPalette.of(context).textMuted;
      expect(
        tester.widget<Text>(_key('home.context.weather.SG')).style?.color,
        muted,
      );
      expect(
        tester.widget<Text>(_key('home.context.weather.JB')).style?.color,
        isNot(muted),
      );
      expect(
        _text(tester, 'home.context.weather.JB'),
        'Johor Bahru 30 °C, cloudy (13:45)',
      );
      expect(WeatherHolidaySummary.showsWeatherValue(data), isTrue);
    });

    testWidgets('FB-11 weather with status unavailable: "not available" and '
        'no value, also when the answer wrongly carries one', (tester) async {
      final data = edited((body) {
        // MADE-UP wrong answer: unavailable but with an old value.
        weather(body, 0)['status'] = 'unavailable';
        weather(body, 1)
          ..['status'] = 'unavailable'
          ..['valid_at'] = null
          ..['age_seconds'] = null
          ..['temperature_c'] = null
          ..['weather_code'] = null
          ..['condition'] = null
          ..['source'] = null;
      });
      await pumpLine(tester, data);

      expect(
        _text(tester, 'home.context.weather.SG'),
        'Singapore weather: not available',
      );
      expect(
        _text(tester, 'home.context.weather.JB'),
        'Johor Bahru weather: not available',
      );
      expect(find.textContaining('°C'), findsNothing);
      expect(find.textContaining('rain'), findsNothing);
      expect(WeatherHolidaySummary.showsWeatherValue(data), isFalse);
    });

    testWidgets('FB-11 public holidays: "Public holiday in Singapore", '
        '"Public holiday in Johor" (never "Malaysia") with the names', (
      tester,
    ) async {
      // MADE-UP holidays.
      final data = edited((body) {
        holiday(body, 0)
          ..['is_public_holiday'] = true
          ..['holiday_names'] = ['Christmas Day'];
        holiday(body, 1)
          ..['is_public_holiday'] = true
          ..['holiday_names'] = ['Hari Hol Almarhum Sultan Iskandar'];
      });
      await pumpLine(tester, data);

      expect(
        _text(tester, 'home.context.holiday.SG'),
        'Public holiday in Singapore: Christmas Day',
      );
      expect(
        _text(tester, 'home.context.holiday.MY'),
        'Public holiday in Johor: Hari Hol Almarhum Sultan Iskandar',
      );
      expect(find.text('No public holiday today'), findsNothing);
      expect(find.textContaining('Malaysia'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('FB-11 an unknown calendar reads "not loaded", never "no '
        'holiday": "Holiday calendar not loaded (Singapore)", "School '
        'calendar not loaded (Singapore)"', (tester) async {
      final data = edited((body) {
        holiday(body, 0)
          ..['is_public_holiday'] = null
          ..['is_school_holiday'] = null
          ..['school_holiday_names'] = <Object>[];
      });
      await pumpLine(tester, data);

      expect(
        _text(tester, 'home.context.holiday.SG'),
        'Holiday calendar not loaded (Singapore)',
      );
      // Johor says no, Singapore is unknown: not "No public holiday today".
      expect(find.text('No public holiday today'), findsNothing);
      expect(
        _text(tester, 'home.context.school.SG'),
        'School calendar not loaded (Singapore)',
      );
      expect(_text(tester, 'home.context.school'), 'School holidays: Johor');
    });

    testWidgets('FB-11 no school holidays in both countries: no school item', (
      tester,
    ) async {
      final data = edited((body) {
        for (var i = 0; i < 2; i++) {
          holiday(body, i)
            ..['is_school_holiday'] = false
            ..['school_holiday_names'] = <Object>[];
        }
      });
      await pumpLine(tester, data);

      expect(find.textContaining('School'), findsNothing);
      expect(
        _text(tester, 'home.context.holiday.none'),
        'No public holiday today',
      );
    });

    testWidgets('FB-11 a failed context does not hide the cards: the line '
        'reads "Weather and holidays: not available"', (tester) async {
      answerEstimate(kJourneyEstimateDemo);
      failContext(kNetworkError);
      await pumpHome(tester);

      expect(
        _text(tester, 'home.contextError'),
        'Weather and holidays: not available',
      );
      expect(_key('home.context'), findsNothing);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
      expect(_key('home.leg.JB_CIQ'), findsOneWidget);
      expect(_key('home.total'), findsOneWidget);
      expect(_key('home.chart'), findsOneWidget);
      expect(_key('state.error'), findsNothing);
    });

    testWidgets('FB-11 the line on Home with the real sample, and old '
        'weather kept after a failed refresh is marked by the old-data '
        'banner', (tester) async {
      answerReal();
      await pumpHome(tester);
      expect(
        _text(tester, 'home.context.weather.SG'),
        'Singapore 31 °C, rain (13:45)',
      );
      expect(
        _text(tester, 'home.context.school'),
        'School holidays: Singapore, Johor',
      );

      failContext(kNetworkError);
      await _pullToRefresh(tester);
      expect(
        find.textContaining('Old data: weather and holidays.'),
        findsOneWidget,
      );
      expect(
        _text(tester, 'home.context.weather.SG'),
        'Singapore 31 °C, rain (13:45)',
      );
    });
  });

  // -------------------------------------------------------------------
  // The forecast chart (FB-10).
  // -------------------------------------------------------------------
  group('the forecast chart (FB-10)', () {
    List<JourneyLeg> legs(
      String name, [
      void Function(Map<String, dynamic> body)? edit,
    ]) => JourneyEstimate.fromJson(editedSample(name, edit ?? (_) {})).legs;

    Map<String, dynamic> leg(Map<String, dynamic> body, int i) =>
        (body['legs'] as List)[i] as Map<String, dynamic>;

    Map<String, dynamic> horizon(Map<String, dynamic> body, int l, int h) =>
        (leg(body, l)['horizons'] as List)[h] as Map<String, dynamic>;

    Future<void> pumpChart(
      WidgetTester tester,
      List<JourneyLeg> chartLegs, {
      String travelMode = 'car',
      Size size = const Size(360, 740),
      ThemeData? theme,
    }) async {
      _setView(tester, size);
      await tester.pumpWidget(
        MaterialApp(
          theme: theme ?? buildAppTheme(),
          home: Scaffold(
            body: SingleChildScrollView(
              padding: const EdgeInsets.all(16),
              child: WaitingTimeForecastChart(
                // A new chart for every pump of one test.
                key: UniqueKey(),
                legs: chartLegs,
                travelMode: travelMode,
              ),
            ),
          ),
        ),
      );
      await tester.pump();
    }

    testWidgets('FB-10 mode rule and title: "Waiting Time Forecast" only when '
        'at least one horizon has minutes; else "Congestion Forecast"', (
      tester,
    ) async {
      await pumpChart(tester, legs(kJourneyEstimateDemo));
      expect(_text(tester, 'home.chart.title'), 'Waiting Time Forecast');
      expect(find.text('Congestion Forecast'), findsNothing);

      await pumpChart(tester, legs(kJourneyEstimateReal));
      expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
      expect(find.text('Waiting Time Forecast'), findsNothing);
      expect(_text(tester, 'home.chart.sub'), 'No waiting-time estimate yet');

      // One horizon of one leg with minutes is enough for minutes mode.
      // MADE-UP: only +120 of Woodlands keeps its minutes.
      await pumpChart(
        tester,
        legs(kJourneyEstimateDemo, (body) {
          for (var h = 0; h < 3; h++) {
            horizon(body, 0, h)
              ..['predicted_wait_minutes'] = null
              ..['wait_lower_minutes'] = null
              ..['wait_upper_minutes'] = null
              ..['wait_unavailable_reason'] = 'not_enough_measured_data';
          }
        }),
      );
      expect(_text(tester, 'home.chart.title'), 'Waiting Time Forecast');
      final line = _lines(tester).single;
      expect(
        [for (final s in line.spots) s.isNull()],
        [true, true, true, false],
      );

      // The demonstration minutes with another vehicle: level mode.
      await pumpChart(
        tester,
        legs(kJourneyEstimateDemo),
        travelMode: 'motorcycle',
      );
      expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
      expect(find.text('Waiting Time Forecast'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('L2 the line under the level chart: "No waiting-time '
        'estimate yet" for the car, the cars-only words for another vehicle', (
      tester,
    ) async {
      for (final sample in const [kJourneyEstimateReal, kJourneyEstimateDemo]) {
        for (final mode in const ['motorcycle', 'bus']) {
          await pumpChart(tester, legs(sample), travelMode: mode);
          expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
          // The same words as the total card gives for these vehicles.
          expect(
            _text(tester, 'home.chart.sub'),
            'Waiting times are estimated for cars only.',
            reason: '$sample $mode',
          );
          expect(find.text('No waiting-time estimate yet'), findsNothing);
        }
      }
      // The car without minutes (real data today) keeps its own line.
      await pumpChart(tester, legs(kJourneyEstimateReal));
      expect(_text(tester, 'home.chart.sub'), 'No waiting-time estimate yet');
      // Minutes mode has no such line.
      await pumpChart(tester, legs(kJourneyEstimateDemo));
      expect(_key('home.chart.sub'), findsNothing);
    });

    testWidgets('R7 the chart alone: "Forecast made" with the day when the '
        'forecast is not of today, in the empty state and with a plot', (
      tester,
    ) async {
      Future<void> pumpAt(DateTime? now, List<JourneyLeg> chartLegs) async {
        _setView(tester, const Size(360, 740));
        await tester.pumpWidget(
          MaterialApp(
            theme: buildAppTheme(),
            home: Scaffold(
              body: SingleChildScrollView(
                padding: const EdgeInsets.all(16),
                child: WaitingTimeForecastChart(
                  key: UniqueKey(),
                  legs: chartLegs,
                  travelMode: 'car',
                  now: now,
                ),
              ),
            ),
          ),
        );
        await tester.pump();
      }

      final stale = legs(kJourneyEstimateReal, (body) {
        for (var i = 0; i < 2; i++) {
          leg(body, i)
            ..['forecast_status'] = 'stale'
            ..['horizons'] = <Object>[];
        }
      });
      // The samples' forecast was made on Wed 9 Dec at 14:03 SGT.
      final threeDaysLater = DateTime.utc(2026, 12, 12, 1);

      await pumpAt(kJourneyNow, stale);
      expect(_text(tester, 'home.chart.empty'), 'The forecast is out of date.');
      expect(_text(tester, 'home.chart.made'), 'Forecast made 14:03');

      await pumpAt(threeDaysLater, stale);
      expect(_text(tester, 'home.chart.empty'), 'The forecast is out of date.');
      expect(_text(tester, 'home.chart.made'), 'Forecast made 9 Dec, 14:03');

      await pumpAt(threeDaysLater, legs(kJourneyEstimateReal));
      expect(find.byType(LineChart), findsOneWidget);
      expect(_text(tester, 'home.chart.made'), 'Forecast made 9 Dec, 14:03');
      expect(_tooltip(tester, 0), contains('Woodlands, measured 9 Dec, 14:02'));

      await pumpAt(kJourneyNow, legs(kJourneyEstimateReal));
      expect(_text(tester, 'home.chart.made'), 'Forecast made 14:03');
      expect(_tooltip(tester, 0), contains('Woodlands, measured 14:02'));
    });

    testWidgets('FB-10 no "measured" text and no filled dot on the Malaysian '
        'leg, none in minutes mode, and none when measured.congestion_level '
        'is null', (tester) async {
      // Level mode, real sample: the only filled dot is Woodlands "Now".
      final real = ForecastChartData.fromLegs(
        legs(kJourneyEstimateReal),
        travelMode: 'car',
      );
      expect(real.mode, ForecastChartMode.levels);
      final sg = real.series[0];
      final my = real.series[1];
      expect(sg.paired, isFalse);
      expect(my.paired, isTrue);
      expect(
        [for (final p in sg.points) p!.filled],
        [true, false, false, false],
      );
      expect([for (final p in my.points) p!.filled], everyElement(isFalse));
      for (final tip in my.tips) {
        expect(tip!.toLowerCase(), isNot(contains('measured')));
      }
      expect(my.legend.toLowerCase(), isNot(contains('measured')));
      expect(real.hasMeasuredPoint, isTrue);

      // Minutes mode, demonstration sample: nothing is "measured".
      final demo = ForecastChartData.fromLegs(
        legs(kJourneyEstimateDemo),
        travelMode: 'car',
      );
      expect(demo.mode, ForecastChartMode.minutes);
      expect(demo.hasMeasuredPoint, isFalse);
      for (final series in demo.series) {
        for (final point in series.points) {
          expect(point == null || !point.filled, isTrue);
        }
        for (final tip in series.tips) {
          expect(tip!.toLowerCase(), isNot(contains('measured')));
        }
      }
      await pumpChart(tester, legs(kJourneyEstimateDemo));
      expect(find.textContaining('Measured'), findsNothing);
      expect(find.textContaining('measured'), findsNothing);
      expect(_key('home.chart.legend.measured'), findsNothing);

      // MADE-UP: no measured level at Woodlands. Its "Now" point is the
      // model's level, hollow, and the tooltip says "(model)".
      final noMeasured = legs(kJourneyEstimateReal, (body) {
        (leg(body, 0)['measured'] as Map<String, dynamic>)
          ..['congestion_level'] = null
          ..['level_unavailable_reason'] = 'no_recent_data'
          ..['observed_at'] = null;
      });
      final data = ForecastChartData.fromLegs(noMeasured, travelMode: 'car');
      expect(data.hasMeasuredPoint, isFalse);
      expect(data.series[0].points[0]!.filled, isFalse);
      expect(data.series[0].tips[0], 'Woodlands, now: Heavy (model)');
      await pumpChart(tester, noMeasured);
      expect(_key('home.chart.legend.measured'), findsNothing);
      expect(find.textContaining('Measured'), findsNothing);
      expect(_text(tester, 'home.chart.legend.forecast'), 'Forecast');
      for (final line in _lines(tester)) {
        for (var i = 0; i < 4; i++) {
          expect(_dotIsFilled(line, i), isFalse);
        }
      }
      expect(tester.takeException(), isNull);
    });

    testWidgets('FB-10 level mode with equal levels: both legs are in the '
        'chart data and in the tooltip; the legs differ by colour and '
        'stroke', (tester) async {
      await pumpChart(tester, legs(kJourneyEstimateReal));

      final lines = _lines(tester);
      expect(lines, hasLength(2));
      expect(
        [for (final s in lines[0].spots) s.y],
        [for (final s in lines[1].spots) s.y],
      );
      // Under: the leg without cameras, 6 dp, translucent. On top: the
      // camera leg, 2 dp. Every segment is dashed.
      expect(lines[0].barWidth, 6);
      expect(lines[0].color!.a, lessThan(1));
      expect(lines[1].barWidth, 2);
      expect(lines[1].color!.a, 1);
      expect(lines[0].color, isNot(lines[1].color));
      expect(lines[0].dashArray, isNotNull);
      expect(lines[1].dashArray, isNotNull);
      for (var i = 0; i < 4; i++) {
        final tip = _tooltip(tester, i);
        expect(tip, contains('Woodlands, '), reason: 'point $i');
        expect(tip, contains('BSI, '), reason: 'point $i');
        expect(tip.split('\n'), hasLength(2));
      }
      // The row of a level is a drawing position: no number is printed.
      for (final text in _textsIn(tester, _key('home.chart.plot'))) {
        expect(RegExp(r'^\d+(\.\d+)?$').hasMatch(text), isFalse, reason: text);
      }
    });

    testWidgets('FB-10 a null horizon between horizons with minutes: no '
        'point at +60, the line is broken, the tooltip says "no estimate"', (
      tester,
    ) async {
      // MADE-UP: the +60 horizon of Woodlands has no minutes.
      final chartLegs = legs(kJourneyEstimateDemo, (body) {
        horizon(body, 0, 2)
          ..['predicted_wait_minutes'] = null
          ..['wait_lower_minutes'] = null
          ..['wait_upper_minutes'] = null
          ..['wait_unavailable_reason'] = 'not_enough_measured_data';
      });
      await pumpChart(tester, chartLegs);

      expect(_text(tester, 'home.chart.title'), 'Waiting Time Forecast');
      final line = _lines(tester).single;
      expect(
        [for (final s in line.spots) s.isNull()],
        [false, false, true, false],
      );
      expect(line.spots[1].y, 18.0);
      expect(line.spots[3].y, 25.1);
      // Nothing is drawn across the gap and no value is made up for it.
      expect(line.spots.where((s) => !s.isNull()), hasLength(3));
      expect(
        _tooltip(tester, 2),
        'Woodlands, +60 (14:55): no estimate, Heavy\n'
        'BSI, +60 (14:55): Heavy (estimate, copied from Woodlands)',
      );
      expect(_minutesFigure.hasMatch(_tooltip(tester, 2)), isFalse);
      expect(tester.takeException(), isNull);
    });

    testWidgets('FB-10 empty texts: "No forecast yet." and "The forecast is '
        'out of date."', (tester) async {
      List<JourneyLeg> without(String status) =>
          legs(kJourneyEstimateReal, (body) {
            for (var i = 0; i < 2; i++) {
              leg(body, i)
                ..['forecast_status'] = status
                ..['horizons'] = <Object>[];
            }
          });

      await pumpChart(tester, without('no_forecast_yet'));
      expect(_text(tester, 'home.chart.empty'), 'No forecast yet.');
      expect(find.byType(LineChart), findsNothing);
      expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');

      await pumpChart(tester, without('stale'));
      expect(_text(tester, 'home.chart.empty'), 'The forecast is out of date.');
      expect(find.byType(LineChart), findsNothing);
      expect(find.text('Waiting Time Forecast'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('FB-10 the chart does not overflow at 320 dp in both modes '
        'and both themes', (tester) async {
      for (final name in [kJourneyEstimateReal, kJourneyEstimateDemo]) {
        for (final theme in [
          buildAppTheme(),
          buildAppTheme(brightness: Brightness.light),
        ]) {
          await pumpChart(
            tester,
            legs(name),
            size: const Size(320, 568),
            theme: theme,
          );
          expect(tester.takeException(), isNull, reason: name);
          expect(find.byType(LineChart), findsOneWidget);
        }
      }
    });
  });

  // -------------------------------------------------------------------
  // Navigation and the About sheet (FB-14).
  // -------------------------------------------------------------------
  group('navigation and the About sheet (FB-14)', () {
    for (final (key, label, route) in const [
      ('home.openMap', 'Live cameras', '/map'),
      ('home.openPredictions', 'Forecast details', '/predictions'),
      ('home.openOverview', 'All checkpoints', '/overview'),
    ]) {
      testWidgets('FB-14 navigation: "$label" pushes $route, Home stays '
          'below it and back returns to Home', (tester) async {
        answerDemo();
        await pumpHome(tester);
        expect(_in(key, find.text(label)), findsOneWidget);

        await _tap(tester, key);
        await _frames(tester);
        expect(find.text('route: $route'), findsOneWidget);
        // Pushed, not replaced: Home is still in the tree.
        expect(find.byType(HomeScreen, skipOffstage: false), findsOneWidget);
        final router = GoRouter.of(tester.element(find.text('route: $route')));
        expect(router.canPop(), isTrue);
        router.pop();
        await _frames(tester);
        expect(find.text('route: $route'), findsNothing);
        expect(_key('home.refresh'), findsOneWidget);
        expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
      });
    }

    testWidgets('navigation: tapping a checkpoint card pushes its checkpoint '
        'page', (tester) async {
      answerDemo();
      await pumpHome(tester);

      await tester.tap(_key('home.leg.JB_CIQ.title'));
      await _frames(tester);
      expect(find.text('route: /checkpoint/JB_CIQ'), findsOneWidget);
      expect(find.byType(HomeScreen, skipOffstage: false), findsOneWidget);
    });

    testWidgets('navigation: while a pushed page covers Home its timer '
        'pauses, and Home refreshes once when it is shown again', (
      tester,
    ) async {
      answerDemo();
      await pumpHome(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');

      await _tap(tester, 'home.openOverview');
      await _frames(tester);
      expect(find.text('route: /overview'), findsOneWidget);
      await tester.pump(const Duration(hours: 3));
      await _settle(tester);
      verifyNoEstimate();

      GoRouter.of(tester.element(find.text('route: /overview'))).pop();
      await _frames(tester);
      verifyEstimate('CAUSEWAY', 'SG_TO_MY', 'car');
    });

    testWidgets('FB-14 "About these figures" opens the sheet; it scrolls and '
        'does not overflow at 360 x 740; the demonstration paragraph is '
        'there with demonstration data', (tester) async {
      answerDemo();
      await pumpHome(tester);

      await _tap(tester, 'home.about');
      await _frames(tester);
      expect(_key('about.sheet'), findsOneWidget);
      expect(tester.takeException(), isNull);
      expect(_key('about.A1'), findsOneWidget);

      // The sheet is a list: it scrolls to its last paragraph.
      final list = find.descendant(
        of: _key('about.sheet'),
        matching: find.byType(Scrollable),
      );
      await tester.scrollUntilVisible(
        _key('about.A8'),
        120,
        scrollable: list.first,
      );
      expect(_key('about.A8'), findsOneWidget);
      await tester.scrollUntilVisible(
        _key('about.A9'),
        120,
        scrollable: list.first,
      );
      expect(_key('about.A9'), findsOneWidget);
      // The Planner paragraphs are not on Home's sheet.
      expect(
        find.byKey(const Key('about.A10'), skipOffstage: false),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('FB-14 the About sheet on real data has no demonstration '
        'paragraph', (tester) async {
      answerReal();
      await pumpHome(tester);

      await _tap(tester, 'home.about');
      await _frames(tester);
      final list = find.descendant(
        of: _key('about.sheet'),
        matching: find.byType(Scrollable),
      );
      await tester.scrollUntilVisible(
        _key('about.A9'),
        120,
        scrollable: list.first,
      );
      expect(_key('about.A9'), findsOneWidget);
      expect(
        find.byKey(const Key('about.A8'), skipOffstage: false),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('pull to refresh keeps the key home.refresh and the figures '
        'of the same journey', (tester) async {
      answerDemo();
      await pumpHome(tester);
      expect(_key('home.refresh'), findsOneWidget);
      expect(tester.widget(_key('home.refresh')), isA<RefreshIndicator>());

      await _pullToRefresh(tester);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
      expect(_key('home.loading'), findsNothing);
    });
  });

  // -------------------------------------------------------------------
  // Small screens, the first screen and the pinned notice (FB-16).
  // -------------------------------------------------------------------
  group('small screens and the pinned notice (FB-16)', () {
    for (final size in const [Size(360, 740), Size(320, 568)]) {
      final name = '${size.width.round()} x ${size.height.round()}';

      for (final (label, stored, sample) in const [
        ('O1 real data', _o1, kJourneyEstimateReal),
        ('O1 demonstration data', _o1, kJourneyEstimateDemo),
        ('O2 motorcycle from Malaysia', _o2, kJourneyEstimateDemo),
        ('O3 Tuas and KSAB', _o3, kJourneyEstimateDemo),
        ('O4 motorcycle, KSAB and Tuas', _o4, kJourneyEstimateReal),
      ]) {
        testWidgets('small screen $name, $label: no overflow at the top, at '
            'the end of the list and with the panel expanded', (tester) async {
          answerEstimate(sample);
          answerContext(kJourneyContextReal);
          await pumpHome(tester, size: size, stored: stored);
          expect(tester.takeException(), isNull);
          expect(
            find.byType(CheckpointWaitingCard, skipOffstage: false),
            findsNWidgets(2),
          );

          final position = listPosition(tester);
          position.jumpTo(position.maxScrollExtent);
          await tester.pump();
          expect(tester.takeException(), isNull);
          position.jumpTo(0);
          await tester.pump();

          await _tap(tester, 'journey.change');
          await _settle(tester);
          expect(_key('journey.mode'), findsOneWidget);
          expect(tester.takeException(), isNull);
          // A menu opens as an overlay without an error.
          await tester.ensureVisible(_key('journey.direction'));
          await tester.pump();
          await tester.tap(_key('journey.direction'));
          await _frames(tester);
          expect(tester.takeException(), isNull);
        });
      }

      testWidgets('small screen $name: no overflow on a first run (expanded '
          'panel) while loading', (tester) async {
        await pumpHome(tester, size: size, stored: null);
        expect(_key('journey.mode'), findsOneWidget);
        expect(
          find.byKey(const Key('home.loading'), skipOffstage: false),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
        final position = listPosition(tester);
        position.jumpTo(position.maxScrollExtent);
        await tester.pump();
        expect(tester.takeException(), isNull);
      });

      testWidgets('small screen $name: no overflow with the error panel '
          'below an expanded panel', (tester) async {
        failEstimate(kNetworkError);
        failContext(kNetworkError);
        await pumpHome(tester, size: size, stored: null);
        expect(
          find.byKey(const Key('home.estimateError'), skipOffstage: false),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
        final position = listPosition(tester);
        position.jumpTo(position.maxScrollExtent);
        await tester.pump();
        expect(tester.takeException(), isNull);
      });

      testWidgets('small screen $name: no overflow with two old-data banners '
          'above an expanded panel', (tester) async {
        answerEstimate(kJourneyEstimateDemo, isOld: true);
        answerContext(kJourneyContextReal, isOld: true);
        await pumpHome(tester, size: size, stored: null);
        expect(_key('banner.old'), findsNWidgets(2));
        expect(tester.takeException(), isNull);
        final position = listPosition(tester);
        position.jumpTo(position.maxScrollExtent);
        await tester.pump();
        expect(tester.takeException(), isNull);
      });
    }

    testWidgets('small screen: the main list is the only Scrollable of the '
        'screen, also with the panel expanded', (tester) async {
      answerDemo();
      await pumpHome(tester, stored: null);

      expect(find.byType(Scrollable), findsOneWidget);
      final first = tester.widget<Scrollable>(find.byType(Scrollable).first);
      expect(first.axisDirection, AxisDirection.down);
      expect(
        find.ancestor(
          of: _key('home.selection'),
          matching: find.byWidget(first),
        ),
        findsOneWidget,
      );
    });

    // The acceptance test FB-16 (home.total above the NavigationBar inside
    // the real shell) is in test/live/home_first_screen_test.dart: it needs
    // the app's real font, which a test file loads for all of its tests.

    testWidgets('S2 the demo notice stays pinned under the title bar while '
        'Home is scrolled to its end and back (360 x 640)', (tester) async {
      answerDemo();
      await pumpHome(tester, size: const Size(360, 640));

      final notice = await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: _key('home.about'),
      );
      // The amber banners belong to the list, below the notice.
      failEstimate(kNetworkError);
      await _pullToRefresh(tester);
      expectInsideListBelowNotice(tester, _key('banner.old'), notice);
      expect(expectDemoNoticePinned(tester), notice);
      expect(tester.takeException(), isNull);
    });

    testWidgets('S1 real data: no demo notice at the top and none at the end '
        'of the list', (tester) async {
      answerReal();
      await pumpHome(tester, size: const Size(360, 640));

      expectNoDemoNotice(tester);
      await scrollListToEnd(tester);
      expectNoDemoNotice(tester);
      expect(find.text(kDemoNoticeText), findsNothing);
    });

    testWidgets('the notice shows when only the context answer is synthetic '
        '(MADE-UP mix): one synthetic answer marks the whole screen', (
      tester,
    ) async {
      answerEstimate(kJourneyEstimateReal);
      answerContext(kJourneyContextDemo);
      await pumpHome(tester);
      expectDemoNoticePinned(tester);
    });
  });
}
