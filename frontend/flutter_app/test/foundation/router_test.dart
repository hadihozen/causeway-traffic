// Navigation and configuration (contract section 5 and 4.1; tests T9F-52 to
// T9F-55), and the four-tab shell of the UI simplification (its contract
// 2.0, 2.6, 5.2, 5.5; tests FA-05 to FA-08 and FA-15). Paths and hosts
// written by hand are MADE-UP. Everything typed into the report form here
// is MADE-UP test data, never a measured waiting time.

import 'dart:async';

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/features/analytics/analytics_screen.dart';
import 'package:causeway_traffic/features/analytics/waiting_analytics_screen.dart';
import 'package:causeway_traffic/features/authentication/welcome_screen.dart';
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/map/map_screen.dart';
import 'package:causeway_traffic/features/notifications/alert_settings_screen.dart';
import 'package:causeway_traffic/features/observations/report_screen.dart';
import 'package:causeway_traffic/features/overview/overview_screen.dart';
import 'package:causeway_traffic/features/planner/journey_planner_screen.dart';
import 'package:causeway_traffic/features/planner/plan_detail_screen.dart';
import 'package:causeway_traffic/features/planner/plan_history_screen.dart';
import 'package:causeway_traffic/features/planner/planner_screen.dart';
import 'package:causeway_traffic/features/predictions/predictions_screen.dart';
import 'package:causeway_traffic/features/settings/settings_screen.dart';
import 'package:causeway_traffic/features/traffic/checkpoint_detail_screen.dart';
import 'package:causeway_traffic/models/observation_models.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/app_router.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/services/observations_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/report_form.dart';
import '../helpers/samples.dart';

