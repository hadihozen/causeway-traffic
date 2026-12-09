// JourneyApi through the real ApiClient on the fake HTTP adapter
// (docs/ui_simplify_proposal.md, sections 3 and 5.3; test FA-03). No network
// (TST9-1).
//
// MADEUP_SHAPE__journey_* were written by hand in the shape of the contract:
// every value in them is MADE-UP. The tokens of these tests are MADE-UP too.

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/services/api_client.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/journey_api.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

const JourneyPlanRequest _request = JourneyPlanRequest(
  crossing: 'CAUSEWAY',
  direction: 'SG_TO_MY',
  travelMode: 'car',
  departureTime: null,
);

class _Harness {
  _Harness() {
    client = ApiClient(
      config: ApiConfig.parse('http://10.0.2.2:8011'),
      tokens: tokens,
      events: AuthEvents(),
      cache: ResponseCache(keyValues),
      clock: clock,
      adapter: http,
    );
    api = JourneyApi(client);
  }

  final FakeHttpAdapter http = FakeHttpAdapter();
  final FakeClock clock = FakeClock(kJourneyNow);
  final MemorySecureStore secure = MemorySecureStore();
  final MemoryKeyValueStore keyValues = MemoryKeyValueStore();
  late final TokenStorage tokens = TokenStorage(secure);
  late final ApiClient client;
  late final JourneyApi api;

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
  group('FA-03 JourneyApi', () {
    test('estimate: GET /journey/estimate with the three query names, no '
        'token, the normal timeout', () async {
      final h = _Harness();
      h.http.reply(
        'GET',
        '/journey/estimate',
        200,
        sampleBody(kJourneyEstimateReal),
      );

      final answer = await h.api.estimate(
        crossing: 'CAUSEWAY',
        direction: 'SG_TO_MY',
        travelMode: 'car',
      );

      final request = h.http.requests.single;
      expect(request.method, 'GET');
      expect(request.uri.path, '/api/v1/journey/estimate');
      // Rule (contract 3.1): exactly crossing, direction, travel_mode.
      expect(request.uri.queryParameters, {
        'crossing': 'CAUSEWAY',
        'direction': 'SG_TO_MY',
        'travel_mode': 'car',
      });
      expect(request.headers['Authorization'], isNull);
      expect(request.receiveTimeout, ApiTimeouts.receive);
      expect(answer.isOld, isFalse);
      expect(answer.receivedAt, kJourneyNow);
      expect(answer.data.crossing, 'CAUSEWAY');
      expect(answer.data.legs, hasLength(2));
    });

    test('context: GET /journey/context without a query', () async {
      final h = _Harness();
      h.http.reply(
        'GET',
        '/journey/context',
        200,
        sampleBody(kJourneyContextReal),
      );

      final answer = await h.api.context();

      final request = h.http.requests.single;
      expect(request.method, 'GET');
      expect(request.uri.path, '/api/v1/journey/context');
      expect(request.uri.queryParameters, isEmpty);
      expect(request.headers['Authorization'], isNull);
      expect(answer.data.localDate, '2026-12-09');
    });

    test('analytics: GET /journey/analytics with the three query names and '
        'the longer timeout', () async {
      final h = _Harness();
      h.http.reply(
        'GET',
        '/journey/analytics',
        200,
        sampleBody(kJourneyWaitsObserved),
      );

      final answer = await h.api.analytics(
        crossing: 'SECOND_LINK',
        direction: 'MY_TO_SG',
        travelMode: 'motorcycle',
      );

      final request = h.http.requests.single;
      expect(request.method, 'GET');
      expect(request.uri.path, '/api/v1/journey/analytics');
      expect(request.uri.queryParameters, {
        'crossing': 'SECOND_LINK',
        'direction': 'MY_TO_SG',
        'travel_mode': 'motorcycle',
      });
      // Rule (contract 5.3): analytics may take longer, like /analytics.
      expect(request.receiveTimeout, ApiTimeouts.analyticsReceive);
      expect(ApiTimeouts.analyticsReceive, greaterThan(ApiTimeouts.receive));
      expect(answer.data.displayBasis, 'observed_waits');
    });

    test('plan: POST /journey/plan with the bearer header and the four '
        'keys; the answer is live', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply('POST', '/journey/plan', 200, sampleBody(kJourneyPlanReal));

      final answer = await h.api.plan(_request);

      final request = h.http.requests.single;
      expect(request.method, 'POST');
      expect(
        request.uri.toString(),
        'http://10.0.2.2:8011/api/v1/journey/plan',
      );
      expect(request.headers['Authorization'], 'Bearer madeup_access_1');
      expect(request.data, {
        'crossing': 'CAUSEWAY',
        'direction': 'SG_TO_MY',
        'travel_mode': 'car',
        'departure_time': null,
      });
      expect(answer.isOld, isFalse);
      expect(answer.receivedAt, kJourneyNow);
      expect(answer.data.planId, 41);
    });

    test('plan: without a stored token nothing is sent', () async {
      final h = _Harness();

      // Rule (contract 3.4): the plan needs the token.
      final error = await _errorOf(h.api.plan(_request));

      expect(error.kind, AppErrorKind.signedOut);
      expect(h.http.requests, isEmpty);
    });

    test('plan: a failed request is an error, never an older plan', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply('POST', '/journey/plan', 200, sampleBody(kJourneyPlanReal));
      await h.api.plan(_request);
      h.http.fail('POST', '/journey/plan');

      // Rule: a personal answer is never cached.
      final error = await _errorOf(h.api.plan(_request));

      expect(error.kind, AppErrorKind.network);
    });

