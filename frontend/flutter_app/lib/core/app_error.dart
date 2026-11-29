import 'package:dio/dio.dart';

// The one error type of the app (contract AE9-1 to AE9-6).
//
// The backend sends every error in one shape:
//   {"error": {"code": "...", "message": "...", "details": [...]}}
// The app decides only on `code`. The backend `message` is kept but never
// shown and never used to decide anything.

/// What kind of failure an AppError is.
enum AppErrorKind {
  /// The API answered with its error shape.
  api,

  /// No answer at all (server off, no network).
  network,

  /// The API took too long.
  timeout,

  /// An answer the app cannot read.
  badResponse,

  /// The request was cancelled.
  cancelled,

  /// A call that needs a sign-in was made while signed out.
  signedOut,

  /// The phone's secure storage failed.
  storage,
}

/// One item of the backend's `details` list (field problems of a 422).
class ErrorDetail {
  const ErrorDetail({required this.loc, required this.msg, required this.type});

  factory ErrorDetail.fromJson(Map<String, dynamic> json) {
    final Object? rawLoc = json['loc'];
    final loc = <Object>[];
    if (rawLoc is List<Object?>) {
      for (final part in rawLoc) {
        if (part is String || part is int) {
          loc.add(part!);
        }
      }
    }
    final Object? msg = json['msg'];
    final Object? type = json['type'];
    return ErrorDetail(
      loc: loc,
      msg: msg is String ? msg : '',
      type: type is String ? type : '',
    );
  }

  /// Strings and ints, as sent.
  final List<Object> loc;
  final String msg;
  final String type;
}

class AppError implements Exception {
  const AppError({
    required this.kind,
    required this.code,
    this.statusCode,
    this.message = '',
    this.details = const [],
  });

  /// The error used when a token-only call is made while no token is stored.
  static const AppError signedOut = AppError(
    kind: AppErrorKind.signedOut,
    code: 'signed_out',
  );

  final AppErrorKind kind;

  /// The backend code, or one of the local codes of AE9-6.
  final String code;

  /// HTTP status when there was an HTTP answer.
  final int? statusCode;

  /// The backend message; never decided on, never shown.
  final String message;

  final List<ErrorDetail> details;

  /// The text a screen shows (AE9-3). Chosen by `code` only.
  String get userMessage {
    switch (code) {
      case 'network_unreachable':
        return 'Cannot reach the server. Check the connection and that the server is running.';
      case 'timeout':
        return 'The server took too long to answer. Try again.';
      case 'bad_response':
        return 'The server sent an answer the app cannot read.';
      case 'cancelled':
        return 'The request was cancelled.';
      case 'signed_out':
        return 'You are not signed in.';
      case 'storage_error':
        return 'The app could not save your sign-in on this phone.';
      case 'not_authenticated':
      case 'invalid_token':
      case 'token_expired':
      case 'invalid_refresh_token':
        return 'Your session has ended. Please sign in again.';
      case 'account_inactive':
        return 'This account is not active.';
      case 'invalid_credentials':
        return 'The e-mail or password is not correct.';
      case 'email_already_registered':
        return 'This e-mail address is already registered.';
      case 'already_registered':
        return 'This account is already registered.';
      case 'not_found':
        return 'Not found.';
      case 'payload_too_large':
        return 'The request is too large.';
      case 'validation_error':
        if (details.isEmpty) {
          return 'Some values are not valid.';
        }
        return 'Some values are not valid: ${details.first.msg}';
      case 'daily_limit_reached':
        return 'The daily limit of stored travel plans for this account has been reached. Try again tomorrow.';
      case 'database_unavailable':
        return 'The server cannot reach its database right now. Try again in a minute.';
      case 'internal_error':
        return 'The server had a problem. Try again later.';
      case 'non_production_refused':
        return 'This server is not a production server (it shows demonstration or test data). A release build of the app does not show it.';
      case 'guest_not_allowed':
      case 'insufficient_role':
      case 'demo_mode_read_only':
      case 'observation_entry_closed':
        return 'This action is not allowed.';
      default:
        return 'The request failed.';
    }
  }

