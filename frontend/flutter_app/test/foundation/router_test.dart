// Navigation and configuration (contract section 5 and 4.1; tests T9F-52 to
// T9F-55). Paths and hosts written by hand are MADE-UP.

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/features/analytics/analytics_screen.dart';
import 'package:causeway_traffic/features/authentication/welcome_screen.dart';
import 'package:causeway_traffic/features/observations/report_screen.dart';
import 'package:causeway_traffic/features/planner/plan_detail_screen.dart';
import 'package:causeway_traffic/features/settings/settings_screen.dart';
import 'package:causeway_traffic/features/traffic/checkpoint_detail_screen.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/app_router.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';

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

  testWidgets('T9F-53 five destinations; analytics branch', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    // Rule (contract NV9-3, as changed by the UI redesign of 4 December
    // 2026): exact keys and labels, in order. Settings moved to the account
    // button of the top bar (key nav.settings); Predictions is a new tab.
    await pumpApp(tester, apis: apis);
    const destinations = {
      'nav.home': 'Dashboard',
      'nav.map': 'Live traffic',
      'nav.predictions': 'Predictions',
      'nav.planner': 'Planner',
      'nav.analytics': 'Analytics',
    };
    final bar = tester.widget<NavigationBar>(find.byType(NavigationBar));
    expect(
      bar.destinations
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
    // The account button of the top bar opens Settings.
    expect(find.byKey(const Key('nav.settings')), findsOneWidget);
    await tester.tap(find.byKey(const Key('nav.analytics')));
    await tester.pump();
    await tester.pump();
    expect(find.byType(AnalyticsScreen), findsOneWidget);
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
      // Settings is not a tab (UI redesign): no tab is highlighted.
      final bar = tester.widget<NavigationBar>(find.byType(NavigationBar));
      expect(bar.indicatorColor, Colors.transparent);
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