    test('plan: a 422 keeps its code', () async {
      final h = _Harness();
      await h.storeTokens();
      // MADE-UP error body in the API's error envelope.
      h.http.reply('POST', '/journey/plan', 422, {
        'error': {
          'code': 'validation_error',
          'message': 'MADEUP_MESSAGE',
          'details': <Object>[],
        },
      });

      final error = await _errorOf(h.api.plan(_request));

      expect(error.statusCode, 422);
      expect(error.code, 'validation_error');
    });

    test(
      'estimate: an answer that does not fit the model is bad_response',
      () async {
        final h = _Harness();
        // MADE-UP body: the sample without its legs.
        h.http.reply(
          'GET',
          '/journey/estimate',
          200,
          editedSample(kJourneyEstimateReal, (b) => b.remove('legs')),
        );

        final error = await _errorOf(
          h.api.estimate(
            crossing: 'CAUSEWAY',
            direction: 'SG_TO_MY',
            travelMode: 'car',
          ),
        );

        expect(error.code, 'bad_response');
      },
    );

    test('each selection has its own saved answer: a failed request never '
        'returns the answer of another journey', () async {
      final h = _Harness();
      h.http.reply(
        'GET',
        '/journey/estimate',
        200,
        sampleBody(kJourneyEstimateDemo),
      );
      await h.api.estimate(
        crossing: 'CAUSEWAY',
        direction: 'SG_TO_MY',
        travelMode: 'car',
      );

      // Another journey, connection lost: an error, not the saved answer
      // of Woodlands and BSI.
      h.http.fail('GET', '/journey/estimate');
      final error = await _errorOf(
        h.api.estimate(
          crossing: 'SECOND_LINK',
          direction: 'SG_TO_MY',
          travelMode: 'car',
        ),
      );
      expect(error.kind, AppErrorKind.network);

      // The same journey, connection lost: its own answer, marked old.
      h.clock.advance(const Duration(minutes: 5));
      h.http.fail('GET', '/journey/estimate');
      final old = await h.api.estimate(
        crossing: 'CAUSEWAY',
        direction: 'SG_TO_MY',
        travelMode: 'car',
      );
      expect(old.isOld, isTrue);
      expect(old.receivedAt, kJourneyNow);
      expect(old.data.crossing, 'CAUSEWAY');
      expect(old.data.legs.first.horizons.first.predictedWaitMinutes, 16.6);
    });
  });
}
