// The one error type: user texts and the old-answer rule (contract 4.3,
// tests T9F-12 and T9F-14).

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/clock.dart';
import 'package:causeway_traffic/services/api_client.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

AppError _api(
  String code, {
  int? status,
  List<ErrorDetail> details = const [],
}) => AppError(
  kind: AppErrorKind.api,
  code: code,
  statusCode: status,
  details: details,
);

/// An ApiClient on the fake adapter (no network).
(ApiClient, FakeHttpAdapter) _client() {
  final http = FakeHttpAdapter();
  final Clock clock = FakeClock(kTestNow);
  final client = ApiClient(
    config: ApiConfig.parse('http://10.0.2.2:8011'),
    tokens: TokenStorage(MemorySecureStore()),
    events: AuthEvents(),
    cache: ResponseCache(MemoryKeyValueStore()),
    clock: clock,
    adapter: http,
  );
  return (client, http);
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
  group('T9F-12 userMessage', () {
    test('exact texts by code', () {
      // Rule (contract AE9-3): the text is chosen by code only.
      expect(
        _api('invalid_credentials', status: 401).userMessage,
        'The e-mail or password is not correct.',
      );
      expect(
        kNetworkError.userMessage,
        'Cannot reach the server. Check the connection and that the server is running.',
      );
      expect(
        const AppError(kind: AppErrorKind.timeout, code: 'timeout').userMessage,
        'The server took too long to answer. Try again.',
      );
      expect(
        _api('database_unavailable', status: 503).userMessage,
        'The server cannot reach its database right now. Try again in a minute.',
      );
      expect(
        _api(
          'validation_error',
          status: 422,
          details: const [
            ErrorDetail(
              loc: ['body', 'password'],
              msg: 'String should have at least 8 characters',
              type: 'string_too_short',
            ),
          ],
        ).userMessage,
        'Some values are not valid: String should have at least 8 characters',
      );
      expect(
        _api('validation_error', status: 422).userMessage,
        'Some values are not valid.',
      );
      expect(
        _api('madeup_code', status: 400).userMessage,
        'The request failed.',
      );
    });

    test('the backend message is never shown', () {
      const error = AppError(
        kind: AppErrorKind.api,
        code: 'not_found',
        statusCode: 404,
        message: 'madeup backend message',
      );
      // Rule (contract AE9-3, AE9-5): `message` is never the user text.
      expect(error.userMessage, 'Not found.');
    });

    test('the other local codes', () {
      // Rule (contract AE9-3, AE9-6): texts of the local codes.
      expect(
        const AppError(
          kind: AppErrorKind.badResponse,
          code: 'bad_response',
        ).userMessage,
        'The server sent an answer the app cannot read.',
      );
      expect(AppError.signedOut.userMessage, 'You are not signed in.');
      expect(
        const AppError(
          kind: AppErrorKind.storage,
          code: 'storage_error',
        ).userMessage,
        'The app could not save your sign-in on this phone.',
      );
      expect(
        _api('token_expired', status: 401).userMessage,
        'Your session has ended. Please sign in again.',
      );
      expect(
        _api('daily_limit_reached', status: 429).userMessage,
        'The daily limit of stored travel plans for this account has been reached. Try again tomorrow.',
      );
      expect(
        _api('email_already_registered', status: 409).userMessage,
        'This e-mail address is already registered.',
      );
    });
  });

  group('T9F-14 allowsOldAnswer', () {
    test('true for network, timeout, 5xx, a parse failure and unexpected', () {
      final errors = <AppError>[
        kNetworkError,
        const AppError(kind: AppErrorKind.timeout, code: 'timeout'),
        _api('database_unavailable', status: 503),
        _api('internal_error', status: 500),
        const AppError(
          kind: AppErrorKind.badResponse,
          code: 'bad_response',
          statusCode: 500,
        ),
        const AppError(
          kind: AppErrorKind.badResponse,
          code: 'bad_response',
          statusCode: 200,
        ),
        const AppError(kind: AppErrorKind.badResponse, code: 'unexpected'),
      ];
      // Rule (contract AE9-4): these may show the last good answer.
      final values = errors.map((e) => e.allowsOldAnswer).toList();
      expect(values, everyElement(isTrue));
    });

    test('false for 4xx, cancelled, signed out and storage', () {
      final errors = <AppError>[
        _api('token_expired', status: 401),
        _api('not_found', status: 404),
        _api('validation_error', status: 422),
        _api('daily_limit_reached', status: 429),
        const AppError(
          kind: AppErrorKind.badResponse,
          code: 'bad_response',
          statusCode: 404,
        ),
        const AppError(kind: AppErrorKind.cancelled, code: 'cancelled'),
        AppError.signedOut,
        const AppError(kind: AppErrorKind.storage, code: 'storage_error'),
      ];
      // Rule (contract AE9-4): these never show an old answer.
      final values = errors.map((e) => e.allowsOldAnswer).toList();
      expect(values, everyElement(isFalse));
    });

    test('a plain-text 500 through the client allows an old answer', () async {
      final (client, http) = _client();
      http.reply('GET', '/traffic/current', 500, 'madeup plain text failure');
      // Rule (contract AE9-2, AE9-4): a non-API 500 is bad_response, true.
      final error = await _errorOf(client.getJson('/traffic/current'));
      expect(error.kind, AppErrorKind.badResponse);
      expect(error.code, 'bad_response');
      expect(error.statusCode, 500);
      expect(error.allowsOldAnswer, isTrue);
    });

    test('a plain-text 404 through the client does not', () async {
      final (client, http) = _client();
      http.reply('GET', '/traffic/current', 404, 'madeup plain text not found');
      // Rule (contract AE9-4): any 400 to 499 is false, whatever the kind.
      final error = await _errorOf(client.getJson('/traffic/current'));
      expect(error.kind, AppErrorKind.badResponse);
      expect(error.statusCode, 404);
      expect(error.allowsOldAnswer, isFalse);
    });
  });
}
