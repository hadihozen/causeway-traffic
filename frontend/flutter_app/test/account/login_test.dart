// Account tests: sign in (contract 6.2, AT9-3, AT9-4, AU9-12, NV9-4;
// T9A-04, T9A-05, T9A-22). Every e-mail, password and token is MADE-UP.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/features/authentication/login_screen.dart';
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/onboarding/onboarding_screen.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _madeUpEmail = 'madeup_p9@example.com';
const String _madeUpPassword = 'madeup-Pass-9137';

const AppError _invalidCredentials = AppError(
  kind: AppErrorKind.api,
  code: 'invalid_credentials',
  statusCode: 401,
  message: 'The e-mail address or the password is wrong.',
);

Future<void> _frames(WidgetTester tester, [int count = 10]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

TokenPair _madeUpTokens(int n) => TokenPair.fromJson(
  editedSample('EMPTY_TEST_DB__auth_login_ok', (body) {
    body['access_token'] = 'madeup_access_$n';
    body['refresh_token'] = 'madeup_refresh_$n';
  }),
);

UserProfile _registeredProfile() =>
    UserProfile.fromJson(sampleBody('EMPTY_TEST_DB__auth_me_after_register'));

void _stubLogin(TestApis apis, Future<TokenPair> Function() answer) {
  when(
    () => apis.auth.login(
      email: any(named: 'email'),
      password: any(named: 'password'),
    ),
  ).thenAnswer((_) => answer());
}

Future<void> _pumpLogin(
  WidgetTester tester,
  TestApis apis, {
  MemorySecureStore? secure,
  MemoryKeyValueStore? keyValues,
}) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: const LoginScreen(),
    location: AppRoutes.login,
    apis: apis,
    session: const SignedOut(),
    secure: secure,
    keyValues: keyValues,
  );
  await _frames(tester, 3);
}

Future<void> _typeCredentials(WidgetTester tester) async {
  await tester.enterText(find.byKey(const Key('login.email')), _madeUpEmail);
  await tester.enterText(
    find.byKey(const Key('login.password')),
    _madeUpPassword,
  );
}

TextField _field(WidgetTester tester, String key) =>
    tester.widget<TextField>(find.byKey(Key(key)));

