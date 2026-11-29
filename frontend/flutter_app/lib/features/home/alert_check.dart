import 'dart:async';

import 'package:causeway_traffic/core/clock.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/services/local_notifier.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

// Local alerts (contract NT9-4, NT9-5). The app checks for alerts only
// while Home is open, each time Home refreshes its data. Nothing runs in the
// background and the server sends no push message.

/// The time a shown alert is not shown again (NT9-5, 30 minutes (P)).
const Duration _repeatGap = Duration(minutes: 30);

/// Only these forecast steps count: "within the next hour" (NT9-4 (P)).
const Set<int> _countedHorizons = {30, 60};

/// One notification to show.
class AlertMessage {
  const AlertMessage({
    required this.key,
    required this.id,
    required this.title,
    required this.body,
    required this.payload,
  });

  /// `high|CODE|DIR` or `wait|CODE|DIR`, for example `high|WOODLANDS|SG_TO_MY`.
  final String key;

  /// high: 1000 + 10 * c + d; wait: 2000 + 10 * c + d.
  final int id;
  final String title;
  final String body;

  /// The route opened when the notification is tapped.
  final String payload;
}

/// The alerts that the forecasts of [predictions] raise for [settings]
/// (NT9-4). It only selects API values and compares a wait with the user's
/// threshold; it computes no figure.
List<AlertMessage> findAlerts({
  required PredictionsCurrent predictions,
  required NotificationSettings settings,
  Preferences? preferences,
}) {
  final preferredCode = preferences?.preferredCheckpointCode;
  final usualDirection = preferences?.usualDirection;
  final watchedDirections = usualDirection == null
      ? Directions.all
      : <String>[usualDirection];
  final threshold = settings.waitThresholdMinutes;
  final answerIsSynthetic = isSyntheticSource(predictions.dataSource);
  final messages = <AlertMessage>[];

  for (final checkpoint in predictions.checkpoints) {
    if (preferredCode != null && checkpoint.checkpointCode != preferredCode) {
      continue;
    }
    for (final direction in checkpoint.directions) {
      if (!watchedDirections.contains(direction.direction)) {
        continue;
      }
      if (direction.status != PredictionStatuses.ok) {
        continue;
      }
      final counted = direction.horizons
          .where(
            (h) =>
                !h.isObservation && _countedHorizons.contains(h.horizonMinutes),
          )
          .toList();

      if (settings.highCongestionEnabled) {
        final high = _firstWhereOrNull(
          counted,
          (h) =>
              h.congestionLevel == CongestionLevels.high ||
              h.congestionLevel == CongestionLevels.severe,
        );
        if (high != null) {
          messages.add(
            _highMessage(checkpoint, direction, high, answerIsSynthetic),
          );
        }
      }

      if (settings.waitThresholdEnabled && threshold != null) {
        final wait = _firstWhereOrNull(counted, (h) {
          final minutes = h.predictedWaitMinutes;
          return minutes != null && minutes >= threshold;
        });
        if (wait != null) {
          messages.add(
            _waitMessage(
              checkpoint,
              direction,
              wait,
              threshold,
              answerIsSynthetic,
            ),
          );
        }
      }
    }
  }
  return messages;
}

AlertMessage _highMessage(
  CheckpointPredictions checkpoint,
  DirectionPredictions direction,
  HorizonPrediction horizon,
  bool answerIsSynthetic,
) {
  final code = checkpoint.checkpointCode;
  final buffer = StringBuffer()
    ..write(
      '${directionLabel(direction.direction)}: '
      '${levelLabel(horizon.congestionLevel)} for '
      '${formatSg(horizon.targetTime)}. '
      'Confidence: ${confidenceLabel(horizon.confidenceLevel)}.',
    )
    ..write(_forecastMade(direction.generatedAt));
  if (direction.isPairedEstimate) {
    final source = direction.sourceCheckpoint;
    buffer.write(
      source == null
          ? ' Paired estimate.'
          : ' Paired estimate copied from $source.',
    );
  }
  buffer.write(_demoEnding(horizon, answerIsSynthetic));
  return AlertMessage(
    key: 'high|$code|${direction.direction}',
    id: 1000 + _idPart(code, direction.direction),
    title: 'High congestion: ${checkpoint.checkpointName}',
    body: buffer.toString(),
    payload: AppRoutes.checkpoint(code),
  );
}

