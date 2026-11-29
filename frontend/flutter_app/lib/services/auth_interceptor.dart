import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/services/api_client.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:dio/dio.dart';

/// Adds the access token to requests and renews it without asking the user
/// (contract AU9-4 to AU9-9).
///
/// On a 401 for a request that carried a token, ONE shared refresh is sent
/// (POST /auth/refresh), the new tokens are stored (refresh token first) and
/// the request is sent again once. A refused refresh ends the session: the
/// interceptor emits AuthEvent.refreshRefused and the session controller
/// signs out.
class AuthInterceptor extends Interceptor {
  AuthInterceptor({
    // Private named parameters: the caller writes tokens:, events:, dio:
    // and refreshDio:.
    required this._tokens,
    required this._events,
    required this._dio,
    required this._refreshDio,
  });

  /// RequestOptions.extra key that holds the AuthMode of a request.
  static const String modeKey = 'auth_mode';

  /// RequestOptions.extra key set on the one retried request.
  static const String retriedKey = 'auth_retried';

  /// RequestOptions.extra key that holds the session number
  /// (TokenStorage.generation) of the token a request carried (AU9-13).
  static const String generationKey = 'auth_generation';

  static const String _header = 'Authorization';

  final TokenStorage _tokens;
  final AuthEvents _events;
  final Dio _dio;
  final Dio _refreshDio;

  /// The refresh that is running now, shared by every waiting request.
  Future<String?>? _running;

  @override
  void onRequest(RequestOptions options, RequestInterceptorHandler handler) {
    final Object? mode = options.extra[modeKey];
    if (mode == AuthMode.required || mode == AuthMode.ifAvailable) {
      final current = _tokens.current;
      if (current != null) {
        options.headers[_header] = 'Bearer ${current.accessToken}';
        options.extra[generationKey] = _tokens.generation;
      } else if (mode == AuthMode.required) {
        handler.reject(
          DioException(requestOptions: options, error: AppError.signedOut),
        );
        return;
      } else {
        options.headers.remove(_header);
      }
    }
    handler.next(options);
  }

  @override
  void onError(DioException err, ErrorInterceptorHandler handler) {
    unawaited(_onError(err, handler));
  }

  Future<void> _onError(
    DioException err,
    ErrorInterceptorHandler handler,
  ) async {
    final options = err.requestOptions;
    final Object? sentHeader = options.headers[_header];
    final shouldRefresh =
        err.response?.statusCode == 401 &&
        sentHeader is String &&
        options.extra[retriedKey] != true &&
        _tokens.current != null;
    if (!shouldRefresh) {
      handler.next(err);
      return;
    }
    if (options.extra[generationKey] != _tokens.generation) {
      // AU9-13: the user logged out or another account signed in while this
      // request was on its way. It is never sent again with the tokens of
      // the new session, and no refresh is started for it.
      handler.next(_failure(options, AppError.signedOut, err.response));
      return;
    }
    final sentToken = sentHeader.startsWith('Bearer ')
        ? sentHeader.substring('Bearer '.length)
        : sentHeader;

    final String? newAccess;
    try {
      final stored = _tokens.current;
      if (_running == null &&
          stored != null &&
          stored.accessToken != sentToken) {
        // Another refresh already finished: retry with the stored token.
        newAccess = stored.accessToken;
      } else {
        newAccess = await refreshOnce();
      }
    } catch (error) {
      handler.next(_failure(options, asAppError(error), err.response));
      return;
    }
    if (newAccess == null) {
      handler.next(_failure(options, AppError.signedOut, err.response));
      return;
    }

    final headers = Map<String, dynamic>.of(options.headers);
    headers[_header] = 'Bearer $newAccess';
    final extra = Map<String, dynamic>.of(options.extra);
    extra[retriedKey] = true;
    try {
      final response = await _dio.fetch<Object?>(
        options.copyWith(headers: headers, extra: extra),
      );
      handler.resolve(response);
    } on DioException catch (retryError) {
      handler.next(retryError);
    } catch (error) {
      handler.next(_failure(options, asAppError(error), null));
    }
  }

  /// Sends at most one POST /auth/refresh at a time (AU9-5). Every caller
  /// that arrives while a refresh runs gets the SAME future. Returns the new
  /// access token.
  Future<String?> refreshOnce() {
    final running = _running;
    if (running != null) {
      return running;
    }
    final completer = Completer<String?>();
    _running = completer.future;
    unawaited(
      _refresh()
          .then(completer.complete, onError: completer.completeError)
          .whenComplete(() => _running = null),
    );
    return completer.future;
  }

  /// Completes when no refresh is running (its errors are ignored, AU9-5a).
  Future<void> idle() {
    final running = _running;
    if (running == null) {
      return Future<void>.value();
    }
    return running.then((_) {}, onError: (Object _) {});
  }

  /// One refresh. Every effect (saving, the event) happens here once, never
  /// once per waiting request.
  Future<String?> _refresh() async {
    final before = _tokens.current;
    if (before == null) {
      throw AppError.signedOut;
    }
    final sentRefresh = before.refreshToken;
    final Response<Object?> response;
    try {
      response = await _refreshDio.post<Object?>(
        '/auth/refresh',
        data: <String, Object?>{'refresh_token': sentRefresh},
        options: Options(contentType: Headers.jsonContentType),
      );
    } on DioException catch (error) {
      if (_tokens.current?.refreshToken != sentRefresh) {
        // The user logged out or another account signed in meanwhile: the
        // answer belongs to an old session and is dropped (AU9-5a).
        throw AppError.signedOut;
      }
      final status = error.response?.statusCode;
      if (status == 401 || status == 422) {
        _events.emit(AuthEvent.refreshRefused);
        throw const AppError(
          kind: AppErrorKind.api,
          code: 'invalid_refresh_token',
          statusCode: 401,
        );
      }
      // Network, timeout or a server error: the tokens are kept (AU9-9).
      throw appErrorFromDio(error);
    }
    if (_tokens.current?.refreshToken != sentRefresh) {
      throw AppError.signedOut;
    }
    final Object? data = response.data;
    if (data is! Map<String, dynamic>) {
      throw AppError(
        kind: AppErrorKind.badResponse,
        code: 'bad_response',
        statusCode: response.statusCode,
      );
    }
    final pair = parseAnswer(data, TokenPair.fromJson);
    await _tokens.saveRefreshed(pair);
    if (_tokens.current?.refreshToken != pair.refreshToken) {
      throw AppError.signedOut;
    }
    return pair.accessToken;
  }

  static DioException _failure(
    RequestOptions options,
    AppError error,
    Response<Object?>? response,
  ) {
    return DioException(
      requestOptions: options,
      response: response,
      error: error,
    );
  }
}
