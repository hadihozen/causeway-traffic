import 'dart:async';

import 'package:causeway_traffic/core/journey.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

/// The journey the user chose: a vehicle, a direction and a crossing. The
/// three new screens (Home, Analytics, Planner) share it.
@immutable
class JourneySelection {
  const JourneySelection({
    required this.travelMode,
    required this.direction,
    required this.crossing,
  });

  /// 'car' | 'motorcycle' | 'bus'
  final String travelMode;

  /// 'SG_TO_MY' | 'MY_TO_SG'
  final String direction;

  /// 'CAUSEWAY' | 'SECOND_LINK'
  final String crossing;

  JourneySelection copyWith({
    String? travelMode,
    String? direction,
    String? crossing,
  }) => JourneySelection(
    travelMode: travelMode ?? this.travelMode,
    direction: direction ?? this.direction,
    crossing: crossing ?? this.crossing,
  );

  /// True when an API answer echoes exactly this selection. A screen shows
  /// an answer only then (the selection rule): never the figures of another
  /// journey.
  bool matches({
    required String crossing,
    required String direction,
    required String travelMode,
  }) =>
      crossing == this.crossing &&
      direction == this.direction &&
      travelMode == this.travelMode;

  @override
  bool operator ==(Object other) =>
      other is JourneySelection &&
      other.travelMode == travelMode &&
      other.direction == direction &&
      other.crossing == crossing;

  @override
  int get hashCode => Object.hash(travelMode, direction, crossing);

  @override
  String toString() => 'JourneySelection($travelMode, $direction, $crossing)';
}

/// The shared selection and whether the user ever stored one.
@immutable
class JourneySelectionState {
  const JourneySelectionState({required this.value, required this.isStored});

  /// The stored value, or the default when nothing is stored.
  final JourneySelection value;

  /// False on first run: the selection panel then opens expanded.
  final bool isStored;
}

/// The key of the saved selection in the plain key-value store. It holds
/// three codes (vehicle, direction, crossing): a display choice, never
/// personal data.
const String kJourneySelectionKey = 'ui.journey_selection';

/// The selection of a first run.
const JourneySelection kDefaultJourneySelection = JourneySelection(
  travelMode: 'car',
  direction: 'SG_TO_MY',
  crossing: 'CAUSEWAY',
);

/// The stored form: 'travelMode|direction|crossing', for example
/// 'car|SG_TO_MY|CAUSEWAY'.
String encodeJourneySelection(JourneySelection value) =>
    '${value.travelMode}|${value.direction}|${value.crossing}';

/// The selection of a stored text, or null when the text is not three known
/// codes.
JourneySelection? decodeJourneySelection(String? text) {
  if (text == null) {
    return null;
  }
  final parts = text.split('|');
  if (parts.length != 3 ||
      !kJourneyTravelModes.contains(parts[0]) ||
      !Directions.all.contains(parts[1]) ||
      !Crossings.all.contains(parts[2])) {
    return null;
  }
  return JourneySelection(
    travelMode: parts[0],
    direction: parts[1],
    crossing: parts[2],
  );
}

/// The first journey from the travel answers of onboarding: the usual
/// direction and the crossing of the preferred checkpoint. An answer that
/// was not given (or is not a known code) keeps the default, and so does the
/// vehicle, which onboarding does not ask. Null when neither answer names a
/// journey: then there is nothing to store.
JourneySelection? journeySelectionFromAnswers({
  required String? usualDirection,
  required String? preferredCheckpointCode,
}) {
  final direction = Directions.all.contains(usualDirection)
      ? usualDirection
      : null;
  final crossing = kCheckpointCodes.contains(preferredCheckpointCode)
      ? crossingOfCheckpoint(preferredCheckpointCode!)
      : null;
  if (direction == null && crossing == null) {
    return null;
  }
  return kDefaultJourneySelection.copyWith(
    direction: direction,
    crossing: crossing,
  );
}

/// The shared journey selection. It is null until the store has been read:
/// a screen sends no journey request while it is null and shows its
/// skeletons, so the first request is never made for the default journey
/// while a saved one is about to arrive.
final journeySelectionProvider =
    NotifierProvider<JourneySelectionSetting, JourneySelectionState?>(
      JourneySelectionSetting.new,
    );

class JourneySelectionSetting extends Notifier<JourneySelectionState?> {
  /// True once set() was called: a slow read of the store must not replace
  /// a choice the user has just made.
  bool _chosen = false;

  @override
  JourneySelectionState? build() {
    _chosen = false;
    unawaited(_load());
    return null;
  }

  Future<void> _load() async {
    JourneySelection? saved;
    try {
      saved = decodeJourneySelection(
        await ref.read(keyValueStoreProvider).getString(kJourneySelectionKey),
      );
    } catch (_) {
      // The store cannot be read: the default is used, as on a first run.
    }
    if (!ref.mounted || _chosen) {
      return;
    }
    state = JourneySelectionState(
      value: saved ?? kDefaultJourneySelection,
      isStored: saved != null,
    );
  }

  /// The state changes first (isStored true), then the value is saved. A
  /// failed save is ignored: the choice still applies for this run.
  Future<void> set(JourneySelection value) async {
    _chosen = true;
    state = JourneySelectionState(value: value, isStored: true);
    try {
      await ref
          .read(keyValueStoreProvider)
          .setString(kJourneySelectionKey, encodeJourneySelection(value));
    } catch (_) {
      // Not saved: the choice still applies for this run.
    }
  }

  /// First-run onboarding saved the travel answers (not the edit page
  /// Profile > Travel preferences): they become the stored selection, but
  /// only when no selection is stored yet. A journey the user chose (in
  /// this run or an earlier one) is never replaced. It makes no network
  /// call. Returns true when the selection was stored from the answers.
  Future<bool> seedFromAnswers({
    required String? usualDirection,
    required String? preferredCheckpointCode,
  }) async {
    final seed = journeySelectionFromAnswers(
      usualDirection: usualDirection,
      preferredCheckpointCode: preferredCheckpointCode,
    );
    if (seed == null || _chosen || (state?.isStored ?? false)) {
      return false;
    }
    final String? text;
    try {
      text = await ref
          .read(keyValueStoreProvider)
          .getString(kJourneySelectionKey);
    } catch (_) {
      // The store cannot be read, so a selection may be stored there: it is
      // left alone.
      return false;
    }
    if (!ref.mounted || _chosen || decodeJourneySelection(text) != null) {
      return false;
    }
    await set(seed);
    return true;
  }
}
