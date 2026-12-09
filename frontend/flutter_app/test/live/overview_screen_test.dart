// Live area: the page "All checkpoints" (OverviewScreen), which is the old
// Home dashboard moved to a pushed page (docs/ui_simplify_proposal.md, 2.6,
// 5.2; test FB-15). These are the old Home tests with the renamed page keys
// (overview.*): contract 6.8, HM9-1 to HM9-6, SCR9-1 to SCR9-8, UI9-1 to
// UI9-8; test cases T9L-01 to T9L-11, T9L-13 and T9L-34.
//
// What changed with the move: the title is "All checkpoints" with a back
// arrow; there is no greeting, no bell and no avatar; the page runs no
// alert check (the new Home does, test/live/home_screen_test.dart); the two
// buttons push their pages. The checkpoint cards keep their keys
// (home.card.*, home.dir.*).
//
// Inputs: EMPTY = answers of the test-mode API on the empty test database
// (the shapes the real database gives today); SYNTHETIC = answers of the
// demonstration API; MADE-UP = hand edits, hand-made errors and settings.
// None of them is a project result.
import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/features/home/checkpoint_summary_card.dart';
import 'package:causeway_traffic/features/overview/overview_screen.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/demo_notice.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _synTraffic = 'SYNTHETIC_DEMO__traffic_current';
const String _synPredictions = 'SYNTHETIC_DEMO__predictions_current';
const String _emptyTraffic = 'EMPTY_TEST_DB__traffic_current';
const String _emptyPredictions = 'EMPTY_TEST_DB__predictions_current';

const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';
const String _noForecastYet =
    'No forecast yet. This is normal until a forecasting model is switched on.';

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

/// A view tall enough that every card is built at once, so a test can
/// count texts without scrolling (the list builds lazily).
void _setTallView(WidgetTester tester) {
  tester.view.physicalSize = const Size(411, 12000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

Finder _inside(String key, Finder matching) =>
    find.descendant(of: find.byKey(Key(key)), matching: matching);

/// Lets the mocked futures complete (no pumpAndSettle: a pending call may
/// keep a loading indicator spinning, TST9-8).
Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump();
  }
}

Future<void> _pumpOverview(
  WidgetTester tester,
  TestApis apis, {
  bool tall = true,
  FakeLocalNotifier? notifier,
  FakeClock? clock,
}) async {
  if (tall) {
    _setTallView(tester);
  } else {
    setPhoneSize(tester);
  }
  await pumpScreen(
    tester,
    screen: const OverviewScreen(),
    location: AppRoutes.overview,
    apis: apis,
    notifier: notifier,
    clock: clock,
  );
  await _settle(tester);
}

/// Pull to refresh on the page and let the indicator finish. The pull is done
/// on a phone-sized view (the indicator arms after a pull of a share of the
/// view height), then the view size of the test is put back.
Future<void> _pullToRefresh(WidgetTester tester) async {
  final before = tester.view.physicalSize;
  tester.view.physicalSize = const Size(411, 891);
  await tester.pump();
  await tester.fling(
    find.byKey(const Key('overview.refresh')),
    const Offset(0, 600),
    1000,
  );
  await tester.pump();
  await tester.pump(const Duration(seconds: 1));
  await _settle(tester);
  await tester.pump(const Duration(seconds: 1));
  tester.view.physicalSize = before;
  await _settle(tester);
}

/// One direction of a traffic or predictions body.
Map<String, dynamic> _direction(Map<String, dynamic> body, int cp, int d) {
  final checkpoint = (body['checkpoints'] as List)[cp] as Map<String, dynamic>;
  return (checkpoint['directions'] as List)[d] as Map<String, dynamic>;
}

