import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/clock.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/auth_interceptor.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show kReleaseMode;

/// Whether a request carries the access token (contract AC9-4).
enum AuthMode {
  /// No Authorization header.
  none,

  /// The access token is sent; with no stored token the call fails with
  /// AppError.signedOut before anything is sent.
  required,

  /// The access token is sent when one is stored.
  ifAvailable,
}

/// The one API client of the app (contract AC9-1 to AC9-4, CA9-3).
///
/// Every failure is thrown as an AppError. Nothing about a request (URL,
/// headers, body) is logged anywhere (hard rule 7).
class ApiClient {
  ApiClient({
    required ApiConfig config,
    required TokenStorage tokens,
    required AuthEvents events,
    required this._cache, // named `cache:` for the caller
    required this._clock, // named `clock:` for the caller
    HttpClientAdapter? adapter, // tests pass a fake adapter (TST9-4)
    this.refuseNonProductionData = kReleaseMode,
  }) : _config = config,
       _tokens = tokens {
    final options = BaseOptions(
      baseUrl: config.apiBase,
      connectTimeout: ApiTimeouts.connect,
      sendTimeout: ApiTimeouts.send,
      receiveTimeout: ApiTimeouts.receive,
      responseType: ResponseType.json,
      headers: <String, Object?>{'Accept': 'application/json'},
    );
    _dio = Dio(options);
    _refreshDio = Dio(options.copyWith());
    if (adapter != null) {
      _dio.httpClientAdapter = adapter;
      _refreshDio.httpClientAdapter = adapter;
    }
    _auth = AuthInterceptor(
      tokens: tokens,
      events: events,
      dio: _dio,
      refreshDio: _refreshDio,
    );
    _dio.interceptors.add(_auth);
  }

  final ApiConfig _config;
  final TokenStorage _tokens;
  final ResponseCache _cache;
  final Clock _clock;
  late final Dio _dio;

  /// The Dio of POST /auth/refresh only (no interceptor), closed with _dio.
  late final Dio _refreshDio;
  late final AuthInterceptor _auth;

  /// True in a release build (Phase 12, contract A2): every JSON answer of a
  /// server that is not a production server, or that carries synthetic
  /// data, is refused with the code non_production_refused before it is
  /// returned or cached. Debug, profile and `flutter test` keep showing
  /// demonstration and test-mode answers.
  final bool refuseNonProductionData;

  /// The API this client talks to.
  ApiConfig get config => _config;

  /// The clock used for `Fetched.receivedAt`.
  Clock get clock => _clock;

  Future<Map<String, dynamic>> getJson(
    String path, {
    Map<String, Object?>? query,
    AuthMode auth = AuthMode.none,
    Duration? receiveTimeout,
  }) {
    return _send(
      auth,
      () => _dio.get<Object?>(
        path,
        queryParameters: _withoutNulls(query),
        options: _options(auth, receiveTimeout: receiveTimeout),
      ),
    );
  }

  Future<Map<String, dynamic>> postJson(
    String path, {
    Object? body,
    AuthMode auth = AuthMode.none,
  }) {
    return _send(
      auth,
      () => _dio.post<Object?>(
        path,
        data: body,
        options: _options(auth, json: body != null),
      ),
    );
  }

  /// Like postJson, but the HTTP status of the answer is returned with the
  /// body (Phase 10 contract 3.3). POST /observations answers 201 for a new
  /// report and 200 for one that was already stored, with the same body, so
  /// the status is the only way to tell them apart.
  Future<({int statusCode, Map<String, dynamic> body})> postJsonWithStatus(
    String path, {
    Object? body,
    AuthMode auth = AuthMode.none,
  }) {
    return _sendWithStatus(
      auth,
      () => _dio.post<Object?>(
        path,
        data: body,
        options: _options(auth, json: body != null),
      ),
    );
  }

  Future<Map<String, dynamic>> putJson(
    String path, {
    required Object body,
    AuthMode auth = AuthMode.required,
  }) {
    return _send(
      auth,
      () => _dio.put<Object?>(
        path,
        data: body,
        options: _options(auth, json: true),
      ),
    );
  }

  /// For answers without a body (204). The body is never decoded (trap T12).
  Future<void> postNoContent(
    String path, {
    Object? body,
    Duration? receiveTimeout,
  }) async {
    try {
      await _dio.post<Object?>(
        path,
        data: body,
        options: _options(
          AuthMode.none,
          json: body != null,
          receiveTimeout: receiveTimeout,
          plain: true,
        ),
      );
    } on DioException catch (error) {
      throw appErrorFromDio(error);
    }
  }

