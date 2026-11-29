// Integration test on the emulator against the test-mode API (contract
// IT9-1 to IT9-3; roadmap Phase 9 "How it is tested": login and one data
// screen). It runs the real app: real secure storage, real
// shared_preferences, real HTTP to the API.
//
// Run it ONLY against the test-mode API on port 8011 (empty test database,
// APP_ENV=test), never against the real API:
//   flutter test integration_test/app_flow_test.dart -d emulator-5554
//     --dart-define=API_BASE_URL=http://10.0.2.2:8011
//
// The account it creates is MADE-UP (an example.com e-mail and a password
// made at run time). The password stays in a local variable only: it is
// never printed, logged or written to a file.

import 'dart:math';

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/main.dart' as app;
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

const String _noForecastYet =
    'No forecast yet. This is normal until a forecasting model is switched on.';
const String _analyticsLevelRule =
    'No serving forecaster: no congestion level or score is given; the '
    'figures are counts only.';

/// Pumps in 250 ms steps until `finder` matches (at most 30 s). Never
/// pumpAndSettle: loading indicators and refresh timers never settle.
Future<void> _waitFor(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 120; i++) {
    await tester.pump(const Duration(milliseconds: 250));
    if (finder.evaluate().isNotEmpty) {
      return;
    }
  }
  fail('Not found within 30 s: $finder');
}

/// Scrolls the first list of the screen until `finder` is built, then
/// taps it.
Future<void> _scrollAndTap(WidgetTester tester, Finder finder) async {
  if (finder.evaluate().isEmpty) {
    await tester.scrollUntilVisible(
      finder,
      200,
      scrollable: find.byType(Scrollable).first,
    );
  }
  await tester.ensureVisible(finder);
  await tester.pump(const Duration(milliseconds: 250));
  await tester.tap(finder);
}

Future<void> _tapKey(WidgetTester tester, String key) async {
  final finder = find.byKey(Key(key));
  await _waitFor(tester, finder);
  await tester.tap(finder);
}

/// A password of 16 letters and digits from a secure random source.
String _madeUpPassword() {
  const chars =
      'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
  final random = Random.secure();
  return String.fromCharCodes(
    List<int>.generate(16, (_) => chars.codeUnitAt(random.nextInt(62))),
  );
}

Future<void> _expectHome(WidgetTester tester) async {
  await _waitFor(tester, find.byKey(const Key('home.card.WOODLANDS')));
  await _waitFor(tester, find.text(_noForecastYet));
  expect(find.text(_noForecastYet), findsWidgets);
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('IT9-1 guest, Home, analytics, register, log out, log in', (
    tester,
  ) async {
    // IT9-2: the guard comes first, before any request.
    final origin = ApiConfig.fromEnvironment().origin;
    if (origin.port != 8011 ||
        !(origin.host == '10.0.2.2' || origin.host == '127.0.0.1')) {
      fail('Run only against the test-mode API on port 8011');
    }

    // A clean start: no tokens, no cached answers.
    const secure = FlutterSecureStorage();
    for (final key in const [
      TokenStorage.accessKey,
      TokenStorage.refreshKey,
      TokenStorage.kindKey,
      TokenStorage.originKey,
    ]) {
      await secure.delete(key: key);
    }
    final prefs = await SharedPreferences.getInstance();
    await prefs.clear();

    await app.main();

    // Guest -> onboarding (skipped) -> Home.
    await _tapKey(tester, 'welcome.guest');
    await _tapKey(tester, 'onboarding.skip');
    await _expectHome(tester);

    // One data screen: analytics on the empty test database.
    await _tapKey(tester, 'nav.analytics');
    await _waitFor(tester, find.byKey(const Key('analytics.levelRule')));
    expect(
      tester.widget<Text>(find.byKey(const Key('analytics.levelRule'))).data,
      _analyticsLevelRule,
    );

    // E-mail sign-in path: upgrade the guest to a MADE-UP account.
    final email =
        'madeup_it9_${DateTime.now().millisecondsSinceEpoch}@example.com';
    final password = _madeUpPassword();
    await _tapKey(tester, 'nav.settings');
    await _waitFor(tester, find.byKey(const Key('settings.accountKind')));
    await _scrollAndTap(tester, find.byKey(const Key('settings.upgrade')));
    await _waitFor(tester, find.byKey(const Key('register.email')));
    await tester.enterText(find.byKey(const Key('register.email')), email);
    await tester.enterText(
      find.byKey(const Key('register.password')),
      password,
    );
    await tester.pump(const Duration(milliseconds: 250));
    await _scrollAndTap(tester, find.byKey(const Key('register.submit')));
    // A former guest goes straight to Home.
    await _expectHome(tester);

    // Log out (a registered account: the normal dialog).
    await _tapKey(tester, 'nav.settings');
    await _waitFor(tester, find.byKey(const Key('settings.accountKind')));
    await _scrollAndTap(tester, find.byKey(const Key('settings.logout')));
    await _tapKey(tester, 'logout.confirm');
    await _waitFor(tester, find.byKey(const Key('welcome.login')));

    // Log in with the same MADE-UP account.
    await _tapKey(tester, 'welcome.login');
    await _waitFor(tester, find.byKey(const Key('login.email')));
    await tester.enterText(find.byKey(const Key('login.email')), email);
    await tester.enterText(find.byKey(const Key('login.password')), password);
    await tester.pump(const Duration(milliseconds: 250));
    await _scrollAndTap(tester, find.byKey(const Key('login.submit')));
    // The guest skipped onboarding, so the server still has
    // onboarding_completed false: onboarding opens again.
    await _tapKey(tester, 'onboarding.skip');
    await _expectHome(tester);
  });
}
