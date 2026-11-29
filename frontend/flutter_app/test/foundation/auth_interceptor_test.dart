// The auth interceptor: single-flight refresh, retry once, refused refresh
// and guest after expiry (contract 4.5, tests T9F-18 to T9F-23). Every token
// is MADE-UP (TST9-6). No network: FakeHttpAdapter.

import 'dart:async';

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/services/api_client.dart';
import 'package:causeway_traffic/services/auth_api.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

class _Harness {
  _Harness() {
    client = ApiClient(
      config: ApiConfig.parse('http://10.0.2.2:8011'),
      tokens: tokens,
      events: events,
      cache: ResponseCache(MemoryKeyValueStore()),
      clock: FakeClock(kTestNow),
      adapter: http,
    );
    _subscription = events.stream.listen(emitted.add);
  }

  final FakeHttpAdapter http = FakeHttpAdapter();
  final MemorySecureStore secure = MemorySecureStore();
  late final TokenStorage tokens = TokenStorage(secure);
  final AuthEvents events = AuthEvents();
  final List<AuthEvent> emitted = [];
  late final ApiClient client;
  late final AuthApi auth = AuthApi(client);
  late final StreamSubscription<AuthEvent> _subscription;

  Future<void> dispose() => _subscription.cancel();
}

/// A MADE-UP token answer with distinct tokens (TST9-6).
Map<String, dynamic> _tokenBody(int n) =>
    editedSample('EMPTY_TEST_DB__auth_refresh_ok', (b) {
      b['access_token'] = 'madeup_access_$n';
      b['refresh_token'] = 'madeup_refresh_$n';
    });

TokenPair _pair(int n) => TokenPair.fromJson(_tokenBody(n));

/// The 401 token_expired body of the saved expiry flow (EMPTY sample).
Map<String, dynamic> _tokenExpiredBody() {
  final steps =
      sampleFile('EMPTY_TEST_DB__auth_expired_access_token_flow')['steps']
          as List<dynamic>;
  final step = steps.cast<List<dynamic>>().firstWhere((s) => s[1] == 401);
  final body = step[2] as Map<String, dynamic>;
  expect((body['error'] as Map<String, dynamic>)['code'], 'token_expired');
  return body;
}

Future<AppError> _errorOf(Future<Object?> call) async {
  try {
    await call;
  } on AppError catch (error) {
    return error;
  }
  fail('the call did not throw an AppError');
}

/// Lets the broadcast stream deliver its events.
Future<void> _flushEvents() => Future<void>.delayed(Duration.zero);

