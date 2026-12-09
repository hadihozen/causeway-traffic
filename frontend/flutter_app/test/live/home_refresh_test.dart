// Live area: the refresh timer of Home and of the checkpoint detail
// (contract SCR9-6, HM9-1, TR9-2, C9-36; test cases T9L-12 and T9L-36; test
// FB-12 of docs/ui_simplify_proposal.md, section 6.3).
//
// Since the simplification Home loads GET /journey/estimate, GET
// /journey/context and GET /predictions/current (the last one for the alert
// check only) and never GET /traffic/current.
//
// These tests pass SHORT refresh intervals in `extra` (the pump helpers
// let a later override replace the 1-hour default of TST9-8). No sleeping:
// tester.pump(duration) moves the fake clock of the test.
//
// Inputs: SYNTHETIC = answers of the demonstration API (not a result);
// MADEUP_SHAPE = hand-written journey answers in the shape of the contract
// (every value in them is MADE-UP, not a project result).
import 'package:causeway_traffic/features/analytics/waiting_analytics_screen.dart';
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/map/map_screen.dart';
import 'package:causeway_traffic/features/overview/overview_screen.dart';
import 'package:causeway_traffic/features/planner/journey_planner_screen.dart';
import 'package:causeway_traffic/features/predictions/predictions_screen.dart';
import 'package:causeway_traffic/features/settings/settings_screen.dart';
import 'package:causeway_traffic/features/traffic/checkpoint_detail_screen.dart';
import 'package:causeway_traffic/models/journey_models.dart';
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
    // MADE-UP journey answers, retargeted to the journey asked for.
    when(
      () => apis.journey.estimate(
        crossing: any(named: 'crossing'),
        direction: any(named: 'direction'),
        travelMode: any(named: 'travelMode'),
      ),
    ).thenAnswer(
      (invocation) async => live(
        JourneyEstimate.fromJson(
          journeyVariant(
            kJourneyEstimateDemo,
            crossing: invocation.namedArguments[#crossing] as String,
            direction: invocation.namedArguments[#direction] as String,
            travelMode: invocation.namedArguments[#travelMode] as String,
          ),
        ),
      ),
    );
    when(
      () => apis.journey.context(),
    ).thenAnswer((_) async => live(journeyContextSample(kJourneyContextDemo)));
    when(() => apis.predictions.current()).thenAnswer(
      (_) async => live(
        PredictionsCurrent.fromJson(
          sampleBody('SYNTHETIC_DEMO__predictions_current'),
        ),
      ),
    );
  });

  /// How often Home asked for the estimate since the last check. A first
  /// run stores nothing, so the journey is the fixed default one.
  void verifyEstimateCalled(int times) {
    verify(
      () => apis.journey.estimate(
        crossing: 'CAUSEWAY',
        direction: 'SG_TO_MY',
        travelMode: 'car',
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

  testWidgets('T9L-12 FB-12 Home refreshes its three answers on its timer '
      'while it is visible, and never calls GET /traffic/current (rule '
      'SCR9-6, HM9-1)', (tester) async {
    await pumpHome(tester);
    verifyEstimateCalled(1);
    verify(() => apis.journey.context()).called(1);
    verify(() => apis.predictions.current()).called(1);

    // Rule (contract SCR9-6): one refresh per interval (2 s here).
    await tester.pump(const Duration(seconds: 3));
    await _settle(tester);
    verifyEstimateCalled(1);
    verify(() => apis.journey.context()).called(1);
    verify(() => apis.predictions.current()).called(1);

    await tester.pump(const Duration(seconds: 2));
    await _settle(tester);
    verifyEstimateCalled(1);
    verify(() => apis.journey.context()).called(1);
    verify(() => apis.predictions.current()).called(1);

    // Rule (FB-12): the new Home does not read the per-checkpoint answer.
    verifyNever(() => apis.traffic.current());
  });

  testWidgets('SCR9-6 Home does not refresh while the app is in the '
      'background and refreshes once when it is resumed (rule SCR9-6)', (
    tester,
  ) async {
    await pumpHome(tester);
    verifyEstimateCalled(1);
    verify(() => apis.journey.context()).called(1);
    verify(() => apis.predictions.current()).called(1);

    // Rule (contract SCR9-6): not resumed -> the timer is cancelled.
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump(const Duration(seconds: 7));
    await _settle(tester);
    verifyNoEstimate();
    verifyNever(() => apis.journey.context());
    verifyNever(() => apis.predictions.current());

    // Back in the foreground: one refresh at once, then the timer again.
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump(const Duration(milliseconds: 100));
    await _settle(tester);
    verifyEstimateCalled(1);
    verify(() => apis.journey.context()).called(1);
    verify(() => apis.predictions.current()).called(1);
    verifyNever(() => apis.traffic.current());
  });

  testWidgets('T9L-36 in the real four-tab shell Home stops refreshing '
      'under each other tab (Analytics, Planner, Profile) and refreshes '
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
    verifyEstimateCalled(1);
    verify(() => apis.journey.context()).called(1);

    // The shell of the simplification (docs/ui_simplify_proposal.md, 2.0):
    // four tabs. The map and the predictions are no tabs any more.
    expect(
      tester.widget<NavigationBar>(find.byType(NavigationBar)).destinations,
      hasLength(4),
    );
    expect(find.byKey(const Key('nav.map')), findsNothing);
    expect(find.byKey(const Key('nav.predictions')), findsNothing);

    // GET /journey/context is Home's own call: no other tab makes it, so it
    // counts the refreshes of Home alone. (Analytics and the Planner share
    // the selection, not the calls: Analytics asks GET /journey/analytics
    // and the Planner sends nothing before its button.)
    const otherTabs = <String, Type>{
      'nav.analytics': WaitingAnalyticsScreen,
      'nav.planner': JourneyPlannerScreen,
      'nav.profile': SettingsScreen,
    };
    for (final tab in otherTabs.entries) {
      await tester.tap(find.byKey(Key(tab.key)));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.byType(tab.value), findsOneWidget, reason: tab.key);
      expect(find.byType(HomeScreen), findsNothing, reason: tab.key);
      // Rule (contract SCR9-6): a hidden branch is under TickerMode(false),
      // so no refresh while another tab is shown.
      await tester.pump(const Duration(seconds: 5));
      await _settle(tester);
      verifyNoEstimate();
      verifyNever(() => apis.journey.context());

      await tester.tap(find.byKey(const Key('nav.home')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      await _settle(tester);
      expect(find.byType(HomeScreen), findsOneWidget, reason: tab.key);
      verifyEstimateCalled(1);
      verify(() => apis.journey.context()).called(1);
    }
    // FB-12: the new Home never reads the per-checkpoint answer, and the
    // Planner sent nothing on its own.
    verifyNever(() => apis.traffic.current());
    verifyNever(() => apis.journey.plan(any()));
  });

  testWidgets('FB-12 in the real shell Home stops refreshing under each '
      'pushed page (Live cameras, Forecast details, All checkpoints) and '
      'refreshes exactly once when the page is closed (rule SCR9-6; '
      'docs/ui_simplify_proposal.md, 5.5)', (tester) async {
    setPhoneSize(tester);
    await pumpApp(
      tester,
      apis: apis,
      extra: [refreshIntervalsProvider.overrideWithValue(_fastHome)],
    );
    await _settle(tester);
    expect(find.byType(HomeScreen), findsOneWidget);
    verifyEstimateCalled(1);
    verify(() => apis.journey.context()).called(1);

    // The pages are pushed above the shell, so Home stays below them. The
    // calls of the pages themselves (traffic, predictions) stay pending
    // here; GET /journey/estimate and GET /journey/context are Home's own.
    const pages = <String, Type>{
      'home.openMap': MapScreen,
      'home.openPredictions': PredictionsScreen,
      'home.openOverview': OverviewScreen,
    };
    for (final page in pages.entries) {
      final link = find.byKey(Key(page.key));
      await tester.ensureVisible(link);
      await tester.pump();
      await tester.tap(link);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 600));
      expect(find.byType(page.value), findsOneWidget, reason: page.key);
      // Covered by the page: no bottom bar on stage, and Home's timer is
      // off for longer than two of its intervals.
      expect(find.byType(NavigationBar), findsNothing, reason: page.key);
      clearInteractions(apis.journey);
      await tester.pump(const Duration(seconds: 5));
      await _settle(tester);
      verifyNoEstimate();
      verifyNever(() => apis.journey.context());

      // Back: one refresh at once, not one for every interval missed.
      await tester.pageBack();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 600));
      await _settle(tester);
      expect(find.byType(page.value), findsNothing, reason: page.key);
      expect(find.byType(HomeScreen), findsOneWidget, reason: page.key);
      verifyEstimateCalled(1);
      verify(() => apis.journey.context()).called(1);
    }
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
