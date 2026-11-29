// Live area: the checkpoint detail screen (contract 6.9, TR9-1 to TR9-10,
// SCR9-1 to SCR9-8; test cases T9L-14 to T9L-18 and T9L-29 to T9L-32).
//
// Inputs: EMPTY = answers of the test-mode API on the empty test database;
// SYNTHETIC = answers of the demonstration API; MADE-UP = hand-made errors
// and edits. None of them is a project result.
import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/features/traffic/checkpoint_detail_screen.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/routing/routes.dart';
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

/// MADE-UP: the error the API client gives for a 404 `not_found` answer
/// (the body of the EMPTY sample err_traffic_unknown_code_404).
const AppError _notFound = AppError(
  kind: AppErrorKind.api,
  code: 'not_found',
  statusCode: 404,
  message: 'Not found.',
);

/// A view tall enough that every part of the screen is built at once, so a
/// test can count texts without scrolling (the list builds lazily).
void _setTallView(WidgetTester tester) {
  tester.view.physicalSize = const Size(411, 9000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

Finder _inside(String key, Finder matching) =>
    find.descendant(of: find.byKey(Key(key)), matching: matching);

Future<void> _pumpDetail(
  WidgetTester tester,
  TestApis apis,
  String code, {
  bool tall = true,
}) async {
  if (tall) {
    _setTallView(tester);
  } else {
    setPhoneSize(tester);
  }
  await pumpScreen(
    tester,
    screen: CheckpointDetailScreen(code: code),
    location: AppRoutes.checkpoint(code),
    apis: apis,
  );
  await _settle(tester);
}

/// Lets the mocked futures complete (no pumpAndSettle: a pending call may
/// keep a loading indicator spinning, TST9-8).
Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 5; i++) {
    await tester.pump();
  }
}

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  void answerTraffic(String code, String sample, {bool isOld = false}) {
    final data = CheckpointTrafficAnswer.fromJson(sampleBody(sample));
    when(() => apis.traffic.checkpoint(code))
        .thenAnswer((_) async => isOld ? old(data) : live(data));
  }

  void answerPredictions(String code, String sample, {bool isOld = false}) {
    final data = CheckpointPredictionsAnswer.fromJson(sampleBody(sample));
    when(() => apis.predictions.checkpoint(code))
        .thenAnswer((_) async => isOld ? old(data) : live(data));
  }

  void answerHistory(String code, String sample, {bool isOld = false}) {
    final data = TrafficHistory.fromJson(sampleBody(sample));
    when(() => apis.traffic.history(code, hours: 6))
        .thenAnswer((_) async => isOld ? old(data) : live(data));
  }

  void answerSyntheticWoodlands({bool isOld = false}) {
    answerTraffic(
      'WOODLANDS',
      'SYNTHETIC_DEMO__traffic_WOODLANDS',
      isOld: isOld,
    );
    answerPredictions(
      'WOODLANDS',
      'SYNTHETIC_DEMO__predictions_WOODLANDS',
      isOld: isOld,
    );
    answerHistory(
      'WOODLANDS',
      'SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h',
      isOld: isOld,
    );
  }

  testWidgets('T9L-14 a code the API cannot have shows "Checkpoint not '
      'found." and sends no request (rule TR9-1)', (tester) async {
    // Rule (contract TR9-1): 'woodlands' does not match ^[A-Z][A-Z0-9_]{0,19}$.
    await _pumpDetail(tester, apis, 'woodlands');

    expect(find.byKey(const Key('state.empty')), findsOneWidget);
    expect(find.text('Checkpoint not found.'), findsOneWidget);
    verifyNever(() => apis.traffic.checkpoint(any()));
    verifyNever(() => apis.predictions.checkpoint(any()));
    verifyNever(() => apis.traffic.history(any(), hours: any(named: 'hours')));
    verifyNever(
      () => apis.traffic.images(any(), perCamera: any(named: 'perCamera')),
    );
  });

  testWidgets('T9L-14 a 404 not_found from the traffic call shows the same '
      'empty state (rule TR9-1)', (tester) async {
    when(() => apis.traffic.checkpoint('MADEUP'))
        .thenAnswer((_) => Future.error(_notFound));
    // The predictions call stays pending (TestApis default).
    // Rule (contract TR9-1): a 404 from either call -> EmptyState.
    await _pumpDetail(tester, apis, 'MADEUP');

    expect(find.text('Checkpoint not found.'), findsOneWidget);
    expect(find.byKey(const Key('state.error')), findsNothing);
    expect(find.text('Not found.'), findsNothing);
    verify(() => apis.traffic.checkpoint('MADEUP')).called(1);
    verifyNever(() => apis.traffic.history(any(), hours: any(named: 'hours')));
  });

  testWidgets('T9L-14 a 404 not_found from the predictions call shows the '
      'same empty state (rule TR9-1)', (tester) async {
    when(() => apis.predictions.checkpoint('MADEUP'))
        .thenAnswer((_) => Future.error(_notFound));
    // Rule (contract TR9-1): a 404 from either call -> EmptyState.
    await _pumpDetail(tester, apis, 'MADEUP');

    expect(find.text('Checkpoint not found.'), findsOneWidget);
    expect(find.byKey(const Key('state.loading')), findsNothing);
  });

  testWidgets('T9L-29 with both calls pending the loading state shows '
      '(rule SCR9-1, TR9-2)', (tester) async {
    // Rule (contract TR9-2): first load with the calls pending -> loading.
    await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

    expect(find.byKey(const Key('state.loading')), findsOneWidget);
    expect(find.text('Measured now'), findsNothing);
    verify(() => apis.traffic.checkpoint('WOODLANDS')).called(1);
    verify(() => apis.predictions.checkpoint('WOODLANDS')).called(1);
  });

  testWidgets('T9L-30 both calls failing show the error state; retry calls '
      'both again (rule SCR9-2, TR9-2)', (tester) async {
    when(() => apis.traffic.checkpoint('WOODLANDS'))
        .thenAnswer((_) => Future.error(kNetworkError));
    when(() => apis.predictions.checkpoint('WOODLANDS'))
        .thenAnswer((_) => Future.error(kNetworkError));
    // Rule (contract TR9-2, SCR9-8 case 2): nothing to show -> ErrorState.
    await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

    expect(find.byKey(const Key('state.error')), findsOneWidget);
    expect(find.text(_networkText), findsOneWidget);
    expect(find.textContaining('Congestion'), findsNothing);
    await tester.tap(find.byKey(const Key('state.retry')));
    await _settle(tester);
    verify(() => apis.traffic.checkpoint('WOODLANDS')).called(2);
    verify(() => apis.predictions.checkpoint('WOODLANDS')).called(2);
  });

  testWidgets('TR9-2 one failing call shows its error line and the other '
      'part; a failed history shows its own line (rule TR9-2)', (tester) async {
    answerTraffic('WOODLANDS', 'SYNTHETIC_DEMO__traffic_WOODLANDS');
    when(() => apis.predictions.checkpoint('WOODLANDS'))
        .thenAnswer((_) => Future.error(kNetworkError));
    when(() => apis.traffic.history('WOODLANDS', hours: 6))
        .thenAnswer((_) => Future.error(kNetworkError));
    // Rule (contract TR9-2): per-call error lines.
    await _pumpDetail(tester, apis, 'WOODLANDS');

    expect(
      find.text('Forecasts could not be loaded: $_networkText'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('detail.forecastError')), findsOneWidget);
    expect(
      find.text('Traffic history could not be loaded: $_networkText'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('detail.historyError')), findsOneWidget);
    expect(find.byKey(const Key('history.chart')), findsNothing);
    expect(find.byKey(const Key('state.error')), findsNothing);
    expect(
      _inside('detail.dir.SG_TO_MY', find.text('Vehicles: 5')),
      findsOneWidget,
    );
  });

  testWidgets('T9L-15 SYNTHETIC WOODLANDS measured now: counts by type, '
      'regions, score, thresholds, timestamp and count confidence '
      '(rule TR9-4, UI9-4, UI9-6, UI9-8)', (tester) async {
    answerSyntheticWoodlands();
    // Rule (contract TR9-4): everything of HM9-4 plus the camera details.
    await _pumpDetail(tester, apis, 'WOODLANDS');

    expect(
      find.descendant(
        of: find.byType(AppBar),
        matching: find.text('Woodlands Checkpoint'),
      ),
      findsOneWidget,
    );
    expect(find.text('Demonstration data - not real traffic'), findsOneWidget);
    const dir = 'detail.dir.SG_TO_MY';
    for (final text in [
      'Congestion: Low',
      'Counts from every confirmed camera region.',
      'Vehicles: 5',
      'Cars 2, motorcycles 3, buses 0, heavy vehicles 0',
      'Camera regions reporting: 1 of 1',
      'Congestion score: 17.4 of 100 (a proxy from camera counts, never a '
          'waiting time)',
      'Observed: 22 Nov 2026, 00:20 SGT',
      'Level thresholds: random_forest/demo-p7-probe-r20261120t111512',
      'Confidence: not rated for camera counts.',
      'Detector: not named in this answer.',
    ]) {
      expect(_inside(dir, find.text(text)), findsOneWidget, reason: text);
    }
    expect(
      _inside(
        'detail.dir.MY_TO_SG',
        find.text('Cars 1, motorcycles 1, buses 0, heavy vehicles 0'),
      ),
      findsOneWidget,
    );
    expect(
      _inside(
        'detail.dir.MY_TO_SG',
        find.text(
          'Congestion score: 3.4 of 100 (a proxy from camera counts, never a '
          'waiting time)',
        ),
      ),
      findsOneWidget,
    );
    // observed_from equals observed_to: no 'Earliest camera image' line.
    expect(find.textContaining('Earliest camera image'), findsNothing);
    // Design R46, R47: density, spacing and detection confidence not shown.
    expect(find.textContaining('0.3708'), findsNothing);
    expect(find.textContaining('0.047059'), findsNothing);
    expect(find.textContaining('0.167448'), findsNothing);
    // UI9-8: the score is never in minutes.
    expect(find.textContaining('17.4 min'), findsNothing);
    // TR9-10: the LTA footer.
    expect(
      find.text(
        'Traffic images: LTA DataMall / data.gov.sg (Singapore Open Data '
        'Licence version 1.0)',
      ),
      findsOneWidget,
    );
    verify(() => apis.traffic.history('WOODLANDS', hours: 6)).called(1);
    verifyNever(
      () => apis.traffic.images(any(), perCamera: any(named: 'perCamera')),
    );
  });

  testWidgets('T9L-16 SYNTHETIC WOODLANDS forecasts: four horizon rows in '
      'API order with their own texts (rule TR9-6, UI9-2, UI9-3)', (
    tester,
  ) async {
    answerSyntheticWoodlands();
    // Rule (contract TR9-6): one row per horizon in API order.
    await _pumpDetail(tester, apis, 'WOODLANDS');

    const labels = {
      0: 'Latest observation',
      30: '30-minute forecast',
      60: '60-minute forecast',
      120: '120-minute forecast',
    };
    var lastTop = -1.0;
    for (final entry in labels.entries) {
      final row = find.byKey(Key('detail.horizon.SG_TO_MY.${entry.key}'));
      expect(row, findsOneWidget, reason: entry.value);
      expect(
        find.descendant(of: row, matching: find.text(entry.value)),
        findsOneWidget,
      );
      final top = tester.getTopLeft(row).dy;
      expect(top, greaterThan(lastTop), reason: 'API order');
      lastTop = top;
    }
    final row30 = find.byKey(const Key('detail.horizon.SG_TO_MY.30'));
    for (final text in [
      'For: 22 Nov 2026, 00:50 SGT',
      'Congestion: Low',
      'Trend: steady',
      'Confidence: Unavailable',
      'calibrated class set spans 1 class(es) (calibration n=1551); '
          'calibrated wait interval spans 2 wait class(es) (calibration '
          'n=31); UNAVAILABLE: model trained on synthetic data '
          '(demonstration)',
      'Waiting time: 13.6 min (range 4.5 to 22.7 min)',
      'Car waiting time at this checkpoint only; total journey time is not '
          'estimated.',
    ]) {
      expect(
        find.descendant(of: row30, matching: find.text(text)),
        findsOneWidget,
        reason: text,
      );
    }
    final row0 = find.byKey(const Key('detail.horizon.SG_TO_MY.0'));
    expect(
      find.descendant(
        of: row0,
        matching: find.text('Waiting time: 11.2 min (range 6.1 to 16.2 min)'),
      ),
      findsOneWidget,
    );
    // Horizon 0 has no trend (null): no trend line.
    expect(
      find.descendant(of: row0, matching: find.textContaining('Trend:')),
      findsNothing,
    );
    const forecast = 'detail.forecast.SG_TO_MY';
    expect(
      _inside(forecast, find.text('Forecast made: 22 Nov 2026, 00:28 SGT')),
      findsOneWidget,
    );
    expect(
      _inside(
        forecast,
        find.text(
          'Method: random forest model; model '
          'random_forest/demo-p7-probe-r20261120t111512',
        ),
      ),
      findsOneWidget,
    );
    // MY_TO_SG: no waiting time in any row, shown with the honest text.
    expect(
      _inside(
        'detail.forecast.MY_TO_SG',
        find.text('Waiting time: not enough measured data yet'),
      ),
      findsNWidgets(4),
    );
  });

  testWidgets('T9L-17 a checkpoint without cameras links to its paired '
      'checkpoint; no history and no images (rule TR9-5)', (tester) async {
    answerTraffic('JB_CIQ', 'SYNTHETIC_DEMO__traffic_JB_CIQ');
    answerPredictions('JB_CIQ', 'SYNTHETIC_DEMO__predictions_JB_CIQ');
    // Rule (contract TR9-5): the no-camera text and the paired link.
    await _pumpDetail(tester, apis, 'JB_CIQ');

    expect(
      find.text(
        'No camera at this checkpoint. Its level is a paired estimate copied '
        'from Woodlands Checkpoint (WOODLANDS).',
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('detail.noCamera')), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('detail.openPaired')),
        matching: find.text('Open Woodlands Checkpoint'),
      ),
      findsOneWidget,
    );
    expect(
      _inside('detail.dir.SG_TO_MY', find.text('Confidence: Low')),
      findsOneWidget,
    );
    expect(
      _inside(
        'detail.dir.SG_TO_MY',
        find.text('Observed at WOODLANDS: 22 Nov 2026, 00:20 SGT'),
      ),
      findsOneWidget,
    );
    expect(
      _inside(
        'detail.forecast.SG_TO_MY',
        find.text(
          'Paired estimate copied from WOODLANDS (Singapore side); no camera '
          'at this checkpoint',
        ),
      ),
      findsNWidgets(4),
    );
    expect(
      _inside(
        'detail.forecast.SG_TO_MY',
        find.text(
          'Waiting time: not enough measured data yet (none is given for a '
          'paired estimate)',
        ),
      ),
      findsNWidgets(4),
    );
    expect(find.byKey(const Key('detail.images')), findsNothing);
    expect(find.byKey(const Key('images.show')), findsNothing);
    expect(find.text('Last 6 hours'), findsNothing);
    verifyNever(() => apis.traffic.history(any(), hours: any(named: 'hours')));

    // Rule (contract TR9-5): Open -> context.push(AppRoutes.checkpoint(code)).
    await tester.tap(find.byKey(const Key('detail.openPaired')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('route: /checkpoint/WOODLANDS'), findsOneWidget);
  });

  testWidgets('T9L-18 SYNTHETIC history: the chart and the window text, '
      'with no count of periods (rule TR9-7, UI9-8)', (tester) async {
    answerSyntheticWoodlands();
    // Rule (contract TR9-7): buckets present -> HistoryChart and the text.
    await _pumpDetail(tester, apis, 'WOODLANDS');

    const history = 'detail.history.SG_TO_MY';
    expect(
      _inside(history, find.byKey(const Key('history.chart'))),
      findsOneWidget,
    );
    expect(
      _inside(
        history,
        find.text(
          'Five-minute periods with camera data between 21 Nov 2026, 23:29 '
          'SGT and 22 Nov 2026, 00:29 SGT. Each point is the vehicles in '
          'view in the latest image of that period (all camera regions added '
          'up), not the vehicles that passed. Missing periods are left '
          'empty, not filled in.',
        ),
      ),
      findsOneWidget,
    );
    expect(
      _inside(history, find.text('Confidence: not rated for camera counts.')),
      findsOneWidget,
    );
    expect(
      _inside(history, find.text('Detector: not named in this answer.')),
      findsOneWidget,
    );
    expect(find.text('Vehicles in view'), findsAtLeastNWidgets(1));
  });

  testWidgets('T9L-18 EMPTY history shows "No confirmed camera region yet." '
      'and no chart (rule TR9-7, SC9-5)', (tester) async {
    answerTraffic('WOODLANDS', 'EMPTY_TEST_DB__traffic_WOODLANDS');
    answerPredictions('WOODLANDS', 'EMPTY_TEST_DB__predictions_WOODLANDS');
    answerHistory('WOODLANDS', 'EMPTY_TEST_DB__traffic_WOODLANDS_history_1h');
    // Rule (contract TR9-7): status not ok -> historyStatusText(status).
    await _pumpDetail(tester, apis, 'WOODLANDS');

    expect(find.text('No confirmed camera region yet.'), findsNWidgets(2));
    expect(find.byKey(const Key('history.chart')), findsNothing);
    expect(
      find.text(
        'No forecast yet. This is normal until a forecasting model is '
        'switched on.',
      ),
      findsNWidgets(2),
    );
    expect(
      _inside(
        'detail.dir.SG_TO_MY',
        find.text('No level: no confirmed camera region yet'),
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('banner.demo')), findsNothing);
    expect(find.byKey(const Key('state.error')), findsNothing);
  });

  testWidgets('T9L-31 old answers of all three calls: three old-data '
      'banners and old timestamps (rule UI9-7, SCR9-3, TR9-2)', (tester) async {
    answerSyntheticWoodlands(isOld: true);
    // Rule (contract UI9-7): one OldDataBanner per old answer, isOld on its
    // timestamps.
    await _pumpDetail(tester, apis, 'WOODLANDS');

    for (final subject in [
      'checkpoint traffic',
      'checkpoint forecasts',
      'traffic history',
    ]) {
      expect(
        find.text(
          'Old data: $subject. The latest request failed, so this is the last '
          'answer received, at 22 Nov 2026, 00:30 SGT. It is not current.',
        ),
        findsOneWidget,
        reason: subject,
      );
    }
    expect(find.byKey(const Key('banner.old')), findsNWidgets(3));
    expect(
      find.text('Observed: 22 Nov 2026, 00:20 SGT (old data)'),
      findsNWidgets(2),
    );
    expect(find.text('Observed: 22 Nov 2026, 00:20 SGT'), findsNothing);
    expect(
      _inside(
        'detail.horizon.SG_TO_MY.30',
        find.text('For: 22 Nov 2026, 00:50 SGT (old data)'),
      ),
      findsOneWidget,
    );
    expect(find.text('For: 22 Nov 2026, 00:50 SGT'), findsNothing);
    expect(
      _inside(
        'detail.forecast.SG_TO_MY',
        find.text('Forecast made: 22 Nov 2026, 00:28 SGT (old data)'),
      ),
      findsOneWidget,
    );
  });

  testWidgets('T9L-32 a failed image list shows the error state inside the '
      'images part; retry calls images() again (rule TR9-9)', (tester) async {
    answerSyntheticWoodlands();
    when(() => apis.traffic.images('WOODLANDS', perCamera: 1))
        .thenAnswer((_) => Future.error(kNetworkError));
    await _pumpDetail(tester, apis, 'WOODLANDS');

    verifyNever(
      () => apis.traffic.images(any(), perCamera: any(named: 'perCamera')),
    );
    // Rule (contract TR9-9): images only on the tap; the image list is not
    // cached, so its error is always ErrorState with retry.
    await tester.tap(find.byKey(const Key('images.show')));
    await _settle(tester);

    final error = _inside(
      'detail.images',
      find.byKey(const Key('state.error')),
    );
    expect(error, findsOneWidget);
    expect(
      find.descendant(of: error, matching: find.text(_networkText)),
      findsOneWidget,
    );
    // The rest of the screen is still shown.
    expect(
      _inside('detail.dir.SG_TO_MY', find.text('Vehicles: 5')),
      findsOneWidget,
    );
    await tester.tap(
      _inside('detail.images', find.byKey(const Key('state.retry'))),
    );
    await _settle(tester);
    verify(() => apis.traffic.images('WOODLANDS', perCamera: 1)).called(2);
  });

  testWidgets('TR9-4: a provisional detector level on the detail carries the '
      'provisional label (MADE-UP edit)', (tester) async {
    final data = CheckpointTrafficAnswer.fromJson(
      editedSample('SYNTHETIC_DEMO__traffic_WOODLANDS', (body) {
        final checkpoint = body['checkpoint'] as Map<String, dynamic>;
        final directions = checkpoint['directions'] as List<dynamic>;
        final d = directions.cast<Map<String, dynamic>>().firstWhere(
          (d) => d['direction'] == 'SG_TO_MY',
        );
        d['level_is_provisional'] = true;
      }),
    );
    when(() => apis.traffic.checkpoint('WOODLANDS'))
        .thenAnswer((_) async => live(data));
    answerPredictions('WOODLANDS', 'SYNTHETIC_DEMO__predictions_WOODLANDS');
    answerHistory('WOODLANDS', 'SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h');
    // Rule (contract TR9-4, HM9-4): a provisional level is labelled.
    await _pumpDetail(tester, apis, 'WOODLANDS');

    const provisional =
        'Provisional level (from provisional detector thresholds)';
    expect(
      _inside('detail.dir.SG_TO_MY', find.text(provisional)),
      findsOneWidget,
    );
    expect(
      _inside('detail.dir.MY_TO_SG', find.text(provisional)),
      findsNothing,
    );
  });
  group('review fixes (fix9)', () {
    Future<FakeClock> pumpWithClock(WidgetTester tester) async {
      final clock = FakeClock(kTestNow);
      _setTallView(tester);
      await pumpScreen(
        tester,
        screen: const CheckpointDetailScreen(code: 'WOODLANDS'),
        location: AppRoutes.checkpoint('WOODLANDS'),
        apis: apis,
        clock: clock,
      );
      await _settle(tester);
      return clock;
    }

    /// Pull to refresh on a phone-sized view (the indicator arms after a
    /// pull of a share of the view height), then the tall view again.
    Future<void> pullToRefresh(WidgetTester tester) async {
      final before = tester.view.physicalSize;
      tester.view.physicalSize = const Size(411, 891);
      await tester.pump();
      await tester.fling(
        find.byKey(const Key('detail.refresh')),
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

    void failAll(AppError error) {
      when(() => apis.traffic.checkpoint('WOODLANDS'))
          .thenAnswer((_) => Future.error(error));
      when(() => apis.predictions.checkpoint('WOODLANDS'))
          .thenAnswer((_) => Future.error(error));
      when(() => apis.traffic.history('WOODLANDS', hours: 6))
          .thenAnswer((_) => Future.error(error));
    }

    testWidgets('SCR9-8 case 1: a failed refresh keeps the earlier answers '
        'marked old, with their own receive time; the history window line '
        'says old data too (UI9-7)', (tester) async {
      answerSyntheticWoodlands();
      final clock = await pumpWithClock(tester);
      expect(find.byKey(const Key('banner.old')), findsNothing);

      // MADE-UP: the server stops answering 7 minutes later (00:37 SGT).
      clock.advance(const Duration(minutes: 7));
      failAll(kNetworkError);
      await pullToRefresh(tester);

      for (final subject in [
        'checkpoint traffic',
        'checkpoint forecasts',
        'traffic history',
      ]) {
        expect(
          find.text(
            'Old data: $subject. The latest request failed, so this is the '
            'last answer received, at 22 Nov 2026, 00:30 SGT. It is not '
            'current.',
          ),
          findsOneWidget,
          reason: subject,
        );
      }
      expect(find.textContaining('00:37'), findsNothing);
      expect(
        find.text('Observed: 22 Nov 2026, 00:20 SGT (old data)'),
        findsNWidgets(2),
      );
      expect(find.text('Observed: 22 Nov 2026, 00:20 SGT'), findsNothing);
      expect(
        _inside(
          'detail.history.SG_TO_MY',
          find.textContaining('00:29 SGT (old data). Each point'),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('state.error')), findsNothing);
    });

    testWidgets('SCR9-8 case 2: a refresh failing with 404 drops the earlier '
        'figures and shows Checkpoint not found.', (tester) async {
      answerSyntheticWoodlands();
      await pumpWithClock(tester);
      expect(find.text('Vehicles: 5'), findsWidgets);

      failAll(_notFound);
      await pullToRefresh(tester);

      expect(find.text('Checkpoint not found.'), findsOneWidget);
      expect(find.text('Vehicles: 5'), findsNothing);
      expect(find.byKey(const Key('banner.old')), findsNothing);
    });

    testWidgets('TR9-7: a live history window line has no old-data mark', (
      tester,
    ) async {
      answerSyntheticWoodlands();
      await pumpWithClock(tester);
      expect(find.textContaining('(old data)'), findsNothing);
    });

    for (final syntheticPart in ['forecasts', 'history']) {
      testWidgets('UI9-6: the demonstration banner shows when only the '
          '$syntheticPart answer is synthetic (MADE-UP mix)', (tester) async {
        // Traffic: the SYNTHETIC answer marked as real, so it has camera
        // coverage and the history call is made.
        final traffic = editedSample(
          'SYNTHETIC_DEMO__traffic_WOODLANDS',
          (b) => b['data_source'] = 'real',
        );
        when(() => apis.traffic.checkpoint('WOODLANDS')).thenAnswer(
          (_) async => live(CheckpointTrafficAnswer.fromJson(traffic)),
        );
        answerPredictions(
          'WOODLANDS',
          syntheticPart == 'forecasts'
              ? 'SYNTHETIC_DEMO__predictions_WOODLANDS'
              : 'EMPTY_TEST_DB__predictions_WOODLANDS',
        );
        final history = editedSample(
          'SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h',
          (b) {
            if (syntheticPart != 'history') b['data_source'] = 'real';
          },
        );
        when(() => apis.traffic.history('WOODLANDS', hours: 6))
            .thenAnswer((_) async => live(TrafficHistory.fromJson(history)));
        await pumpWithClock(tester);

        expect(
          find.text('Demonstration data - not real traffic'),
          findsOneWidget,
        );
      });
    }

    testWidgets('SCR9-9: after a long pause the detail answers are marked as '
        'updating until the refresh ends', (tester) async {
      answerSyntheticWoodlands();
      final clock = await pumpWithClock(tester);
      final traffic = Completer<Fetched<CheckpointTrafficAnswer>>();
      final predictions = Completer<Fetched<CheckpointPredictionsAnswer>>();
      when(() => apis.traffic.checkpoint('WOODLANDS'))
          .thenAnswer((_) => traffic.future);
      when(() => apis.predictions.checkpoint('WOODLANDS'))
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

      expect(find.byKey(const Key('banner.updating')), findsNWidgets(3));
      expect(
        find.text(
          'Updating: checkpoint traffic. The answer shown was received at 22 '
          'Nov 2026, 00:30 SGT, so it may not be current.',
        ),
        findsOneWidget,
      );

      traffic.complete(
        live(
          CheckpointTrafficAnswer.fromJson(
            sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS'),
          ),
          at: clock.now,
        ),
      );
      predictions.complete(
        live(
          CheckpointPredictionsAnswer.fromJson(
            sampleBody('SYNTHETIC_DEMO__predictions_WOODLANDS'),
          ),
          at: clock.now,
        ),
      );
      when(() => apis.traffic.history('WOODLANDS', hours: 6)).thenAnswer(
        (_) async => live(
          TrafficHistory.fromJson(
            sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h'),
          ),
          at: clock.now,
        ),
      );
      await _settle(tester);
      expect(find.byKey(const Key('banner.updating')), findsNothing);
    });
  });

  // The demonstration notice is fixed under the title bar (UI9-6 as changed
  // on 25 November 2026; rules PIN-1 to PIN-3 of that contract). All these
  // tests use the phone size, so the list really scrolls.
  group('the pinned demonstration notice (PIN-1)', () {
    final footer = find.byKey(const Key('footer.attribution'));
    final list = find.byType(Scrollable).first;

    Future<FakeClock> pumpPhoneWithClock(WidgetTester tester) async {
      final clock = FakeClock(kTestNow);
      setPhoneSize(tester);
      await pumpScreen(
        tester,
        screen: const CheckpointDetailScreen(code: 'WOODLANDS'),
        location: AppRoutes.checkpoint('WOODLANDS'),
        apis: apis,
        clock: clock,
      );
      await _settle(tester);
      return clock;
    }

    void answerRealWoodlands() {
      answerTraffic('WOODLANDS', 'EMPTY_TEST_DB__traffic_WOODLANDS');
      answerPredictions('WOODLANDS', 'EMPTY_TEST_DB__predictions_WOODLANDS');
      answerHistory('WOODLANDS', 'EMPTY_TEST_DB__traffic_WOODLANDS_history_1h');
    }

    testWidgets('PIN-D1 SYNTHETIC WOODLANDS: the notice stays under the title '
        'bar while the list is scrolled; it is on the screen with the '
        'forecasts of Malaysia to Singapore', (tester) async {
      answerSyntheticWoodlands();
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

      // Rule PIN-1: pinned at every scroll position, exactly once.
      final notice = await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: footer,
      );
      final forecasts = find.byKey(const Key('detail.forecast.MY_TO_SG'));
      await tester.scrollUntilVisible(forecasts, 200, scrollable: list);
      await tester.pump();
      expect(isInListView(tester, forecasts, notice), isTrue);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-D2 EMPTY (real) WOODLANDS: no notice at the top and none '
        'at the end of the list', (tester) async {
      answerRealWoodlands();
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

      // Rule (hard rule 4): the notice is never shown for real data.
      expect(find.text('Measured now'), findsOneWidget);
      expectNoDemoNotice(tester);
      await scrollListToEnd(tester);
      expect(footer, findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-D3a "Checkpoint not found." after a 404: no notice, also '
        'when a SYNTHETIC answer of the other call is held', (tester) async {
      // The traffic answer is SYNTHETIC; the predictions call answers 404.
      answerTraffic('WOODLANDS', 'SYNTHETIC_DEMO__traffic_WOODLANDS');
      answerHistory(
        'WOODLANDS',
        'SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h',
      );
      when(() => apis.predictions.checkpoint('WOODLANDS'))
          .thenAnswer((_) => Future.error(_notFound));
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

      // Rule PIN-1: no figure is on the screen, so no notice.
      expect(find.text('Checkpoint not found.'), findsOneWidget);
      expect(find.text('Measured now'), findsNothing);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-D3a SYNTHETIC data, then a refresh answering 404: the '
        'notice goes with the data', (tester) async {
      answerSyntheticWoodlands();
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);
      expectDemoNoticePinned(tester);

      // MADE-UP: every call now answers 404 not_found.
      when(() => apis.traffic.checkpoint('WOODLANDS'))
          .thenAnswer((_) => Future.error(_notFound));
      when(() => apis.predictions.checkpoint('WOODLANDS'))
          .thenAnswer((_) => Future.error(_notFound));
      when(() => apis.traffic.history('WOODLANDS', hours: 6))
          .thenAnswer((_) => Future.error(_notFound));
      await tester.fling(
        find.byKey(const Key('detail.refresh')),
        const Offset(0, 600),
        1000,
      );
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      await _settle(tester);
      await tester.pump(const Duration(seconds: 1));
      await _settle(tester);

      expect(find.text('Checkpoint not found.'), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-D3b a code the API cannot have (no request): no notice', (
      tester,
    ) async {
      await _pumpDetail(tester, apis, 'woodlands', tall: false);

      expect(find.text('Checkpoint not found.'), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-D4 old SYNTHETIC answers: the notice is pinned; the '
        'three old-data banners stay in the list below it', (tester) async {
      answerSyntheticWoodlands(isOld: true);
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

      final notice = expectDemoNoticePinned(tester);
      final oldBanners = find.byKey(const Key('banner.old'));
      expect(oldBanners, findsNWidgets(3));
      expectInsideListBelowNotice(tester, oldBanners, notice);
      await scrollListToEnd(tester);
      // They still scroll away, as before; the notice does not.
      expect(isInListView(tester, oldBanners, notice), isFalse);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-D4 after a long pause the three updating banners are in '
        'the list below the pinned notice (SCR9-9 unchanged)', (tester) async {
      answerSyntheticWoodlands();
      final clock = await pumpPhoneWithClock(tester);
      expectDemoNoticePinned(tester);

      // MADE-UP: 3 hours in the background; the refresh on return has no
      // answer yet.
      final traffic = Completer<Fetched<CheckpointTrafficAnswer>>();
      final predictions = Completer<Fetched<CheckpointPredictionsAnswer>>();
      when(() => apis.traffic.checkpoint('WOODLANDS'))
          .thenAnswer((_) => traffic.future);
      when(() => apis.predictions.checkpoint('WOODLANDS'))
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
      expect(updating, findsNWidgets(3));
      expectInsideListBelowNotice(tester, updating, notice);

      traffic.complete(
        live(
          CheckpointTrafficAnswer.fromJson(
            sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS'),
          ),
          at: clock.now,
        ),
      );
      predictions.complete(
        live(
          CheckpointPredictionsAnswer.fromJson(
            sampleBody('SYNTHETIC_DEMO__predictions_WOODLANDS'),
          ),
          at: clock.now,
        ),
      );
      await _settle(tester);
      expect(updating, findsNothing);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-D5 MIXED (rule PIN-3): only the history answer is '
        'synthetic, traffic and forecasts are real: the notice is pinned', (
      tester,
    ) async {
      // MADE-UP mix. Traffic: the SYNTHETIC answer marked as real, so it has
      // camera coverage and the history call is made.
      final traffic = editedSample(
        'SYNTHETIC_DEMO__traffic_WOODLANDS',
        (b) => b['data_source'] = 'real',
      );
      when(() => apis.traffic.checkpoint('WOODLANDS')).thenAnswer(
        (_) async => live(CheckpointTrafficAnswer.fromJson(traffic)),
      );
      answerPredictions('WOODLANDS', 'EMPTY_TEST_DB__predictions_WOODLANDS');
      answerHistory(
        'WOODLANDS',
        'SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h',
      );
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

      // Rule PIN-3: one demonstration answer marks the whole screen. The
      // notice then also stands above the real part.
      final notice = expectDemoNoticePinned(tester);
      await scrollListToEnd(tester);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-D6 the camera section with its frames loaded is on the '
        'screen together with the pinned notice', (tester) async {
      answerSyntheticWoodlands();
      when(() => apis.traffic.images('WOODLANDS', perCamera: 1)).thenAnswer(
        (_) async => CheckpointImages.fromJson(
          sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS_images'),
        ),
      );
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);
      final notice = expectDemoNoticePinned(tester);

      final show = find.byKey(const Key('images.show'));
      await tester.scrollUntilVisible(show, 200, scrollable: list);
      await tester.pump();
      await tester.tap(show);
      await _settle(tester);

      // The image answer has no mark of its own (contract 1.3): the camera
      // section is covered by the pinned notice of this screen.
      verify(() => apis.traffic.images('WOODLANDS', perCamera: 1)).called(1);
      expect(show, findsNothing);
      expect(findKeyStartingWith('images.camera.'), findsWidgets);
      expect(
        isInListView(tester, find.byKey(const Key('detail.images')), notice),
        isTrue,
      );
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-D7 the first load (both calls pending) shows no notice', (
      tester,
    ) async {
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-D7 both main calls failed with nothing kept: no notice', (
      tester,
    ) async {
      when(() => apis.traffic.checkpoint('WOODLANDS'))
          .thenAnswer((_) => Future.error(kNetworkError));
      when(() => apis.predictions.checkpoint('WOODLANDS'))
          .thenAnswer((_) => Future.error(kNetworkError));
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-D8 a refresh is running with kept SYNTHETIC data and the '
        'list is at its end: the notice is still pinned', (tester) async {
      answerSyntheticWoodlands();
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);
      final notice = expectDemoNoticePinned(tester);

      // MADE-UP: the refresh has no answer yet.
      final traffic = Completer<Fetched<CheckpointTrafficAnswer>>();
      final predictions = Completer<Fetched<CheckpointPredictionsAnswer>>();
      when(() => apis.traffic.checkpoint('WOODLANDS'))
          .thenAnswer((_) => traffic.future);
      when(() => apis.predictions.checkpoint('WOODLANDS'))
          .thenAnswer((_) => predictions.future);
      await tester.fling(
        find.byKey(const Key('detail.refresh')),
        const Offset(0, 600),
        1000,
      );
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      verify(() => apis.traffic.checkpoint('WOODLANDS')).called(2);
      await scrollListToEnd(tester);

      // Rule PIN-1: loading with kept data is still demonstration data.
      expect(expectDemoNoticePinned(tester), notice);
      expect(footer, findsOneWidget);

      traffic.complete(
        live(
          CheckpointTrafficAnswer.fromJson(
            sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS'),
          ),
        ),
      );
      predictions.complete(
        live(
          CheckpointPredictionsAnswer.fromJson(
            sampleBody('SYNTHETIC_DEMO__predictions_WOODLANDS'),
          ),
        ),
      );
      await _settle(tester);
      await tester.pump(const Duration(seconds: 1));
      await _settle(tester);
      expect(expectDemoNoticePinned(tester), notice);
    });

    // PIN-D9 to PIN-D12 were added by the fix step of 25 November 2026
    // (reviews: states of contract table 1.2 with no test, and a
    // checkpoint without cameras).
    testWidgets('PIN-D9 the forecasts call failed (network) and the measured '
        'traffic and the history are SYNTHETIC: the notice is pinned, also '
        'with the error line in view and at the end', (tester) async {
      answerTraffic('WOODLANDS', 'SYNTHETIC_DEMO__traffic_WOODLANDS');
      answerHistory(
        'WOODLANDS',
        'SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h',
      );
      when(() => apis.predictions.checkpoint('WOODLANDS'))
          .thenAnswer((_) => Future.error(kNetworkError));
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

      // Rule PIN-1: one part failed, the other shows demonstration data.
      final notice = expectDemoNoticePinned(tester);
      await scrollListToEnd(tester);
      expect(expectDemoNoticePinned(tester), notice);
      // The error line of the failed call is a list item below the notice.
      await scrollListToTop(tester);
      final errorLine = find.byKey(const Key('detail.forecastError'));
      await tester.scrollUntilVisible(errorLine, 200, scrollable: list);
      await tester.pump();
      expect(isInListView(tester, errorLine, notice), isTrue);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-D10 the traffic call failed (network) and the forecasts '
        'are SYNTHETIC: the notice is pinned', (tester) async {
      when(() => apis.traffic.checkpoint('WOODLANDS'))
          .thenAnswer((_) => Future.error(kNetworkError));
      answerPredictions('WOODLANDS', 'SYNTHETIC_DEMO__predictions_WOODLANDS');
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

      expect(find.byKey(const Key('detail.trafficError')), findsOneWidget);
      final notice = expectDemoNoticePinned(tester);
      await scrollListToEnd(tester, atLeast: 50);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-D11 MIXED (rule PIN-3): ONLY the traffic answer is '
        'synthetic, forecasts and history are real: the notice is pinned', (
      tester,
    ) async {
      // MADE-UP mix: SYNTHETIC traffic, EMPTY (real) forecasts, and the
      // SYNTHETIC history marked as real.
      answerTraffic('WOODLANDS', 'SYNTHETIC_DEMO__traffic_WOODLANDS');
      answerPredictions('WOODLANDS', 'EMPTY_TEST_DB__predictions_WOODLANDS');
      when(() => apis.traffic.history('WOODLANDS', hours: 6)).thenAnswer(
        (_) async => live(
          TrafficHistory.fromJson(
            editedSample(
              'SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h',
              (b) => b['data_source'] = 'real',
            ),
          ),
        ),
      );
      await _pumpDetail(tester, apis, 'WOODLANDS', tall: false);

      // Rule PIN-3: one demonstration answer marks the whole screen. This
      // is the traffic term of the flag; PIN-D5 covers the history term.
      final notice = expectDemoNoticePinned(tester);
      await scrollListToEnd(tester);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-D12 SYNTHETIC JB_CIQ, a checkpoint without cameras '
        '(paired estimates, no history call): the notice is pinned at the '
        'top and at the end of the list', (tester) async {
      answerTraffic('JB_CIQ', 'SYNTHETIC_DEMO__traffic_JB_CIQ');
      answerPredictions('JB_CIQ', 'SYNTHETIC_DEMO__predictions_JB_CIQ');
      await _pumpDetail(tester, apis, 'JB_CIQ', tall: false);

      // Rule PIN-1: the flag does not depend on cameras.
      final notice = expectDemoNoticePinned(tester);
      expect(find.byKey(const Key('detail.noCamera')), findsOneWidget);
      await scrollListToEnd(tester);
      expect(footer, findsOneWidget);
      expect(expectDemoNoticePinned(tester), notice);
      await scrollListToTop(tester);
      expect(expectDemoNoticePinned(tester), notice);
      verifyNever(
        () => apis.traffic.history(any(), hours: any(named: 'hours')),
      );
    });
  });
}
