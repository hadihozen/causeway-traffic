import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';

// What a screen shows for one endpoint call (contract SCR9-8). One part per
// request, so one failed request does not blank the others. This is the
// public copy of the private classes of the old Home screen, plus reset()
// for a change of the journey selection.

/// The result of one endpoint call: an answer or the error it threw.
class RequestOutcome<T> {
  const RequestOutcome.answer(Fetched<T> this.fetched) : error = null;
  const RequestOutcome.failed(AppError this.error) : fetched = null;

  final Fetched<T>? fetched;
  final AppError? error;
}

/// Runs one call and keeps its error as an AppError (AE9-1a).
Future<RequestOutcome<T>> captureRequest<T>(
  Future<Fetched<T>> Function() call,
) async {
  try {
    return RequestOutcome<T>.answer(await call());
  } catch (error) {
    return RequestOutcome<T>.failed(asAppError(error));
  }
}

/// What the screen shows for one call.
class RequestPart<T> {
  Fetched<T>? shown;
  AppError? error;

  /// Nothing received yet and no error yet (the first load runs).
  bool get pending => shown == null && error == null;

  void apply(RequestOutcome<T> outcome) {
    final fetched = outcome.fetched;
    if (fetched != null) {
      shown = fetched;
      error = null;
      return;
    }
    final failure = outcome.error!;
    final previous = shown;
    if (failure.allowsOldAnswer && previous != null) {
      // Case 1: keep the previous answer of the same request, marked old,
      // with its own receive time.
      shown = Fetched<T>(
        data: previous.data,
        receivedAt: previous.receivedAt,
        oldBecause: failure,
      );
      error = null;
    } else {
      // Case 2: drop it and show the error.
      shown = null;
      error = failure;
    }
  }

  /// Forgets the answer and the error, so the screen shows its skeletons
  /// again. Called when the journey selection changes: an answer of another
  /// selection must never stay on screen, also not as "old data".
  void reset() {
    shown = null;
    error = null;
  }
}
