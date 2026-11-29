// Secure token storage (contract AU9-1, AU9-2, CA9-1; tests T9F-24 and
// T9F-25). Tokens and the password are MADE-UP (TST9-6).

import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

TokenPair _pair(int n) => TokenPair.fromJson(
  editedSample('EMPTY_TEST_DB__auth_login_ok', (b) {
    b['access_token'] = 'madeup_access_$n';
    b['refresh_token'] = 'madeup_refresh_$n';
  }),
);

void main() {
  group('T9F-24 TokenStorage keys', () {
    test('a guest is stored under exactly the three keys', () async {
      final secure = MemorySecureStore();
      final tokens = TokenStorage(secure);
      // Rule (contract AU9-2): the three key names and the kind text.
      await tokens.save(_pair(1), AccountKind.guest);
      expect(secure.values, {
        'auth.access_token': 'madeup_access_1',
        'auth.refresh_token': 'madeup_refresh_1',
        'auth.account_kind': 'guest',
      });
      expect(secure.writeOrder, [
        'auth.refresh_token',
        'auth.account_kind',
        'auth.access_token',
      ]);
      expect(TokenStorage.accessKey, 'auth.access_token');
      expect(TokenStorage.refreshKey, 'auth.refresh_token');
      expect(TokenStorage.kindKey, 'auth.account_kind');
    });

    test('a registered account is stored as registered', () async {
      final secure = MemorySecureStore();
      // Rule (contract AU9-2): kind text 'registered'.
      await TokenStorage(secure).save(_pair(1), AccountKind.registered);
      expect(secure.values['auth.account_kind'], 'registered');
    });

    test('clear removes all three keys and the memory copy', () async {
      final secure = MemorySecureStore();
      final tokens = TokenStorage(secure);
      await tokens.save(_pair(1), AccountKind.guest);
      // Rule (contract AU9-2): clear removes everything.
      await tokens.clear();
      expect(secure.values, isEmpty);
      expect(tokens.current, isNull);
    });

    test('load reads the three keys back', () async {
      final secure = MemorySecureStore();
      await TokenStorage(secure).save(_pair(1), AccountKind.registered);
      // Rule (contract AU9-2): a fresh storage loads what was saved.
      final loaded = await TokenStorage(secure).load();
      expect(loaded!.accessToken, 'madeup_access_1');
      expect(loaded.refreshToken, 'madeup_refresh_1');
      expect(loaded.kind, AccountKind.registered);
    });

    for (final missing in const [
      'auth.access_token',
      'auth.refresh_token',
      'auth.account_kind',
    ]) {
      test('load returns null when $missing is missing', () async {
        final secure = MemorySecureStore();
        await TokenStorage(secure).save(_pair(1), AccountKind.guest);
        secure.values.remove(missing);
        final tokens = TokenStorage(secure);
        // Rule (contract AU9-2): all three must be present.
        final loaded = await tokens.load();
        expect(loaded, isNull);
        expect(tokens.current, isNull);
      });
    }

    test('load returns null for an unknown kind text', () async {
      final secure = MemorySecureStore();
      await TokenStorage(secure).save(_pair(1), AccountKind.guest);
      secure.values['auth.account_kind'] = 'madeup_kind';
      // Rule (contract AU9-2): only 'guest' or 'registered' are valid.
      expect(await TokenStorage(secure).load(), isNull);
    });
  });

  test('T9F-25 after a login and a cached answer no token or password is in plain storage', () async {
    final secure = MemorySecureStore();
    final keyValues = MemoryKeyValueStore();
    final http = FakeHttpAdapter();
    final container = ProviderContainer(
      retry: noAutomaticRetry,
      overrides: mergeOverrides([
        baseOverrides(session: null, secure: secure, keyValues: keyValues),
        [httpAdapterProvider.overrideWithValue(http)],
      ]),
    );
    addTearDown(container.dispose);
    const password = 'madeup_password_p9_1';
    http.reply(
      'POST',
      '/auth/login',
      200,
      editedSample('EMPTY_TEST_DB__auth_login_ok', (b) {
        b['access_token'] = 'madeup_access_1';
        b['refresh_token'] = 'madeup_refresh_1';
      }),
    );
    http.reply(
      'GET',
      '/auth/me',
      200,
      sampleBody('EMPTY_TEST_DB__auth_me_after_register'),
    );
    http.reply(
      'GET',
      '/users/preferences',
      200,
      sampleBody('EMPTY_TEST_DB__users_preferences'),
    );
    http.reply(
      'GET',
      '/traffic/current',
      200,
      sampleBody('SYNTHETIC_DEMO__traffic_current'),
    );
    container.read(sessionProvider);
    for (var i = 0; i < 20; i++) {
      if (container.read(sessionProvider) is! SessionUnknown) break;
      await Future<void>.delayed(Duration.zero);
    }
    expect(container.read(sessionProvider), isA<SignedOut>());

    // Rule (contract AU9-1, CA9-1): tokens only in the secure store; the
    // plain store holds public answers only.
    await container
        .read(sessionProvider.notifier)
        .login(email: 'madeup_p9@example.com', password: password);
    await container.read(trafficApiProvider).current();

    expect(container.read(sessionProvider), isA<SignedIn>());
    expect(secure.values['auth.access_token'], 'madeup_access_1');
    expect(secure.values['auth.refresh_token'], 'madeup_refresh_1');
    // The cache did store something, so the check below is not empty.
    expect(
      keyValues.values.keys,
      contains('${ResponseCache.prefix}http://10.0.2.2:8011|/traffic/current'),
    );
    for (final entry in keyValues.values.entries) {
      final text = '${entry.key} ${entry.value}';
      expect(text, isNot(contains('madeup_access_1')));
      expect(text, isNot(contains('madeup_refresh_1')));
      expect(text, isNot(contains(password)));
    }
    for (final value in secure.values.values) {
      expect(value, isNot(contains(password)));
    }
  });
  group('AU9-2b tokens are tied to the API origin (review fix9)', () {
    const testApi = 'http://10.0.2.2:8011';
    const demoApi = 'http://10.0.2.2:8001';

    test('save writes the origin first, with the tokens', () async {
      final secure = MemorySecureStore();
      await TokenStorage(
        secure,
        origin: testApi,
      ).save(_pair(1), AccountKind.guest);
      expect(secure.values[TokenStorage.originKey], testApi);
      expect(TokenStorage.originKey, 'auth.api_origin');
      expect(secure.writeOrder.first, 'auth.api_origin');
      expect(
        secure.writeOrder.indexOf('auth.refresh_token'),
        lessThan(secure.writeOrder.indexOf('auth.access_token')),
      );
    });

    test('tokens of another API are not loaded (so never sent) and are '
        'kept', () async {
      final secure = MemorySecureStore();
      await TokenStorage(
        secure,
        origin: testApi,
      ).save(_pair(1), AccountKind.guest);

      final other = TokenStorage(secure, origin: demoApi);
      expect(await other.load(), isNull);
      expect(other.current, isNull);
      // Kept: the build for the first API can still use them.
      expect(secure.values['auth.access_token'], 'madeup_access_1');
      final same = TokenStorage(secure, origin: testApi);
      expect((await same.load())!.accessToken, 'madeup_access_1');
    });

    test('tokens without a stored origin are not loaded', () async {
      final secure = MemorySecureStore()
        ..values.addAll({
          'auth.access_token': 'madeup_access_1',
          'auth.refresh_token': 'madeup_refresh_1',
          'auth.account_kind': 'guest',
        });
      expect(await TokenStorage(secure, origin: testApi).load(), isNull);
    });

    test('clear removes the origin too', () async {
      final secure = MemorySecureStore();
      final tokens = TokenStorage(secure, origin: testApi);
      await tokens.save(_pair(1), AccountKind.registered);
      await tokens.clear();
      expect(secure.values, isEmpty);
    });

    test('the app provider ties the storage to the configured API', () {
      final container = ProviderContainer(
        overrides: baseOverrides(session: null),
      );
      addTearDown(container.dispose);
      expect(container.read(tokenStorageProvider).origin, testApi);
    });
  });
}
