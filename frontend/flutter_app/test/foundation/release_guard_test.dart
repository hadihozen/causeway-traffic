// Phase 12, step A2 (contract 7.2, 7.3, file 2): the release guard.
//
// A release build (kReleaseMode) refuses local hosts and the demonstration
// (8001) and test-mode (8011) ports, and refuses every answer of a server
// that is not a production server (demo_mode, database_mode, app_env) or
// that carries synthetic data (data_source, training_data_source).
//
// The tests pass refuseNonProductionData and allowLocalHttp by hand, because
// `flutter test` is never a release build. The answers are the saved API
// samples in test/fixtures/api, some changed by editedSample (MADE-UP
// variants). No response field is invented. https://api.example.invalid is a
// PLACEHOLDER host (a reserved name that never resolves). No network
// (TST9-1).

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/services/api_client.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

const String _refusedMessage =
    'This server is not a production server (it shows demonstration or test '
    'data). A release build of the app does not show it.';

class _Harness {
  _Harness({required bool refuse}) {
    config = ApiConfig.parse('https://api.example.invalid');
    client = ApiClient(
      config: config,
      tokens: TokenStorage(MemorySecureStore()),
      events: AuthEvents(),
      cache: cache,
      clock: FakeClock(kTestNow),
      adapter: http,
      refuseNonProductionData: refuse,
    );
  }

  final FakeHttpAdapter http = FakeHttpAdapter();
  final ResponseCache cache = ResponseCache(MemoryKeyValueStore());
  late final ApiConfig config;
  late final ApiClient client;
}

/// A MADE-UP production health answer: the saved test-mode sample with the
/// three mode fields set to the production values.
Map<String, dynamic> _productionHealth() =>
    editedSample('EMPTY_TEST_DB__health', (b) {
      b['app_env'] = 'production';
      b['demo_mode'] = false;
      b['database_mode'] = 'real';
    });

Future<AppError> _errorOf(Future<Object?> call) async {
  try {
    await call;
  } on AppError catch (error) {
    return error;
  }
  fail('the call did not throw an AppError');
}

Future<void> _expectRefused(Future<Object?> call) async {
  final error = await _errorOf(call);
  expect(error.code, 'non_production_refused');
  expect(error.kind, AppErrorKind.badResponse);
}