/// Short frames, never pumpAndSettle: skeletons animate for ever and the
/// unstubbed calls stay pending (TST9-8).
Future<void> _frames(WidgetTester tester, [int count = 6]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

NavigationBar _bar(WidgetTester tester) =>
    tester.widget<NavigationBar>(find.byType(NavigationBar));

/// The back arrow of the top bar of `screen`: the one the framework adds
/// (BackButton) or the one a pushed page shows when nothing is below it.
/// Both carry the tooltip 'Back'.
Finder _backArrow(Type screen) => find.descendant(
  of: find.descendant(of: find.byType(screen), matching: find.byType(AppBar)),
  matching: find.byTooltip('Back'),
);

/// The bell or the avatar inside `screen`.
Finder _action(Type screen, String key) =>
    find.descendant(of: find.byType(screen), matching: find.byKey(Key(key)));

/// Scrolls the list of Home until the widget with `key` is in view, then
/// taps it.
Future<void> _tapOnHome(WidgetTester tester, String key) async {
  final finder = find.byKey(Key(key));
  await tester.scrollUntilVisible(
    finder,
    200,
    scrollable: find
        .descendant(
          of: find.byType(HomeScreen),
          matching: find.byType(Scrollable),
        )
        .first,
  );
  await tester.pump();
  await tester.tap(finder);
  await _frames(tester);
}

/// Opens the app on the report screen, fills the MADE-UP form and taps
/// Send. The answer stays open until the test completes `pending`.
Future<void> _startPendingReport(
  WidgetTester tester,
  TestApis apis,
  Completer<SentReport> pending,
) async {
  when(() => apis.observations.send(any())).thenAnswer((_) => pending.future);
  setPhoneSize(tester);
  await pumpApp(
    tester,
    apis: apis,
    clock: FakeClock(kTestNow),
    initialLocation: AppRoutes.settingsReport,
  );
  await _frames(tester, 3);
  expect(find.byType(ReportScreen), findsOneWidget);
  await reportFillForm(
    tester,
    checkpoint: 'WOODLANDS',
    direction: 'SG_TO_MY',
    mode: 'car',
    day: 21,
    hour: 23,
    minute: 50,
    minutes: '30',
  );
  await reportTapSend(tester);
  await _frames(tester, 3);
  expect(find.byKey(const Key('report.sending')), findsOneWidget);
}

/// A MADE-UP stored report (the saved answer of the test-mode API).
SentReport _storedReport() => SentReport(
  report: WaitReport.fromJson(
    sampleBody('MADEUP_TEST_DB__observations_post_registered_201'),
  ),
  created: true,
);

String? _text(WidgetTester tester, String key) =>
    tester.widget<Text>(find.byKey(Key(key))).data;

void main() {
  setUpAll(registerFallbacks);

  test('T9F-52 appRedirect table', () {
    const guest = SignedIn(isGuest: true);
    const registered = SignedIn(isGuest: false);
    // Rule (contract NV9-4): the auth redirect.
    final table = <(SessionState, String), String?>{
      (const SessionUnknown(), '/home'): '/splash',
      (const SessionUnknown(), '/splash'): null,
      (const SignedOut(), '/home'): '/welcome',
      (const SignedOut(), '/login'): null,
      (const SignedOut(), '/register'): null,
      (const SignedOut(SignOutReason.guestLost), '/welcome'): null,
      (const SignedIn(isGuest: true, needsOnboarding: true), '/home'):
          '/onboarding',
      (const SignedIn(isGuest: true, needsOnboarding: true), '/onboarding'):
          null,
      (guest, '/welcome'): '/home',
      (guest, '/splash'): '/home',
      (guest, '/login'): '/home',
      (guest, '/onboarding'): '/home',
      (guest, '/register'): null,
      (registered, '/register'): '/home',
      (registered, '/checkpoint/WOODLANDS'): null,
      (guest, '/checkpoint/WOODLANDS'): null,
      (registered, '/settings/alerts'): null,
    };
    for (final entry in table.entries) {
      expect(
        appRedirect(entry.key.$1, entry.key.$2),
        entry.value,
        reason: '${entry.key.$1.runtimeType} at ${entry.key.$2}',
      );
    }
  });

  group('T9F-53, FA-05 the four tabs', () {
    const destinations = {
      'nav.home': 'Home',
      'nav.analytics': 'Analytics',
      'nav.planner': 'Planner',
      'nav.profile': 'Profile',
    };

    testWidgets('FA-05 four destinations with the keys and labels of 2.0, in '
        'order; FA-08 no theme button in the header', (tester) async {
      setPhoneSize(tester);
      final apis = TestApis();
      // Rule (contract NV9-3, as changed by the UI simplification of
      // 9 December 2026, decision D4): exact keys and labels, in order.
      await pumpApp(tester, apis: apis);
      expect(
        _bar(tester).destinations
            .cast<NavigationDestination>()
            .map((d) => ((d.key! as ValueKey<String>).value, d.label))
            .toList(),
        destinations.entries.map((e) => (e.key, e.value)).toList(),
      );
      for (final entry in destinations.entries) {
        expect(
          find.descendant(
            of: find.byKey(Key(entry.key)),
            matching: find.text(entry.value),
          ),
          findsOneWidget,
        );
      }
      // Live traffic and Predictions are pushed pages now, not tabs.
      expect(find.byKey(const Key('nav.map')), findsNothing);
      expect(find.byKey(const Key('nav.predictions')), findsNothing);
      // The header keeps the bell and the avatar; the theme button is gone.
      expect(find.byKey(const Key('nav.alerts')), findsOneWidget);
      expect(find.byKey(const Key('nav.settings')), findsOneWidget);
      expect(find.byKey(const Key('nav.theme')), findsNothing);
      expect(kSettingsBranch, 3);
    });

    testWidgets('FA-05 the tab index equals the branch index: each tab opens '
        'its screen and is the selected one', (tester) async {
      setPhoneSize(tester);
      final apis = TestApis();
      await pumpApp(tester, apis: apis);
      await _frames(tester, 3);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 0);

      // Rule (5.5): branch 1 is the waiting-time analytics, not the old
      // analytics screen.
      await tester.tap(find.byKey(const Key('nav.analytics')));
      await _frames(tester, 3);
      expect(find.byType(WaitingAnalyticsScreen), findsOneWidget);
      expect(find.byType(AnalyticsScreen), findsNothing);
      expect(_bar(tester).selectedIndex, 1);

      // Rule (5.5): branch 2 is the journey planner, not the old form.
      await tester.tap(find.byKey(const Key('nav.planner')));
      await _frames(tester, 3);
      expect(find.byType(JourneyPlannerScreen), findsOneWidget);
      expect(find.byType(PlannerScreen), findsNothing);
      expect(_bar(tester).selectedIndex, 2);

      await tester.tap(find.byKey(const Key('nav.profile')));
      await _frames(tester, 3);
      expect(find.byType(SettingsScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 3);

      await tester.tap(find.byKey(const Key('nav.home')));
      await _frames(tester, 3);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 0);

      // The avatar opens the same branch as the Profile tab.
      await tester.tap(_action(HomeScreen, 'nav.settings'));
      await _frames(tester, 3);
      expect(find.byType(SettingsScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 3);
    });

    testWidgets('FA-05 the side rail of a wide screen has the same four '
        'destinations', (tester) async {
      tester.view.physicalSize = const Size(1366, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      final apis = TestApis();
      await pumpApp(tester, apis: apis);
      await _frames(tester, 3);
      final rail = tester.widget<NavigationRail>(find.byType(NavigationRail));
      expect(
        rail.destinations
            .map(
              (d) => (
                ((d.icon as Icon).key! as ValueKey<String>).value,
                (d.label as Text).data,
              ),
            )
            .toList(),
        destinations.entries.map((e) => (e.key, e.value)).toList(),
      );
      expect(rail.selectedIndex, 0);
      await tester.tap(find.byKey(const Key('nav.profile')));
      await _frames(tester, 3);
      expect(find.byType(SettingsScreen), findsOneWidget);
      expect(
        tester
            .widget<NavigationRail>(find.byType(NavigationRail))
            .selectedIndex,
        3,
      );
    });

    testWidgets('FA-08 the theme changes through settings.theme in Profile', (
      tester,
    ) async {
      setPhoneSize(tester);
      final apis = TestApis();
      await pumpApp(tester, apis: apis, initialLocation: AppRoutes.settings);
      await _frames(tester, 3);
      expect(find.byKey(const Key('nav.theme')), findsNothing);
      Brightness shown() =>
          Theme.of(tester.element(find.byType(SettingsScreen))).brightness;
      final before = shown();

      // The control offers System, Dark and Light; the other one is tapped.
      final control = find.byKey(const Key('settings.theme'));
      await tester.ensureVisible(control);
      await tester.pump();
      final segments = tester.widget<SegmentedButton<ThemeMode>>(control);
      expect(segments.segments.map((s) => s.value), [
        ThemeMode.system,
        ThemeMode.dark,
        ThemeMode.light,
      ]);
      await tester.tap(
        find.descendant(
          of: control,
          matching: find.text(before == Brightness.dark ? 'Light' : 'Dark'),
        ),
      );
      await _frames(tester, 6);
      expect(shown(), isNot(before));
      expect(
        shown(),
        before == Brightness.dark ? Brightness.light : Brightness.dark,
      );
    });
  });

  group('T9F-54 routes given to the router', () {
    testWidgets('/checkpoint/WOODLANDS', (tester) async {
      setPhoneSize(tester);
      // Rule (contract NV9-2, NV9-6): the code comes from the path.
      await pumpApp(
        tester,
        apis: TestApis(),
        initialLocation: '/checkpoint/WOODLANDS',
      );
      final screen = tester.widget<CheckpointDetailScreen>(
        find.byType(CheckpointDetailScreen),
      );
      expect(screen.code, 'WOODLANDS');
    });

    testWidgets('/planner/plan/12', (tester) async {
      setPhoneSize(tester);
      // Rule (contract NV9-2): the plan id text comes from the path.
      await pumpApp(
        tester,
        apis: TestApis(),
        initialLocation: '/planner/plan/12',
      );
      final screen = tester.widget<PlanDetailScreen>(
        find.byType(PlanDetailScreen),
      );
      expect(screen.planIdText, '12');
    });

    for (final (path, screen, title) in const [
      (AppRoutes.map, MapScreen, 'Live traffic'),
      (AppRoutes.predictions, PredictionsScreen, 'AI predictions'),
      (AppRoutes.overview, OverviewScreen, 'All checkpoints'),
    ]) {
      testWidgets('FA-06 $path opened directly: a top-level page with a back '
          'arrow, no bell, no avatar and no bottom bar; back goes to /home', (
        tester,
      ) async {
        setPhoneSize(tester);
        // Rule (UI simplification 2.6, 5.5): the page is outside the shell.
        await pumpApp(tester, apis: TestApis(), initialLocation: path);
        await _frames(tester, 3);
        expect(find.byType(screen), findsOneWidget);
        expect(
          find.descendant(of: find.byType(AppBar), matching: find.text(title)),
          findsOneWidget,
        );
        expect(find.byType(NavigationBar), findsNothing);
        expect(find.byKey(const Key('nav.alerts')), findsNothing);
        expect(find.byKey(const Key('nav.settings')), findsNothing);
        expect(find.byKey(const Key('nav.theme')), findsNothing);

        // Nothing is below the page: the arrow goes to Home.
        expect(_backArrow(screen), findsOneWidget);
        await tester.tap(_backArrow(screen));
        await _frames(tester);
        expect(find.byType(screen), findsNothing);
        expect(find.byType(HomeScreen), findsOneWidget);
        expect(_bar(tester).selectedIndex, 0);
      });
    }

    for (final (key, screen) in const [
      ('home.openMap', MapScreen),
      ('home.openPredictions', PredictionsScreen),
      ('home.openOverview', OverviewScreen),
    ]) {
      testWidgets('FA-06 $key pushes its page over Home: a back arrow, no '
          'bell, no avatar; back shows the same Home again', (tester) async {
        setPhoneSize(tester);
        await pumpApp(tester, apis: TestApis());
        await _frames(tester, 3);
        final home = tester.state(find.byType(HomeScreen));

        await _tapOnHome(tester, key);
        expect(find.byType(screen), findsOneWidget);
        // Rule (5.5): pushed above the shell, so no header actions.
        expect(_action(screen, 'nav.alerts'), findsNothing);
        expect(_action(screen, 'nav.settings'), findsNothing);
        expect(_backArrow(screen), findsOneWidget);
        // Home stays alive below the page.
        expect(find.byType(HomeScreen, skipOffstage: false), findsOneWidget);

        await tester.tap(_backArrow(screen));
        await _frames(tester);
        expect(find.byType(screen), findsNothing);
        expect(find.byType(HomeScreen), findsOneWidget);
        expect(tester.state(find.byType(HomeScreen)), same(home));
        expect(_bar(tester).selectedIndex, 0);
      });
    }

    testWidgets('FA-06 /planner/compare: the old planner form under the '
        'Planner tab, with a back arrow and the header; back opens the '
        'journey planner', (tester) async {
      setPhoneSize(tester);
      // Rule (UI simplification 2.6, 5.5): a child route of branch 2. A
      // page is always below it, so its arrow goes to the Planner tab.
      await pumpApp(
        tester,
        apis: TestApis(),
        initialLocation: AppRoutes.plannerCompare,
      );
      await _frames(tester, 3);
      expect(find.byType(PlannerScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 2);
      expect(_action(PlannerScreen, 'nav.alerts'), findsOneWidget);
      expect(_action(PlannerScreen, 'nav.settings'), findsOneWidget);
      expect(_backArrow(PlannerScreen), findsOneWidget);

      await tester.tap(_backArrow(PlannerScreen));
      await _frames(tester);
      expect(find.byType(PlannerScreen), findsNothing);
      expect(find.byType(JourneyPlannerScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 2);
    });

    testWidgets('FA-06 /settings/advanced-analytics: the old analytics screen '
        'under the Profile tab, with a back arrow and the header; back opens '
        'Profile', (tester) async {
      setPhoneSize(tester);
      // Rule (UI simplification 2.5, 5.5): a child route of branch 3.
      await pumpApp(
        tester,
        apis: TestApis(),
        initialLocation: AppRoutes.settingsAdvancedAnalytics,
      );
      await _frames(tester, 3);
      expect(find.byType(AnalyticsScreen), findsOneWidget);
      expect(find.byType(WaitingAnalyticsScreen), findsNothing);
      expect(_bar(tester).selectedIndex, 3);
      expect(_action(AnalyticsScreen, 'nav.alerts'), findsOneWidget);
      expect(_action(AnalyticsScreen, 'nav.settings'), findsOneWidget);
      expect(_backArrow(AnalyticsScreen), findsOneWidget);

      await tester.tap(_backArrow(AnalyticsScreen));
      await _frames(tester);
      expect(find.byType(AnalyticsScreen), findsNothing);
      expect(find.byType(SettingsScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 3);
    });

    testWidgets('5.6 nothing is deleted: the Planner tab opens the old '
        'planner form (trip.compare) and My plans (trip.history)', (
      tester,
    ) async {
      setPhoneSize(tester);
      await pumpApp(
        tester,
        apis: TestApis(),
        initialLocation: AppRoutes.planner,
      );
      await _frames(tester, 3);
      expect(find.byType(JourneyPlannerScreen), findsOneWidget);

      // "Compare both crossings": the old form, pushed under the tab.
      final compare = find.byKey(const Key('trip.compare'));
      await tester.scrollUntilVisible(
        compare,
        200,
        scrollable: find
            .descendant(
              of: find.byType(JourneyPlannerScreen),
              matching: find.byType(Scrollable),
            )
            .first,
      );
      await tester.pump();
      await tester.tap(compare);
      await _frames(tester);
      expect(find.byType(PlannerScreen), findsOneWidget);
      expect(find.byKey(const Key('planner.submit')), findsOneWidget);
      expect(_bar(tester).selectedIndex, 2);
      await tester.tap(_backArrow(PlannerScreen));
      await _frames(tester);
      expect(find.byType(JourneyPlannerScreen), findsOneWidget);

      // My plans.
      await tester.tap(find.byKey(const Key('trip.history')));
      await _frames(tester);
      expect(find.byType(PlanHistoryScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 2);
    });

    testWidgets('5.6 nothing is deleted: a checkpoint card of "All '
        'checkpoints" opens the checkpoint details; back returns to the page '
        'and then to Home', (tester) async {
      setPhoneSize(tester);
      final apis = TestApis();
      // The saved answers of the demonstration API (synthetic, labelled).
      when(() => apis.traffic.current()).thenAnswer(
        (_) async => live(
          TrafficCurrent.fromJson(
            sampleBody('SYNTHETIC_DEMO__traffic_current'),
          ),
        ),
      );
      await pumpApp(tester, apis: apis);
      await _frames(tester, 3);
      await _tapOnHome(tester, 'home.openOverview');
      expect(find.byType(OverviewScreen), findsOneWidget);

      await tester.tap(find.byKey(const Key('home.dir.WOODLANDS.SG_TO_MY')));
      await _frames(tester);
      expect(find.byType(CheckpointDetailScreen), findsOneWidget);
      expect(
        tester
            .widget<CheckpointDetailScreen>(find.byType(CheckpointDetailScreen))
            .code,
        'WOODLANDS',
      );

      await tester.tap(_backArrow(CheckpointDetailScreen));
      await _frames(tester);
      expect(find.byType(OverviewScreen), findsOneWidget);
      await tester.tap(_backArrow(OverviewScreen));
      await _frames(tester);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 0);
    });

    testWidgets('an unknown path shows Page not found.', (tester) async {
      setPhoneSize(tester);
      // Rule (contract NV9-2): the errorBuilder page.
      await pumpApp(
        tester,
        apis: TestApis(),
        initialLocation: '/madeup/unknown/path',
      );
      expect(find.text('Page not found.'), findsOneWidget);
      expect(find.text('Go to home'), findsOneWidget);
    });
  });

  group('T10R-10 the report route (Phase 10)', () {
    test('the path and the redirect rules', () {
      // Rule (contract RP10-2): /settings/report, under the unchanged
      // redirect rules.
      expect(AppRoutes.settingsReport, '/settings/report');
      expect(appRedirect(const SignedOut(), '/settings/report'), '/welcome');
      expect(
        appRedirect(const SessionUnknown(), '/settings/report'),
        '/splash',
      );
      expect(
        appRedirect(
          const SignedIn(isGuest: true, needsOnboarding: true),
          '/settings/report',
        ),
        '/onboarding',
      );
      // Rule (contract RP10-3): every signed-in account, guests too.
      expect(
        appRedirect(const SignedIn(isGuest: true), '/settings/report'),
        isNull,
      );
      expect(
        appRedirect(const SignedIn(isGuest: false), '/settings/report'),
        isNull,
      );
    });

    testWidgets('/settings/report shows the report screen over Settings', (
      tester,
    ) async {
      setPhoneSize(tester);
      final apis = TestApis();
      // Rule (contract RP10-2): a child route of the Settings branch.
      await pumpApp(tester, apis: apis, initialLocation: '/settings/report');
      await tester.pump();
      expect(find.byType(ReportScreen), findsOneWidget);
      expect(
        find.descendant(
          of: find.byType(AppBar),
          matching: find.text('Report a waiting time'),
        ),
        findsOneWidget,
      );
      // Settings is the Profile tab (UI simplification 5.5): that tab is
      // the selected one and it is highlighted.
      final bar = _bar(tester);
      expect(bar.selectedIndex, 3);
      expect(
        (bar.destinations[3].key! as ValueKey<String>).value,
        'nav.profile',
      );
      expect(bar.indicatorColor, isNot(Colors.transparent));
    });

    testWidgets('a signed-out user lands on Welcome', (tester) async {
      setPhoneSize(tester);
      final apis = TestApis();
      // Rule (contract RP10-2): the redirect sends a signed-out user away.
      await pumpApp(
        tester,
        apis: apis,
        session: const SignedOut(),
        initialLocation: '/settings/report',
      );
      await tester.pump();
      expect(find.byType(ReportScreen), findsNothing);
      expect(find.byType(WelcomeScreen), findsOneWidget);
    });
  });

  group('FA-07, FA-15 RP10-9 in the four-tab shell: a report that is being '
      'sent is not lost', () {
    late TestApis apis;
    setUp(() => apis = TestApis());

    testWidgets('FA-07 a second tap on the selected Profile tab or on the '
        'avatar does nothing; another tab is allowed and the report screen '
        'stays alive', (tester) async {
      final pending = Completer<SentReport>();
      await _startPendingReport(tester, apis, pending);
      expect(_bar(tester).selectedIndex, 3);

      // Rule (contract RP10-9, UI simplification 5.5): the selected tab is
      // tapped again. Without the guard this opens the first screen of
      // the tab and the report screen is gone with the answer.
      await tester.tap(find.byKey(const Key('nav.profile')));
      await _frames(tester, 8);
      expect(find.byType(ReportScreen), findsOneWidget);
      expect(find.byKey(const Key('report.sending')), findsOneWidget);
      // The avatar opens the same branch: the same guard.
      await tester.tap(_action(ReportScreen, 'nav.settings'));
      await _frames(tester, 8);
      expect(find.byType(ReportScreen), findsOneWidget);
      expect(find.byKey(const Key('report.sending')), findsOneWidget);

      // A change to each other tab is allowed; the report screen stays
      // alive under it.
      for (final tab in const ['nav.analytics', 'nav.planner', 'nav.home']) {
        await tester.tap(find.byKey(Key(tab)));
        await _frames(tester, 5);
        expect(find.byType(ReportScreen), findsNothing, reason: tab);
        expect(
          find.byType(ReportScreen, skipOffstage: false),
          findsOneWidget,
          reason: tab,
        );
        // A second tap on that other tab changes nothing for the report.
        await tester.tap(find.byKey(Key(tab)));
        await _frames(tester, 5);
        expect(
          find.byType(ReportScreen, skipOffstage: false),
          findsOneWidget,
          reason: tab,
        );
      }

      // From another tab the avatar and the Profile tab both return to
      // the Profile stack as it was.
      await tester.tap(_action(HomeScreen, 'nav.settings'));
      await _frames(tester, 5);
      expect(find.byType(ReportScreen), findsOneWidget);
      expect(find.byKey(const Key('report.sending')), findsOneWidget);
      await tester.tap(find.byKey(const Key('nav.home')));
      await _frames(tester, 5);
      await tester.tap(find.byKey(const Key('nav.profile')));
      await _frames(tester, 5);
      expect(find.byType(ReportScreen), findsOneWidget);
      await tester.tap(find.byKey(const Key('nav.profile')));
      await _frames(tester, 8);
      expect(find.byType(ReportScreen), findsOneWidget);

      pending.complete(_storedReport());
      await _frames(tester, 5);
      expect(_text(tester, 'report.result.title'), 'Report stored.');
      expect(_text(tester, 'report.result.id'), 'Report number: 2');
      verify(() => apis.observations.send(any())).called(1);

      // Once the answer is there the second tap works as before: it opens
      // the first screen of the tab (Profile).
      await tester.tap(find.byKey(const Key('nav.profile')));
      await _frames(tester, 8);
      expect(find.byType(ReportScreen), findsNothing);
      expect(find.byType(SettingsScreen), findsOneWidget);
    });

    testWidgets('FA-07 from a pushed page ("Live cameras") while a send is '
        'pending: the page has no bell and no avatar; after back the report '
        'screen and its answer are still there', (tester) async {
      final pending = Completer<SentReport>();
      await _startPendingReport(tester, apis, pending);

      // Profile, Report, Send (pending), Home tab, "Live cameras".
      await tester.tap(find.byKey(const Key('nav.home')));
      await _frames(tester, 5);
      await _tapOnHome(tester, 'home.openMap');
      expect(find.byType(MapScreen), findsOneWidget);
      // Rule (5.5): outside the shell the avatar would reset the Profile
      // branch, so the pushed page shows neither button.
      expect(_action(MapScreen, 'nav.settings'), findsNothing);
      expect(_action(MapScreen, 'nav.alerts'), findsNothing);
      expect(find.byType(ReportScreen, skipOffstage: false), findsOneWidget);

      // The answer arrives while the pushed page covers the shell.
      pending.complete(_storedReport());
      await _frames(tester, 5);

      await tester.tap(_backArrow(MapScreen));
      await _frames(tester);
      expect(find.byType(MapScreen), findsNothing);
      expect(find.byType(HomeScreen), findsOneWidget);

      await tester.tap(find.byKey(const Key('nav.profile')));
      await _frames(tester, 5);
      expect(find.byType(ReportScreen), findsOneWidget);
      expect(_text(tester, 'report.result.title'), 'Report stored.');
      expect(_text(tester, 'report.result.id'), 'Report number: 2');
      verify(() => apis.observations.send(any())).called(1);
    });

    testWidgets('FA-07 a send still pending after the pushed page is closed: '
        'the report screen is still sending and then shows the answer', (
      tester,
    ) async {
      final pending = Completer<SentReport>();
      await _startPendingReport(tester, apis, pending);
      await tester.tap(find.byKey(const Key('nav.home')));
      await _frames(tester, 5);
      await _tapOnHome(tester, 'home.openOverview');
      expect(find.byType(OverviewScreen), findsOneWidget);
      expect(_action(OverviewScreen, 'nav.settings'), findsNothing);
      await tester.tap(_backArrow(OverviewScreen));
      await _frames(tester);

      await tester.tap(_action(HomeScreen, 'nav.settings'));
      await _frames(tester, 5);
      expect(find.byType(ReportScreen), findsOneWidget);
      expect(find.byKey(const Key('report.sending')), findsOneWidget);
      pending.complete(_storedReport());
      await _frames(tester, 5);
      expect(_text(tester, 'report.result.title'), 'Report stored.');
      verify(() => apis.observations.send(any())).called(1);
    });

    testWidgets('FA-07 predictions.planLater on the pushed page opens the '
        'Planner tab, also while a send is pending, and the report screen '
        'with its answer survives', (tester) async {
      // The saved answer of the test-mode API on an empty test database.
      when(() => apis.predictions.current()).thenAnswer(
        (_) async => live(
          PredictionsCurrent.fromJson(
            sampleBody('EMPTY_TEST_DB__predictions_current'),
          ),
        ),
      );
      final pending = Completer<SentReport>();
      await _startPendingReport(tester, apis, pending);
      await tester.tap(find.byKey(const Key('nav.home')));
      await _frames(tester, 5);
      await _tapOnHome(tester, 'home.openPredictions');
      expect(find.byType(PredictionsScreen), findsOneWidget);

      // Rule (UI simplification 2.6): the button still goes to the Planner
      // tab. It leaves the Profile branch as it is.
      final button = find.byKey(const Key('predictions.planLater'));
      await tester.scrollUntilVisible(
        button,
        200,
        scrollable: find
            .descendant(
              of: find.byType(PredictionsScreen),
              matching: find.byType(Scrollable),
            )
            .first,
      );
      await tester.pump();
      await tester.tap(button);
      await _frames(tester);
      expect(find.byType(PredictionsScreen), findsNothing);
      expect(find.byType(JourneyPlannerScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 2);
      expect(find.byType(ReportScreen, skipOffstage: false), findsOneWidget);

      pending.complete(_storedReport());
      await _frames(tester, 5);
      await tester.tap(find.byKey(const Key('nav.profile')));
      await _frames(tester, 5);
      expect(find.byType(ReportScreen), findsOneWidget);
      expect(_text(tester, 'report.result.title'), 'Report stored.');
      verify(() => apis.observations.send(any())).called(1);
    });

    testWidgets('FA-15 the bell does nothing while a report is being sent, on '
        'the report screen and on another tab; it works again afterwards', (
      tester,
    ) async {
      final pending = Completer<SentReport>();
      await _startPendingReport(tester, apis, pending);

      // Rule (UI simplification 5.2): going to /settings/alerts resets the
      // Profile branch, so the bell waits for the answer.
      await tester.tap(_action(ReportScreen, 'nav.alerts'));
      await _frames(tester, 8);
      expect(find.byType(ReportScreen), findsOneWidget);
      expect(find.byKey(const Key('report.sending')), findsOneWidget);
      expect(
        find.byType(AlertSettingsScreen, skipOffstage: false),
        findsNothing,
      );

      await tester.tap(find.byKey(const Key('nav.home')));
      await _frames(tester, 5);
      await tester.tap(_action(HomeScreen, 'nav.alerts'));
      await _frames(tester, 8);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 0);
      expect(
        find.byType(AlertSettingsScreen, skipOffstage: false),
        findsNothing,
      );
      expect(find.byType(ReportScreen, skipOffstage: false), findsOneWidget);

      pending.complete(_storedReport());
      await _frames(tester, 5);
      await tester.tap(find.byKey(const Key('nav.profile')));
      await _frames(tester, 5);
      expect(_text(tester, 'report.result.title'), 'Report stored.');
      verify(() => apis.observations.send(any())).called(1);

      // With the answer there the bell opens the alert settings again.
      await tester.tap(_action(ReportScreen, 'nav.alerts'));
      await _frames(tester, 8);
      expect(find.byType(AlertSettingsScreen), findsOneWidget);
      expect(_bar(tester).selectedIndex, 3);
    });

    testWidgets('FA-15 after a FAILED send the bell works again', (
      tester,
    ) async {
      final pending = Completer<SentReport>();
      await _startPendingReport(tester, apis, pending);
      await tester.tap(_action(ReportScreen, 'nav.alerts'));
      await _frames(tester, 8);
      expect(find.byType(ReportScreen), findsOneWidget);

      pending.completeError(kNetworkError);
      await _frames(tester, 5);
      expect(find.byKey(const Key('report.refusal')), findsOneWidget);
      // The guard ends with the send, also a failed one.
      await tester.tap(_action(ReportScreen, 'nav.alerts'));
      await _frames(tester, 8);
      expect(find.byType(AlertSettingsScreen), findsOneWidget);
    });

    testWidgets('5.2 the avatar with no shell above it (safety net): to the '
        'report screen while a report is being sent, else to Profile', (
      tester,
    ) async {
      setPhoneSize(tester);
      // No app screen outside the shell shows the header actions any more.
      // This MADE-UP page does, to reach the fallback branch.
      Future<void> pumpOutside() => pumpScreen(
        tester,
        screen: Scaffold(appBar: AppBar(actions: const [AppTopActions()])),
        location: AppRoutes.map,
        apis: apis,
      );

      await pumpOutside();
      final container = ProviderScope.containerOf(
        tester.element(find.byType(AppTopActions)),
      );
      container.read(reportSendingProvider.notifier).set(sending: true);
      await tester.tap(find.byKey(const Key('nav.settings')));
      await _frames(tester, 5);
      expect(find.text('route: /settings/report'), findsOneWidget);

      await tester.pumpWidget(const SizedBox.shrink());
      await pumpOutside();
      expect(
        ProviderScope.containerOf(tester.element(find.byType(AppTopActions)))
            .read(reportSendingProvider),
        isFalse,
      );
      await tester.tap(find.byKey(const Key('nav.settings')));
      await _frames(tester, 5);
      expect(find.text('route: /settings'), findsOneWidget);
    });
  });

  group('T9F-55 ApiConfig', () {
    test('a trailing / and /api/v1 are removed', () {
      // Rule (contract CF9-2): the origin only.
      final config = ApiConfig.parse('http://10.0.2.2:8011/api/v1/');
      expect(config.originText, 'http://10.0.2.2:8011');
      expect(config.apiBase, 'http://10.0.2.2:8011/api/v1');
      expect(config.origin.path, '');
      expect(
        ApiConfig.parse('http://10.0.2.2:8011/').originText,
        'http://10.0.2.2:8011',
      );
      expect(
        ApiConfig.parse('http://10.0.2.2:8011/api/v1').apiBase,
        'http://10.0.2.2:8011/api/v1',
      );
    });

    test('other schemes and a query are refused', () {
      // Rule (contract CF9-2).
      expect(() => ApiConfig.parse('ftp://x'), throwsFormatException);
      expect(() => ApiConfig.parse('http://h/x?y=1'), throwsFormatException);
    });

    test('the four http/https examples of CF9-4', () {
      // Rule (contract CF9-2a, CF9-4, hard rule 7).
      expect(
        () => ApiConfig.parse('http://example.org:8000'),
        throwsFormatException,
      );
      expect(
        () => ApiConfig.parse('http://10.0.2.2:8011', allowLocalHttp: false),
        throwsFormatException,
      );
      expect(
        ApiConfig.parse('https://example.org').originText,
        'https://example.org',
      );
      expect(
        ApiConfig.parse('http://192.168.1.20:8000').originText,
        'http://192.168.1.20:8000',
      );
    });

    test('local and private http hosts', () {
      // Rule (contract CF9-2a): only local and private IPv4 hosts.
      for (final ok in const [
        'http://127.0.0.1:8011',
        'http://localhost:8011',
        'http://10.1.2.3:8000',
        'http://172.16.0.5:8000',
        'http://172.31.255.1:8000',
      ]) {
        expect(ApiConfig.parse(ok).origin.scheme, 'http', reason: ok);
      }
      for (final bad in const [
        'http://172.32.0.1:8000',
        'http://192.169.1.1:8000',
        'http://8.8.8.8:8000',
      ]) {
        expect(() => ApiConfig.parse(bad), throwsFormatException, reason: bad);
      }
    });

    test('resolveFileUrl', () {
      final config = ApiConfig.parse('http://10.0.2.2:8011');
      // Rule (contract CF9-4): only paths of the app's own API.
      expect(
        config.resolveFileUrl('/api/v1/traffic/images/7/file'),
        'http://10.0.2.2:8011/api/v1/traffic/images/7/file',
      );
      expect(config.resolveFileUrl('https://example.org/x.jpg'), isNull);
      expect(config.resolveFileUrl('/other'), isNull);
    });
  });
  group('AP9-1, NT9-7 a tapped notification (review fix9)', () {
    Future<void> frames(WidgetTester tester) async {
      for (var i = 0; i < 6; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
    }

    final detail = find.byType(CheckpointDetailScreen, skipOffstage: false);

    testWidgets('a checkpoint payload opens that checkpoint over Home; a '
        'second tap for the same checkpoint opens nothing new', (tester) async {
      setPhoneSize(tester);
      final notifier = FakeLocalNotifier();
      await pumpApp(tester, apis: TestApis(), notifier: notifier);
      await frames(tester);
      expect(notifier.initializeCount, 1);
      expect(detail, findsNothing);

      notifier.onTap!('/checkpoint/WOODLANDS');
      await frames(tester);
      expect(detail, findsOneWidget);
      expect(tester.widget<CheckpointDetailScreen>(detail).code, 'WOODLANDS');

      // Rule (AP9-1a): the same checkpoint is already on top.
      notifier.onTap!('/checkpoint/WOODLANDS');
      await frames(tester);
      expect(detail, findsOneWidget);

      // Back goes to Home.
      tester.state<NavigatorState>(find.byType(Navigator).first).pop();
      await frames(tester);
      expect(detail, findsNothing);
      expect(find.byKey(const Key('nav.home')), findsOneWidget);
    });

    testWidgets('a payload that is not a checkpoint path opens nothing', (
      tester,
    ) async {
      setPhoneSize(tester);
      final notifier = FakeLocalNotifier();
      await pumpApp(tester, apis: TestApis(), notifier: notifier);
      await frames(tester);
      notifier.onTap!('/settings');
      await frames(tester);
      expect(find.byType(SettingsScreen, skipOffstage: false), findsNothing);
      expect(detail, findsNothing);
    });
  });
}
