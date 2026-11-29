// Account tests: create an account (contract 6.3, AT9-5, AT9-6, AU9-11,
// I9-1; T9A-06, T9A-07, T9A-08, T9A-23). Every e-mail, password and token
// is MADE-UP.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/features/authentication/register_screen.dart';
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/onboarding/onboarding_screen.dart';
import 'package:causeway_traffic/features/settings/settings_screen.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _madeUpEmail = 'madeup_p9@example.com';
const String _madeUpPassword = 'madeup-Pass-9137';

Future<void> _frames(WidgetTester tester, [int count = 10]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

TokenPair _madeUpTokens(int n) => TokenPair.fromJson(
  editedSample('EMPTY_TEST_DB__auth_register_upgrade_guest', (body) {
    body['access_token'] = 'madeup_access_$n';
    body['refresh_token'] = 'madeup_refresh_$n';
  }),
);

UserProfile _registeredProfile() =>
    UserProfile.fromJson(sampleBody('EMPTY_TEST_DB__auth_me_after_register'));

void _stubRegister(TestApis apis, Future<TokenPair> Function() answer) {
  when(
    () => apis.auth.register(
      email: any(named: 'email'),
      password: any(named: 'password'),
      displayName: any(named: 'displayName'),
    ),
  ).thenAnswer((_) => answer());
}

void _verifyNoRegister(TestApis apis) {
  verifyNever(
    () => apis.auth.register(
      email: any(named: 'email'),
      password: any(named: 'password'),
      displayName: any(named: 'displayName'),
    ),
  );
}

Future<void> _pumpRegister(
  WidgetTester tester,
  TestApis apis, {
  SessionState session = const SignedOut(),
}) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: const RegisterScreen(),
    location: AppRoutes.register,
    apis: apis,
    session: session,
  );
  await _frames(tester, 3);
}

Future<void> _type(
  WidgetTester tester, {
  String email = _madeUpEmail,
  String password = _madeUpPassword,
  String? name,
}) async {
  await tester.enterText(find.byKey(const Key('register.email')), email);
  await tester.enterText(find.byKey(const Key('register.password')), password);
  if (name != null) {
    await tester.enterText(find.byKey(const Key('register.displayName')), name);
  }
}

Future<void> _submit(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('register.submit')));
  await _frames(tester, 3);
}

TextField _field(WidgetTester tester, String key) =>
    tester.widget<TextField>(find.byKey(Key(key)));

Finder _appBarText(String text) =>
    find.descendant(of: find.byType(AppBar), matching: find.text(text));

