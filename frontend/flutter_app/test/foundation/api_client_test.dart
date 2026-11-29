// The API client and its error mapping, on the fake HTTP adapter (contract
// 4.3, tests T9F-11, T9F-13, T9F-15 to T9F-17). No network (TST9-1).

import 'dart:io';

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/analytics_models.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:causeway_traffic/services/analytics_api.dart';
import 'package:causeway_traffic/services/api_client.dart';
import 'package:causeway_traffic/services/auth_api.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/health_api.dart';
import 'package:causeway_traffic/services/planner_api.dart';
import 'package:causeway_traffic/services/predictions_api.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:causeway_traffic/services/traffic_api.dart';
import 'package:causeway_traffic/services/users_api.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

class _Harness {
  _Harness() {
    client = ApiClient(
      config: ApiConfig.parse('http://10.0.2.2:8011'),
      tokens: tokens,
      events: AuthEvents(),
      cache: ResponseCache(MemoryKeyValueStore()),
      clock: FakeClock(kTestNow),
      adapter: http,
    );
  }

  final FakeHttpAdapter http = FakeHttpAdapter();
  final MemorySecureStore secure = MemorySecureStore();
  late final TokenStorage tokens = TokenStorage(secure);
  late final ApiClient client;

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
  group('T9F-11 every 4xx err_ sample becomes an api AppError', () {
    final names =
        Directory('test/fixtures/api')
            .listSync()
            .whereType<File>()
            .map((f) => f.uri.pathSegments.last)
            .where((n) => n.contains('err_'))
            .toList()
          ..sort();

    test('there are err_ samples to replay', () {
      // Rule (contract TST9-6): the error samples were copied.
      expect(names.length, greaterThan(20));
    });

    for (final name in names) {
      final sample = sampleFile(name);
      final status = sample['status'] as int;
      if (status < 400 || status > 499) continue;
      test(name, () async {
        final h = _Harness();
        final body = sample['body'] as Map<String, dynamic>;
        h.http.reply('GET', '/madeup/replay', status, body);
        // Rule (contract AE9-2): the error shape gives kind api, the code
        // as sent and the HTTP status.
        final error = await _errorOf(h.client.getJson('/madeup/replay'));
        final inner = body['error'] as Map<String, dynamic>;
        expect(error.kind, AppErrorKind.api);
        expect(error.code, inner['code']);
        expect(error.statusCode, status);
        expect(
          error.details.length,
          (inner['details'] as List<dynamic>).length,
        );
      });
    }

    test('err_register_short_password_422 in detail', () async {
      final h = _Harness();
      h.http.reply(
        'POST',
        '/auth/register',
        422,
        sampleBody('EMPTY_TEST_DB__err_register_short_password_422'),
      );
      // Rule (contract AE9-2, AE9-1): details are read with their msg.
      final error = await _errorOf(
        AuthApi(h.client)
            .register(email: 'madeup_p9@example.com', password: 'short'),
      );
      expect(error.code, 'validation_error');
      expect(error.statusCode, 422);
      expect(
        error.details.first.msg,
        'String should have at least 8 characters',
      );
      expect(error.details.first.loc, ['body', 'password']);
      expect(
        error.userMessage,
        'Some values are not valid: String should have at least 8 characters',
      );
    });
  });

  group('T9F-13 transport and body failures', () {
    test('a connection failure is network_unreachable', () async {
      final h = _Harness();
      h.http.fail('GET', '/traffic/current');
      // Rule (contract AE9-2): connectionError -> network_unreachable.
      final error = await _errorOf(h.client.getJson('/traffic/current'));
      expect(error.kind, AppErrorKind.network);
      expect(error.code, 'network_unreachable');
      expect(error.statusCode, isNull);
    });

    test('a 500 with a plain-text body is bad_response 500', () async {
      final h = _Harness();
      h.http.reply('GET', '/traffic/current', 500, 'Internal Server Error');
      // Rule (contract AE9-2, AC9-3): a String error body is not the API's.
      final error = await _errorOf(h.client.getJson('/traffic/current'));
      expect(error.kind, AppErrorKind.badResponse);
      expect(error.code, 'bad_response');
      expect(error.statusCode, 500);
    });

    test('a 200 with a JSON list is bad_response', () async {
      final h = _Harness();
      h.http.reply('GET', '/traffic/current', 200, const ['madeup', 'list']);
      // Rule (contract AC9-3): a 2xx body that is not an object.
      final error = await _errorOf(h.client.getJson('/traffic/current'));
      expect(error.kind, AppErrorKind.badResponse);
      expect(error.code, 'bad_response');
    });

    test('a 200 with plain text is bad_response (never decoded)', () async {
      final h = _Harness();
      h.http.reply('GET', '/traffic/current', 200, '{"madeup": "json"}');
      // Rule (contract AC9-3): the client never decodes a String body.
      final error = await _errorOf(h.client.getJson('/traffic/current'));
      expect(error.code, 'bad_response');
    });

    test(
      'a 200 whose JSON does not fit the model is bad_response 200',
      () async {
        final h = _Harness();
        h.http.reply('GET', '/traffic/current', 200, const {'madeup': 1});
        // Rule (contract AE9-1 parseAnswer): a parse failure -> 200.
        final error = await _errorOf(TrafficApi(h.client).current());
        expect(error.code, 'bad_response');
        expect(error.statusCode, 200);
      },
    );
  });

