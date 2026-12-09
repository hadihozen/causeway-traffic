// Account tests: Settings, the logout warning and sign-out (contract 6.5,
// ST9-1 to ST9-4, I9-3, AU9-11, NV9-4; T9A-13 to T9A-16). Tokens, names
// and e-mails are MADE-UP or come from the saved EMPTY samples.

import 'dart:async';

import 'package:causeway_traffic/features/analytics/analytics_screen.dart';
import 'package:causeway_traffic/features/authentication/welcome_screen.dart';
import 'package:causeway_traffic/features/settings/settings_screen.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/health_models.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _guestLimits =
    'A guest account lives only on this phone. It is lost for good if you log '
    "out, clear the app's data, uninstall the app or do not open the app for "
    '60 days. Create an account to keep it.';
const String _guestLogoutBody =
    'You are using a guest account. If you log out, this guest account and '
    'everything in it (preferences, alert settings and stored plans) are lost '
    'for good. To keep them, create an account first.';
const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';

Future<void> _frames(WidgetTester tester, [int count = 10]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

UserProfile _registeredProfile() =>
    UserProfile.fromJson(sampleBody('EMPTY_TEST_DB__auth_me_after_register'));

UserProfile _guestProfile() =>
    UserProfile.fromJson(sampleBody('EMPTY_TEST_DB__auth_me'));

Future<void> _pumpSettings(
  WidgetTester tester,
  TestApis apis, {
  SessionState session = const SignedIn(isGuest: true),
}) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: const SettingsScreen(),
    location: AppRoutes.settings,
    apis: apis,
    session: session,
  );
  await _frames(tester, 3);
}

Future<void> _scrollTo(WidgetTester tester, Finder finder) =>
    _reveal(tester, finder);

Future<void> _tapLogout(WidgetTester tester) async {
  await _scrollTo(tester, find.byKey(const Key('settings.logout')));
  await tester.tap(find.byKey(const Key('settings.logout')));
  await _frames(tester, 5);
}

Finder _inDialog(Finder finder) =>
    find.descendant(of: find.byType(AlertDialog), matching: finder);

/// A MemorySecureStore holding a MADE-UP guest token set.
MemorySecureStore _storedGuest() {
  final secure = MemorySecureStore();
  secure.values['auth.access_token'] = 'madeup_access_1';
  secure.values['auth.refresh_token'] = 'madeup_refresh_1';
  secure.values['auth.account_kind'] = 'guest';
  // AU9-2b: the tokens belong to the test API origin.
  secure.values['auth.api_origin'] = 'http://10.0.2.2:8011';
  return secure;
}

String _serverModeText(WidgetTester tester) =>
    tester.widget<Text>(find.byKey(const Key('settings.serverMode'))).data!;

/// Jumps the list back to the top, then scrolls down until `finder` is
/// visible (a finder skips list items outside the viewport).
Future<void> _reveal(WidgetTester tester, Finder finder) async {
  final scrollable = find.byType(Scrollable).first;
  tester.state<ScrollableState>(scrollable).position.jumpTo(0);
  await tester.pump();
  await tester.scrollUntilVisible(finder, 200, scrollable: scrollable);
  // One frame, so the scrolled position is laid out before a tap (with the
  // Phase 10 row the list no longer fits the screen above the bottom bar).
  await tester.pump();
}

