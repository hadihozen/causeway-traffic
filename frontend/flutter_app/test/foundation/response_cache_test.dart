// The last-good-answer cache and the old-data rule (contract CA9-3, CA9-4;
// tests T9F-26 to T9F-29). Answers are EMPTY or SYNTHETIC samples; keys
// and bodies written by hand are MADE-UP.

import 'dart:convert';

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/services/api_client.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:causeway_traffic/services/traffic_api.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

class _Harness {
  _Harness({String origin = 'http://10.0.2.2:8011', MemoryKeyValueStore? kv})
    : config = ApiConfig.parse(origin),
      keyValues = kv ?? MemoryKeyValueStore() {
    client = ApiClient(
      config: config,
      tokens: TokenStorage(MemorySecureStore()),
      events: AuthEvents(),
      cache: ResponseCache(keyValues),
      clock: clock,
      adapter: http,
    );
  }

  final ApiConfig config;
  final MemoryKeyValueStore keyValues;
  final FakeHttpAdapter http = FakeHttpAdapter();
  final FakeClock clock = FakeClock(kTestNow);
  late final ApiClient client;
  late final TrafficApi traffic = TrafficApi(client);
}

Future<AppError> _errorOf(Future<Object?> call) async {
  try {
    await call;
  } on AppError catch (error) {
    return error;
  }
  fail('the call did not throw an AppError');
}