  /// True when a cached answer may be shown instead (AE9-4, CA9-3).
  bool get allowsOldAnswer {
    // A release build that refused a demo or test-mode answer shows the
    // error, never an older cached answer instead (contract A2).
    if (code == 'non_production_refused') {
      return false;
    }
    if (kind == AppErrorKind.cancelled ||
        kind == AppErrorKind.signedOut ||
        kind == AppErrorKind.storage) {
      return false;
    }
    final status = statusCode;
    if (status != null && status >= 400 && status <= 499) {
      return false;
    }
    if (kind == AppErrorKind.network || kind == AppErrorKind.timeout) {
      return true;
    }
    // kind api or badResponse.
    if (status == null) {
      return true;
    }
    return (status >= 200 && status <= 299) || status >= 500;
  }

  @override
  String toString() => 'AppError($code, status $statusCode)';
}

/// Maps a dio failure to an AppError (AE9-2).
AppError appErrorFromDio(DioException error) {
  final inner = error.error;
  if (inner is AppError) {
    return inner;
  }
  switch (error.type) {
    case DioExceptionType.connectionTimeout:
    case DioExceptionType.sendTimeout:
    case DioExceptionType.receiveTimeout:
    case DioExceptionType.transformTimeout:
      return const AppError(kind: AppErrorKind.timeout, code: 'timeout');
    case DioExceptionType.connectionError:
    case DioExceptionType.badCertificate:
    case DioExceptionType.unknown:
      return const AppError(
        kind: AppErrorKind.network,
        code: 'network_unreachable',
      );
    case DioExceptionType.cancel:
      return const AppError(kind: AppErrorKind.cancelled, code: 'cancelled');
    case DioExceptionType.badResponse:
      return _fromErrorBody(error.response);
  }
}

AppError _fromErrorBody(Response<Object?>? response) {
  final status = response?.statusCode;
  final Object? body = response?.data;
  if (body is Map<String, dynamic>) {
    final Object? inner = body['error'];
    if (inner is Map<String, dynamic>) {
      final Object? code = inner['code'];
      if (code is String && code.isNotEmpty) {
        final Object? message = inner['message'];
        final Object? rawDetails = inner['details'];
        final details = <ErrorDetail>[];
        if (rawDetails is List<Object?>) {
          for (final item in rawDetails) {
            if (item is Map<String, dynamic>) {
              details.add(ErrorDetail.fromJson(item));
            }
          }
        }
        return AppError(
          kind: AppErrorKind.api,
          code: code,
          statusCode: status,
          message: message is String ? message : '',
          details: details,
        );
      }
    }
  }
  return AppError(
    kind: AppErrorKind.badResponse,
    code: 'bad_response',
    statusCode: status,
  );
}

/// Parses an answer; a FormatException or TypeError becomes
/// AppError(kind: badResponse, code: 'bad_response', statusCode: 200).
T parseAnswer<T>(
  Map<String, dynamic> json,
  T Function(Map<String, dynamic>) parse,
) {
  try {
    return parse(json);
  } on FormatException {
    throw const AppError(
      kind: AppErrorKind.badResponse,
      code: 'bad_response',
      statusCode: 200,
    );
  } on TypeError {
    throw const AppError(
      kind: AppErrorKind.badResponse,
      code: 'bad_response',
      statusCode: 200,
    );
  }
}

/// Turns ANY caught object into an AppError: an AppError is returned as it
/// is; a DioException goes through appErrorFromDio; anything else
/// (TypeError, StateError, PlatformException, ...) becomes
/// AppError(kind: badResponse, code: 'unexpected').
AppError asAppError(Object error) {
  if (error is AppError) {
    return error;
  }
  if (error is DioException) {
    return appErrorFromDio(error);
  }
  return const AppError(kind: AppErrorKind.badResponse, code: 'unexpected');
}