void main() {
  setUpAll(registerFallbacks);

  testWidgets(
    'T9A-13 ST9-1: as a guest Settings shows Guest account, the guest '
    'limits and the upgrade button',
    (tester) async {
      final apis = TestApis();
      // Rule (contract ST9-1): the account part of a guest.
      await _pumpSettings(tester, apis);

      // Rule (UI simplification 2.5, FA-13): the screen is the Profile tab.
      expect(
        find.descendant(
          of: find.byType(AppBar),
          matching: find.text('Profile'),
        ),
        findsOneWidget,
      );
      expect(find.text('Settings'), findsNothing);
      expect(
        tester.widget<Text>(find.byKey(const Key('settings.accountKind'))).data,
        'Guest account',
      );
      expect(find.text(_guestLimits), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('settings.upgrade')),
          matching: find.text('Create an account (keeps your data)'),
        ),
        findsOneWidget,
      );
    },
  );

  testWidgets('ST9-1: settings.upgrade opens /register', (tester) async {
    final apis = TestApis();
    await _pumpSettings(tester, apis);
    // Rule (contract ST9-1): upgrade -> context.push(AppRoutes.register).
    await tester.tap(find.byKey(const Key('settings.upgrade')));
    await _frames(tester, 5);
    expect(find.text('route: /register'), findsOneWidget);
  });

  testWidgets('T9A-13 ST9-4: Log out as a guest shows the guest warning; '
      'Cancel closes it and calls nothing', (tester) async {
    final apis = TestApis();
    await _pumpSettings(tester, apis);

    // Rule (contract ST9-4): a guest is warned before logging out.
    await _tapLogout(tester);

    expect(find.byType(AlertDialog), findsOneWidget);
    expect(
      _inDialog(find.text('Log out of the guest account?')),
      findsOneWidget,
    );
    expect(_inDialog(find.text(_guestLogoutBody)), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('logout.confirm')),
        matching: find.text('Log out and lose the guest account'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('logout.cancel')),
        matching: find.text('Cancel'),
      ),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const Key('logout.cancel')));
    await _frames(tester, 5);

    expect(find.byType(AlertDialog), findsNothing);
    verifyNever(() => apis.auth.logout(any()));
    final session = ProviderScope.containerOf(
      tester.element(find.byType(SettingsScreen)),
    ).read(sessionProvider);
    expect(session, isA<SignedIn>());
  });

  testWidgets('T9A-14 ST9-4, AU9-11: confirming calls auth.logout with the '
      'stored refresh token, empties the secure store and the redirect shows '
      'the welcome screen with the logged-out message', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    final secure = _storedGuest();
    when(() => apis.auth.me()).thenAnswer((_) async => _guestProfile());
    when(() => apis.auth.logout(any())).thenAnswer((_) async {});
    await pumpApp(
      tester,
      apis: apis,
      session: null,
      secure: secure,
      initialLocation: AppRoutes.home,
    );
    await _frames(tester, 5);
    // The session restores through /splash and lands on Home; open Settings.
    await tester.tap(find.byKey(const Key('nav.settings')));
    await _frames(tester, 5);
    expect(find.byType(SettingsScreen), findsOneWidget);
    await _tapLogout(tester);

    // Rule (contract ST9-4, AU9-11): confirm -> logout(<stored refresh token>), tokens cleared, SignedOut(loggedOut).
    await tester.tap(find.byKey(const Key('logout.confirm')));
    await _frames(tester, 10);

    verify(() => apis.auth.logout('madeup_refresh_1')).called(1);
    expect(secure.values, isEmpty);
    expect(find.byType(WelcomeScreen), findsOneWidget);
    expect(
      tester.widget<Text>(find.byKey(const Key('welcome.message'))).data,
      'You have logged out.',
    );
  });

  testWidgets('AU9-11: a failing logout request still signs out and clears the '
      'tokens', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    final secure = _storedGuest();
    when(() => apis.auth.me()).thenAnswer((_) async => _guestProfile());
    when(() => apis.auth.logout(any()))
        .thenAnswer((_) async => throw kNetworkError);
    await pumpApp(
      tester,
      apis: apis,
      session: null,
      secure: secure,
      initialLocation: AppRoutes.home,
    );
    await _frames(tester, 5);
    // The session restores through /splash and lands on Home; open Settings.
    await tester.tap(find.byKey(const Key('nav.settings')));
    await _frames(tester, 5);
    await _tapLogout(tester);

    // Rule (contract AU9-11): logout errors are ignored; the phone forgets the tokens.
    await tester.tap(find.byKey(const Key('logout.confirm')));
    await _frames(tester, 10);

    verify(() => apis.auth.logout('madeup_refresh_1')).called(1);
    expect(secure.values, isEmpty);
    expect(find.byType(WelcomeScreen), findsOneWidget);
  });

  testWidgets(
    'AU9-11, AT9-1: a refused refresh while a guest signs out and the '
    'welcome screen says the guest account is lost',
    (tester) async {
      setPhoneSize(tester);
      final apis = TestApis();
      final secure = _storedGuest();
      when(() => apis.auth.me()).thenAnswer((_) async => _guestProfile());
      await pumpApp(
        tester,
        apis: apis,
        session: null,
        secure: secure,
        initialLocation: AppRoutes.home,
      );
      await _frames(tester, 5);
      await tester.tap(find.byKey(const Key('nav.settings')));
      await _frames(tester, 5);
      expect(find.byType(SettingsScreen), findsOneWidget);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(SettingsScreen)),
      );

      // Rule (contract AU9-11): refreshRefused while a guest -> SignedOut(guestLost) -> /welcome.
      container.read(authEventsProvider).emit(AuthEvent.refreshRefused);
      await _frames(tester, 10);

      expect(find.byType(WelcomeScreen), findsOneWidget);
      expect(
        tester.widget<Text>(find.byKey(const Key('welcome.message'))).data,
        'Your guest session ended and that guest account cannot be reached '
        'again. Continue as a new guest or sign in.',
      );
      expect(secure.values, isEmpty);
      verifyNever(() => apis.auth.logout(any()));
    },
  );

  testWidgets(
    'T9A-15 ST9-1, ST9-4: registered: Signed in as <e-mail>, the name '
    'pre-filled, and the plain Log out? dialog',
    (tester) async {
      final apis = TestApis();
      // Rule (contract ST9-1): a registered user -> 'Signed in as {email}'.
      await _pumpSettings(
        tester,
        apis,
        session: SignedIn(isGuest: false, user: _registeredProfile()),
      );

      expect(
        tester.widget<Text>(find.byKey(const Key('settings.accountKind'))).data,
        'Signed in as made-up-guest2@example.test',
      );
      expect(find.text('Guest account'), findsNothing);
      expect(find.byKey(const Key('settings.upgrade')), findsNothing);
      expect(find.text(_guestLimits), findsNothing);
      expect(
        tester
            .widget<TextField>(find.byKey(const Key('settings.displayName')))
            .controller!
            .text,
        'Made Up',
      );

      // Rule (contract ST9-4): registered -> AppTexts.logoutTitle, logoutBody, logoutConfirm.
      await _tapLogout(tester);

      expect(_inDialog(find.text('Log out?')), findsOneWidget);
      expect(
        _inDialog(
          find.text('You can sign in again with your e-mail and password.'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('logout.confirm')),
          matching: find.text('Log out'),
        ),
        findsOneWidget,
      );
      expect(find.text('Log out of the guest account?'), findsNothing);
      await tester.tap(find.byKey(const Key('logout.cancel')));
      await _frames(tester, 5);
      verifyNever(() => apis.auth.logout(any()));
    },
  );

  testWidgets('ST9-1: registered with no profile shows Signed in', (
    tester,
  ) async {
    final apis = TestApis();
    // Rule (contract ST9-1): 'Signed in' when user or email is null.
    await _pumpSettings(tester, apis, session: const SignedIn(isGuest: false));
    expect(
      tester.widget<Text>(find.byKey(const Key('settings.accountKind'))).data,
      'Signed in',
    );
  });

  testWidgets('T9A-16 ST9-3: EMPTY health shows Server mode: test and the '
      'server origin', (tester) async {
    final apis = TestApis();
    // Rule (contract ST9-3): demoMode false -> 'Server mode: {app_env}'.
    await _pumpSettings(tester, apis);
    await _scrollTo(tester, find.byKey(const Key('settings.serverMode')));

    expect(_serverModeText(tester), 'Server mode: test');
    expect(
      tester.widget<Text>(find.byKey(const Key('settings.server'))).data,
      'Server: http://10.0.2.2:8011',
    );
    expect(find.byKey(const Key('settings.serverRetry')), findsNothing);
  });

  testWidgets('T9A-16 ST9-3: SYNTHETIC health shows the demonstration mode', (
    tester,
  ) async {
    final apis = TestApis();
    when(() => apis.health.health()).thenAnswer(
      (_) async => HealthInfo.fromJson(sampleBody('SYNTHETIC_DEMO__health')),
    );
    // Rule (contract ST9-3): demoMode true -> 'Server mode: demonstration (synthetic data)'.
    await _pumpSettings(tester, apis);
    await _scrollTo(tester, find.byKey(const Key('settings.serverMode')));

    expect(
      _serverModeText(tester),
      'Server mode: demonstration (synthetic data)',
    );
  });

  testWidgets('T9A-16 ST9-3, I9-3: a health error shows Server not reachable. '
      'and Check again asks again', (tester) async {
    final apis = TestApis();
    var calls = 0;
    when(() => apis.health.health()).thenAnswer((_) async {
      calls++;
      if (calls == 1) {
        throw kNetworkError;
      }
      return HealthInfo.fromJson(sampleBody('EMPTY_TEST_DB__health'));
    });
    // Rule (contract ST9-3): error -> 'Server not reachable.' (key settings.serverMode).
    await _pumpSettings(tester, apis);
    await _scrollTo(tester, find.byKey(const Key('settings.serverMode')));

    expect(_serverModeText(tester), 'Server not reachable.');
    expect(find.text(_networkText), findsNothing);

    // Rule (contract I9-3): settings.serverRetry 'Check again' -> ref.invalidate(healthProvider).
    expect(
      find.descendant(
        of: find.byKey(const Key('settings.serverRetry')),
        matching: find.text('Check again'),
      ),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const Key('settings.serverRetry')));
    await _frames(tester, 3);

    verify(() => apis.health.health()).called(2);
    expect(_serverModeText(tester), 'Server mode: test');
  });

  testWidgets('ST9-3: while health is loading no server-mode line shows', (
    tester,
  ) async {
    final apis = TestApis();
    final pending = Completer<HealthInfo>();
    when(() => apis.health.health()).thenAnswer((_) => pending.future);
    // Rule (contract ST9-3): loading -> nothing.
    await _pumpSettings(tester, apis);
    await _scrollTo(tester, find.byKey(const Key('settings.server')));
    expect(find.byKey(const Key('settings.serverMode')), findsNothing);
  });

  testWidgets('ST9-3: the three list tiles open their routes', (tester) async {
    final apis = TestApis();
    await _pumpSettings(tester, apis);
    await _scrollTo(tester, find.byKey(const Key('settings.about')));
    expect(
      find.descendant(
        of: find.byKey(const Key('settings.preferences')),
        matching: find.text('Travel preferences'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('settings.alerts')),
        matching: find.text('Alerts'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('settings.about')),
        matching: find.text('About and data sources'),
      ),
      findsOneWidget,
    );

    // Rule (contract ST9-3): settings.alerts -> push(settingsAlerts).
    await tester.tap(find.byKey(const Key('settings.alerts')));
    await _frames(tester, 5);
    expect(find.text('route: /settings/alerts'), findsOneWidget);
  });

  testWidgets('T10R-10 RP10-1: Report a waiting time stands between Alerts '
      'and About, and opens /settings/report', (tester) async {
    final apis = TestApis();
    await _pumpSettings(tester, apis);
    await _scrollTo(tester, find.byKey(const Key('settings.about')));

    // Rule (contract RP10-1): one row, between Alerts and About.
    final report = find.byKey(const Key('settings.report'));
    final tile = tester.widget<ListTile>(report);
    expect((tile.title! as Text).data, 'Report a waiting time');
    expect((tile.leading! as Icon).icon, Icons.timer_outlined);
    expect((tile.trailing! as Icon).icon, Icons.chevron_right);
    final alertsY = tester
        .getTopLeft(find.byKey(const Key('settings.alerts')))
        .dy;
    final reportY = tester.getTopLeft(report).dy;
    final aboutY = tester
        .getTopLeft(find.byKey(const Key('settings.about')))
        .dy;
    expect(reportY, greaterThan(alertsY));
    expect(aboutY, greaterThan(reportY));
    // The report row follows Alerts directly. The UI simplification (2.5)
    // places one new row, Advanced analytics, after the report row.
    final tiles = tester
        .widgetList<ListTile>(find.byType(ListTile))
        .map((t) => (t.key! as ValueKey<String>).value)
        .toList();
    expect(tiles.sublist(tiles.indexOf('settings.alerts')), [
      'settings.alerts',
      'settings.report',
      'settings.advancedAnalytics',
      'settings.about',
    ]);

    // Rule (contract RP10-1): settings.report -> push(settingsReport).
    await tester.tap(report);
    await _frames(tester, 5);
    expect(find.text('route: /settings/report'), findsOneWidget);
  });

  testWidgets('FA-13 Profile: the tile Advanced analytics stands after the '
      'report row and opens /settings/advanced-analytics', (tester) async {
    final apis = TestApis();
    await _pumpSettings(tester, apis);
    await _scrollTo(tester, find.byKey(const Key('settings.about')));

    // Rule (UI simplification 2.5): title, subtitle, place.
    final advanced = find.byKey(const Key('settings.advancedAnalytics'));
    final tile = tester.widget<ListTile>(advanced);
    expect((tile.title! as Text).data, 'Advanced analytics');
    expect(
      (tile.subtitle! as Text).data,
      'Detailed camera statistics, including the congestion score',
    );
    expect((tile.trailing! as Icon).icon, Icons.chevron_right);
    expect(
      tester.getTopLeft(advanced).dy,
      greaterThan(
        tester.getTopLeft(find.byKey(const Key('settings.report'))).dy,
      ),
    );
    // The other blocks of the screen are still there (nothing moved).
    for (final key in const [
      'settings.displayName',
      'settings.saveName',
      'settings.preferences',
      'settings.alerts',
      'settings.report',
      'settings.about',
      'settings.server',
      'settings.theme',
      'settings.logout',
    ]) {
      expect(
        find.byKey(Key(key), skipOffstage: false),
        findsOneWidget,
        reason: key,
      );
    }

    await tester.tap(advanced);
    await _frames(tester, 5);
    expect(find.text('route: /settings/advanced-analytics'), findsOneWidget);
  });

  testWidgets('FA-13 Profile in the app: the tile opens the old analytics '
      'screen with the title Advanced analytics, a back arrow and the header '
      'actions', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    await pumpApp(tester, apis: apis, initialLocation: AppRoutes.settings);
    await _frames(tester, 3);
    expect(find.byType(SettingsScreen), findsOneWidget);
    await _scrollTo(tester, find.byKey(const Key('settings.about')));
    await tester.tap(find.byKey(const Key('settings.advancedAnalytics')));
    await _frames(tester, 5);

    // Rule (UI simplification 2.5): the existing AnalyticsScreen, new title.
    expect(find.byType(AnalyticsScreen), findsOneWidget);
    final bar = find.ancestor(
      of: find.text('Advanced analytics'),
      matching: find.byType(AppBar),
    );
    expect(bar, findsOneWidget);
    expect(
      find.descendant(of: bar, matching: find.byType(BackButton)),
      findsOneWidget,
    );
    // A child page of a tab keeps the bell and the avatar (5.5).
    expect(
      find.descendant(of: bar, matching: find.byKey(const Key('nav.alerts'))),
      findsOneWidget,
    );
    expect(
      find.descendant(of: bar, matching: find.byKey(const Key('nav.settings'))),
      findsOneWidget,
    );
    // The Profile tab is the selected tab.
    expect(
      tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex,
      3,
    );

    // Back returns to Profile.
    await tester.pageBack();
    await _frames(tester, 5);
    expect(find.byType(AnalyticsScreen), findsNothing);
    expect(find.byType(SettingsScreen), findsOneWidget);
  });

  testWidgets('ST9-3: Travel preferences opens /settings/preferences', (
    tester,
  ) async {
    final apis = TestApis();
    await _pumpSettings(tester, apis);
    await _scrollTo(tester, find.byKey(const Key('settings.preferences')));
    // Rule (contract ST9-3): settings.preferences -> push(settingsPreferences).
    await tester.tap(find.byKey(const Key('settings.preferences')));
    await _frames(tester, 5);
    expect(find.text('route: /settings/preferences'), findsOneWidget);
  });

  testWidgets('ST9-3: About and data sources opens /settings/about', (
    tester,
  ) async {
    final apis = TestApis();
    await _pumpSettings(tester, apis);
    await _scrollTo(tester, find.byKey(const Key('settings.about')));
    // Rule (contract ST9-3): settings.about -> push(settingsAbout).
    await tester.tap(find.byKey(const Key('settings.about')));
    await _frames(tester, 5);
    expect(find.text('route: /settings/about'), findsOneWidget);
  });

  testWidgets('ST9-2: Save name sends the trimmed name and shows Name saved.', (
    tester,
  ) async {
    final apis = TestApis();
    when(() => apis.users.updateDisplayName(any()))
        .thenAnswer((_) async => _registeredProfile());
    await _pumpSettings(tester, apis);
    await tester.enterText(
      find.byKey(const Key('settings.displayName')),
      '  Madeup Name  ',
    );

    // Rule (contract ST9-2): saveName -> updateDisplayName(<trimmed>).
    await tester.tap(find.byKey(const Key('settings.saveName')));
    await _frames(tester, 3);

    verify(() => apis.users.updateDisplayName('Madeup Name')).called(1);
    expect(find.text('Name saved.'), findsOneWidget);
  });

  testWidgets('ST9-2: an empty name is sent as null', (tester) async {
    final apis = TestApis();
    when(() => apis.users.updateDisplayName(any()))
        .thenAnswer((_) async => _guestProfile());
    await _pumpSettings(tester, apis);
    await tester.enterText(
      find.byKey(const Key('settings.displayName')),
      '   ',
    );
    // Rule (contract ST9-2): <trimmed, null when empty>.
    await tester.tap(find.byKey(const Key('settings.saveName')));
    await _frames(tester, 3);
    verify(() => apis.users.updateDisplayName(null)).called(1);
  });

  testWidgets('ST9-2: a name of 81 characters is refused without a request', (
    tester,
  ) async {
    final apis = TestApis();
    await _pumpSettings(tester, apis);
    await tester.enterText(
      find.byKey(const Key('settings.displayName')),
      'n' * 81,
    );
    // Rule (contract ST9-2): more than 80 characters -> the length text, no request.
    await tester.tap(find.byKey(const Key('settings.saveName')));
    await _frames(tester, 3);
    expect(
      find.text('The name can have at most 80 characters.'),
      findsOneWidget,
    );
    verifyNever(() => apis.users.updateDisplayName(any()));
  });

  testWidgets('ST9-2: a failed name save shows its text under '
      'settings.nameError', (tester) async {
    final apis = TestApis();
    when(() => apis.users.updateDisplayName(any()))
        .thenAnswer((_) async => throw kNetworkError);
    await _pumpSettings(tester, apis);
    await tester.enterText(
      find.byKey(const Key('settings.displayName')),
      'Madeup Name',
    );
    // Rule (contract ST9-2): error -> Text(error.userMessage) key settings.nameError.
    await tester.tap(find.byKey(const Key('settings.saveName')));
    await _frames(tester, 3);
    expect(
      tester.widget<Text>(find.byKey(const Key('settings.nameError'))).data,
      _networkText,
    );
    expect(find.text('Name saved.'), findsNothing);
  });
  group('ST9-2a the profile after an offline start (review fix9)', () {
    testWidgets('with the profile unknown, Save name on an untouched field '
        'sends nothing (it would clear the name on the server)', (
      tester,
    ) async {
      final apis = TestApis();
      // The session starts offline: SignedIn with no profile; /auth/me
      // stays pending.
      await _pumpSettings(tester, apis);
      await tester.tap(find.byKey(const Key('settings.saveName')));
      await _frames(tester, 3);

      verifyNever(() => apis.users.updateDisplayName(any()));
      expect(
        find.text(
          'Your profile has not loaded yet, so there is no name to save.',
        ),
        findsOneWidget,
      );
    });

    testWidgets('Settings reads the profile again and fills the name field', (
      tester,
    ) async {
      final apis = TestApis();
      final profile = UserProfile.fromJson(
        editedSample(
          'EMPTY_TEST_DB__auth_me_after_register',
          (b) => b['display_name'] = 'Madeup Name',
        ),
      );
      when(() => apis.auth.me()).thenAnswer((_) async => profile);
      await _pumpSettings(
        tester,
        apis,
        session: const SignedIn(isGuest: false),
      );
      await _frames(tester, 3);

      verify(() => apis.auth.me()).called(1);
      expect(
        tester
            .widget<TextField>(find.byKey(const Key('settings.displayName')))
            .controller!
            .text,
        'Madeup Name',
      );
    });
  });
}