  group('T9F-15 request shape', () {
    test('the path is under /api/v1 on the origin, JSON accepted', () async {
      final h = _Harness();
      h.http.reply(
        'GET',
        '/traffic/current',
        200,
        sampleBody('EMPTY_TEST_DB__traffic_current'),
      );
      // Rule (contract AC9-2): origin + /api/v1 + path, Accept JSON.
      await TrafficApi(h.client).current();
      final request = h.http.requests.single;
      expect(
        request.uri.toString(),
        'http://10.0.2.2:8011/api/v1/traffic/current',
      );
      expect(request.method, 'GET');
      expect(request.headers['Accept'], 'application/json');
    });

    test('query entries whose value is null are dropped', () async {
      final h = _Harness();
      h.http.reply(
        'GET',
        '/analytics/peak-hours',
        200,
        sampleBody('EMPTY_TEST_DB__analytics_peak_hours'),
      );
      // Rule (contract AC9-2, 4.7): null query entries are not sent.
      await AnalyticsApi(h.client)
          .fetch(AnalyticsKind.peakHours, direction: 'SG_TO_MY');
      final request = h.http.requests.single;
      expect(request.uri.path, '/api/v1/analytics/peak-hours');
      expect(request.uri.queryParameters, {'direction': 'SG_TO_MY'});
    });
  });

  group('T9F-16 auth modes', () {
    test('none sends no Authorization even with tokens stored', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply('GET', '/health', 200, sampleBody('EMPTY_TEST_DB__health'));
      // Rule (contract AC9-4): AuthMode.none.
      await h.client.getJson('/health');
      expect(h.http.requests.single.headers['Authorization'], isNull);
    });

    test('required sends the stored access token', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply(
        'GET',
        '/auth/me',
        200,
        sampleBody('EMPTY_TEST_DB__auth_me'),
      );
      // Rule (contract AC9-4): Bearer <access>.
      await AuthApi(h.client).me();
      expect(
        h.http.requests.single.headers['Authorization'],
        'Bearer madeup_access_1',
      );
    });

    test(
      'required without tokens throws signed_out and sends nothing',
      () async {
        final h = _Harness();
        // Rule (contract AC9-4): nothing is sent without a token.
        final error = await _errorOf(AuthApi(h.client).me());
        expect(error.code, 'signed_out');
        expect(error.kind, AppErrorKind.signedOut);
        expect(h.http.requests, isEmpty);
      },
    );

    test('ifAvailable without tokens sends no header', () async {
      final h = _Harness();
      h.http.reply(
        'POST',
        '/auth/register',
        201,
        editedSample('EMPTY_TEST_DB__auth_register_upgrade_guest', (b) {
          b['access_token'] = 'madeup_access_1';
          b['refresh_token'] = 'madeup_refresh_1';
        }),
      );
      // Rule (contract AC9-4): ifAvailable with no token.
      final pair = await AuthApi(
        h.client,
      ).register(email: 'madeup_p9@example.com', password: 'madeup_password_1');
      final request = h.http.requests.single;
      expect(request.headers['Authorization'], isNull);
      expect(request.data, {
        'email': 'madeup_p9@example.com',
        'password': 'madeup_password_1',
        'display_name': null,
      });
      expect(pair.accessToken, 'madeup_access_1');
    });

