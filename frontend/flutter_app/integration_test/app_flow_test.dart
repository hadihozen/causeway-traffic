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
//
// Since the UI simplification of 9 December 2026 the four checkpoint cards
// are on the page "All checkpoints" (one tap from Home) and the old
// analytics screen is "Advanced analytics" in Profile. The test goes there.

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

/// Taps `finder` only in a frame in which a tap at its centre reaches it.
/// Before each try it is brought into view again and one frame is drawn:
/// while answers arrive, the content above a button grows and the button
/// moves, also below the end of its list, where a tap lands on the bottom
/// bar (review finding R24 of 9 December 2026). At most 10 s.
Future<void> _tapWhenHittable(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 40; i++) {
    if (finder.evaluate().isNotEmpty) {
      await tester.ensureVisible(finder);
      await tester.pump();
      if (finder.hitTestable().evaluate().isNotEmpty) {
        await tester.tap(finder);
        return;
      }
    }
    await tester.pump(const Duration(milliseconds: 250));
  }
  fail('Not built or not reachable by a tap within 10 s: $finder');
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
  await _tapWhenHittable(tester, finder);
}

Future<void> _tapKey(WidgetTester tester, String key) async {
  final finder = find.byKey(Key(key));
  await _waitFor(tester, finder);
  await _tapWhenHittable(tester, finder);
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

/// Lets a page change end (the route animation takes 300 ms).
Future<void> _pageChange(WidgetTester tester) async {
  for (var i = 0; i < 4; i++) {
    await tester.pump(const Duration(milliseconds: 250));
  }
}

/// Waits for the new Home, opens the page "All checkpoints" from it and
/// checks the four-checkpoint dashboard on the empty test database. The
/// test stays on that page; `_backToHome` returns.
///
/// Home is still loading when its button is tapped, and its answers move
/// the button (R24). The button is tapped only when a tap reaches it, and
/// when the page has not appeared 3 s after a tap the step scrolls and taps
/// again (the page is pushed by the tap itself, without a request).
Future<void> _expectHome(WidgetTester tester) async {
  await _waitFor(tester, find.byKey(const Key('home.selection')));
  final page = find.byKey(const Key('overview.refresh'));
  for (var i = 0; i < 5 && page.evaluate().isEmpty; i++) {
    await _scrollAndTap(tester, find.byKey(const Key('home.openOverview')));
    for (var n = 0; n < 12 && page.evaluate().isEmpty; n++) {
      await tester.pump(const Duration(milliseconds: 250));
    }
  }
  if (page.evaluate().isEmpty) {
    fail('"All checkpoints" did not open after 5 taps on home.openOverview');
  }
  await _pageChange(tester);
  await _waitFor(tester, find.byKey(const Key('home.card.WOODLANDS')));
  await _waitFor(tester, find.text(_noForecastYet));
  expect(find.text(_noForecastYet), findsWidgets);
}

/// The back arrow of the page on top; then Home (or Profile) is shown again.
Future<void> _back(WidgetTester tester, String keyBelow) async {
  await _tapWhenHittable(tester, find.byTooltip('Back').first);
  await _pageChange(tester);
  await _waitFor(tester, find.byKey(Key(keyBelow)));
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('IT9-1 guest, Home, All checkpoints, advanced analytics, '
      'register, log out, log in', (tester) async {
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

    await _back(tester, 'home.selection');

    // One data screen: the camera statistics on the empty test database.
    // They are the page "Advanced analytics" in Profile now.
    await _tapKey(tester, 'nav.settings');
    await _waitFor(tester, find.byKey(const Key('settings.accountKind')));
    await _scrollAndTap(
      tester,
      find.byKey(const Key('settings.advancedAnalytics')),
    );
    await _waitFor(tester, find.byKey(const Key('analytics.levelRule')));
    expect(
      tester.widget<Text>(find.byKey(const Key('analytics.levelRule'))).data,
      _analyticsLevelRule,
    );
    await _back(tester, 'settings.accountKind');

    // E-mail sign-in path: upgrade the guest to a MADE-UP account (Profile
    // is open).
    final email =
        'madeup_it9_${DateTime.now().millisecondsSinceEpoch}@example.com';
    final password = _madeUpPassword();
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
    await _back(tester, 'home.selection');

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