/// The text of every Text widget found by [finder].
List<String> _texts(WidgetTester tester, Finder finder) => [
  for (final text in tester.widgetList<Text>(finder))
    text.data ?? text.textSpan?.toPlainText() ?? '',
];

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  void answerTraffic(
    Map<String, dynamic> body, {
    bool isOld = false,
    DateTime? at,
  }) {
    final data = TrafficCurrent.fromJson(body);
    when(
      () => apis.traffic.current(),
    ).thenAnswer((_) async => isOld ? old(data, at: at) : live(data, at: at));
  }

  void answerPredictions(Map<String, dynamic> body, {bool isOld = false}) {
    final data = PredictionsCurrent.fromJson(body);
    when(() => apis.predictions.current())
        .thenAnswer((_) async => isOld ? old(data) : live(data));
  }

  void answerSynthetic() {
    answerTraffic(sampleBody(_synTraffic));
    answerPredictions(sampleBody(_synPredictions));
  }

  void failBoth(AppError error) {
    when(() => apis.traffic.current()).thenAnswer((_) => Future.error(error));
    when(() => apis.predictions.current())
        .thenAnswer((_) => Future.error(error));
  }

  testWidgets('FB-15 the page is titled "All checkpoints", has a back arrow '
      'and shows no greeting, no bell and no avatar (contract 2.6, 5.2)', (
    tester,
  ) async {
    answerSynthetic();
    await _pumpOverview(tester, apis, tall: false);

    expect(
      find.descendant(
        of: find.byType(AppBar),
        matching: find.text('All checkpoints'),
      ),
      findsOneWidget,
    );
    expect(find.text('Causeway Traffic'), findsNothing);
    // No greeting header.
    expect(find.byKey(const Key('home.header')), findsNothing);
    expect(find.text('Your Causeway traffic overview'), findsNothing);
    expect(find.textContaining('Good '), findsNothing);
    // No header actions: the only top-bar control is the back arrow.
    expect(find.byType(AppTopActions), findsNothing);
    for (final key in ['nav.alerts', 'nav.settings', 'nav.theme']) {
      expect(find.byKey(Key(key)), findsNothing, reason: key);
    }
    // Opened directly (no page below), the arrow goes to Home.
    expect(find.byTooltip('Back'), findsOneWidget);
    await tester.tap(find.byTooltip('Back'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('route: /home'), findsOneWidget);
  });

  for (final (key, route) in const [
    ('overview.openMap', '/map'),
    ('overview.openPredictions', '/predictions'),
  ]) {
    testWidgets('FB-15 the button $key pushes $route and the page stays '
        'below it (contract 5.2: push, not go)', (tester) async {
      answerSynthetic();
      await _pumpOverview(tester, apis);
      await tester.ensureVisible(find.byKey(Key(key)));
      await tester.pump();
      await tester.tap(find.byKey(Key(key)));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));

      expect(find.text('route: $route'), findsOneWidget);
      // Pushed: the page is still in the tree under the new one.
      expect(find.byType(OverviewScreen, skipOffstage: false), findsOneWidget);
      final router = GoRouter.of(tester.element(find.text('route: $route')));
      expect(router.canPop(), isTrue);
      router.pop();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      expect(find.byKey(Key(key)), findsOneWidget);
    });
  }

  testWidgets('FB-15 the old Home keys are gone from the page: its own keys '
      'start with overview. (contract 5.2)', (tester) async {
    answerSynthetic();
    await _pumpOverview(tester, apis);

    for (final key in [
      'overview.refresh',
      'overview.levelRule',
      'overview.model',
      'overview.map',
      'overview.openMap',
      'overview.ai',
      'overview.ai.direction',
      'overview.ai.cp.WOODLANDS',
      'overview.openPredictions',
    ]) {
      expect(find.byKey(Key(key)), findsOneWidget, reason: key);
    }
    for (final key in [
      'home.refresh',
      'home.levelRule',
      'home.model',
      'home.map',
      'home.openMap',
      'home.ai',
      'home.ai.direction',
      'home.openPredictions',
    ]) {
      expect(find.byKey(Key(key)), findsNothing, reason: key);
    }
    // The checkpoint cards keep their keys (the Phase 10 markers read them).
    expect(find.byKey(const Key('home.card.WOODLANDS')), findsOneWidget);
    expect(
      find.byKey(const Key('home.dir.WOODLANDS.SG_TO_MY')),
      findsOneWidget,
    );
  });

  testWidgets('T9L-01 with both calls pending the page shows the loading state '
      '(rule SCR9-1, HM9-2)', (tester) async {
    // Rule (contract HM9-2): both loading the first time -> LoadingState.
    await _pumpOverview(tester, apis, tall: false);

    expect(find.byKey(const Key('state.loading')), findsOneWidget);
    expect(find.byType(CheckpointSummaryCard), findsNothing);
    verify(() => apis.traffic.current()).called(1);
    verify(() => apis.predictions.current()).called(1);
  });

  testWidgets('T9L-02 EMPTY answers (today\'s real state): no forecast yet, '
      'no level with its reason, paired labels, no demo banner, no minutes '
      '(rule SC9-5, HM9-4, HM9-5, UI9-3, UI9-6)', (tester) async {
    answerTraffic(sampleBody(_emptyTraffic));
    answerPredictions(sampleBody(_emptyPredictions));
    // Rule (contract SC9-5): the normal state today, shown as information.
    await _pumpOverview(tester, apis);

    expect(find.byType(CheckpointSummaryCard), findsNWidgets(4));
    expect(find.text(_noForecastYet), findsNWidgets(8));
    expect(
      _inside(
        'home.card.WOODLANDS',
        find.text('No level: no confirmed camera region yet'),
      ),
      findsNWidgets(2),
    );
    expect(
      _inside(
        'home.card.WOODLANDS',
        find.text('No confirmed camera region yet, so no counts are shown.'),
      ),
      findsNWidgets(2),
    );
    expect(
      _inside(
        'home.card.JB_CIQ',
        find.text(
          'Paired estimate copied from WOODLANDS (Singapore side); no camera '
          'at this checkpoint',
        ),
      ),
      findsOneWidget,
    );
    expect(
      _inside('home.card.JB_CIQ', find.text('Confidence: Low')),
      findsNWidgets(2),
    );
    expect(
      _inside(
        'home.card.SECOND_LINK',
        find.text(
          'Paired estimate copied from TUAS (Singapore side); no camera at '
          'this checkpoint',
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.text('Forecasting model: none is serving yet.'),
      findsOneWidget,
    );
    const note =
        'No serving forecaster: a level is shown only from the provisional '
        "thresholds of the rows' own detector version, and it is marked "
        'provisional.';
    expect(find.text(note), findsOneWidget);
    expect(
      tester.widget<Text>(find.byKey(const Key('overview.levelRule'))).data,
      note,
    );
    expect(find.text('How levels are worked out'), findsOneWidget);
    expect(find.byKey(const Key('banner.demo')), findsNothing);
    expect(find.text('Demonstration data - not real traffic'), findsNothing);
    expect(find.byKey(const Key('banner.old')), findsNothing);
    expect(
      find.text('Measured traffic received: 22 Nov 2026, 00:30 SGT'),
      findsOneWidget,
    );
    expect(
      find.text('Forecasts received: 22 Nov 2026, 00:30 SGT'),
      findsOneWidget,
    );
    expect(
      find.text(
        'Traffic images: LTA DataMall / data.gov.sg (Singapore Open Data '
        'Licence version 1.0)',
      ),
      findsOneWidget,
    );
    // UI9-3, UI9-8: no figure in minutes and no zero shown for a missing
    // value anywhere in the cards.
    final cardTexts = _texts(
      tester,
      find.descendant(
        of: find.byType(CheckpointSummaryCard),
        matching: find.byType(Text),
      ),
    );
    expect(cardTexts, isNotEmpty);
    final minutes = RegExp(r'\d(\.\d)? min\b');
    for (final text in cardTexts) {
      expect(minutes.hasMatch(text), isFalse, reason: text);
      expect(text, isNot(anyOf('0', '0.0', '-', '0 min')));
    }
    expect(find.textContaining('Vehicles'), findsNothing);
  });

  testWidgets('T9L-03 SYNTHETIC answers: demo banner and the API values '
      'unchanged for WOODLANDS SG_TO_MY (rule UI9-6, HM9-4, HM9-5, HM9-6)', (
    tester,
  ) async {
    answerSynthetic();
    // Rule (contract HM9-6): the card shows the API's values unchanged.
    await _pumpOverview(tester, apis);

    expect(find.byKey(const Key('banner.demo')), findsOneWidget);
    expect(find.text('Demonstration data - not real traffic'), findsOneWidget);
    const dir = 'home.dir.WOODLANDS.SG_TO_MY';
    // One level chip for "Measured now" and one for the forecast.
    expect(_inside(dir, find.text('Congestion: Low')), findsNWidgets(2));
    for (final text in [
      'Singapore to Malaysia',
      'Measured now',
      'Vehicles: 5',
      'Observed: 22 Nov 2026, 00:20 SGT',
      'Confidence: not rated for camera counts.',
      'Detector: not named in this answer.',
      'Forecast',
      '30-minute forecast',
      'Waiting time: 13.6 min (range 4.5 to 22.7 min)',
      'Car waiting time at this checkpoint only; total journey time is not '
          'estimated.',
      'Confidence: Unavailable',
      'For: 22 Nov 2026, 00:50 SGT',
      'Forecast made: 22 Nov 2026, 00:28 SGT',
    ]) {
      expect(_inside(dir, find.text(text)), findsOneWidget, reason: text);
    }
    // C9-23: the card shows the 30-minute step only, not the observation.
    expect(_inside(dir, find.text('Latest observation')), findsNothing);
    expect(
      _inside(dir, find.text('Waiting time: 11.2 min (range 6.1 to 16.2 min)')),
      findsNothing,
    );
    // UI9-8: the score is never shown here and never in minutes.
    expect(find.textContaining('Congestion score'), findsNothing);
    expect(
      find.text(
        'Forecasting model: random_forest/demo-p7-probe-r20261120t111512, '
        'trained on synthetic data.',
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('overview.model')), findsOneWidget);
    // HM9-1, owner decision O8-1: the page never calls the planner.
    verifyNever(() => apis.planner.recommend(any()));
  });

  testWidgets('T9L-04 a paired JB_CIQ forecast: the null wait reads "not '
      'enough measured data yet", with the paired label (rule UI9-3, WT9-1, '
      'HM9-5)', (tester) async {
    answerSynthetic();
    // Rule (contract WT9-1): paired_estimate -> the bracket text.
    await _pumpOverview(tester, apis);

    const dir = 'home.dir.JB_CIQ.SG_TO_MY';
    expect(
      _inside(
        dir,
        find.text(
          'Waiting time: not enough measured data yet (none is given for a '
          'paired estimate)',
        ),
      ),
      findsOneWidget,
    );
    expect(
      _inside(
        dir,
        find.text(
          'Paired estimate copied from WOODLANDS (Singapore side); no camera '
          'at this checkpoint',
        ),
      ),
      findsOneWidget,
    );
    expect(
      _inside(dir, find.text('Observed at WOODLANDS: 22 Nov 2026, 00:20 SGT')),
      findsOneWidget,
    );
    expect(_inside(dir, find.text('Confidence: Low')), findsOneWidget);
    for (final text in _texts(tester, _inside(dir, find.byType(Text)))) {
      expect(text, isNot(anyOf('0', '0.0', '-', '0 min', '0.0 min')));
    }
    // The card itself is labelled as a paired estimate (HM9-3).
    expect(
      _inside(
        'home.card.JB_CIQ',
        find.text(
          'Paired estimate copied from WOODLANDS (Singapore side); no camera '
          'at this checkpoint',
        ),
      ),
      findsNWidgets(3),
    );
    // MY_TO_SG at WOODLANDS has no wait either (not_enough_measured_data).
    expect(
      _inside(
        'home.dir.WOODLANDS.MY_TO_SG',
        find.text('Waiting time: not enough measured data yet'),
      ),
      findsOneWidget,
    );
  });

  testWidgets('T9L-05 an old traffic answer: the old-data banner and old '
      'timestamps; the live forecasts stay current (rule UI9-7, CA9-3)', (
    tester,
  ) async {
    // The cached answer was received at 00:10 SGT, 20 minutes before now.
    answerTraffic(
      sampleBody(_synTraffic),
      isOld: true,
      at: DateTime.utc(2026, 11, 21, 16, 10),
    );
    answerPredictions(sampleBody(_synPredictions));
    // Rule (contract UI9-7): banner with the subject and isOld timestamps.
    await _pumpOverview(tester, apis);

    expect(
      find.text(
        'Old data: measured traffic. The latest request failed, so this is the '
        'last answer received, at 22 Nov 2026, 00:10 SGT. It is not current.',
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('banner.old')), findsOneWidget);
    expect(
      _inside(
        'home.dir.WOODLANDS.SG_TO_MY',
        find.text('Observed: 22 Nov 2026, 00:20 SGT (old data)'),
      ),
      findsOneWidget,
    );
    expect(find.text('Observed: 22 Nov 2026, 00:20 SGT'), findsNothing);
    expect(
      find.text('Measured traffic received: 22 Nov 2026, 00:10 SGT (old data)'),
      findsOneWidget,
    );
    expect(
      find.text('Forecasts received: 22 Nov 2026, 00:30 SGT'),
      findsOneWidget,
    );
    expect(
      _inside(
        'home.dir.WOODLANDS.SG_TO_MY',
        find.text('For: 22 Nov 2026, 00:50 SGT'),
      ),
      findsOneWidget,
    );
    expect(find.textContaining('Old data: forecasts'), findsNothing);
  });

  testWidgets('T9L-06 both calls failing with nothing to show: the error '
      'state; retry calls both again (rule SCR9-2, HM9-2)', (tester) async {
    failBoth(kNetworkError);
    // Rule (contract HM9-2): both failed -> ErrorState(traffic error).
    await _pumpOverview(tester, apis, tall: false);

    expect(find.byKey(const Key('state.error')), findsOneWidget);
    expect(find.text(_networkText), findsOneWidget);
    expect(find.byType(CheckpointSummaryCard), findsNothing);
    await tester.tap(find.byKey(const Key('state.retry')));
    await _settle(tester);
    verify(() => apis.traffic.current()).called(2);
    verify(() => apis.predictions.current()).called(2);
  });

  testWidgets('T9L-07 traffic failing, predictions OK: the traffic error '
      'line and the cards from the predictions (rule HM9-2)', (tester) async {
    when(() => apis.traffic.current())
        .thenAnswer((_) => Future.error(kNetworkError));
    answerPredictions(sampleBody(_synPredictions));
    // Rule (contract HM9-2): one failed -> its line and the other's cards.
    await _pumpOverview(tester, apis);

    expect(
      find.text('Measured traffic could not be loaded: $_networkText'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('overview.trafficError')), findsOneWidget);
    expect(find.byKey(const Key('state.error')), findsNothing);
    expect(find.byType(CheckpointSummaryCard), findsNWidgets(4));
    expect(
      _inside('home.dir.WOODLANDS.SG_TO_MY', find.text('30-minute forecast')),
      findsOneWidget,
    );
    expect(find.text('Measured now'), findsNothing);
    expect(find.textContaining('Vehicles'), findsNothing);
    expect(find.byKey(const Key('overview.levelRule')), findsNothing);
  });

  testWidgets('HM9-2 predictions failing, traffic OK: the forecast error '
      'line and the measured cards (rule HM9-2)', (tester) async {
    answerTraffic(sampleBody(_synTraffic));
    when(() => apis.predictions.current())
        .thenAnswer((_) => Future.error(kNetworkError));
    // Rule (contract HM9-2): one failed -> its line and the other's cards.
    await _pumpOverview(tester, apis);

    expect(
      find.text('Forecasts could not be loaded: $_networkText'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('overview.forecastError')), findsOneWidget);
    expect(
      _inside('home.dir.WOODLANDS.SG_TO_MY', find.text('Vehicles: 5')),
      findsOneWidget,
    );
    expect(find.text('Forecast'), findsNothing);
    expect(find.byKey(const Key('overview.model')), findsNothing);
  });

  testWidgets('T9L-08 a provisional HIGH level is labelled provisional with '
      'the detector line (rule HM9-4, F9-6, UI9-4)', (tester) async {
    // MADE-UP: WOODLANDS SG_TO_MY made a provisional HIGH level.
    answerTraffic(
      editedSample(_synTraffic, (body) {
        final d = _direction(body, 0, 0);
        d['congestion_level'] = 'HIGH';
        d['level_is_provisional'] = true;
        d['detector_status'] = 'provisional';
        d['detector_accuracy'] = 'not measured: MADEUP';
      }),
    );
    answerPredictions(sampleBody(_synPredictions));
    // Rule (contract HM9-4): LevelChip plus ProvisionalLabel.
    await _pumpOverview(tester, apis);

    const dir = 'home.dir.WOODLANDS.SG_TO_MY';
    expect(_inside(dir, find.text('Congestion: Heavy')), findsOneWidget);
    expect(
      _inside(
        dir,
        find.text('Provisional level (from provisional detector thresholds)'),
      ),
      findsOneWidget,
    );
    expect(
      _inside(
        dir,
        find.text('Detector: provisional; accuracy: not measured: MADEUP.'),
      ),
      findsOneWidget,
    );
    // The other direction keeps its own, non-provisional level.
    expect(
      _inside(
        'home.dir.WOODLANDS.MY_TO_SG',
        find.text('Provisional level (from provisional detector thresholds)'),
      ),
      findsNothing,
    );
  });

  testWidgets('T9L-08 counts without a level show "No level: no congestion '
      'score for these rows" and the count (rule HM9-4, F9-6)', (tester) async {
    // MADE-UP: WOODLANDS SG_TO_MY keeps its counts but has no level.
    answerTraffic(
      editedSample(_synTraffic, (body) {
        final d = _direction(body, 0, 0);
        d['congestion_level'] = null;
        d['congestion_score'] = null;
        d['level_unavailable_reason'] = 'score_not_available';
      }),
    );
    answerPredictions(sampleBody(_synPredictions));
    // Rule (contract HM9-4): noLevel(reason) and the vehicles text.
    await _pumpOverview(tester, apis);

    const dir = 'home.dir.WOODLANDS.SG_TO_MY';
    expect(
      _inside(dir, find.text('No level: no congestion score for these rows')),
      findsOneWidget,
    );
    expect(_inside(dir, find.text('Vehicles: 5')), findsOneWidget);
    expect(
      _inside(dir, find.text('Confidence: not rated for camera counts.')),
      findsOneWidget,
    );
    // The measured part of this direction shows no level chip; the only
    // chip left is the forecast's.
    expect(_inside(dir, find.text('Congestion: Low')), findsOneWidget);
    expect(
      _inside(
        dir,
        find.text('Provisional level (from provisional detector thresholds)'),
      ),
      findsNothing,
    );
  });

  testWidgets('T9L-09 lower-bound counts read "at least" (rule HM9-4)', (
    tester,
  ) async {
    // MADE-UP: WOODLANDS SG_TO_MY counts marked as a lower bound.
    answerTraffic(
      editedSample(_synTraffic, (body) {
        _direction(body, 0, 0)['counts_are_lower_bound'] = true;
      }),
    );
    answerPredictions(sampleBody(_synPredictions));
    // Rule (contract HM9-4): vehicles(total, lowerBound: true).
    await _pumpOverview(tester, apis);

    const dir = 'home.dir.WOODLANDS.SG_TO_MY';
    expect(_inside(dir, find.text('Vehicles: at least 5')), findsOneWidget);
    expect(_inside(dir, find.text('Vehicles: 5')), findsNothing);
  });

  testWidgets('T9L-10 tapping the WOODLANDS card opens its checkpoint '
      '(rule NV9-6, HM9-3)', (tester) async {
    answerTraffic(sampleBody(_emptyTraffic));
    answerPredictions(sampleBody(_emptyPredictions));
    await _pumpOverview(tester, apis, tall: false);
    final title = _inside(
      'home.card.WOODLANDS',
      find.text('Woodlands Checkpoint'),
    );
    // Rule (contract HM9-3): tap -> context.push(AppRoutes.checkpoint(code)).
    await tester.tap(title);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('route: /checkpoint/WOODLANDS'), findsOneWidget);
  });

  testWidgets('T9L-11 pull to refresh calls both APIs a second time '
      '(rule HM9-1, SCR9-5)', (tester) async {
    answerSynthetic();
    await _pumpOverview(tester, apis);
    verify(() => apis.traffic.current()).called(1);
    verify(() => apis.predictions.current()).called(1);
    // Rule (contract HM9-1): pull to refresh (overview.refresh) reloads both.
    await _pullToRefresh(tester);
    verify(() => apis.traffic.current()).called(1);
    verify(() => apis.predictions.current()).called(1);
    // A refresh of the same request keeps the figures (SCR9-1).
    expect(
      _inside('home.dir.WOODLANDS.SG_TO_MY', find.text('Vehicles: 5')),
      findsOneWidget,
    );
  });

  testWidgets('T9L-13 a stale forecast is never shown as current '
      '(rule HM9-5)', (tester) async {
    answerTraffic(sampleBody(_synTraffic));
    // MADE-UP: WOODLANDS SG_TO_MY forecast marked stale, without horizons.
    answerPredictions(
      editedSample(_synPredictions, (body) {
        final d = _direction(body, 0, 0);
        d['status'] = 'stale';
        d['horizons'] = <Object>[];
      }),
    );
    // Rule (contract HM9-5): stale -> staleForecast(generatedAt).
    await _pumpOverview(tester, apis);

    const dir = 'home.dir.WOODLANDS.SG_TO_MY';
    expect(
      _inside(
        dir,
        find.text(
          'Forecast out of date (made 22 Nov 2026, 00:28 SGT). It is not shown '
          'as current.',
        ),
      ),
      findsOneWidget,
    );
    expect(_inside(dir, find.text('30-minute forecast')), findsNothing);
    expect(_inside(dir, find.textContaining('Waiting time')), findsNothing);
    expect(_inside(dir, find.textContaining('Forecast made')), findsNothing);
  });

  testWidgets('HM9-2 an empty checkpoint list shows the empty state '
      '(rule HM9-2)', (tester) async {
    // MADE-UP: both EMPTY answers with every checkpoint removed.
    answerTraffic(
      editedSample(_emptyTraffic, (b) => b['checkpoints'] = <Object>[]),
    );
    answerPredictions(
      editedSample(_emptyPredictions, (b) => b['checkpoints'] = <Object>[]),
    );
    // Rule (contract HM9-2): EmptyState with the fixed message.
    await _pumpOverview(tester, apis);

    expect(find.byKey(const Key('state.empty')), findsOneWidget);
    expect(
      find.text('No checkpoints are set up on the server.'),
      findsOneWidget,
    );
    expect(find.byType(CheckpointSummaryCard), findsNothing);
  });

  testWidgets('FB-15 the page runs no alert check: SYNTHETIC forecasts that '
      'would raise an alert on Home raise none here and the alert settings '
      'are never read (contract 5.2)', (tester) async {
    answerSynthetic();
    // MADE-UP settings that raise two alerts on Home with these answers.
    when(() => apis.users.getNotificationSettings())
        .thenAnswer((_) async => _waitAtOneMinute);
    final notifier = FakeLocalNotifier(permitted: true);
    await _pumpOverview(tester, apis, notifier: notifier);
    await _pullToRefresh(tester);

    expect(find.byType(CheckpointSummaryCard), findsNWidgets(4));
    expect(notifier.shown, isEmpty);
    expect(notifier.requestCount, 0);
    verifyNever(() => apis.users.getNotificationSettings());
    verifyNever(() => apis.users.getPreferences());
  });

  testWidgets('UI9-7 old forecasts at the first load show the old-data '
      'banner (rule UI9-7)', (tester) async {
    answerTraffic(sampleBody(_synTraffic));
    answerPredictions(sampleBody(_synPredictions), isOld: true);
    await _pumpOverview(tester, apis);

    expect(
      find.text(
        'Old data: forecasts. The latest request failed, so this is the last '
        'answer received, at 22 Nov 2026, 00:30 SGT. It is not current.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('T9L-34 a failed refresh keeps the previous answers marked '
      'old (rule SCR9-8 case 1, UI9-7)', (tester) async {
    answerSynthetic();
    final clock = FakeClock(kTestNow);
    await _pumpOverview(tester, apis, clock: clock);
    expect(find.byKey(const Key('banner.old')), findsNothing);

    // MADE-UP: the server stops answering (the mocks throw, no cache), and
    // the failed request is made 7 minutes later (00:37 SGT).
    failBoth(kNetworkError);
    clock.advance(const Duration(minutes: 7));
    // Rule (contract SCR9-8 case 1): allowsOldAnswer and a previous Fetched
    // of the same request -> shown old, with its own receivedAt.
    await _pullToRefresh(tester);

    expect(
      find.text(
        'Old data: measured traffic. The latest request failed, so this is the '
        'last answer received, at 22 Nov 2026, 00:30 SGT. It is not current.',
      ),
      findsOneWidget,
    );
    expect(
      find.text(
        'Old data: forecasts. The latest request failed, so this is the last '
        'answer received, at 22 Nov 2026, 00:30 SGT. It is not current.',
      ),
      findsOneWidget,
    );
    expect(
      _inside(
        'home.dir.WOODLANDS.SG_TO_MY',
        find.text('Observed: 22 Nov 2026, 00:20 SGT (old data)'),
      ),
      findsOneWidget,
    );
    expect(find.text('Observed: 22 Nov 2026, 00:20 SGT'), findsNothing);
    expect(
      _inside(
        'home.dir.WOODLANDS.SG_TO_MY',
        find.text('For: 22 Nov 2026, 00:50 SGT (old data)'),
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('state.error')), findsNothing);
    expect(find.textContaining('00:37'), findsNothing);
  });

  testWidgets('T9L-34 a refresh failing with a 404 drops the earlier '
      'figures and shows the error (rule SCR9-8 case 2, AE9-4)', (
    tester,
  ) async {
    answerSynthetic();
    await _pumpOverview(tester, apis);
    expect(find.text('Vehicles: 5'), findsOneWidget);

    // MADE-UP: both calls now answer 404 not_found (no allowsOldAnswer).
    failBoth(_notFound);
    // Rule (contract SCR9-8 case 2): the previous data is dropped.
    await _pullToRefresh(tester);

    expect(find.byKey(const Key('state.error')), findsOneWidget);
    expect(find.text('Not found.'), findsOneWidget);
    expect(find.text('Vehicles: 5'), findsNothing);
    expect(find.byType(CheckpointSummaryCard), findsNothing);
    expect(find.byKey(const Key('banner.old')), findsNothing);
    expect(find.byKey(const Key('banner.demo')), findsNothing);
  });

  for (final syntheticPart in const ['forecasts', 'measured traffic']) {
    testWidgets('UI9-6: the demonstration banner shows when only the '
        '$syntheticPart answer is synthetic (MADE-UP mix)', (tester) async {
      if (syntheticPart == 'forecasts') {
        answerTraffic(sampleBody(_emptyTraffic));
        answerPredictions(sampleBody(_synPredictions));
      } else {
        answerTraffic(sampleBody(_synTraffic));
        answerPredictions(sampleBody(_emptyPredictions));
      }
      // Rule (contract UI9-6): any synthetic answer on the screen gets the
      // banner.
      await _pumpOverview(tester, apis);

      expect(
        find.text('Demonstration data - not real traffic'),
        findsOneWidget,
      );
    });
  }
  testWidgets('SCR9-9: after a long pause the answers shown are marked as '
      'updating until the refresh ends', (tester) async {
    answerSynthetic();
    final clock = FakeClock(kTestNow);
    await _pumpOverview(tester, apis, clock: clock);
    expect(find.byKey(const Key('banner.updating')), findsNothing);

    // MADE-UP: the app is in the background for 3 hours (more than twice
    // the refresh interval of the test, 1 hour), and the refresh that starts
    // on return has no answer yet.
    final traffic = Completer<Fetched<TrafficCurrent>>();
    final predictions = Completer<Fetched<PredictionsCurrent>>();
    when(() => apis.traffic.current()).thenAnswer((_) => traffic.future);
    when(() => apis.predictions.current())
        .thenAnswer((_) => predictions.future);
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
    for (final subject in ['measured traffic', 'forecasts']) {
      expect(
        find.text(
          'Updating: $subject. The answer shown was received at 22 Nov 2026, '
          '00:30 SGT, so it may not be current.',
        ),
        findsOneWidget,
        reason: subject,
      );
    }
    expect(find.byKey(const Key('banner.old')), findsNothing);

    traffic.complete(
      live(TrafficCurrent.fromJson(sampleBody(_synTraffic)), at: clock.now),
    );
    predictions.complete(
      live(
        PredictionsCurrent.fromJson(sampleBody(_synPredictions)),
        at: clock.now,
      ),
    );
    await _settle(tester);
    expect(find.byKey(const Key('banner.updating')), findsNothing);
    expect(
      find.text('Measured traffic received: 22 Nov 2026, 03:30 SGT'),
      findsOneWidget,
    );
  });

  testWidgets('SCR9-9: a short pause (less than twice the interval) adds no '
      'updating mark', (tester) async {
    answerSynthetic();
    final clock = FakeClock(kTestNow);
    await _pumpOverview(tester, apis, clock: clock);
    final traffic = Completer<Fetched<TrafficCurrent>>();
    when(() => apis.traffic.current()).thenAnswer((_) => traffic.future);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
    clock.advance(const Duration(minutes: 90));
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await _settle(tester);
    expect(find.byKey(const Key('banner.updating')), findsNothing);
    traffic.complete(
      live(TrafficCurrent.fromJson(sampleBody(_synTraffic)), at: clock.now),
    );
    await _settle(tester);
  });

  // The demonstration notice is fixed under the title bar (UI9-6 as changed
  // on 25 November 2026; rules PIN-1 to PIN-3 of that contract). All these
  // tests use the phone size, so the list really scrolls.
  group('the pinned demonstration notice (PIN-1)', () {
    final footer = find.byKey(const Key('footer.attribution'));

    /// Starts a pull to refresh and leaves it running (the mocked calls
    /// must be pending).
    Future<void> startPull(WidgetTester tester) async {
      await tester.fling(
        find.byKey(const Key('overview.refresh')),
        const Offset(0, 600),
        1000,
      );
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
    }

    testWidgets('PIN-H1 SYNTHETIC answers: the notice stays under the title '
        'bar while the list is scrolled to its end and back', (tester) async {
      answerSynthetic();
      await _pumpOverview(tester, apis, tall: false);

      // Rule PIN-1: pinned at every scroll position, exactly once.
      final notice = await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: footer,
      );
      // At the end of the list invented figures are in view (since the UI
      // redesign: the AI overview panel with its forecast figures),
      // together with the notice.
      await scrollListToEnd(tester);
      expect(
        isInListView(tester, find.byKey(const Key('overview.ai')), notice),
        isTrue,
        reason: 'the AI overview is in view at the end of the list',
      );
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-H2 EMPTY (real) answers: no notice at the top and none '
        'at the end of the list', (tester) async {
      answerTraffic(sampleBody(_emptyTraffic));
      answerPredictions(sampleBody(_emptyPredictions));
      await _pumpOverview(tester, apis, tall: false);

      // Rule (hard rule 4): the notice is never shown for real data.
      expect(find.byType(CheckpointSummaryCard), findsWidgets);
      expectNoDemoNotice(tester);
      await scrollListToEnd(tester);
      expect(footer, findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-H3 a refresh is running with kept SYNTHETIC data and the '
        'list is at its end: the notice is still pinned', (tester) async {
      answerSynthetic();
      await _pumpOverview(tester, apis, tall: false);
      final notice = expectDemoNoticePinned(tester);

      // MADE-UP: the refresh has no answer yet.
      final traffic = Completer<Fetched<TrafficCurrent>>();
      final predictions = Completer<Fetched<PredictionsCurrent>>();
      when(() => apis.traffic.current()).thenAnswer((_) => traffic.future);
      when(() => apis.predictions.current())
          .thenAnswer((_) => predictions.future);
      await startPull(tester);
      verify(() => apis.traffic.current()).called(2);
      await scrollListToEnd(tester);

      // Rule PIN-1: loading with kept data is still demonstration data.
      expect(expectDemoNoticePinned(tester), notice);
      expect(footer, findsOneWidget);

      traffic.complete(live(TrafficCurrent.fromJson(sampleBody(_synTraffic))));
      predictions.complete(
        live(PredictionsCurrent.fromJson(sampleBody(_synPredictions))),
      );
      await _settle(tester);
      await tester.pump(const Duration(seconds: 1));
      await _settle(tester);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-H4 old SYNTHETIC data after a network failure: the '
        'notice is pinned; the two old-data banners stay in the list and '
        'still scroll away', (tester) async {
      answerSynthetic();
      await _pumpOverview(tester, apis, tall: false);
      expectDemoNoticePinned(tester);

      // MADE-UP: the server stops answering.
      failBoth(kNetworkError);
      await _pullToRefresh(tester);

      final notice = expectDemoNoticePinned(tester);
      final oldBanners = find.byKey(const Key('banner.old'));
      expect(oldBanners, findsNWidgets(2));
      // The amber banners keep their behaviour: list children, below the
      // notice, scrolling with the list.
      expectInsideListBelowNotice(tester, oldBanners, notice);
      expect(isInListView(tester, oldBanners, notice), isTrue);
      await scrollListToEnd(tester);
      expect(isInListView(tester, oldBanners, notice), isFalse);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-H5 the forecasts failed and the measured traffic is '
        'SYNTHETIC: the notice is pinned above the error line', (tester) async {
      answerTraffic(sampleBody(_synTraffic));
      when(() => apis.predictions.current())
          .thenAnswer((_) => Future.error(kNetworkError));
      await _pumpOverview(tester, apis, tall: false);

      final notice = expectDemoNoticePinned(tester);
      expectInsideListBelowNotice(
        tester,
        find.byKey(const Key('overview.forecastError')),
        notice,
      );
    });

    for (final syntheticPart in const ['forecasts', 'measured traffic']) {
      testWidgets('PIN-H5 MIXED (rule PIN-3): only the $syntheticPart answer '
          'is synthetic, the other is real: the notice is pinned', (
        tester,
      ) async {
        // MADE-UP mix of a demonstration answer and a real (EMPTY) answer.
        if (syntheticPart == 'forecasts') {
          answerTraffic(sampleBody(_emptyTraffic));
          answerPredictions(sampleBody(_synPredictions));
        } else {
          answerTraffic(sampleBody(_synTraffic));
          answerPredictions(sampleBody(_emptyPredictions));
        }
        await _pumpOverview(tester, apis, tall: false);

        // Rule PIN-3: one demonstration answer marks the whole screen. The
        // notice then also stands above the real part.
        final notice = expectDemoNoticePinned(tester);
        await scrollListToEnd(tester);
        expect(expectDemoNoticePinned(tester), notice);
      });
    }

    testWidgets('PIN-H6 a SYNTHETIC answer with no checkpoints: the notice is '
        'pinned and the empty text is in the list below it', (tester) async {
      // MADE-UP: both SYNTHETIC answers with every checkpoint removed.
      answerTraffic(
        editedSample(_synTraffic, (b) => b['checkpoints'] = <Object>[]),
      );
      answerPredictions(
        editedSample(_synPredictions, (b) => b['checkpoints'] = <Object>[]),
      );
      await _pumpOverview(tester, apis, tall: false);

      final notice = expectDemoNoticePinned(tester);
      expectInsideListBelowNotice(
        tester,
        find.text('No checkpoints are set up on the server.'),
        notice,
      );
    });

    testWidgets('PIN-H7 the first load (both calls pending) shows no notice', (
      tester,
    ) async {
      await _pumpOverview(tester, apis, tall: false);

      // Rule PIN-1: no figure on the screen, no notice.
      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-H7 both calls failed with nothing kept: no notice', (
      tester,
    ) async {
      failBoth(kNetworkError);
      await _pumpOverview(tester, apis, tall: false);

      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-H8 SYNTHETIC data, then a refresh that drops it (404): '
        'the notice goes with the data', (tester) async {
      answerSynthetic();
      await _pumpOverview(tester, apis, tall: false);
      expectDemoNoticePinned(tester);

      // MADE-UP: both calls now answer 404 not_found.
      failBoth(_notFound);
      await _pullToRefresh(tester);

      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expect(find.byType(CheckpointSummaryCard), findsNothing);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-H8 SYNTHETIC data, then a refresh that brings REAL '
        'answers: no notice afterwards', (tester) async {
      answerSynthetic();
      await _pumpOverview(tester, apis, tall: false);
      expectDemoNoticePinned(tester);

      // MADE-UP: the server at this address now gives real (EMPTY) answers.
      answerTraffic(sampleBody(_emptyTraffic));
      answerPredictions(sampleBody(_emptyPredictions));
      await _pullToRefresh(tester);

      // Rule (hard rule 4): never shown for real data.
      expect(find.text(_noForecastYet), findsWidgets);
      expectNoDemoNotice(tester);
      await scrollListToEnd(tester);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-H9 after a long pause the two updating banners are in '
        'the list, below the pinned notice (SCR9-9 unchanged)', (tester) async {
      answerSynthetic();
      final clock = FakeClock(kTestNow);
      await _pumpOverview(tester, apis, tall: false, clock: clock);
      expectDemoNoticePinned(tester);

      // MADE-UP: 3 hours in the background; the refresh on return has no
      // answer yet.
      final traffic = Completer<Fetched<TrafficCurrent>>();
      final predictions = Completer<Fetched<PredictionsCurrent>>();
      when(() => apis.traffic.current()).thenAnswer((_) => traffic.future);
      when(() => apis.predictions.current())
          .thenAnswer((_) => predictions.future);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      clock.advance(const Duration(hours: 3));
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _settle(tester);

      final notice = expectDemoNoticePinned(tester);
      final updating = find.byKey(const Key('banner.updating'));
      expect(updating, findsNWidgets(2));
      expectInsideListBelowNotice(tester, updating, notice);

      traffic.complete(
        live(TrafficCurrent.fromJson(sampleBody(_synTraffic)), at: clock.now),
      );
      predictions.complete(
        live(
          PredictionsCurrent.fromJson(sampleBody(_synPredictions)),
          at: clock.now,
        ),
      );
      await _settle(tester);
      expect(updating, findsNothing);
      expect(expectDemoNoticePinned(tester), notice);
    });

    // PIN-H10 to PIN-H12 were added by the fix step of 25 November 2026
    // (review, lens "tests": states of contract table 1.2 with no test).
    testWidgets('PIN-H10 OLD SYNTHETIC answers at the first load (read from '
        'the phone cache): the notice is pinned, also at the end of the '
        'list', (tester) async {
      // MADE-UP: the server cannot be reached; both answers come from the
      // cache and are marked old.
      answerTraffic(sampleBody(_synTraffic), isOld: true);
      answerPredictions(sampleBody(_synPredictions), isOld: true);
      await _pumpOverview(tester, apis, tall: false);

      // Rule PIN-1 (hard rule 4): old demonstration data is demonstration
      // data.
      final notice = expectDemoNoticePinned(tester);
      final oldBanners = find.byKey(const Key('banner.old'));
      expect(oldBanners, findsNWidgets(2));
      expectInsideListBelowNotice(tester, oldBanners, notice);
      await scrollListToEnd(tester);
      expect(footer, findsOneWidget);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-H11 OLD EMPTY (real) answers at the first load: no '
        'notice at the top and none at the end of the list', (tester) async {
      answerTraffic(sampleBody(_emptyTraffic), isOld: true);
      answerPredictions(sampleBody(_emptyPredictions), isOld: true);
      await _pumpOverview(tester, apis, tall: false);

      // Rule (hard rule 4): never shown for real data, also when it is old.
      expect(find.byKey(const Key('banner.old')), findsNWidgets(2));
      expectNoDemoNotice(tester);
      await scrollListToEnd(tester);
      expect(footer, findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-H12 a pull that starts ON the notice does not refresh '
        'and does not move the list (owner point Q12); a pull that starts '
        'on the list refreshes as before', (tester) async {
      answerSynthetic();
      await _pumpOverview(tester, apis, tall: false);
      final notice = expectDemoNoticePinned(tester);
      verify(() => apis.traffic.current()).called(1);
      verify(() => apis.predictions.current()).called(1);

      // The finger goes down on the notice and moves 600 down, over the
      // list. The notice is outside the list, so nothing happens.
      await tester.flingFrom(notice.center, const Offset(0, 600), 1000);
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      await _settle(tester);
      verifyNever(() => apis.traffic.current());
      verifyNever(() => apis.predictions.current());
      expect(listPosition(tester).pixels, 0);
      expect(expectDemoNoticePinned(tester), notice);

      // The same pull, started on the list.
      await _pullToRefresh(tester);
      verify(() => apis.traffic.current()).called(1);
      verify(() => apis.predictions.current()).called(1);
      expect(expectDemoNoticePinned(tester), notice);
    });
  });
}
