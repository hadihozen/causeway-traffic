// Live area: the refresh timer of Home and of the checkpoint detail
// (contract SCR9-6, HM9-1, TR9-2, C9-36; test cases T9L-12 and T9L-36).
//
// These tests pass SHORT refresh intervals in `extra` (the pump helpers
// let a later override replace the 1-hour default of TST9-8). No sleeping:
// tester.pump(duration) moves the fake clock of the test.
//
// Inputs: SYNTHETIC = answers of the demonstration API (not a result).
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/traffic/checkpoint_detail_screen.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

/// Home every 2 s, the detail every hour.
const RefreshIntervals _fastHome = RefreshIntervals(
  home: Duration(seconds: 2),
  checkpointDetail: Duration(hours: 1),
);

/// The detail every 2 s, Home every hour.
const RefreshIntervals _fastDetail = RefreshIntervals(
  home: Duration(hours: 1),
  checkpointDetail: Duration(seconds: 2),
);

Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 5; i++) {
    await tester.pump();
  }
}

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() {
    apis = TestApis();
    when(() => apis.traffic.current()).thenAnswer(
      (_) async => live(
        TrafficCurrent.fromJson(sampleBody('SYNTHETIC_DEMO__traffic_current')),
      ),
    );
    when(() => apis.predictions.current()).thenAnswer(
      (_) async => live(
        PredictionsCurrent.fromJson(
          sampleBody('SYNTHETIC_DEMO__predictions_current'),
        ),
      ),
    );
  });

  Future<void> pumpHome(WidgetTester tester) async {
    setPhoneSize(tester);
    await pumpScreen(
      tester,
      screen: const HomeScreen(),
      location: AppRoutes.home,
      apis: apis,
      extra: [refreshIntervalsProvider.overrideWithValue(_fastHome)],
    );
    await _settle(tester);
  }

  testWidgets('T9L-12 Home refreshes both answers on its timer while it is '
      'visible (rule SCR9-6, HM9-1)', (tester) async {
    await pumpHome(tester);
    verify(() => apis.traffic.current()).called(1);
    verify(() => apis.predictions.current()).called(1);

    // Rule (contract SCR9-6): one refresh per interval (2 s here).
    await tester.pump(const Duration(seconds: 3));
    await _settle(tester);
    verify(() => apis.traffic.current()).called(1);
    verify(() => apis.predictions.current()).called(1);

    await tester.pump(const Duration(seconds: 2));
    await _settle(tester);
    verify(() => apis.traffic.current()).called(1);
    verify(() => apis.predictions.current()).called(1);
  });

  testWidgets('SCR9-6 Home does not refresh while the app is in the '
      'background and refreshes once when it is resumed (rule SCR9-6)', (
    tester,
  ) async {
    await pumpHome(tester);
    verify(() => apis.traffic.current()).called(1);
    verify(() => apis.predictions.current()).called(1);

    // Rule (contract SCR9-6): not resumed -> the timer is cancelled.
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump(const Duration(seconds: 7));
    await _settle(tester);
    verifyNever(() => apis.traffic.current());
    verifyNever(() => apis.predictions.current());

    // Back in the foreground: one refresh at once, then the timer again.
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump(const Duration(milliseconds: 100));
    await _settle(tester);
    verify(() => apis.traffic.current()).called(1);
    verify(() => apis.predictions.current()).called(1);
  });

  testWidgets('T9L-36 Home stops refreshing under another tab and refreshes '
      'exactly once when it is shown again (rule SCR9-6, C9-36)', (
    tester,
  ) async {
    setPhoneSize(tester);
    await pumpApp(
      tester,
      apis: apis,
      extra: [refreshIntervalsProvider.overrideWithValue(_fastHome)],
    );
    await _settle(tester);
    expect(find.byType(HomeScreen), findsOneWidget);
    verify(() => apis.traffic.current()).called(1);

    // Analytics, not Live traffic: since the UI redesign Live traffic reads
    // GET /traffic/current itself, which is not a refresh of Home.
    await tester.tap(find.byKey(const Key('nav.analytics')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    // Rule (contract SCR9-6): a hidden branch is under TickerMode(false),
    // so no refresh while another tab is shown.
    await tester.pump(const Duration(seconds: 5));
    await _settle(tester);
    verifyNever(() => apis.traffic.current());

    await tester.tap(find.byKey(const Key('nav.home')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await _settle(tester);
    verify(() => apis.traffic.current()).called(1);
  });

  testWidgets('SCR9-6 the checkpoint detail refreshes on its own timer '
      '(rule SCR9-6, TR9-2)', (tester) async {
    when(() => apis.traffic.checkpoint('WOODLANDS')).thenAnswer(
      (_) async => live(
        CheckpointTrafficAnswer.fromJson(
          sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS'),
        ),
      ),
    );
    when(() => apis.predictions.checkpoint('WOODLANDS')).thenAnswer(
      (_) async => live(
        CheckpointPredictionsAnswer.fromJson(
          sampleBody('SYNTHETIC_DEMO__predictions_WOODLANDS'),
        ),
      ),
    );
    when(() => apis.traffic.history('WOODLANDS', hours: 6)).thenAnswer(
      (_) async => live(
        TrafficHistory.fromJson(
          sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h'),
        ),
      ),
    );
    setPhoneSize(tester);
    await pumpScreen(
      tester,
      screen: const CheckpointDetailScreen(code: 'WOODLANDS'),
      location: AppRoutes.checkpoint('WOODLANDS'),
      apis: apis,
      extra: [refreshIntervalsProvider.overrideWithValue(_fastDetail)],
    );
    await _settle(tester);
    verify(() => apis.traffic.checkpoint('WOODLANDS')).called(1);
    verify(() => apis.predictions.checkpoint('WOODLANDS')).called(1);
    verify(() => apis.traffic.history('WOODLANDS', hours: 6)).called(1);

    // Rule (contract SCR9-6): one refresh of all three calls per interval.
    await tester.pump(const Duration(seconds: 3));
    await _settle(tester);
    verify(() => apis.traffic.checkpoint('WOODLANDS')).called(1);
    verify(() => apis.predictions.checkpoint('WOODLANDS')).called(1);
    verify(() => apis.traffic.history('WOODLANDS', hours: 6)).called(1);
  });
}
