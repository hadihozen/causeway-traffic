// Account tests: the welcome screen and the guest start (contract 6.1,
// AT9-1, AT9-2, T9A-01 to T9A-03). Every token and e-mail here is MADE-UP.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/features/authentication/welcome_screen.dart';
import 'package:causeway_traffic/features/onboarding/onboarding_screen.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _description =
    'Congestion estimates for the Woodlands and Tuas crossings between '
    'Singapore and Johor.';
const String _guestLimits =
    'A guest account lives only on this phone. It is lost for good if you log '
    "out, clear the app's data, uninstall the app or do not open the app for "
    '60 days. Create an account to keep it.';
const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';

/// Pumps short frames without waiting for every animation to end (a
/// progress indicator never ends, TST9-8).
Future<void> _frames(WidgetTester tester, [int count = 10]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

/// MADE-UP token answer (TST9-6: distinct made-up values).
TokenPair _madeUpTokens(int n) => TokenPair.fromJson(
  editedSample('EMPTY_TEST_DB__auth_guest', (body) {
    body['access_token'] = 'madeup_access_$n';
    body['refresh_token'] = 'madeup_refresh_$n';
  }),
);

FilledButton _filled(WidgetTester tester, String key) =>
    tester.widget<FilledButton>(find.byKey(Key(key)));

OutlinedButton _outlined(WidgetTester tester, String key) =>
    tester.widget<OutlinedButton>(find.byKey(Key(key)));

Future<void> _pumpWelcome(
  WidgetTester tester,
  TestApis apis,
  SessionState session,
) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: const WelcomeScreen(),
    location: AppRoutes.welcome,
    apis: apis,
    session: session,
  );
  await _frames(tester, 3);
}