void main() {
  setUpAll(registerFallbacks);

  testWidgets('AT9-3: title, labelled fields, obscured password, buttons, no '
      'forgot-password control', (tester) async {
    final apis = TestApis();
    // Rule (contract AT9-3): the sign-in screen layout.
    await _pumpLogin(tester, apis);

    expect(
      find.descendant(of: find.byType(AppBar), matching: find.text('Sign in')),
      findsOneWidget,
    );
    expect(_field(tester, 'login.email').decoration!.labelText, 'E-mail');
    expect(
      _field(tester, 'login.email').keyboardType,
      TextInputType.emailAddress,
    );
    expect(_field(tester, 'login.password').decoration!.labelText, 'Password');
    expect(_field(tester, 'login.password').obscureText, isTrue);
    expect(
      find.descendant(
        of: find.byKey(const Key('login.submit')),
        matching: find.text('Sign in'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('login.toRegister')),
        matching: find.text('Create an account instead'),
      ),
      findsOneWidget,
    );
    // Design R33: no password reset route exists, so no such control.
    expect(
      find.textContaining(RegExp('forgot', caseSensitive: false)),
      findsNothing,
    );
  });

  testWidgets('AT9-3: the back button goes to /welcome', (tester) async {
    final apis = TestApis();
    await _pumpLogin(tester, apis);
    // Rule (contract AT9-3): back button to /welcome.
    await tester.tap(find.byType(BackButton));
    await _frames(tester, 5);
    expect(find.text('route: /welcome'), findsOneWidget);
  });

  testWidgets('AT9-3: Create an account instead goes to /register', (
    tester,
  ) async {
    final apis = TestApis();
    await _pumpLogin(tester, apis);
    // Rule (contract AT9-3): login.toRegister -> context.go(AppRoutes.register).
    await tester.tap(find.byKey(const Key('login.toRegister')));
    await _frames(tester, 5);
    expect(find.text('route: /register'), findsOneWidget);
  });

  testWidgets('T9A-04 AT9-4: an empty submit shows both field errors and calls '
      'nothing', (tester) async {
    final apis = TestApis();
    await _pumpLogin(tester, apis);

    // Rule (contract AT9-4): empty e-mail and password -> errorTexts, no request.
    await tester.tap(find.byKey(const Key('login.submit')));
    await _frames(tester, 2);

    expect(find.text('Enter your e-mail address.'), findsOneWidget);
    expect(find.text('Enter your password.'), findsOneWidget);
    expect(
      _field(tester, 'login.email').decoration!.errorText,
      'Enter your e-mail address.',
    );
    expect(
      _field(tester, 'login.password').decoration!.errorText,
      'Enter your password.',
    );
    verifyNever(
      () => apis.auth.login(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    );
  });

  testWidgets('AT9-4: an e-mail of spaces only counts as empty', (
    tester,
  ) async {
    final apis = TestApis();
    await _pumpLogin(tester, apis);
    await tester.enterText(find.byKey(const Key('login.email')), '   ');
    await tester.enterText(
      find.byKey(const Key('login.password')),
      _madeUpPassword,
    );
    // Rule (contract AT9-4): the TRIMMED e-mail must not be empty.
    await tester.tap(find.byKey(const Key('login.submit')));
    await _frames(tester, 2);
    expect(find.text('Enter your e-mail address.'), findsOneWidget);
    expect(find.text('Enter your password.'), findsNothing);
    verifyNever(
      () => apis.auth.login(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    );
  });

  testWidgets('T9A-05 AT9-4: a valid submit calls login with the typed values, '
      'shows login.progress while pending, then the invalid_credentials text', (
    tester,
  ) async {
    final apis = TestApis();
    final pending = Completer<TokenPair>();
    _stubLogin(apis, () => pending.future);
    await _pumpLogin(tester, apis);
    await _typeCredentials(tester);

    // Rule (contract AT9-4): valid -> sessionProvider.notifier.login(email, password).
    await tester.tap(find.byKey(const Key('login.submit')));
    await tester.pump();

    verify(
      () => apis.auth.login(email: _madeUpEmail, password: _madeUpPassword),
    ).called(1);
    expect(find.byKey(const Key('login.progress')), findsOneWidget);
    expect(
      tester
          .widget<FilledButton>(find.byKey(const Key('login.submit')))
          .onPressed,
      isNull,
    );

    pending.completeError(_invalidCredentials);
    await _frames(tester, 3);

    expect(find.byKey(const Key('login.progress')), findsNothing);
    expect(
      tester.widget<Text>(find.byKey(const Key('login.error'))).data,
      'The e-mail or password is not correct.',
    );
    // AE9-5: the backend message is never shown.
    expect(
      find.text('The e-mail address or the password is wrong.'),
      findsNothing,
    );
  });

  testWidgets('AT9-4: the e-mail is sent trimmed (AU9-11 login)', (
    tester,
  ) async {
    final apis = TestApis();
    _stubLogin(apis, () async => throw _invalidCredentials);
    await _pumpLogin(tester, apis);
    await tester.enterText(
      find.byKey(const Key('login.email')),
      '  $_madeUpEmail  ',
    );
    await tester.enterText(
      find.byKey(const Key('login.password')),
      ' $_madeUpPassword ',
    );
    // Rule (contract AU9-11): login(email: email.trim(), password: password as typed).
    await tester.tap(find.byKey(const Key('login.submit')));
    await _frames(tester, 3);
    verify(
      () =>
          apis.auth.login(email: _madeUpEmail, password: ' $_madeUpPassword '),
    ).called(1);
  });

  testWidgets('T9A-22 AU9-12: after a successful sign-in no stored value holds '
      'the password; the made-up tokens are in the secure store only', (
    tester,
  ) async {
    final apis = TestApis();
    final secure = MemorySecureStore();
    final keyValues = MemoryKeyValueStore();
    _stubLogin(apis, () async => _madeUpTokens(1));
    when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
    await _pumpLogin(tester, apis, secure: secure, keyValues: keyValues);
    await _typeCredentials(tester);

    // Rule (contract AU9-12): the password is never stored anywhere.
    await tester.tap(find.byKey(const Key('login.submit')));
    await _frames(tester, 5);

    // The login really ran and saved the tokens.
    expect(secure.values['auth.refresh_token'], 'madeup_refresh_1');
    expect(secure.values['auth.access_token'], 'madeup_access_1');
    expect(secure.values['auth.account_kind'], 'registered');
    for (final value in [...secure.values.values, ...keyValues.values.values]) {
      expect(value.contains(_madeUpPassword), isFalse);
    }
    // AU9-1: no token in the key-value store (shared_preferences).
    for (final value in keyValues.values.values) {
      expect(value.contains('madeup_access_1'), isFalse);
      expect(value.contains('madeup_refresh_1'), isFalse);
    }
  });

  testWidgets('T9A-22 AU9-12: after invalid_credentials the password field '
      'still holds the typed text', (tester) async {
    final apis = TestApis();
    _stubLogin(apis, () async => throw _invalidCredentials);
    await _pumpLogin(tester, apis);
    await _typeCredentials(tester);

    // Rule (contract AU9-12): after an AppError the password field keeps its text.
    await tester.tap(find.byKey(const Key('login.submit')));
    await _frames(tester, 3);

    expect(find.byKey(const Key('login.error')), findsOneWidget);
    expect(_field(tester, 'login.password').controller!.text, _madeUpPassword);
    expect(_field(tester, 'login.email').controller!.text, _madeUpEmail);
  });

  testWidgets('NV9-4: a sign-in whose preferences say onboarding is done is '
      'sent to Home by the redirect', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    _stubLogin(apis, () async => _madeUpTokens(1));
    when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
    when(() => apis.users.getPreferences()).thenAnswer(
      (_) async => Preferences.fromJson(
        editedSample('EMPTY_TEST_DB__users_preferences', (body) {
          body['onboarding_completed'] = true;
        }),
      ),
    );
    await pumpApp(
      tester,
      apis: apis,
      session: null,
      initialLocation: AppRoutes.welcome,
    );
    await _frames(tester, 5);
    await tester.tap(find.byKey(const Key('welcome.login')));
    await _frames(tester, 5);
    expect(find.byType(LoginScreen), findsOneWidget);
    await _typeCredentials(tester);

    // Rule (contract NV9-4, AU9-11): SignedIn without needsOnboarding -> /home.
    await tester.tap(find.byKey(const Key('login.submit')));
    await _frames(tester, 10);

    expect(find.byType(HomeScreen), findsOneWidget);
    expect(find.byType(LoginScreen), findsNothing);
  });

  testWidgets('NV9-4: a sign-in whose onboarding is not completed is sent to '
      'onboarding by the redirect', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    _stubLogin(apis, () async => _madeUpTokens(1));
    when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
    // EMPTY default preferences: onboarding_completed false.
    await pumpApp(
      tester,
      apis: apis,
      session: null,
      initialLocation: AppRoutes.welcome,
    );
    await _frames(tester, 5);
    await tester.tap(find.byKey(const Key('welcome.login')));
    await _frames(tester, 5);
    expect(find.byType(LoginScreen), findsOneWidget);
    await _typeCredentials(tester);

    // Rule (contract NV9-4, AU9-11): needsOnboarding = !onboardingCompleted -> /onboarding.
    await tester.tap(find.byKey(const Key('login.submit')));
    await _frames(tester, 10);

    expect(find.byType(OnboardingScreen), findsOneWidget);
    expect(find.text('A few questions'), findsOneWidget);
  });
}
