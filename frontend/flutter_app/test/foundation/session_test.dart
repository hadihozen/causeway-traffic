// The real SessionController with mocked AuthApi / UsersApi and an
// in-memory secure store (contract AU9-10, AU9-11; tests T9F-45 to T9F-51).
// Tokens, e-mails and passwords are MADE-UP (TST9-6).

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

TokenPair _pair(int n) => TokenPair.fromJson(
  editedSample('EMPTY_TEST_DB__auth_login_ok', (b) {
    b['access_token'] = 'madeup_access_$n';
    b['refresh_token'] = 'madeup_refresh_$n';
  }),
);

UserProfile _guestProfile() =>
    UserProfile.fromJson(sampleBody('EMPTY_TEST_DB__auth_me'));

UserProfile _registeredProfile() =>
    UserProfile.fromJson(sampleBody('EMPTY_TEST_DB__auth_me_after_register'));

Preferences _preferences({required bool onboardingCompleted}) =>
    Preferences.fromJson(
      editedSample('EMPTY_TEST_DB__users_preferences', (b) {
        b['onboarding_completed'] = onboardingCompleted;
      }),
    );

/// Puts MADE-UP tokens into the store as an earlier app run would have.
void _storeTokens(MemorySecureStore secure, {required String kind}) {
  secure.values['auth.access_token'] = 'madeup_access_1';
  secure.values['auth.refresh_token'] = 'madeup_refresh_1';
  secure.values['auth.account_kind'] = kind;
  // AU9-2b: the tokens belong to the test API origin.
  secure.values['auth.api_origin'] = 'http://10.0.2.2:8011';
}

class _Session {
  _Session(this.apis, {MemorySecureStore? secure})
    : secure = secure ?? MemorySecureStore() {
    container = ProviderContainer(
      retry: noAutomaticRetry,
      overrides: mergeOverrides([
        baseOverrides(session: null, secure: this.secure),
        apis.overrides,
        [httpAdapterProvider.overrideWithValue(http)],
      ]),
    );
    addTearDown(container.dispose);
  }

  final TestApis apis;
  final MemorySecureStore secure;
  final FakeHttpAdapter http = FakeHttpAdapter();
  late final ProviderContainer container;

  SessionState get state => container.read(sessionProvider);
  SessionController get controller => container.read(sessionProvider.notifier);

  /// Starts the controller and waits for the scheduled restore (PV9-4).
  Future<SessionState> started() async {
    container.read(sessionProvider);
    for (var i = 0; i < 50 && state is SessionUnknown; i++) {
      await Future<void>.delayed(Duration.zero);
    }
    expect(state, isNot(isA<SessionUnknown>()));
    return state;
  }

  Future<void> emitRefused() async {
    container.read(authEventsProvider).emit(AuthEvent.refreshRefused);
    await Future<void>.delayed(Duration.zero);
    await Future<void>.delayed(Duration.zero);
  }
}