void main() {
  setUpAll(registerFallbacks);

  testWidgets('AT9-5: signed out: title Create account, the three labelled '
      'fields, obscured password, back to /welcome', (tester) async {
    final apis = TestApis();
    // Rule (contract AT9-5): the register screen layout for a new account.
    await _pumpRegister(tester, apis);

    expect(_appBarText('Create account'), findsOneWidget);
    expect(
      find.text(
        'Your preferences, alert settings and stored plans stay with the '
        'new account.',
      ),
      findsNothing,
    );
    expect(_field(tester, 'register.email').decoration!.labelText, 'E-mail');
    expect(
      _field(tester, 'register.password').decoration!.labelText,
      'Password (8 to 128 characters)',
    );
    expect(_field(tester, 'register.password').obscureText, isTrue);
    expect(
      _field(tester, 'register.displayName').decoration!.labelText,
      'Name to show (optional)',
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('register.submit')),
        matching: find.text('Create account'),
      ),
      findsOneWidget,
    );

    await tester.tap(find.byType(BackButton));
    await _frames(tester, 5);
    expect(find.text('route: /welcome'), findsOneWidget);
  });

  testWidgets('T9A-08 AT9-5: as a guest the title is the keep-your-data title, '
      'the keep text shows and back goes to /settings', (tester) async {
    final apis = TestApis();
    // Rule (contract AT9-5): a guest sees the upgrade title and text.
    await _pumpRegister(tester, apis, session: const SignedIn(isGuest: true));

    expect(
      _appBarText('Keep your guest data: create an account'),
      findsOneWidget,
    );
    expect(_appBarText('Create account'), findsNothing);
    expect(
      find.text(
        'Your preferences, alert settings and stored plans stay with the '
        'new account.',
      ),
      findsOneWidget,
    );

    await tester.tap(find.byType(BackButton));
    await _frames(tester, 5);
    expect(find.text('route: /settings'), findsOneWidget);
  });

  testWidgets('T9A-06 AT9-6: password "short" shows the length text and calls '
      'nothing', (tester) async {
    final apis = TestApis();
    await _pumpRegister(tester, apis);
    await _type(tester, password: 'short');

    // Rule (contract AT9-6): password length 8 to 128, checked before any request.
    await _submit(tester);

    expect(
      find.text('The password needs 8 to 128 characters.'),
      findsOneWidget,
    );
    expect(find.text('Enter a valid e-mail address.'), findsNothing);
    _verifyNoRegister(apis);
  });

  testWidgets('T9A-06 AT9-6: e-mail "madeup" shows the e-mail text and calls '
      'nothing', (tester) async {
    final apis = TestApis();
    await _pumpRegister(tester, apis);
    await _type(tester, email: 'madeup');

    // Rule (contract AT9-6): the trimmed e-mail must match ^[^@\s]+@[^@\s]+\.[^@\s]+$.
    await _submit(tester);

    expect(find.text('Enter a valid e-mail address.'), findsOneWidget);
    expect(find.text('The password needs 8 to 128 characters.'), findsNothing);
    _verifyNoRegister(apis);
  });

  testWidgets('AT9-6: other refused inputs (MADE-UP): no dot after @, a '
      'space inside, 7 and 129 characters, a name of 81 characters', (
    tester,
  ) async {
    final apis = TestApis();
    await _pumpRegister(tester, apis);

    // Rule (contract AT9-6): every invalid value is refused before a request.
    await _type(tester, email: 'madeup@example', password: 'a' * 7);
    await _submit(tester);
    expect(find.text('Enter a valid e-mail address.'), findsOneWidget);
    expect(
      find.text('The password needs 8 to 128 characters.'),
      findsOneWidget,
    );

    await _type(tester, email: 'made up@example.com', password: 'a' * 129);
    await _submit(tester);
    expect(find.text('Enter a valid e-mail address.'), findsOneWidget);
    expect(
      find.text('The password needs 8 to 128 characters.'),
      findsOneWidget,
    );

    await _type(tester, name: 'n' * 81);
    await _submit(tester);
    expect(find.text('Enter a valid e-mail address.'), findsNothing);
    expect(find.text('The password needs 8 to 128 characters.'), findsNothing);
    expect(
      find.text('The name can have at most 80 characters.'),
      findsOneWidget,
    );

    _verifyNoRegister(apis);
  });

  testWidgets('AT9-6: limits accepted: 8 and 128 characters, a name of 80 '
      'characters plus spaces; the request carries trimmed values', (
    tester,
  ) async {
    final apis = TestApis();
    _stubRegister(
      apis,
      () async => throw const AppError(
        kind: AppErrorKind.api,
        code: 'email_already_registered',
        statusCode: 409,
      ),
    );
    await _pumpRegister(tester, apis);
    final name80 = 'n' * 80;

    // Rule (contract AT9-6, AU9-11): valid -> register(email.trim(), password as typed, name trimmed).
    await _type(
      tester,
      email: '  $_madeUpEmail ',
      password: 'p' * 8,
      name: '  $name80  ',
    );
    await _submit(tester);
    verify(
      () => apis.auth.register(
        email: _madeUpEmail,
        password: 'p' * 8,
        displayName: name80,
      ),
    ).called(1);

    await _type(tester, password: 'q' * 128, name: '   ');
    await _submit(tester);
    // An empty name is sent as null.
    verify(
      () => apis.auth.register(
        email: _madeUpEmail,
        password: 'q' * 128,
        displayName: null,
      ),
    ).called(1);
  });

  testWidgets('T9A-07 AT9-6: email_already_registered shows its text under '
      'register.error and keeps the typed values', (tester) async {
    final apis = TestApis();
    _stubRegister(
      apis,
      () async => throw const AppError(
        kind: AppErrorKind.api,
        code: 'email_already_registered',
        statusCode: 409,
        message: 'MADEUP backend message',
      ),
    );
    await _pumpRegister(tester, apis);
    await _type(tester);

    // Rule (contract AT9-6, AE9-3): 409 -> 'This e-mail address is already registered.'
    await _submit(tester);

    expect(
      tester.widget<Text>(find.byKey(const Key('register.error'))).data,
      'This e-mail address is already registered.',
    );
    expect(find.text('MADEUP backend message'), findsNothing);
    expect(
      _field(tester, 'register.password').controller!.text,
      _madeUpPassword,
    );
    expect(find.byKey(const Key('register.progress')), findsNothing);
  });

  testWidgets('AT9-6: a 422 validation_error shows the first detail', (
    tester,
  ) async {
    final apis = TestApis();
    // The saved 422 answer of a too short password, replayed as an AppError.
    final body = sampleBody('EMPTY_TEST_DB__err_register_short_password_422');
    final error = body['error'] as Map<String, dynamic>;
    final details = (error['details'] as List<dynamic>)
        .map((d) => ErrorDetail.fromJson(d as Map<String, dynamic>))
        .toList();
    _stubRegister(
      apis,
      () async => throw AppError(
        kind: AppErrorKind.api,
        code: error['code'] as String,
        statusCode: 422,
        details: details,
      ),
    );
    await _pumpRegister(tester, apis);
    await _type(tester);

    // Rule (contract AT9-6, AE9-3): validation_error -> 'Some values are not valid: {msg}'.
    await _submit(tester);

    expect(
      tester.widget<Text>(find.byKey(const Key('register.error'))).data,
      'Some values are not valid: String should have at least 8 characters',
    );
  });

  testWidgets('T9A-23 AT9-6: while register is pending register.progress shows '
      'and register.submit is disabled', (tester) async {
    final apis = TestApis();
    final pending = Completer<TokenPair>();
    _stubRegister(apis, () => pending.future);
    await _pumpRegister(tester, apis);
    await _type(tester);
    expect(find.byKey(const Key('register.progress')), findsNothing);

    // Rule (contract AT9-6): progress key register.progress while the request runs.
    await tester.tap(find.byKey(const Key('register.submit')));
    await tester.pump();

    expect(find.byKey(const Key('register.progress')), findsOneWidget);
    expect(
      tester
          .widget<FilledButton>(find.byKey(const Key('register.submit')))
          .onPressed,
      isNull,
    );
    verify(
      () => apis.auth.register(
        email: _madeUpEmail,
        password: _madeUpPassword,
        displayName: null,
      ),
    ).called(1);

    pending.completeError(kNetworkError);
    await _frames(tester, 3);
    expect(find.byKey(const Key('register.progress')), findsNothing);
    expect(
      tester.widget<Text>(find.byKey(const Key('register.error'))).data,
      'Cannot reach the server. Check the connection and that the server is '
      'running.',
    );
  });

  testWidgets('AT9-6, I9-1: a guest who creates an account from Settings goes '
      'on to Home with the same data (no onboarding)', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    final secure = MemorySecureStore();
    _stubRegister(apis, () async => _madeUpTokens(2));
    when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
    await pumpApp(
      tester,
      apis: apis,
      secure: secure,
      initialLocation: AppRoutes.settings,
    );
    await _frames(tester, 5);
    expect(find.byType(SettingsScreen), findsOneWidget);
    await tester.tap(find.byKey(const Key('settings.upgrade')));
    await _frames(tester, 5);
    expect(find.byType(RegisterScreen), findsOneWidget);
    await _type(tester);

    // Rule (contract AT9-6, I9-1): success -> go(home); the redirect keeps a former guest on Home.
    await tester.tap(find.byKey(const Key('register.submit')));
    await _frames(tester, 10);

    expect(find.byType(HomeScreen), findsOneWidget);
    expect(find.byType(RegisterScreen), findsNothing);
    expect(find.byType(OnboardingScreen), findsNothing);
    final container = ProviderScope.containerOf(
      tester.element(find.byType(HomeScreen)),
    );
    final session = container.read(sessionProvider);
    expect(session, isA<SignedIn>());
    session as SignedIn;
    expect(session.isGuest, isFalse);
    expect(session.needsOnboarding, isFalse);
    expect(secure.values['auth.account_kind'], 'registered');
    expect(secure.values['auth.refresh_token'], 'madeup_refresh_2');
  });

  testWidgets('AT9-6: a new account (not a guest before) goes to onboarding', (
    tester,
  ) async {
    setPhoneSize(tester);
    final apis = TestApis();
    _stubRegister(apis, () async => _madeUpTokens(1));
    when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
    await pumpApp(
      tester,
      apis: apis,
      session: const SignedOut(),
      initialLocation: AppRoutes.register,
    );
    await _frames(tester, 5);
    expect(find.byType(RegisterScreen), findsOneWidget);
    await _type(tester);

    // Rule (contract AT9-6, AU9-11): needsOnboarding = !wasGuest -> the redirect opens /onboarding.
    await tester.tap(find.byKey(const Key('register.submit')));
    await _frames(tester, 10);

    expect(find.byType(OnboardingScreen), findsOneWidget);
    expect(find.text('A few questions'), findsOneWidget);
  });
}