void main() {
  test('RG-5 with the guard off, a demo answer is returned', () async {
    final h = _Harness(refuse: false);
    final body = sampleBody('SYNTHETIC_DEMO__health_models');
    expect(body['database_mode'], 'demo');
    expect(body['latest_predictions']['data_source'], 'synthetic');
    h.http.reply('GET', '/health/models', 200, body);
    final answer = await h.client.getJson('/health/models');
    expect(answer['database_mode'], 'demo');
    final traffic = sampleBody('SYNTHETIC_DEMO__traffic_current');
    expect(traffic['data_source'], 'synthetic');
    h.http.reply('GET', '/traffic/current', 200, traffic);
    final second = await h.client.getJson('/traffic/current');
    expect(second['data_source'], 'synthetic');
  });

  group('RG-10 a release build refuses local hosts, any scheme', () {
    for (final value in [
      'https://localhost',
      'https://127.0.0.1:8443',
      'https://10.0.2.2',
      'https://[::1]',
    ]) {
      test(value, () {
        expect(
          () => ApiConfig.parse(value, allowLocalHttp: false),
          throwsA(
            isA<FormatException>().having(
              (e) => e.message,
              'message',
              'API_BASE_URL: a release build may not use a local host',
            ),
          ),
        );
        // Debug and profile builds are not changed.
        expect(
          ApiConfig.parse(value, allowLocalHttp: true).origin.scheme,
          'https',
        );
      });
    }
  });

  group('RG-11 a release build refuses the demo and test-mode ports', () {
    for (final value in [
      'https://api.example.invalid:8001',
      'https://api.example.invalid:8011',
    ]) {
      test(value, () {
        expect(
          () => ApiConfig.parse(value, allowLocalHttp: false),
          throwsA(
            isA<FormatException>().having(
              (e) => e.message,
              'message',
              'API_BASE_URL: a release build may not use the demonstration '
                  'or test port',
            ),
          ),
        );
        expect(ApiConfig.parse(value, allowLocalHttp: true).originText, value);
      });
    }
  });

  group('RG-12 with the guard on, non-production answers are refused', () {
    test('health with demo_mode true', () async {
      final h = _Harness(refuse: true);
      h.http.reply(
        'GET',
        '/health',
        200,
        editedSample('EMPTY_TEST_DB__health', (b) {
          b['app_env'] = 'production';
          b['database_mode'] = 'real';
          b['demo_mode'] = true;
        }),
      );
      await _expectRefused(h.client.getJson('/health'));
    });

    test('health with database_mode demo (the demo sample)', () async {
      final h = _Harness(refuse: true);
      h.http.reply('GET', '/health', 200, sampleBody('SYNTHETIC_DEMO__health'));
      await _expectRefused(h.client.getJson('/health'));
    });

    test('database health with database_mode demo', () async {
      final h = _Harness(refuse: true);
      h.http.reply(
        'GET',
        '/health/database',
        200,
        editedSample('EMPTY_TEST_DB__health_database', (b) {
          b['database_mode'] = 'demo';
        }),
      );
      await _expectRefused(h.client.getJson('/health/database'));
    });

    test('database health with database_mode test', () async {
      final h = _Harness(refuse: true);
      final body = sampleBody('EMPTY_TEST_DB__health_database');
      expect(body['database_mode'], 'test');
      h.http.reply('GET', '/health/database', 200, body);
      await _expectRefused(h.client.getJson('/health/database'));
    });

    for (final appEnv in ['development', 'test']) {
      test('health with app_env $appEnv', () async {
        final h = _Harness(refuse: true);
        h.http.reply(
          'GET',
          '/health',
          200,
          editedSample('EMPTY_TEST_DB__health', (b) {
            b['app_env'] = appEnv;
            b['demo_mode'] = false;
            b['database_mode'] = 'real';
          }),
        );
        await _expectRefused(h.client.getJson('/health'));
      });
    }

    test('traffic answer with top-level data_source synthetic', () async {
      final h = _Harness(refuse: true);
      h.http.reply(
        'GET',
        '/traffic/current',
        200,
        sampleBody('SYNTHETIC_DEMO__traffic_current'),
      );
      await _expectRefused(h.client.getJson('/traffic/current'));
    });

    test('a list item with data_source synthetic (plan history)', () async {
      final h = _Harness(refuse: true);
      final body = sampleBody('SYNTHETIC_DEMO__planner_history');
      expect(body.containsKey('data_source'), isFalse);
      expect(body['items'][0]['data_source'], 'synthetic');
      h.http.reply('GET', '/planner/history', 200, body);
      await _expectRefused(h.client.getJson('/planner/history'));
    });

    test('a nested training_data_source synthetic', () async {
      final h = _Harness(refuse: true);
      // MADE-UP: the demo models sample with every other mode field set to
      // the production value, so only the nested field is left.
      final body = editedSample('SYNTHETIC_DEMO__health_models', (b) {
        b['database_mode'] = 'real';
        b['active_versions'] = <Object?>[];
        b['latest_predictions'] = null;
        b['serving_model']['training_data_source'] = 'synthetic';
      });
      h.http.reply('GET', '/health/models', 200, body);
      await _expectRefused(h.client.getJson('/health/models'));
    });
  });

  test('RG-13 with the guard on, a production answer is returned', () async {
    final h = _Harness(refuse: true);
    h.http.reply('GET', '/health', 200, _productionHealth());
    final health = await h.client.getJson('/health');
    expect(health['app_env'], 'production');
    final traffic = sampleBody('EMPTY_TEST_DB__traffic_current');
    expect(traffic['data_source'], 'real');
    h.http.reply('GET', '/traffic/current', 200, traffic);
    final answer = await h.client.getJson('/traffic/current');
    expect(answer['data_source'], 'real');
    // An answer without any mode field (an observation report) passes too.
    h.http.reply(
      'POST',
      '/observations',
      201,
      sampleBody('MADEUP_TEST_DB__observations_post_registered_201'),
    );
    final posted = await h.client.postJsonWithStatus('/observations');
    expect(posted.statusCode, 201);
  });

  test('RG-14 getCached: a refused answer is not cached and no old answer '
      'is shown', () async {
    final h = _Harness(refuse: true);
    final key = ResponseCache.keyFor(h.config, '/traffic/current', null);
    final older = sampleBody('EMPTY_TEST_DB__traffic_current');
    final olderAt = kTestNow.subtract(const Duration(minutes: 10));
    await h.cache.put(key, older, olderAt);
    h.http.reply(
      'GET',
      '/traffic/current',
      200,
      sampleBody('SYNTHETIC_DEMO__traffic_current'),
    );
    await _expectRefused(
      h.client.getCached<Map<String, dynamic>>(
        '/traffic/current',
        parse: (m) => m,
      ),
    );
    final cached = await h.cache.get(key);
    expect(cached, isNotNull);
    expect(cached!.body['data_source'], 'real');
    expect(cached.receivedAt, olderAt);
  });

  test('RG-15 the refusal text, and no old answer allowed', () {
    const error = AppError(
      kind: AppErrorKind.badResponse,
      code: 'non_production_refused',
    );
    expect(error.userMessage, _refusedMessage);
    expect(error.allowsOldAnswer, isFalse);
    const withStatus = AppError(
      kind: AppErrorKind.badResponse,
      code: 'non_production_refused',
      statusCode: 200,
    );
    expect(withStatus.allowsOldAnswer, isFalse);
  });

  test('RG-16 postJsonWithStatus with a refused answer throws', () async {
    final h = _Harness(refuse: true);
    final body = sampleBody(
      'SYNTHETIC_DEMO__planner_recommend_MY_TO_SG_plus30',
    );
    expect(body['data_source'], 'synthetic');
    h.http.reply('POST', '/planner/recommend', 200, body);
    await _expectRefused(h.client.postJsonWithStatus('/planner/recommend'));
  });
}