void main() {
  setUpAll(registerFallbacks);

  test('T9F-45 restore with nothing stored ends SignedOut(none)', () async {
    final s = _Session(TestApis());
    // Rule (contract AU9-11): no tokens -> SignedOut, no request.
    final state = await s.started();
    expect(state, isA<SignedOut>());
    expect((state as SignedOut).reason, SignOutReason.none);
    verifyNever(() => s.apis.auth.me());
  });

  group('T9F-46 restore with tokens', () {
    test('me() OK for a guest -> SignedIn(isGuest: true)', () async {
      final apis = TestApis();
      when(() => apis.auth.me()).thenAnswer((_) async => _guestProfile());
      final secure = MemorySecureStore();
      _storeTokens(secure, kind: 'guest');
      final s = _Session(apis, secure: secure);
      // Rule (contract AU9-11): restore checks the tokens with /auth/me.
      final state = await s.started();
      expect(state, isA<SignedIn>());
      state as SignedIn;
      expect(state.isGuest, isTrue);
      expect(state.user!.id, '9b173da8-d2c8-40c8-b801-bafd197cbe0f');
      expect(state.needsOnboarding, isFalse);
    });

    for (final kind in const ['guest', 'registered']) {
      test('me() offline -> SignedIn(user: null), stored kind $kind', () async {
        final apis = TestApis();
        when(() => apis.auth.me()).thenThrow(kNetworkError);
        final secure = MemorySecureStore();
        _storeTokens(secure, kind: kind);
        final s = _Session(apis, secure: secure);
        // Rule (contract AU9-11): an offline start keeps the session.
        final state = await s.started();
        expect(state, isA<SignedIn>());
        state as SignedIn;
        expect(state.user, isNull);
        expect(state.isGuest, kind == 'guest');
        expect(secure.values['auth.refresh_token'], 'madeup_refresh_1');
      });
    }
  });

  test('T9F-47 startGuest stores kind guest and asks onboarding', () async {
    final apis = TestApis();
    when(() => apis.auth.createGuest()).thenAnswer((_) async => _pair(1));
    when(() => apis.auth.me()).thenAnswer((_) async => _guestProfile());
    final s = _Session(apis);
    await s.started();
    // Rule (contract AU9-11, C9-7): a guest only on this call.
    await s.controller.startGuest();
    final state = s.state as SignedIn;
    expect(state.isGuest, isTrue);
    expect(state.needsOnboarding, isTrue);
    expect(state.user, isNotNull);
    expect(s.secure.values, {
      'auth.api_origin': 'http://10.0.2.2:8011',
      'auth.refresh_token': 'madeup_refresh_1',
      'auth.account_kind': 'guest',
      'auth.access_token': 'madeup_access_1',
    });
    verify(() => apis.auth.createGuest()).called(1);
  });

  group('T9F-48 login', () {
    for (final completed in const [false, true]) {
      test('needsOnboarding is ${!completed} when onboarding_completed is '
          '$completed', () async {
        final apis = TestApis();
        when(
          () => apis.auth.login(
            email: any(named: 'email'),
            password: any(named: 'password'),
          ),
        ).thenAnswer((_) async => _pair(1));
        when(() => apis.auth.me())
            .thenAnswer((_) async => _registeredProfile());
        when(
          () => apis.users.getPreferences(),
        ).thenAnswer((_) async => _preferences(onboardingCompleted: completed));
        final s = _Session(apis);
        await s.started();
        // Rule (contract AU9-11): kind registered; the e-mail is trimmed.
        await s.controller.login(
          email: '  madeup_p9@example.com ',
          password: 'madeup_password_1',
        );
        final state = s.state as SignedIn;
        expect(state.isGuest, isFalse);
        expect(state.needsOnboarding, !completed);
        expect(state.user!.email, 'made-up-guest2@example.test');
        expect(s.secure.values['auth.account_kind'], 'registered');
        verify(
          () => apis.auth.login(
            email: 'madeup_p9@example.com',
            password: 'madeup_password_1',
          ),
        ).called(1);
      });
    }

    test('a preferences error counts as onboarding completed', () async {
      final apis = TestApis();
      when(
        () => apis.auth.login(
          email: any(named: 'email'),
          password: any(named: 'password'),
        ),
      ).thenAnswer((_) async => _pair(1));
      when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
      when(() => apis.users.getPreferences()).thenThrow(kNetworkError);
      final s = _Session(apis);
      await s.started();
      // Rule (contract AU9-11): an error -> onboardingCompleted true.
      await s.controller.login(
        email: 'madeup_p9@example.com',
        password: 'madeup_password_1',
      );
      expect((s.state as SignedIn).needsOnboarding, isFalse);
    });
  });

  group('T9F-49 register', () {
    test('while a guest: no onboarding, kind registered', () async {
      final apis = TestApis();
      when(() => apis.auth.createGuest()).thenAnswer((_) async => _pair(1));
      when(() => apis.auth.me()).thenAnswer((_) async => _guestProfile());
      when(
        () => apis.auth.register(
          email: any(named: 'email'),
          password: any(named: 'password'),
          displayName: any(named: 'displayName'),
        ),
      ).thenAnswer((_) async => _pair(2));
      final s = _Session(apis);
      await s.started();
      await s.controller.startGuest();
      when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
      // Rule (contract AU9-11): the guest is upgraded in place.
      await s.controller.register(
        email: 'madeup_p9@example.com',
        password: 'madeup_password_1',
        displayName: '  ',
      );
      final state = s.state as SignedIn;
      expect(state.isGuest, isFalse);
      expect(state.needsOnboarding, isFalse);
      expect(s.secure.values['auth.account_kind'], 'registered');
      expect(s.secure.values['auth.access_token'], 'madeup_access_2');
      verify(
        () => apis.auth.register(
          email: 'madeup_p9@example.com',
          password: 'madeup_password_1',
          displayName: null,
        ),
      ).called(1);
    });

    test('while signed out: a new account needs onboarding', () async {
      final apis = TestApis();
      when(
        () => apis.auth.register(
          email: any(named: 'email'),
          password: any(named: 'password'),
          displayName: any(named: 'displayName'),
        ),
      ).thenAnswer((_) async => _pair(1));
      when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
      final s = _Session(apis);
      await s.started();
      // Rule (contract AU9-11): needsOnboarding = !wasGuest.
      await s.controller.register(
        email: 'madeup_p9@example.com',
        password: 'madeup_password_1',
        displayName: ' Madeup Name ',
      );
      expect((s.state as SignedIn).needsOnboarding, isTrue);
      verify(
        () => apis.auth.register(
          email: 'madeup_p9@example.com',
          password: 'madeup_password_1',
          displayName: 'Madeup Name',
        ),
      ).called(1);
    });
  });

  group('T9F-50 refreshRefused', () {
    test('while a guest -> SignedOut(guestLost), storage empty', () async {
      final apis = TestApis();
      when(() => apis.auth.me()).thenAnswer((_) async => _guestProfile());
      final secure = MemorySecureStore();
      _storeTokens(secure, kind: 'guest');
      final s = _Session(apis, secure: secure);
      await s.started();
      // Rule (contract AU9-11, AU9-13): the guest is told it is lost.
      await s.emitRefused();
      expect((s.state as SignedOut).reason, SignOutReason.guestLost);
      expect(secure.values, isEmpty);
    });

    test('while registered -> SignedOut(sessionEnded)', () async {
      final apis = TestApis();
      when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
      final secure = MemorySecureStore();
      _storeTokens(secure, kind: 'registered');
      final s = _Session(apis, secure: secure);
      await s.started();
      // Rule (contract AU9-11).
      await s.emitRefused();
      expect((s.state as SignedOut).reason, SignOutReason.sessionEnded);
      expect(secure.values, isEmpty);
    });

    test('two events in a row while a guest stay guestLost', () async {
      final apis = TestApis();
      when(() => apis.auth.me()).thenAnswer((_) async => _guestProfile());
      final secure = MemorySecureStore();
      _storeTokens(secure, kind: 'guest');
      final s = _Session(apis, secure: secure);
      await s.started();
      // Rule (contract AU9-11, S7): the second event finds SignedOut and
      // does nothing.
      await s.emitRefused();
      await s.emitRefused();
      expect((s.state as SignedOut).reason, SignOutReason.guestLost);
    });
  });

  group('T9F-51 logout', () {
    test('calls logout with the refresh token and signs out', () async {
      final apis = TestApis();
      when(() => apis.auth.me()).thenAnswer((_) async => _guestProfile());
      when(() => apis.auth.logout(any())).thenAnswer((_) async {});
      final secure = MemorySecureStore();
      _storeTokens(secure, kind: 'guest');
      final s = _Session(apis, secure: secure);
      await s.started();
      // Rule (contract AU9-11): revoke on the server, then clear.
      await s.controller.logout();
      verify(() => apis.auth.logout('madeup_refresh_1')).called(1);
      expect((s.state as SignedOut).reason, SignOutReason.loggedOut);
      expect(secure.values, isEmpty);
    });

    test('clears even when the server call throws', () async {
      final apis = TestApis();
      when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
      when(() => apis.auth.logout(any())).thenThrow(kNetworkError);
      final secure = MemorySecureStore();
      _storeTokens(secure, kind: 'registered');
      final s = _Session(apis, secure: secure);
      await s.started();
      // Rule (contract AU9-11): errors of the logout call are ignored.
      await s.controller.logout();
      expect((s.state as SignedOut).reason, SignOutReason.loggedOut);
      expect(secure.values, isEmpty);
    });

    test('markOnboardingDone clears needsOnboarding', () async {
      final apis = TestApis();
      when(() => apis.auth.createGuest()).thenAnswer((_) async => _pair(1));
      when(
        () => apis.auth.me(),
      ).thenThrow(const AppError(kind: AppErrorKind.timeout, code: 'timeout'));
      final s = _Session(apis);
      await s.started();
      await s.controller.startGuest();
      expect((s.state as SignedIn).needsOnboarding, isTrue);
      expect((s.state as SignedIn).user, isNull);
      // Rule (contract AU9-11): the same state without onboarding.
      s.controller.markOnboardingDone();
      expect((s.state as SignedIn).needsOnboarding, isFalse);
      expect((s.state as SignedIn).isGuest, isTrue);
    });
  });
  group('AU9-11a a session ended during a sign-in (review fix9)', () {
    const refused = AppError(
      kind: AppErrorKind.api,
      code: 'invalid_refresh_token',
      statusCode: 401,
    );

    test('login: a refused refresh after the save ends SignedOut with no '
        'tokens, and login throws', () async {
      final apis = TestApis();
      when(
        () => apis.auth.login(
          email: any(named: 'email'),
          password: any(named: 'password'),
        ),
      ).thenAnswer((_) async => _pair(1));
      // MADE-UP: /auth/me gets a 401 and the refresh is refused.
      when(() => apis.auth.me()).thenThrow(refused);
      final s = _Session(apis);
      await s.started();

      Object? thrown;
      try {
        await s.controller.login(
          email: 'madeup_p9@example.com',
          password: 'madeup_password_1',
        );
      } catch (error) {
        thrown = error;
      }
      await Future<void>.delayed(Duration.zero);

      expect(thrown, isA<AppError>());
      expect((thrown! as AppError).code, 'invalid_refresh_token');
      expect(s.state, isA<SignedOut>());
      expect(s.container.read(tokenStorageProvider).current, isNull);
      expect(s.secure.values, isEmpty);
      verifyNever(() => apis.users.getPreferences());
    });

    test('startGuest: the refused event during /auth/me removes the tokens '
        'and the state stays SignedOut', () async {
      final apis = TestApis();
      when(() => apis.auth.createGuest()).thenAnswer((_) async => _pair(1));
      final s = _Session(apis);
      await s.started();
      // MADE-UP: the refusal arrives as the event while /auth/me waits; the
      // call itself then fails with a network error.
      when(() => apis.auth.me()).thenAnswer((_) async {
        s.container.read(authEventsProvider).emit(AuthEvent.refreshRefused);
        await Future<void>.delayed(Duration.zero);
        await Future<void>.delayed(Duration.zero);
        throw kNetworkError;
      });

      await expectLater(s.controller.startGuest(), throwsA(isA<AppError>()));

      expect(s.state, isA<SignedOut>());
      expect(s.secure.values, isEmpty);
    });

    test('register while a guest: a refused refresh after the save ends '
        'SignedOut(guestLost), never SignedIn without tokens', () async {
      final apis = TestApis();
      when(() => apis.auth.createGuest()).thenAnswer((_) async => _pair(1));
      when(() => apis.auth.me()).thenAnswer((_) async => _guestProfile());
      when(
        () => apis.auth.register(
          email: any(named: 'email'),
          password: any(named: 'password'),
          displayName: any(named: 'displayName'),
        ),
      ).thenAnswer((_) async => _pair(2));
      final s = _Session(apis);
      await s.started();
      await s.controller.startGuest();
      when(() => apis.auth.me()).thenThrow(refused);

      await expectLater(
        s.controller.register(
          email: 'madeup_p9@example.com',
          password: 'madeup_password_1',
        ),
        throwsA(isA<AppError>()),
      );

      expect(s.state, isA<SignedOut>());
      expect(s.container.read(tokenStorageProvider).current, isNull);
    });
  });

  group('AU9-11a refreshProfile (review fix9)', () {
    test('after an offline start the profile is read again', () async {
      final apis = TestApis();
      when(() => apis.auth.me()).thenThrow(kNetworkError);
      final secure = MemorySecureStore();
      _storeTokens(secure, kind: 'registered');
      final s = _Session(apis, secure: secure);
      final start = await s.started();
      expect((start as SignedIn).user, isNull);

      when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
      await s.controller.refreshProfile();

      final state = s.state as SignedIn;
      expect(state.user!.email, 'made-up-guest2@example.test');
      expect(state.isGuest, isFalse);
    });

    test('a known profile is not read again', () async {
      final apis = TestApis();
      when(() => apis.auth.me()).thenAnswer((_) async => _registeredProfile());
      final secure = MemorySecureStore();
      _storeTokens(secure, kind: 'registered');
      final s = _Session(apis, secure: secure);
      await s.started();
      await s.controller.refreshProfile();
      verify(() => apis.auth.me()).called(1);
    });
  });
}
