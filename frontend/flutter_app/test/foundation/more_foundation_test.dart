// asAppError, refresh tied to its session, and session error paths
// (contract AE9-1a, AU9-2a, AU9-5a, AU9-11; tests T9F-56 to T9F-60).
// Tokens, e-mails and passwords are MADE-UP (TST9-6).

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/services/api_client.dart';
import 'package:causeway_traffic/services/auth_api.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/secure_store.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:dio/dio.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

Map<String, dynamic> _tokenBody(int n) =>
    editedSample('EMPTY_TEST_DB__auth_refresh_ok', (b) {
      b['access_token'] = 'madeup_access_$n';
      b['refresh_token'] = 'madeup_refresh_$n';
    });

TokenPair _pair(int n) => TokenPair.fromJson(_tokenBody(n));

Map<String, dynamic> _tokenExpiredBody() {
  final steps =
      sampleFile('EMPTY_TEST_DB__auth_expired_access_token_flow')['steps']
          as List<dynamic>;
  return steps.cast<List<dynamic>>().firstWhere((s) => s[1] == 401)[2]
      as Map<String, dynamic>;
}

/// A secure store whose reads fail like a broken Android keystore.
class _ReadFailingStore implements SecureStore {
  @override
  Future<String?> read(String key) async =>
      throw PlatformException(code: 'madeup_keystore_error');

  @override
  Future<void> write(String key, String value) async {}

  @override
  Future<void> delete(String key) async {}
}

/// A secure store whose writes fail (reads find nothing).
class _WriteFailingStore implements SecureStore {
  @override
  Future<String?> read(String key) async => null;

  @override
  Future<void> write(String key, String value) async =>
      throw PlatformException(code: 'madeup_keystore_error');

  @override
  Future<void> delete(String key) async {}
}

/// The client stack on the fake adapter, with a listener on the events.
class _Stack {
  _Stack() {
    client = ApiClient(
      config: ApiConfig.parse('http://10.0.2.2:8011'),
      tokens: tokens,
      events: events,
      cache: ResponseCache(MemoryKeyValueStore()),
      clock: FakeClock(kTestNow),
      adapter: http,
    );
    final sub = events.stream.listen(emitted.add);
    addTearDown(sub.cancel);
  }

  final FakeHttpAdapter http = FakeHttpAdapter();
  final MemorySecureStore secure = MemorySecureStore();
  late final TokenStorage tokens = TokenStorage(secure);
  final AuthEvents events = AuthEvents();
  final List<AuthEvent> emitted = [];
  late final ApiClient client;
  late final AuthApi auth = AuthApi(client);
}

ProviderContainer _container(
  List<Override> extra, {
  MemorySecureStore? secure,
}) {
  final container = ProviderContainer(
    retry: noAutomaticRetry,
    overrides: mergeOverrides([
      baseOverrides(session: null, secure: secure),
      extra,
    ]),
  );
  addTearDown(container.dispose);
  return container;
}

/// Starts the controller and waits for the scheduled restore (PV9-4). In a
/// widget test the fake clock only moves with tester.pump, so the tester is
/// passed there.
Future<SessionState> _started(
  ProviderContainer container, {
  WidgetTester? tester,
}) async {
  container.read(sessionProvider);
  for (var i = 0; i < 50; i++) {
    if (container.read(sessionProvider) is! SessionUnknown) break;
    if (tester != null) {
      // dio schedules zero-length timers, which fire only when fake time
      // moves.
      await tester.pump(const Duration(milliseconds: 1));
    } else {
      await Future<void>.delayed(Duration.zero);
    }
  }
  return container.read(sessionProvider);
}