    test('ifAvailable with tokens sends the guest token', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply(
        'POST',
        '/auth/register',
        201,
        editedSample('EMPTY_TEST_DB__auth_register_upgrade_guest', (b) {
          b['access_token'] = 'madeup_access_2';
          b['refresh_token'] = 'madeup_refresh_2';
        }),
      );
      // Rule (contract AC9-4, 4.7): register upgrades the signed-in guest.
      await AuthApi(
        h.client,
      ).register(email: 'madeup_p9@example.com', password: 'madeup_password_1');
      expect(
        h.http.requests.single.headers['Authorization'],
        'Bearer madeup_access_1',
      );
    });
  });

  group('T10R-06 postJsonWithStatus (Phase 10)', () {
    const body = {'madeup': 1};

    test('signed out: AppError.signedOut and no request', () async {
      final h = _Harness();
      // Rule (contract 3.3): the same signed-out check as postJson.
      final error = await _errorOf(
        h.client.postJsonWithStatus(
          '/madeup/path',
          body: body,
          auth: AuthMode.required,
        ),
      );
      expect(error.kind, AppErrorKind.signedOut);
      expect(error.code, 'signed_out');
      expect(h.http.requests, isEmpty);
    });

    test('a body that is a list is bad_response', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply('POST', '/madeup/path', 201, const ['madeup', 'list']);
      // Rule (contract 3.3): a body that is not an object.
      final error = await _errorOf(
        h.client.postJsonWithStatus(
          '/madeup/path',
          body: body,
          auth: AuthMode.required,
        ),
      );
      expect(error.kind, AppErrorKind.badResponse);
      expect(error.code, 'bad_response');
      expect(error.statusCode, 201);
    });

    test('the status of the answer is returned with its body', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply('POST', '/madeup/path', 201, const {'madeup': 'new'});
      h.http.reply('POST', '/madeup/path', 200, const {'madeup': 'old'});
      // Rule (contract 3.3): 201 and 200 are told apart by the status.
      final first = await h.client.postJsonWithStatus(
        '/madeup/path',
        body: body,
        auth: AuthMode.required,
      );
      final second = await h.client.postJsonWithStatus(
        '/madeup/path',
        body: body,
        auth: AuthMode.required,
      );
      expect(first.statusCode, 201);
      expect(first.body, {'madeup': 'new'});
      expect(second.statusCode, 200);
      expect(second.body, {'madeup': 'old'});
      final request = h.http.requests.first;
      expect(request.method, 'POST');
      expect(request.data, body);
      expect(request.headers['Authorization'], 'Bearer madeup_access_1');
    });

    test('an error answer is an AppError, as in postJson', () async {
      final h = _Harness();
      await h.storeTokens();
      h.http.reply(
        'POST',
        '/madeup/path',
        403,
        sampleBody('EMPTY_TEST_DB__observations_post_as_guest'),
      );
      final error = await _errorOf(
        h.client.postJsonWithStatus(
          '/madeup/path',
          body: body,
          auth: AuthMode.required,
        ),
      );
      expect(error.kind, AppErrorKind.api);
      expect(error.code, 'observation_entry_closed');
      expect(error.statusCode, 403);
    });

    test(
      'without auth: no token is sent (the default, as in postJson)',
      () async {
        final h = _Harness();
        await h.storeTokens();
        h.http.reply('POST', '/madeup/path', 200, const {'madeup': 'x'});
        final answer = await h.client.postJsonWithStatus('/madeup/path');
        expect(answer.statusCode, 200);
        expect(h.http.requests.single.headers['Authorization'], isNull);
      },
    );
  });

  test('T9F-17 logout with a 204 and an empty body completes', () async {
    final h = _Harness();
    await h.storeTokens();
    h.http.reply('POST', '/auth/logout', 204, null);
    // Rule (contract AC9-3, trap T12): the 204 body is never decoded.
    await expectLater(AuthApi(h.client).logout('madeup_refresh_1'), completes);
    final request = h.http.requests.single;
    expect(request.data, {'refresh_token': 'madeup_refresh_1'});
    expect(request.headers['Authorization'], isNull);
  });

  test('PL9-5: a no_estimate answer of POST /planner/recommend is a normal '
      'answer through the real client, never an error', () async {
    final h = _Harness();
    await h.storeTokens();
    h.http.reply(
      'POST',
      '/planner/recommend',
      200,
      sampleBody(
        'EMPTY_TEST_DB__planner_recommend_SG_TO_MY_plus60_no_estimate',
      ),
    );
    // Rule (contract PL9-5): "no estimate available" is a normal answer.
    final fetched = await PlannerApi(h.client)
        .recommend(const PlanRequest(direction: 'SG_TO_MY'));
    expect(fetched.data.status, 'no_estimate');
    expect(fetched.data.recommendation, isNull);
    expect(fetched.isOld, isFalse);
    expect(fetched.receivedAt, kTestNow);
    expect(
      h.http.requests.single.headers['Authorization'],
      'Bearer madeup_access_1',
    );
  });
  group(
    'request shape of UsersApi, PredictionsApi, HealthApi (review fix9)',
    () {
      Future<_Harness> signedIn() async {
        final h = _Harness();
        await h.storeTokens();
        return h;
      }

      void expectOne(
        _Harness h,
        String method,
        String path, {
        required bool withToken,
      }) {
        final request = h.http.requests.single;
        expect(request.method, method);
        expect(request.uri.path, '/api/v1$path');
        expect(
          request.headers['Authorization'],
          withToken ? 'Bearer madeup_access_1' : isNull,
        );
      }

      test('GET and PUT /users/profile', () async {
        var h = await signedIn();
        h.http.reply(
          'GET',
          '/users/profile',
          200,
          sampleBody('EMPTY_TEST_DB__users_profile'),
        );
        await UsersApi(h.client).getProfile();
        expectOne(h, 'GET', '/users/profile', withToken: true);

        h = await signedIn();
        h.http.reply(
          'PUT',
          '/users/profile',
          200,
          sampleBody('EMPTY_TEST_DB__users_profile_put'),
        );
        await UsersApi(h.client).updateDisplayName('Madeup Name');
        expectOne(h, 'PUT', '/users/profile', withToken: true);
        expect(h.http.requests.single.data, {'display_name': 'Madeup Name'});
      });

      test('GET and PUT /users/preferences', () async {
        var h = await signedIn();
        h.http.reply(
          'GET',
          '/users/preferences',
          200,
          sampleBody('EMPTY_TEST_DB__users_preferences'),
        );
        final value = await UsersApi(h.client).getPreferences();
        expectOne(h, 'GET', '/users/preferences', withToken: true);

        h = await signedIn();
        h.http.reply(
          'PUT',
          '/users/preferences',
          200,
          sampleBody('EMPTY_TEST_DB__users_preferences_after_put'),
        );
        await UsersApi(h.client).putPreferences(value);
        expectOne(h, 'PUT', '/users/preferences', withToken: true);
        expect(h.http.requests.single.data, value.toUpdateJson());
      });

      test('GET and PUT /users/notification-settings', () async {
        var h = await signedIn();
        h.http.reply(
          'GET',
          '/users/notification-settings',
          200,
          sampleBody('EMPTY_TEST_DB__users_notification_settings'),
        );
        final value = await UsersApi(h.client).getNotificationSettings();
        expectOne(h, 'GET', '/users/notification-settings', withToken: true);

        h = await signedIn();
        h.http.reply(
          'PUT',
          '/users/notification-settings',
          200,
          sampleBody('EMPTY_TEST_DB__users_notification_settings_put'),
        );
        await UsersApi(h.client).putNotificationSettings(value);
        expectOne(h, 'PUT', '/users/notification-settings', withToken: true);
        expect(h.http.requests.single.data, value.toUpdateJson());
      });

      test('GET /predictions/current and /predictions/WOODLANDS', () async {
        var h = _Harness();
        h.http.reply(
          'GET',
          '/predictions/current',
          200,
          sampleBody('EMPTY_TEST_DB__predictions_current'),
        );
        final current = await PredictionsApi(h.client).current();
        expectOne(h, 'GET', '/predictions/current', withToken: false);
        expect(current.isOld, isFalse);

        h = _Harness();
        h.http.reply(
          'GET',
          '/predictions/WOODLANDS',
          200,
          sampleBody('EMPTY_TEST_DB__predictions_WOODLANDS'),
        );
        final one = await PredictionsApi(h.client).checkpoint('WOODLANDS');
        expectOne(h, 'GET', '/predictions/WOODLANDS', withToken: false);
        expect(one.data.checkpoint.checkpointCode, 'WOODLANDS');
      });

      test('GET /health sends no token', () async {
        final h = await signedIn();
        h.http.reply(
          'GET',
          '/health',
          200,
          sampleBody('EMPTY_TEST_DB__health'),
        );
        await HealthApi(h.client).health();
        expectOne(h, 'GET', '/health', withToken: false);
      });
    },
  );
}
