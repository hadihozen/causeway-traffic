// Helpers that pump the app or one screen with test doubles (contract 9.2,
// TST9-1, TST9-2, TST9-8, TST9-9).

import 'dart:typed_data';

import 'package:causeway_traffic/app.dart';
import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'fakes.dart';
import 'mocks.dart';
import 'samples.dart';

/// A 1 x 1 transparent PNG, drawn instead of a camera frame (no network).
const List<int> kTransparentPng = [
  0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, //
  0x49, 0x48, 0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, //
  0x08, 0x06, 0x00, 0x00, 0x00, 0x1F, 0x15, 0xC4, 0x89, 0x00, 0x00, 0x00, //
  0x0A, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0x63, 0x00, 0x01, 0x00, 0x00, //
  0x05, 0x00, 0x01, 0x0D, 0x0A, 0x2D, 0xB4, 0x00, 0x00, 0x00, 0x00, 0x49, //
  0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82, //
];

/// The overrides every widget test needs (no real storage, clock, plugin,
/// tile or image; refresh timers made harmless). The session is a
/// FakeSessionController(session) ONLY when `session` is non-null; with
/// null the real SessionController runs and restores from `secure`.
List<Override> baseOverrides({
  required SessionState? session,
  FakeClock? clock,
  FakeLocalNotifier? notifier,
  MemoryKeyValueStore? keyValues,
  MemorySecureStore? secure,
}) => [
  clockProvider.overrideWithValue(clock ?? FakeClock(kTestNow)),
  keyValueStoreProvider.overrideWithValue(keyValues ?? MemoryKeyValueStore()),
  secureStoreProvider.overrideWithValue(secure ?? MemorySecureStore()),
  localNotifierProvider.overrideWithValue(notifier ?? FakeLocalNotifier()),
  apiConfigProvider.overrideWithValue(ApiConfig.parse('http://10.0.2.2:8011')),
  osmTilesEnabledProvider.overrideWithValue(false),
  imageProviderFactoryProvider.overrideWithValue(
    (url) => MemoryImage(Uint8List.fromList(kTransparentPng)),
  ),
  refreshIntervalsProvider.overrideWithValue(
    const RefreshIntervals(
      home: Duration(hours: 1),
      checkpointDetail: Duration(hours: 1),
    ),
  ),
  if (session != null)
    sessionProvider.overrideWith(() => FakeSessionController(session)),
];

/// Joins override lists; a later override of the same provider replaces an
/// earlier one (Riverpod refuses two overrides of one provider). So a test
/// can pass, for example, its own refreshIntervalsProvider in `extra`.
List<Override> mergeOverrides(List<List<Override>> lists) {
  final byOrigin = <Object, Override>{};
  for (final list in lists) {
    for (final override in list) {
      byOrigin.remove(override.origin);
      byOrigin[override.origin] = override;
    }
  }
  return byOrigin.values.toList();
}

/// Pumps the whole app (CausewayApp with its real router) at
/// `initialLocation`. It stubs nothing: the TestApis constructor did.
Future<void> pumpApp(
  WidgetTester tester, {
  required TestApis apis,
  SessionState? session = const SignedIn(isGuest: true),
  FakeLocalNotifier? notifier,
  MemorySecureStore? secure,
  MemoryKeyValueStore? keyValues,
  FakeClock? clock,
  String initialLocation = AppRoutes.home,
  List<Override> extra = const [],
}) async {
  await tester.pumpWidget(
    ProviderScope(
      retry: noAutomaticRetry,
      overrides: mergeOverrides([
        baseOverrides(
          session: session,
          clock: clock,
          notifier: notifier,
          keyValues: keyValues,
          secure: secure,
        ),
        apis.overrides,
        [initialLocationProvider.overrideWithValue(initialLocation)],
        extra,
      ]),
      child: const CausewayApp(),
    ),
  );
  await tester.pump();
}

/// Shows 'route: PATH' for every app route other than the screen under
/// test, so a test can see where a tap navigated to.
class RouteProbe extends StatelessWidget {
  const RouteProbe({super.key, required this.path});

  final String path;

  @override
  Widget build(BuildContext context) => Scaffold(body: Text('route: $path'));
}

/// Every path of AppRoutes, with the two parameter routes.
const List<String> kProbePaths = [
  AppRoutes.splash,
  AppRoutes.welcome,
  AppRoutes.login,
  AppRoutes.register,
  AppRoutes.onboarding,
  AppRoutes.home,
  AppRoutes.overview,
  AppRoutes.map,
  AppRoutes.predictions,
  AppRoutes.planner,
  AppRoutes.plannerCompare,
  AppRoutes.plannerHistory,
  AppRoutes.analytics,
  AppRoutes.settings,
  AppRoutes.settingsPreferences,
  AppRoutes.settingsAlerts,
  AppRoutes.settingsAbout,
  AppRoutes.settingsReport,
  AppRoutes.settingsAdvancedAnalytics,
  '/checkpoint/:code',
  '/planner/plan/:planId',
];

/// Pumps one screen at `location` inside MaterialApp.router. The first route
/// is `location` building `screen`; every other app path builds RouteProbe.
Future<void> pumpScreen(
  WidgetTester tester, {
  required Widget screen,
  required String location,
  required TestApis apis,
  SessionState? session = const SignedIn(isGuest: true),
  FakeLocalNotifier? notifier,
  MemorySecureStore? secure,
  MemoryKeyValueStore? keyValues,
  FakeClock? clock,
  List<Override> extra = const [],
}) async {
  final router = GoRouter(
    initialLocation: location,
    routes: [
      GoRoute(path: location, builder: (_, _) => screen),
      for (final path in kProbePaths)
        if (path != location)
          GoRoute(
            path: path,
            builder: (_, state) => RouteProbe(path: state.uri.path),
          ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      retry: noAutomaticRetry,
      overrides: mergeOverrides([
        baseOverrides(
          session: session,
          clock: clock,
          notifier: notifier,
          keyValues: keyValues,
          secure: secure,
        ),
        apis.overrides,
        extra,
      ]),
      child: MaterialApp.router(
        theme: buildAppTheme(),
        routerConfig: router,
        debugShowCheckedModeBanner: false,
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
          child: child ?? const SizedBox.shrink(),
        ),
      ),
    ),
  );
  await tester.pump();
}

/// A phone-sized screen of 411 x 891 logical pixels (TST9-9). It resets
/// itself when the test ends.
void setPhoneSize(WidgetTester tester) {
  tester.view.physicalSize = const Size(411, 891);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}