AlertMessage _waitMessage(
  CheckpointPredictions checkpoint,
  DirectionPredictions direction,
  HorizonPrediction horizon,
  int threshold,
  bool answerIsSynthetic,
) {
  final code = checkpoint.checkpointCode;
  // The caller only passes a horizon whose wait is non-null.
  final minutes = horizon.predictedWaitMinutes!;
  final body =
      '${directionLabel(direction.direction)}: car waiting time '
      '${formatMinutes(minutes)} for ${formatSg(horizon.targetTime)}, '
      'at or above your $threshold min alert. '
      'Confidence: ${confidenceLabel(horizon.confidenceLevel)}.'
      '${_forecastMade(direction.generatedAt)}'
      '${_demoEnding(horizon, answerIsSynthetic)}';
  return AlertMessage(
    key: 'wait|$code|${direction.direction}',
    id: 2000 + _idPart(code, direction.direction),
    title: 'Long wait: ${checkpoint.checkpointName}',
    body: body,
    payload: AppRoutes.checkpoint(code),
  );
}

/// ' Forecast made <time>.', or nothing when the API gives no time.
String _forecastMade(DateTime? generatedAt) =>
    generatedAt == null ? '' : ' Forecast made ${formatSg(generatedAt)}.';

/// ' Demonstration data - not real traffic.' for synthetic data.
String _demoEnding(HorizonPrediction horizon, bool answerIsSynthetic) =>
    (answerIsSynthetic || isSyntheticSource(horizon.dataSource))
    ? ' ${AppTexts.demoNotice}.'
    : '';

/// 10 * c + d of the notification id (NT9-4).
int _idPart(String code, String direction) {
  final index = kCheckpointCodes.indexOf(code);
  final c = index < 0 ? 9 : index;
  final d = switch (direction) {
    Directions.sgToMy => 0,
    Directions.myToSg => 1,
    _ => 2,
  };
  return 10 * c + d;
}

T? _firstWhereOrNull<T>(List<T> items, bool Function(T) test) {
  for (final item in items) {
    if (test(item)) {
      return item;
    }
  }
  return null;
}

/// Shows the alerts of a Home refresh and keeps repeats away (NT9-5).
///
/// The memory of shown alerts is in RAM only: it is lost when the app
/// restarts or the session changes.
class AlertCheck {
  AlertCheck({required this._notifier, required this._clock});

  final LocalNotifier _notifier;
  final Clock _clock;

  /// The keys found by the previous counted run.
  Set<String> _previousKeys = <String>{};

  /// When each key was last shown.
  final Map<String, DateTime> _lastShown = <String, DateTime>{};

  /// Runs are done one at a time, so two refreshes never mix the memory.
  Future<int> _queue = Future<int>.value(0);

  /// Returns the number of notifications shown.
  Future<int> run({
    required Fetched<PredictionsCurrent> predictions,
    required NotificationSettings? settings,
    Preferences? preferences,
  }) {
    final next = _queue.then(
      (_) => _runOnce(
        predictions: predictions,
        settings: settings,
        preferences: preferences,
      ),
    );
    _queue = next.catchError((Object _) => 0);
    return next;
  }

  Future<int> _runOnce({
    required Fetched<PredictionsCurrent> predictions,
    required NotificationSettings? settings,
    Preferences? preferences,
  }) async {
    if (predictions.isOld || settings == null) {
      return 0;
    }
    if (!settings.highCongestionEnabled && !settings.waitThresholdEnabled) {
      return 0;
    }
    final bool permitted;
    try {
      permitted = await _notifier.isPermitted();
    } catch (_) {
      return 0;
    }
    if (!permitted) {
      return 0;
    }

    // A counted run: only these read or change the memory.
    final now = _clock.nowUtc();
    final messages = findAlerts(
      predictions: predictions.data,
      settings: settings,
      preferences: preferences,
    );
    final toShow = <AlertMessage>[];
    for (final message in messages) {
      if (_previousKeys.contains(message.key)) {
        continue;
      }
      final last = _lastShown[message.key];
      if (last != null && now.difference(last) < _repeatGap) {
        continue;
      }
      toShow.add(message);
    }
    _previousKeys = {for (final message in messages) message.key};

    var shown = 0;
    for (final message in toShow) {
      try {
        await _notifier.show(
          id: message.id,
          title: message.title,
          body: message.body,
          payload: message.payload,
        );
      } catch (_) {
        // The phone refused the notification; it is not counted as shown.
        continue;
      }
      _lastShown[message.key] = now;
      shown++;
    }
    return shown;
  }
}

/// One AlertCheck per session: it is rebuilt (and its memory lost) when the
/// session signs in or out.
final alertCheckProvider = Provider<AlertCheck>((ref) {
  ref.watch(sessionProvider.select((s) => s is SignedIn));
  return AlertCheck(
    notifier: ref.watch(localNotifierProvider),
    clock: ref.watch(clockProvider),
  );
});
