// ObservationsApi.send through the real ApiClient on the fake HTTP adapter
// (Phase 10 contract 3.3, RP10-8, RP10-9; tests T10R-04, T10R-05 and the
// client half of T10R-26). No network (TST9-1).
//
// MADEUP_TEST_DB__observations_* are answers of the test-mode API recorded
// on 24 November 2026: their accounts and their waiting-time reports are
// MADE-UP test data, never a measured waiting time. The request of these
// tests and its tokens are MADE-UP as well.

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/observation_models.dart';
import 'package:causeway_traffic/services/api_client.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/observations_api.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

const String _registered = 'MADEUP_TEST_DB__observations_post_registered_201';
const String _again = 'MADEUP_TEST_DB__observations_post_again_200';
const String _limit = 'MADEUP_TEST_DB__observations_post_limit_429';
const String _inFuture = 'MADEUP_TEST_DB__observations_post_in_future_422';
const String _tooOld = 'MADEUP_TEST_DB__observations_post_too_old_422';
const String _closed = 'EMPTY_TEST_DB__observations_post_as_guest';
const String _demo = 'SYNTHETIC_DEMO__err_observations_post_demo_read_only_403';

/// A MADE-UP request: joined 23:50 SGT on 21 Nov 2026, waited 30 minutes.
final WaitReportRequest _request = WaitReportRequest(
  checkpoint: 'TUAS',
  direction: 'MY_TO_SG',
  travelMode: 'bus',
  joinedAt: DateTime.utc(2026, 11, 21, 15, 50),
  waitMinutes: 30,
);

class _Harness {
  _Harness() {
    client = ApiClient(
      config: ApiConfig.parse('http://10.0.2.2:8011'),
      tokens: tokens,
      events: AuthEvents(),
      cache: ResponseCache(keyValues),
      clock: FakeClock(kTestNow),
      adapter: http,
    );
    api = ObservationsApi(client);
  }

  final FakeHttpAdapter http = FakeHttpAdapter();
  final MemorySecureStore secure = MemorySecureStore();
  final MemoryKeyValueStore keyValues = MemoryKeyValueStore();
  late final TokenStorage tokens = TokenStorage(secure);
  late final ApiClient client;
  late final ObservationsApi api;

  /// Stores MADE-UP tokens madeup_access_1 / madeup_refresh_1.
  Future<void> storeTokens() => tokens.save(
    TokenPair.fromJson(
      editedSample('EMPTY_TEST_DB__auth_login_ok', (b) {
        b['access_token'] = 'madeup_access_1';
        b['refresh_token'] = 'madeup_refresh_1';
      }),
    ),
    AccountKind.registered,
  );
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
  group('T10R-04 ObservationsApi.send', () {
    test('POST /api/v1/observations with the bearer header and the body as '
        'given; 201 means a new report', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply('POST', '/observations', 201, sampleBody(_registered));

      // Rule (contract RP10-8): one POST, token required, the five keys.
      final sent = await h.api.send(_request);

      final request = h.http.requests.single;
      expect(request.method, 'POST');
      expect(
        request.uri.toString(),
        'http://10.0.2.2:8011/api/v1/observations',
      );
      expect(request.headers['Authorization'], 'Bearer madeup_access_1');
      expect(request.data, {
        'checkpoint': 'TUAS',
        'direction': 'MY_TO_SG',
        'travel_mode': 'bus',
        'observed_at': '2026-11-21T15:50:00.000Z',
        'wait_minutes': 30,
      });
      // Rule (contract RP10-10): 201 -> created; the report is the answer.
      expect(sent.created, isTrue);
      expect(sent.report.id, 2);
      expect(sent.report.checkpoint, 'WOODLANDS');
      expect(sent.report.waitMinutes, 12.5);
    });

    test('200 means the report was already stored: created is false', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply('POST', '/observations', 200, sampleBody(_again));

      // Rule (contract RP10-12): 200 is never a new report.
      final sent = await h.api.send(_request);

      expect(sent.created, isFalse);
      expect(sent.report.id, 2);
      expect(sent.report.qualityStatus, 'accepted');
    });

    test('without a stored token nothing is sent', () async {
      final h = _Harness();

      // Rule (contract RP10-8): AuthMode.required.
      final error = await _errorOf(h.api.send(_request));

      expect(error.kind, AppErrorKind.signedOut);
      expect(h.http.requests, isEmpty);
    });

    test('a 201 whose body does not fit the model is bad_response', () async {
      final h = _Harness();
      await h.storeTokens();
      // MADE-UP body: the sample without its id.
      h.http.reply(
        'POST',
        '/observations',
        201,
        editedSample(_registered, (b) => b.remove('id')),
      );

      final error = await _errorOf(h.api.send(_request));

      expect(error.kind, AppErrorKind.badResponse);
      expect(error.code, 'bad_response');
    });
  });

  group('T10R-05 a refusal becomes an AppError with code, status, details', () {
    Future<AppError> refusedWith(String sample) async {
      final h = _Harness();
      await h.storeTokens();
      final status = sampleFile(sample)['status'] as int;
      h.http.reply('POST', '/observations', status, sampleBody(sample));
      final error = await _errorOf(h.api.send(_request));
      // A refusal is final: the client does not send the report again.
      expect(h.http.requests.length, 1);
      return error;
    }

    test('403 observation_entry_closed', () async {
      // Rule (contract RP10-13): the screen decides on this code.
      final error = await refusedWith(_closed);

      expect(error.kind, AppErrorKind.api);
      expect(error.code, 'observation_entry_closed');
      expect(error.statusCode, 403);
      expect(error.details, isEmpty);
    });

    test('403 demo_mode_read_only', () async {
      final error = await refusedWith(_demo);

      expect(error.kind, AppErrorKind.api);
      expect(error.code, 'demo_mode_read_only');
      expect(error.statusCode, 403);
    });

    test('429 daily_limit_reached', () async {
      final error = await refusedWith(_limit);

      expect(error.kind, AppErrorKind.api);
      expect(error.code, 'daily_limit_reached');
      expect(error.statusCode, 429);
      expect(error.details, isEmpty);
    });

    test('422 with the detail type in_future', () async {
      final error = await refusedWith(_inFuture);

      expect(error.kind, AppErrorKind.api);
      expect(error.code, 'validation_error');
      expect(error.statusCode, 422);
      expect(error.details.single.type, 'in_future');
      expect(error.details.single.loc, ['body', 'observed_at']);
    });

    test('422 with the detail type too_old', () async {
      final error = await refusedWith(_tooOld);

      expect(error.code, 'validation_error');
      expect(error.statusCode, 422);
      expect(error.details.single.type, 'too_old');
    });
  });

  group('T10R-26 (client) a report is never cached and never queued', () {
    test('after a stored report the key-value store is empty', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply('POST', '/observations', 201, sampleBody(_registered));

      // Rule (contract RP10-8, RP10-9): never cached.
      await h.api.send(_request);

      expect(h.keyValues.values, isEmpty);
    });

    test(
      'after a failed send nothing is kept and nothing is sent again',
      () async {
        final h = _Harness();
        await h.storeTokens();
        final secureBefore = Map<String, String>.of(h.secure.values);
        h.http.fail('POST', '/observations');

        // Rule (contract RP10-9): no automatic retry, no queue.
        final error = await _errorOf(h.api.send(_request));

        expect(error.kind, AppErrorKind.network);
        expect(h.http.requests.length, 1);
        expect(h.keyValues.values, isEmpty);
        // The secure store holds the token entries only, unchanged.
        expect(h.secure.values, secureBefore);
      },
    );
  });
}
