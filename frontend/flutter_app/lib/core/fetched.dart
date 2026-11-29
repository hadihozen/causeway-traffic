import 'package:causeway_traffic/core/app_error.dart';

/// One answer of the API together with the time the phone received it
/// (contract TF9-2).
///
/// An "old" answer is the last good answer of the same request, read from
/// the phone's cache because the request just made failed. It is never
/// shown as current.
class Fetched<T> {
  const Fetched({
    required this.data,
    required this.receivedAt,
    this.oldBecause,
  });

  final T data;

  /// Device clock (UTC) when this answer was received.
  final DateTime receivedAt;

  /// Non-null: an old answer, shown because this request failed.
  final AppError? oldBecause;

  bool get isOld => oldBecause != null;
}