void main() {
  setUpAll(registerFallbacks);

  testWidgets('T9A-01 AT9-1: title, description, three buttons in order and '
      'the guest limits text', (tester) async {
    final apis = TestApis();
    // Rule (contract AT9-1): the welcome screen shows its texts and buttons in order.
    await _pumpWelcome(tester, apis, const SignedOut());

    expect(find.text('Causeway Traffic'), findsOneWidget);
    expect(find.text(_description), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('welcome.guest')),
        matching: find.text('Continue as guest'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('welcome.login')),
        matching: find.text('Sign in'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('welcome.register')),
        matching: find.text('Create account'),
      ),
      findsOneWidget,
    );
    expect(find.text(_guestLimits), findsOneWidget);
    // SignOutReason.none shows no sign-out message.
    expect(find.byKey(const Key('welcome.message')), findsNothing);

    final order = [
      find.text('Causeway Traffic'),
      find.text(_description),
      find.byKey(const Key('welcome.guest')),
      find.byKey(const Key('welcome.login')),
      find.byKey(const Key('welcome.register')),
      find.text(_guestLimits),
    ].map((f) => tester.getTopLeft(f).dy).toList();
    for (var i = 1; i < order.length; i++) {
      expect(order[i], greaterThan(order[i - 1]), reason: 'item $i order');
    }
    // A guest is never created automatically (C9-7).
    verifyNever(() => apis.auth.createGuest());
  });

  testWidgets(
    'T9A-01 AT9-1: SignedOut(guestLost) shows the guest-lost message',
    (tester) async {
      final apis = TestApis();
      // Rule (contract AT9-1): guestLost -> AppTexts.guestLostMessage under welcome.message.
      await _pumpWelcome(
        tester,
        apis,
        const SignedOut(SignOutReason.guestLost),
      );

      expect(
        tester.widget<Text>(find.byKey(const Key('welcome.message'))).data,
        'Your guest session ended and that guest account cannot be reached '
        'again. Continue as a new guest or sign in.',
      );
      final messageY = tester.getTopLeft(
        find.byKey(const Key('welcome.message')),
      );
      final guestY = tester.getTopLeft(find.byKey(const Key('welcome.guest')));
      expect(messageY.dy, lessThan(guestY.dy));
    },
  );

  testWidgets(
    'AT9-1: SignedOut(sessionEnded) shows the session-ended message',
    (tester) async {
      final apis = TestApis();
      // Rule (contract AT9-1): sessionEnded -> AppTexts.sessionEndedMessage.
      await _pumpWelcome(
        tester,
        apis,
        const SignedOut(SignOutReason.sessionEnded),
      );
      expect(
        tester.widget<Text>(find.byKey(const Key('welcome.message'))).data,
        'Your session has ended. Please sign in again.',
      );
    },
  );

  testWidgets('AT9-1: SignedOut(loggedOut) shows the logged-out message', (
    tester,
  ) async {
    final apis = TestApis();
    // Rule (contract AT9-1): loggedOut -> AppTexts.loggedOutMessage.
    await _pumpWelcome(tester, apis, const SignedOut(SignOutReason.loggedOut));
    expect(
      tester.widget<Text>(find.byKey(const Key('welcome.message'))).data,
      'You have logged out.',
    );
  });

  testWidgets('AT9-1: Sign in opens /login', (tester) async {
    final apis = TestApis();
    await _pumpWelcome(tester, apis, const SignedOut());
    // Rule (contract AT9-1): welcome.login -> context.go(AppRoutes.login).
    await tester.tap(find.byKey(const Key('welcome.login')));
    await _frames(tester, 5);
    expect(find.text('route: /login'), findsOneWidget);
  });

  testWidgets('AT9-1: Create account opens /register', (tester) async {
    final apis = TestApis();
    await _pumpWelcome(tester, apis, const SignedOut());
    // Rule (contract AT9-1): welcome.register -> context.go(AppRoutes.register).
    await tester.tap(find.byKey(const Key('welcome.register')));
    await _frames(tester, 5);
    expect(find.text('route: /register'), findsOneWidget);
  });

  testWidgets('T9A-02 AT9-2: Continue as guest calls createGuest once, stores '
      'a guest token set and the redirect opens onboarding', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    final secure = MemorySecureStore();
    when(() => apis.auth.createGuest())
        .thenAnswer((_) async => _madeUpTokens(1));
    when(() => apis.auth.me()).thenAnswer(
      (_) async => UserProfile.fromJson(sampleBody('EMPTY_TEST_DB__auth_me')),
    );
    await pumpApp(
      tester,
      apis: apis,
      session: null,
      secure: secure,
      initialLocation: AppRoutes.welcome,
    );
    await _frames(tester, 5);
    expect(find.byType(WelcomeScreen), findsOneWidget);
    verifyNever(() => apis.auth.createGuest());

    // Rule (contract AT9-2): the tap starts a guest; the redirect sends a new guest to /onboarding.
    await tester.tap(find.byKey(const Key('welcome.guest')));
    await _frames(tester, 10);

    verify(() => apis.auth.createGuest()).called(1);
    expect(find.byType(OnboardingScreen), findsOneWidget);
    expect(find.byType(WelcomeScreen), findsNothing);
    expect(secure.values['auth.account_kind'], 'guest');
    expect(secure.values['auth.refresh_token'], 'madeup_refresh_1');
    expect(secure.values['auth.access_token'], 'madeup_access_1');
  });

  testWidgets('AT9-2: while startGuest runs the three buttons are disabled and '
      'welcome.progress shows', (tester) async {
    final apis = TestApis();
    final pending = Completer<TokenPair>();
    when(() => apis.auth.createGuest()).thenAnswer((_) => pending.future);
    await _pumpWelcome(tester, apis, const SignedOut());
    expect(find.byKey(const Key('welcome.progress')), findsNothing);

    // Rule (contract AT9-2): buttons disabled and a progress indicator while the request runs.
    await tester.tap(find.byKey(const Key('welcome.guest')));
    await tester.pump();

    expect(find.byKey(const Key('welcome.progress')), findsOneWidget);
    expect(_filled(tester, 'welcome.guest').onPressed, isNull);
    expect(_outlined(tester, 'welcome.login').onPressed, isNull);
    expect(_outlined(tester, 'welcome.register').onPressed, isNull);

    pending.completeError(kNetworkError);
    await _frames(tester, 3);
    expect(find.byKey(const Key('welcome.progress')), findsNothing);
    expect(_filled(tester, 'welcome.guest').onPressed, isNotNull);
  });

  testWidgets('T9A-03 AT9-2: createGuest throwing kNetworkError shows the '
      'network text under welcome.error', (tester) async {
    final apis = TestApis();
    when(() => apis.auth.createGuest())
        .thenAnswer((_) async => throw kNetworkError);
    await _pumpWelcome(tester, apis, const SignedOut());

    // Rule (contract AT9-2): an AppError shows error.userMessage with key welcome.error.
    await tester.tap(find.byKey(const Key('welcome.guest')));
    await _frames(tester, 3);

    expect(
      tester.widget<Text>(find.byKey(const Key('welcome.error'))).data,
      _networkText,
    );
    verify(() => apis.auth.createGuest()).called(1);
    // Still on the welcome screen, the buttons usable again.
    expect(find.byType(WelcomeScreen), findsOneWidget);
    expect(_filled(tester, 'welcome.guest').onPressed, isNotNull);
  });

  testWidgets('AT9-2: a storage failure shows the storage text (AU9-2a)', (
    tester,
  ) async {
    final apis = TestApis();
    when(() => apis.auth.createGuest()).thenAnswer(
      (_) async => throw const AppError(
        kind: AppErrorKind.storage,
        code: 'storage_error',
      ),
    );
    await _pumpWelcome(tester, apis, const SignedOut());
    // Rule (contract AT9-2, AE9-3): the error text is chosen by code.
    await tester.tap(find.byKey(const Key('welcome.guest')));
    await _frames(tester, 3);
    expect(
      tester.widget<Text>(find.byKey(const Key('welcome.error'))).data,
      'The app could not save your sign-in on this phone.',
    );
  });
}