void main() {
  setUpAll(registerFallbacks);

  group('T9F-56 asAppError', () {
    test('an AppError is returned as it is', () {
      // Rule (contract AE9-1a): one conversion for every caught object.
      expect(identical(asAppError(kNetworkError), kNetworkError), isTrue);
    });

    test('a DioException connectionError -> network_unreachable', () {
      final error = asAppError(
        DioException.connectionError(
          requestOptions: RequestOptions(path: '/madeup'),
          reason: 'made-up',
        ),
      );
      // Rule (contract AE9-1a, AE9-2).
      expect(error.kind, AppErrorKind.network);
      expect(error.code, 'network_unreachable');
    });

    test('a StateError -> unexpected', () {
      // Rule (contract AE9-1a, AE9-3): never a raw exception text.
      final error = asAppError(StateError('x'));
      expect(error.kind, AppErrorKind.badResponse);
      expect(error.code, 'unexpected');
      expect(error.userMessage, 'The request failed.');
      expect(error.allowsOldAnswer, isTrue);
    });
  });

  group('T9F-57 a refresh is tied to its session', () {
    testWidgets('logout waits for a running refresh and ends empty', (
      tester,
    ) async {
      final secure = MemorySecureStore()
        ..values.addAll({
          'auth.access_token': 'madeup_access_1',
          'auth.refresh_token': 'madeup_refresh_1',
          'auth.account_kind': 'guest',
          'auth.api_origin': 'http://10.0.2.2:8011',
        });
      final http = FakeHttpAdapter();
      final container = _container([
        httpAdapterProvider.overrideWithValue(http),
      ], secure: secure);
      http.reply('GET', '/auth/me', 200, sampleBody('EMPTY_TEST_DB__auth_me'));
      final restored = await _started(container, tester: tester);
      expect(restored, isA<SignedIn>());

      http.reply('GET', '/users/preferences', 401, _tokenExpiredBody());
      http.reply(
        'POST',
        '/auth/refresh',
        200,
        _tokenBody(2),
        delay: const Duration(milliseconds: 200),
      );
      http.reply(
        'GET',
        '/users/preferences',
        200,
        sampleBody('EMPTY_TEST_DB__users_preferences'),
      );
      http.reply('POST', '/auth/logout', 204, null);
      final preferences = container.read(usersApiProvider).getPreferences();
      await tester.pump(const Duration(milliseconds: 50));
      expect(http.requestsFor('POST', '/auth/refresh'), hasLength(1));

      // Rule (contract AU9-5a, AU9-11): logout awaits refreshIdle first.
      final logout = container.read(sessionProvider.notifier).logout();
      await tester.pump(const Duration(milliseconds: 50));
      expect(http.requestsFor('POST', '/auth/logout'), isEmpty);
      await tester.pump(const Duration(milliseconds: 200));
      await tester.pump();
      await logout;
      await preferences.then((_) {}, onError: (Object _) {});

      final logoutRequests = http.requestsFor('POST', '/auth/logout');
      expect(logoutRequests, hasLength(1));
      // The token of the finished refresh is the one revoked.
      expect(logoutRequests.single.data, {'refresh_token': 'madeup_refresh_2'});
      expect(secure.values, isEmpty);
      expect(
        (container.read(sessionProvider) as SignedOut).reason,
        SignOutReason.loggedOut,
      );
    });

    testWidgets('a 200 refresh after clear() writes nothing', (tester) async {
      final s = _Stack();
      await s.tokens.save(_pair(1), AccountKind.guest);
      s.http.reply('GET', '/auth/me', 401, _tokenExpiredBody());
      s.http.reply(
        'POST',
        '/auth/refresh',
        200,
        _tokenBody(2),
        delay: const Duration(milliseconds: 200),
      );
      AppError? failure;
      final call = s.auth.me().then<void>(
        (_) {},
        onError: (Object e) => failure = asAppError(e),
      );
      await tester.pump(const Duration(milliseconds: 50));
      expect(s.http.requestsFor('POST', '/auth/refresh'), hasLength(1));

      // Rule (contract AU9-5a, AU9-2): the late answer is dropped.
      await s.tokens.clear();
      await tester.pump(const Duration(milliseconds: 200));
      await tester.pump();
      await call;

      expect(failure?.code, 'signed_out');
      expect(s.secure.values, isEmpty);
      expect(s.tokens.current, isNull);
      expect(s.http.requestsFor('GET', '/auth/me'), hasLength(1));
      expect(s.emitted, isEmpty);
    });

    testWidgets('a refused refresh after a new save changes nothing', (
      tester,
    ) async {
      final s = _Stack();
      await s.tokens.save(_pair(1), AccountKind.guest);
      s.http.reply('GET', '/auth/me', 401, _tokenExpiredBody());
      s.http.reply(
        'POST',
        '/auth/refresh',
        401,
        sampleBody('EMPTY_TEST_DB__err_refresh_unknown_401'),
        delay: const Duration(milliseconds: 200),
      );
      AppError? failure;
      final call = s.auth.me().then<void>(
        (_) {},
        onError: (Object e) => failure = asAppError(e),
      );
      await tester.pump(const Duration(milliseconds: 50));

      // Rule (contract AU9-5a): another account signed in meanwhile.
      await s.tokens.save(_pair(3), AccountKind.registered);
      await tester.pump(const Duration(milliseconds: 200));
      await tester.pump();
      await call;

      expect(s.emitted, isEmpty);
      expect(failure?.code, 'signed_out');
      expect(s.tokens.current!.accessToken, 'madeup_access_3');
      expect(s.secure.values, {
        'auth.refresh_token': 'madeup_refresh_3',
        'auth.account_kind': 'registered',
        'auth.access_token': 'madeup_access_3',
      });
    });
  });

  group('T9F-58 errors after a successful save', () {
    test('login with me() failing ends SignedIn(user: null)', () async {
      final apis = TestApis();
      when(
        () => apis.auth.login(
          email: any(named: 'email'),
          password: any(named: 'password'),
        ),
      ).thenAnswer((_) async => _pair(1));
      when(() => apis.auth.me()).thenThrow(kNetworkError);
      final secure = MemorySecureStore();
      final container = _container(apis.overrides, secure: secure);
      await _started(container);
      // Rule (contract AU9-11, C2): after the save the method ends SignedIn.
      await container
          .read(sessionProvider.notifier)
          .login(email: 'madeup_p9@example.com', password: 'madeup_password_1');
      final state = container.read(sessionProvider) as SignedIn;
      expect(state.isGuest, isFalse);
      expect(state.user, isNull);
      expect(secure.values['auth.account_kind'], 'registered');
    });

    test('register while a guest with me() failing', () async {
      final apis = TestApis();
      when(() => apis.auth.createGuest()).thenAnswer((_) async => _pair(1));
      when(() => apis.auth.me()).thenThrow(kNetworkError);
      when(
        () => apis.auth.register(
          email: any(named: 'email'),
          password: any(named: 'password'),
          displayName: any(named: 'displayName'),
        ),
      ).thenAnswer((_) async => _pair(2));
      final container = _container(apis.overrides);
      await _started(container);
      final controller = container.read(sessionProvider.notifier);
      await controller.startGuest();
      // Rule (contract AU9-11).
      await controller.register(
        email: 'madeup_p9@example.com',
        password: 'madeup_password_1',
      );
      final state = container.read(sessionProvider) as SignedIn;
      expect(state.isGuest, isFalse);
      expect(state.user, isNull);
      expect(state.needsOnboarding, isFalse);
    });

    test('a refused login rethrows and changes nothing', () async {
      final apis = TestApis();
      const refused = AppError(
        kind: AppErrorKind.api,
        code: 'invalid_credentials',
        statusCode: 401,
      );
      when(
        () => apis.auth.login(
          email: any(named: 'email'),
          password: any(named: 'password'),
        ),
      ).thenThrow(refused);
      final secure = MemorySecureStore();
      final container = _container(apis.overrides, secure: secure);
      await _started(container);
      // Rule (contract AU9-11): an error before the save is rethrown.
      await expectLater(
        container
            .read(sessionProvider.notifier)
            .login(email: 'madeup_p9@example.com', password: 'madeup_wrong_1'),
        throwsA(
          isA<AppError>().having((e) => e.code, 'code', 'invalid_credentials'),
        ),
      );
      final state = container.read(sessionProvider);
      expect(state, isA<SignedOut>());
      expect((state as SignedOut).reason, SignOutReason.none);
      expect(secure.values, isEmpty);
      verifyNever(() => apis.auth.me());
    });
  });

  group('T9F-59 secure store failures', () {
    test('a failing read ends SignedOut, never SessionUnknown', () async {
      final apis = TestApis();
      final container = _container([
        ...apis.overrides,
        secureStoreProvider.overrideWithValue(_ReadFailingStore()),
      ]);
      // Rule (contract AU9-2a): load never throws.
      final state = await _started(container);
      expect(state, isA<SignedOut>());
      expect((state as SignedOut).reason, SignOutReason.none);
    });

    test('a failing write makes startGuest throw storage_error', () async {
      final apis = TestApis();
      when(() => apis.auth.createGuest()).thenAnswer((_) async => _pair(1));
      final container = _container([
        ...apis.overrides,
        secureStoreProvider.overrideWithValue(_WriteFailingStore()),
      ]);
      await _started(container);
      // Rule (contract AU9-2a, AE9-6): kind storage, code storage_error.
      AppError? error;
      try {
        await container.read(sessionProvider.notifier).startGuest();
      } on AppError catch (e) {
        error = e;
      }
      expect(error, isNotNull);
      expect(error!.kind, AppErrorKind.storage);
      expect(error.code, 'storage_error');
      expect(
        error.userMessage,
        'The app could not save your sign-in on this phone.',
      );
      expect(container.read(sessionProvider), isA<SignedOut>());
    });
  });

  test('T9F-60 restore with me() throwing a TypeError', () async {
    final apis = TestApis();
    when(() => apis.auth.me()).thenAnswer((_) async => throw TypeError());
    final secure = MemorySecureStore()
      ..values.addAll({
        'auth.access_token': 'madeup_access_1',
        'auth.refresh_token': 'madeup_refresh_1',
        'auth.account_kind': 'registered',
        'auth.api_origin': 'http://10.0.2.2:8011',
      });
    final container = _container(apis.overrides, secure: secure);
    // Rule (contract AU9-11): a non-AppError counts as offline.
    final state = await _started(container);
    expect(state, isA<SignedIn>());
    state as SignedIn;
    expect(state.user, isNull);
    expect(state.isGuest, isFalse);
  });
}