void main() {
  test(
    'T9F-18 a 401 is refreshed once and retried (guest after expiry)',
    () async {
      final h = _Harness();
      addTearDown(h.dispose);
      // A guest whose access token has expired (AU9-13).
      await h.tokens.save(_pair(1), AccountKind.guest);
      final writesBefore = h.secure.writeOrder.length;
      h.http.reply('GET', '/auth/me', 401, _tokenExpiredBody());
      h.http.reply('POST', '/auth/refresh', 200, _tokenBody(2));
      h.http.reply(
        'GET',
        '/auth/me',
        200,
        sampleBody('EMPTY_TEST_DB__auth_me'),
      );

      // Rule (contract AU9-4..AU9-7, AU9-13): one refresh, one retry.
      final user = await h.auth.me();

      expect(user.isGuest, isTrue);
      final requests = h.http.requests;
      expect(requests.map((r) => '${r.method} ${FakeHttpAdapter.pathOf(r)}'), [
        'GET /auth/me',
        'POST /auth/refresh',
        'GET /auth/me',
      ]);
      expect(requests[0].headers['Authorization'], 'Bearer madeup_access_1');
      expect(requests[1].headers['Authorization'], isNull);
      expect(requests[1].data, {'refresh_token': 'madeup_refresh_1'});
      expect(requests[2].headers['Authorization'], 'Bearer madeup_access_2');
      final writes = h.secure.writeOrder.sublist(writesBefore);
      expect(
        writes.indexOf('auth.refresh_token'),
        lessThan(writes.indexOf('auth.access_token')),
      );
      expect(writes, [
        'auth.refresh_token',
        'auth.account_kind',
        'auth.access_token',
      ]);
      expect(h.secure.values['auth.access_token'], 'madeup_access_2');
      expect(h.secure.values['auth.refresh_token'], 'madeup_refresh_2');
      // The guest stays a guest after the refresh (AU9-13).
      expect(h.secure.values['auth.account_kind'], 'guest');
      expect(h.tokens.current!.kind, AccountKind.guest);
      await _flushEvents();
      expect(h.emitted, isEmpty);
    },
  );

  testWidgets('T9F-19 three 401s at once share ONE refresh', (tester) async {
    final h = _Harness();
    addTearDown(h.dispose);
    await h.tokens.save(_pair(1), AccountKind.registered);
    for (var i = 0; i < 3; i++) {
      h.http.reply('GET', '/auth/me', 401, _tokenExpiredBody());
    }
    h.http.reply(
      'POST',
      '/auth/refresh',
      200,
      _tokenBody(2),
      delay: const Duration(milliseconds: 100),
    );
    for (var i = 0; i < 3; i++) {
      h.http.reply(
        'GET',
        '/auth/me',
        200,
        sampleBody('EMPTY_TEST_DB__auth_me_after_register'),
      );
    }

    // Rule (contract AU9-5): concurrent 401s await the same refresh.
    final calls = [h.auth.me(), h.auth.me(), h.auth.me()];
    await tester.pump(const Duration(milliseconds: 150));
    await tester.pump();
    final users = await Future.wait(calls);

    expect(users, hasLength(3));
    expect(h.http.requestsFor('POST', '/auth/refresh'), hasLength(1));
    final meRequests = h.http.requestsFor('GET', '/auth/me');
    expect(meRequests, hasLength(6));
    expect(
      meRequests.take(3).map((r) => r.headers['Authorization']),
      everyElement('Bearer madeup_access_1'),
    );
    expect(
      meRequests.skip(3).map((r) => r.headers['Authorization']),
      everyElement('Bearer madeup_access_2'),
    );
  });

  test(
    'T9F-20 a refused refresh emits refreshRefused once, no retry',
    () async {
      final h = _Harness();
      addTearDown(h.dispose);
      await h.tokens.save(_pair(1), AccountKind.guest);
      h.http.reply('GET', '/auth/me', 401, _tokenExpiredBody());
      h.http.reply(
        'POST',
        '/auth/refresh',
        401,
        sampleBody('EMPTY_TEST_DB__err_refresh_unknown_401'),
      );

      // Rule (contract AU9-8): refused -> event once, invalid_refresh_token.
      final error = await _errorOf(h.auth.me());
      await _flushEvents();

      expect(error.kind, AppErrorKind.api);
      expect(error.code, 'invalid_refresh_token');
      expect(error.statusCode, 401);
      expect(h.emitted, [AuthEvent.refreshRefused]);
      expect(h.http.requestsFor('GET', '/auth/me'), hasLength(1));
      expect(h.http.requestsFor('POST', '/auth/refresh'), hasLength(1));
      // The interceptor itself does not clear the tokens (AU9-8).
      expect(h.secure.values['auth.refresh_token'], 'madeup_refresh_1');
    },
  );

  test('T9F-20 a 422 from the refresh is refused the same way', () async {
    final h = _Harness();
    addTearDown(h.dispose);
    await h.tokens.save(_pair(1), AccountKind.registered);
    h.http.reply('GET', '/auth/me', 401, _tokenExpiredBody());
    h.http.reply(
      'POST',
      '/auth/refresh',
      422,
      sampleBody('EMPTY_TEST_DB__err_refresh_bad_chars_422'),
    );

    // Rule (contract AU9-8): a 422 from /auth/refresh is a refusal.
    final error = await _errorOf(h.auth.me());
    await _flushEvents();

    expect(error.code, 'invalid_refresh_token');
    expect(error.statusCode, 401);
    expect(h.emitted, [AuthEvent.refreshRefused]);
  });

  test('T9F-21 a 401 on the retried request is final', () async {
    final h = _Harness();
    addTearDown(h.dispose);
    await h.tokens.save(_pair(1), AccountKind.registered);
    h.http.reply('GET', '/auth/me', 401, _tokenExpiredBody());
    h.http.reply('POST', '/auth/refresh', 200, _tokenBody(2));
    h.http.reply(
      'GET',
      '/auth/me',
      401,
      sampleBody('EMPTY_TEST_DB__err_me_malformed_token_401'),
    );

    // Rule (contract AU9-7): no second refresh after the retry.
    final error = await _errorOf(h.auth.me());

    expect(error.statusCode, 401);
    expect(
      error.code,
      ((sampleBody('EMPTY_TEST_DB__err_me_malformed_token_401')['error'])
          as Map<String, dynamic>)['code'],
    );
    expect(h.http.requestsFor('POST', '/auth/refresh'), hasLength(1));
    expect(h.http.requestsFor('GET', '/auth/me'), hasLength(2));
    expect(
      h.http.requestsFor('GET', '/auth/me').last.headers['Authorization'],
      'Bearer madeup_access_2',
    );
  });

  test('T9F-22 a login 401 never starts a refresh', () async {
    final h = _Harness();
    addTearDown(h.dispose);
    await h.tokens.save(_pair(1), AccountKind.registered);
    h.http.reply(
      'POST',
      '/auth/login',
      401,
      sampleBody('EMPTY_TEST_DB__err_login_wrong_password_401'),
    );

    // Rule (contract AU9-4, trap T13): /auth/login carries no token.
    final error = await _errorOf(
      h.auth.login(email: 'madeup_p9@example.com', password: 'madeup_wrong_1'),
    );

    expect(error.code, 'invalid_credentials');
    expect(error.statusCode, 401);
    expect(h.http.requests, hasLength(1));
    expect(h.http.requests.single.headers['Authorization'], isNull);
    expect(h.http.requestsFor('POST', '/auth/refresh'), isEmpty);
  });

  test('T9F-23 a refresh that cannot connect keeps the tokens', () async {
    final h = _Harness();
    addTearDown(h.dispose);
    await h.tokens.save(_pair(1), AccountKind.guest);
    h.http.reply('GET', '/auth/me', 401, _tokenExpiredBody());
    h.http.fail('POST', '/auth/refresh');

    // Rule (contract AU9-9): network failure -> tokens kept, no event.
    final error = await _errorOf(h.auth.me());
    await _flushEvents();

    expect(error.code, 'network_unreachable');
    expect(error.allowsOldAnswer, isTrue);
    expect(h.emitted, isEmpty);
    expect(h.tokens.current!.accessToken, 'madeup_access_1');
    expect(h.tokens.current!.refreshToken, 'madeup_refresh_1');
    expect(h.secure.values, {
      'auth.refresh_token': 'madeup_refresh_1',
      'auth.account_kind': 'guest',
      'auth.access_token': 'madeup_access_1',
    });
    expect(h.http.requestsFor('GET', '/auth/me'), hasLength(1));
  });
  group('AU9-13 a request is tied to its session (review fix9)', () {
    test('a 401 that arrives after a log out and a sign-in of another '
        'account is never retried with the new tokens', () async {
      final h = _Harness();
      addTearDown(h.dispose);
      await h.tokens.save(_pair(1), AccountKind.registered);
      // MADE-UP: account 1 saves its name; the answer (401 token_expired)
      // comes only after account 1 logged out and account 2 signed in.
      // The answer is held back by a GATE, not by a real waiting time: the
      // order below is the same on a fast and on a busy PC (Phase 10: a
      // fixed 5 ms wait failed once under load, and a 500 ms answer delay
      // only made the race smaller).
      final answer = Completer<void>();
      h.http.reply(
        'PUT',
        '/users/profile',
        401,
        _tokenExpiredBody(),
        gate: answer,
      );
      final put = h.client.putJson(
        '/users/profile',
        body: <String, Object?>{'display_name': 'MADE-UP name of account 1'},
      );
      // Set as soon as the call has ended, with a value or with an error.
      var answered = false;
      unawaited(
        put.then<void>(
          (_) => answered = true,
          onError: (Object _) => answered = true,
        ),
      );
      // Rule (AU9-13): the log out comes AFTER the request has left with
      // account 1's token. Each turn only lets waiting work run (no time
      // passes); the request is recorded by the adapter after a few turns.
      for (var i = 0; i < 1000 && h.http.requests.isEmpty; i++) {
        await Future<void>.delayed(Duration.zero);
      }
      expect(h.http.requests, hasLength(1));
      await h.tokens.clear();
      await h.tokens.save(_pair(2), AccountKind.registered);
      // ... and BEFORE its answer. The gate still holds it back: however
      // many turns pass, the call has not ended. (Without the gate the
      // order would only hold by luck of the scheduling.)
      for (var i = 0; i < 200; i++) {
        await Future<void>.delayed(Duration.zero);
      }
      expect(answered, isFalse);
      answer.complete();

      final error = await _errorOf(put);

      // Rule (AU9-13): no refresh, no retry with madeup_access_2.
      expect(error.code, 'signed_out');
      expect(
        h.http.requests.map((r) => '${r.method} ${FakeHttpAdapter.pathOf(r)}'),
        ['PUT /users/profile'],
      );
      expect(
        h.http.requests.single.headers['Authorization'],
        'Bearer madeup_access_1',
      );
      expect(h.emitted, isEmpty);
      // The new account's tokens are untouched.
      expect(h.tokens.current!.accessToken, 'madeup_access_2');
    });

    test('the session number goes up on save, load and clear, never on '
        'saveRefreshed', () async {
      final h = _Harness();
      addTearDown(h.dispose);
      final start = h.tokens.generation;
      await h.tokens.save(_pair(1), AccountKind.guest);
      expect(h.tokens.generation, start + 1);
      await h.tokens.saveRefreshed(_pair(2));
      expect(h.tokens.generation, start + 1);
      await h.tokens.load();
      expect(h.tokens.generation, start + 2);
      await h.tokens.clear();
      expect(h.tokens.generation, start + 3);
    });
  });

  test('ApiClient.close closes the main and the refresh connection', () {
    final adapter = _CountingAdapter();
    final client = ApiClient(
      config: ApiConfig.parse('http://10.0.2.2:8011'),
      tokens: TokenStorage(MemorySecureStore()),
      events: AuthEvents(),
      cache: ResponseCache(MemoryKeyValueStore()),
      clock: FakeClock(kTestNow),
      adapter: adapter,
    );
    client.close();
    // Rule (review fix9): both Dio objects are closed (one adapter each in
    // the app; here both share the fake adapter).
    expect(adapter.closeCount, 2);
  });
}

/// A FakeHttpAdapter that counts close() calls.
class _CountingAdapter extends FakeHttpAdapter {
  int closeCount = 0;

  @override
  void close({bool force = false}) {
    closeCount++;
  }
}