  /// GET with the last-good-answer cache (section 4.6, CA9-3).
  ///
  /// A live answer is stored and returned with the clock time. When the
  /// request fails with an error that allows an old answer, the cached
  /// answer is returned with its own receive time and `oldBecause` set, so
  /// it is never shown as current. Otherwise the error is thrown.
  Future<Fetched<T>> getCached<T>(
    String path, {
    Map<String, Object?>? query,
    required T Function(Map<String, dynamic>) parse,
    Duration? receiveTimeout,
  }) async {
    final key = ResponseCache.keyFor(_config, path, query);
    AppError failure;
    try {
      final body = await getJson(
        path,
        query: query,
        receiveTimeout: receiveTimeout,
      );
      final data = parseAnswer(body, parse);
      final receivedAt = _clock.nowUtc();
      try {
        await _cache.put(key, body, receivedAt);
      } catch (_) {
        // A full or broken cache never turns a good answer into an error.
      }
      return Fetched(data: data, receivedAt: receivedAt);
    } catch (error) {
      failure = asAppError(error);
    }
    if (!failure.allowsOldAnswer) {
      throw failure;
    }
    final CachedJson? cached;
    try {
      cached = await _cache.get(key);
    } catch (_) {
      throw failure;
    }
    if (cached == null) {
      throw failure;
    }
    final T data;
    try {
      data = parse(cached.body);
    } catch (_) {
      try {
        await _cache.remove(key);
      } catch (_) {
        // Ignored: the entry is simply not used.
      }
      throw failure;
    }
    return Fetched(
      data: data,
      receivedAt: cached.receivedAt,
      oldBecause: failure,
    );
  }

  /// Completes when no token refresh is running (AuthInterceptor.idle(),
  /// AU9-5a).
  Future<void> refreshIdle() => _auth.idle();

  /// Closes the connections of both Dio objects (called when the provider
  /// is disposed).
  void close() {
    _dio.close(force: true);
    _refreshDio.close(force: true);
  }

  Future<Map<String, dynamic>> _send(
    AuthMode auth,
    Future<Response<Object?>> Function() call,
  ) async {
    final response = await _sendRaw(auth, call);
    final Object? data = response.data;
    if (data is Map<String, dynamic>) {
      _checkProduction(data, response.statusCode);
      return data;
    }
    throw AppError(
      kind: AppErrorKind.badResponse,
      code: 'bad_response',
      statusCode: response.statusCode,
    );
  }

  /// _send with the HTTP status kept. An answer that is not a JSON object,
  /// or that has no status, is bad_response.
  Future<({int statusCode, Map<String, dynamic> body})> _sendWithStatus(
    AuthMode auth,
    Future<Response<Object?>> Function() call,
  ) async {
    final response = await _sendRaw(auth, call);
    final Object? data = response.data;
    final int? status = response.statusCode;
    if (data is Map<String, dynamic> && status != null) {
      _checkProduction(data, status);
      return (statusCode: status, body: data);
    }
    throw AppError(
      kind: AppErrorKind.badResponse,
      code: 'bad_response',
      statusCode: status,
    );
  }

  /// The one place a request is made: the signed-out check first, then the
  /// call; every failure becomes an AppError.
  Future<Response<Object?>> _sendRaw(
    AuthMode auth,
    Future<Response<Object?>> Function() call,
  ) async {
    if (auth == AuthMode.required && _tokens.current == null) {
      throw AppError.signedOut;
    }
    try {
      return await call();
    } on DioException catch (error) {
      throw appErrorFromDio(error);
    }
  }

  /// Throws non_production_refused when refuseNonProductionData is on and
  /// the answer is not from a production server (contract A2, 7.2). Only
  /// field names of the API schemas are read: a top-level demo_mode,
  /// database_mode or app_env, and data_source or training_data_source at
  /// any depth (up to _maxScanDepth).
  void _checkProduction(Map<String, dynamic> body, int? status) {
    if (!refuseNonProductionData) {
      return;
    }
    final refused =
        body['demo_mode'] == true ||
        (body.containsKey('database_mode') &&
            body['database_mode'] != 'real') ||
        (body.containsKey('app_env') && body['app_env'] != 'production') ||
        _hasSyntheticSource(body, 0);
    if (refused) {
      throw AppError(
        kind: AppErrorKind.badResponse,
        code: 'non_production_refused',
        statusCode: status,
      );
    }
  }

  static const int _maxScanDepth = 8;

  static bool _hasSyntheticSource(Object? value, int depth) {
    if (depth > _maxScanDepth) {
      return false;
    }
    if (value is Map) {
      for (final entry in value.entries) {
        if ((entry.key == 'data_source' ||
                entry.key == 'training_data_source') &&
            entry.value == 'synthetic') {
          return true;
        }
        if (_hasSyntheticSource(entry.value, depth + 1)) {
          return true;
        }
      }
    } else if (value is List) {
      for (final item in value) {
        if (_hasSyntheticSource(item, depth + 1)) {
          return true;
        }
      }
    }
    return false;
  }

  Options _options(
    AuthMode auth, {
    bool json = false,
    Duration? receiveTimeout,
    bool plain = false,
  }) {
    return Options(
      extra: <String, Object?>{AuthInterceptor.modeKey: auth},
      receiveTimeout: receiveTimeout,
      contentType: json ? Headers.jsonContentType : null,
      responseType: plain ? ResponseType.plain : null,
    );
  }

  static Map<String, Object?>? _withoutNulls(Map<String, Object?>? query) {
    if (query == null) {
      return null;
    }
    return <String, Object?>{
      for (final entry in query.entries)
        if (entry.value != null) entry.key: entry.value,
    };
  }
}