void main() {
  test('T9F-26 a failure after a success returns the OLD answer', () async {
    final h = _Harness();
    h.http.reply(
      'GET',
      '/traffic/current',
      200,
      sampleBody('SYNTHETIC_DEMO__traffic_current'),
    );
    h.http.fail('GET', '/traffic/current');
    final first = await h.traffic.current();
    expect(first.isOld, isFalse);
    expect(first.receivedAt, kTestNow);
    h.clock.advance(const Duration(minutes: 7));

    // Rule (contract CA9-3): an old answer keeps its own receive time.
    final second = await h.traffic.current();

    expect(second.isOld, isTrue);
    expect(second.oldBecause!.code, 'network_unreachable');
    expect(second.receivedAt, kTestNow);
    expect(second.data.retrievedAt, first.data.retrievedAt);
    expect(second.data.dataSource, 'synthetic');
    expect(
      second.data.checkpoints.map((c) => c.checkpointCode),
      first.data.checkpoints.map((c) => c.checkpointCode),
    );
  });

  test('T9F-26 a later live answer is live with the new time', () async {
    final h = _Harness();
    final body = sampleBody('SYNTHETIC_DEMO__traffic_current');
    h.http.reply('GET', '/traffic/current', 200, body);
    h.http.reply('GET', '/traffic/current', 200, body);
    await h.traffic.current();
    h.clock.advance(const Duration(minutes: 1));
    // Rule (contract CA9-3): a cached answer is never returned as live,
    // and a live answer carries the clock time.
    final again = await h.traffic.current();
    expect(again.isOld, isFalse);
    expect(again.receivedAt, kTestNow.add(const Duration(minutes: 1)));
  });

  test('T9F-27 a 404 with an entry stored throws (no old answer)', () async {
    final h = _Harness();
    h.http.reply(
      'GET',
      '/traffic/MADEUP',
      200,
      sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS'),
    );
    h.http.reply(
      'GET',
      '/traffic/MADEUP',
      404,
      sampleBody('SYNTHETIC_DEMO__err_traffic_unknown_code_404'),
    );
    await h.traffic.checkpoint('MADEUP');
    // Rule (contract CA9-3, AE9-4): 4xx never shows the cached answer.
    final error = await _errorOf(h.traffic.checkpoint('MADEUP'));
    expect(error.statusCode, 404);
    expect(error.allowsOldAnswer, isFalse);
  });

  test('T9F-28 a failure with nothing cached throws', () async {
    final h = _Harness();
    h.http.fail('GET', '/traffic/current');
    // Rule (contract CA9-3): no entry -> the error is thrown.
    final error = await _errorOf(h.traffic.current());
    expect(error.code, 'network_unreachable');
  });

  group('T9F-29 ResponseCache', () {
    test('41 keys: the oldest is evicted', () async {
      final kv = MemoryKeyValueStore();
      final cache = ResponseCache(kv);
      // Rule (contract CA9-4): at most 40 entries (P); oldest go first.
      for (var i = 0; i < 41; i++) {
        await cache.put('madeup_key_$i', {'n': i}, kTestNow);
      }
      expect(await cache.get('madeup_key_0'), isNull);
      expect(kv.values.containsKey('cache.v1.madeup_key_0'), isFalse);
      expect((await cache.get('madeup_key_1'))!.body, {'n': 1});
      expect((await cache.get('madeup_key_40'))!.body, {'n': 40});
      final index = jsonDecode(kv.values[ResponseCache.indexKey]!) as List;
      expect(index, hasLength(40));
      expect(index.first, 'madeup_key_1');
      expect(index.last, 'madeup_key_40');
    });

    test('an entry is stored with received_at and body', () async {
      final kv = MemoryKeyValueStore();
      // Rule (contract CA9-4): the stored shape.
      await ResponseCache(kv).put('madeup_key', {'a': 1}, kTestNow);
      expect(jsonDecode(kv.values['cache.v1.madeup_key']!), {
        'received_at': '2026-11-21T16:30:00.000Z',
        'body': {'a': 1},
      });
    });

    test('a corrupt entry is treated as absent and removed', () async {
      final kv = MemoryKeyValueStore();
      final cache = ResponseCache(kv);
      await cache.put('madeup_key', {'a': 1}, kTestNow);
      kv.values['cache.v1.madeup_key'] = 'madeup not json {';
      // Rule (contract CA9-4): corrupt -> null and removed.
      expect(await cache.get('madeup_key'), isNull);
      expect(kv.values.containsKey('cache.v1.madeup_key'), isFalse);
      final index = jsonDecode(kv.values[ResponseCache.indexKey]!) as List;
      expect(index, isNot(contains('madeup_key')));
    });

    test('a key holds the origin, so another API never reads it', () async {
      final kv = MemoryKeyValueStore();
      final demo = _Harness(origin: 'http://10.0.2.2:8001', kv: kv);
      demo.http.reply(
        'GET',
        '/traffic/current',
        200,
        sampleBody('SYNTHETIC_DEMO__traffic_current'),
      );
      await demo.traffic.current();
      final test = _Harness(kv: kv);
      test.http.fail('GET', '/traffic/current');
      // Rule (contract CA9-4): the 8001 answer is never shown for 8011.
      final error = await _errorOf(test.traffic.current());
      expect(error.code, 'network_unreachable');
      expect(
        ResponseCache.keyFor(demo.config, '/traffic/current', null),
        'http://10.0.2.2:8001|/traffic/current',
      );
      expect(
        ResponseCache.keyFor(test.config, '/traffic/current', null),
        'http://10.0.2.2:8011|/traffic/current',
      );
    });

    test('the query is sorted by name and nulls are left out', () {
      final config = ApiConfig.parse('http://10.0.2.2:8011');
      // Rule (contract CA9-4): key = origin|path?sorted query.
      expect(
        ResponseCache.keyFor(config, '/analytics/daily', {
          'direction': 'SG_TO_MY',
          'checkpoint': 'WOODLANDS',
          'madeup_null': null,
        }),
        'http://10.0.2.2:8011|/analytics/daily?checkpoint=WOODLANDS&direction=SG_TO_MY',
      );
    });

    test('two puts started together keep both keys in the index', () async {
      final kv = MemoryKeyValueStore();
      final cache = ResponseCache(kv);
      // Rule (contract CA9-4): put calls run one at a time.
      await Future.wait([
        cache.put('madeup_traffic', {'a': 1}, kTestNow),
        cache.put('madeup_forecasts', {'b': 2}, kTestNow),
      ]);
      final index = jsonDecode(kv.values[ResponseCache.indexKey]!) as List;
      expect(index, ['madeup_traffic', 'madeup_forecasts']);
    });
  });
}
