// The shared journey selection and the per-request part of a screen
// (docs/ui_simplify_proposal.md, sections 2.0 and 5.3; tests FA-04, FA-14).
// Every stored text and every answer here is MADE-UP.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/request_part.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/services/key_value_store.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

/// A store whose read waits until the test opens the gate.
class _SlowStore extends MemoryKeyValueStore {
  final Completer<void> gate = Completer<void>();

  @override
  Future<String?> getString(String key) async {
    await gate.future;
    return super.getString(key);
  }
}

/// A store that cannot be read or written.
class _BrokenStore implements KeyValueStore {
  @override
  Future<String?> getString(String key) async => throw StateError('MADEUP');

  @override
  Future<void> setString(String key, String value) async =>
      throw StateError('MADEUP');

  @override
  Future<void> remove(String key) async => throw StateError('MADEUP');
}

ProviderContainer _container(KeyValueStore store) {
  final container = ProviderContainer(
    overrides: [keyValueStoreProvider.overrideWithValue(store)],
  );
  addTearDown(container.dispose);
  return container;
}

/// Lets the pending read of the store finish.
Future<void> _settle() => Future<void>.delayed(Duration.zero);

const JourneySelection _tuasMotorcycle = JourneySelection(
  travelMode: 'motorcycle',
  direction: 'MY_TO_SG',
  crossing: 'SECOND_LINK',
);

const AppError _serverError = AppError(
  kind: AppErrorKind.api,
  code: 'internal_error',
  statusCode: 500,
);

const AppError _notFound = AppError(
  kind: AppErrorKind.api,
  code: 'not_found',
  statusCode: 404,
);

void main() {
  group('FA-04 journeySelectionProvider', () {
    test('null until the store has been read; then the stored value', () async {
      final store = _SlowStore()
        ..values[kJourneySelectionKey] = 'motorcycle|MY_TO_SG|SECOND_LINK';
      final container = _container(store);

      // Rule (contract 5.3): no value before the store answered, so a
      // screen sends no request for the default journey while a saved one
      // is about to arrive.
      expect(container.read(journeySelectionProvider), isNull);
      await _settle();
      expect(container.read(journeySelectionProvider), isNull);

      store.gate.complete();
      await _settle();

      final state = container.read(journeySelectionProvider)!;
      expect(state.value, _tuasMotorcycle);
      expect(state.isStored, isTrue);
    });

    test('nothing stored: the default with isStored false', () async {
      final container = _container(MemoryKeyValueStore());

      container.read(journeySelectionProvider);
      await _settle();

      final state = container.read(journeySelectionProvider)!;
      // Rule (lead decision Q7): car, Singapore to Malaysia, Causeway.
      expect(state.value.travelMode, 'car');
      expect(state.value.direction, 'SG_TO_MY');
      expect(state.value.crossing, 'CAUSEWAY');
      expect(state.value, kDefaultJourneySelection);
      expect(state.isStored, isFalse);
    });

    test('set(): the state changes at once and the value is saved', () async {
      final store = MemoryKeyValueStore();
      final container = _container(store);
      container.read(journeySelectionProvider);
      await _settle();

      await container
          .read(journeySelectionProvider.notifier)
          .set(_tuasMotorcycle);

      final state = container.read(journeySelectionProvider)!;
      expect(state.value, _tuasMotorcycle);
      expect(state.isStored, isTrue);
      expect(
        store.values[kJourneySelectionKey],
        'motorcycle|MY_TO_SG|SECOND_LINK',
      );
      // Only this one key: three codes, no personal data.
      expect(store.values.keys, [kJourneySelectionKey]);
    });

    test('the saved value is read again by the next start', () async {
      final store = MemoryKeyValueStore();
      final first = _container(store);
      first.read(journeySelectionProvider);
      await _settle();
      await first.read(journeySelectionProvider.notifier).set(_tuasMotorcycle);

      final second = _container(store);
      second.read(journeySelectionProvider);
      await _settle();

      expect(second.read(journeySelectionProvider)!.value, _tuasMotorcycle);
      expect(second.read(journeySelectionProvider)!.isStored, isTrue);
    });

    for (final broken in const [
      'MADEUP_TEXT',
      'car|SG_TO_MY',
      'car|SG_TO_MY|CAUSEWAY|MADEUP',
      'other|SG_TO_MY|CAUSEWAY',
      'car|MADEUP_DIR|CAUSEWAY',
      'car|SG_TO_MY|MADEUP_CROSSING',
      '',
    ]) {
      test('a broken stored value is ignored: "$broken"', () async {
        final store = MemoryKeyValueStore()
          ..values[kJourneySelectionKey] = broken;
        final container = _container(store);

        container.read(journeySelectionProvider);
        await _settle();

        final state = container.read(journeySelectionProvider)!;
        expect(state.value, kDefaultJourneySelection);
        expect(state.isStored, isFalse);
      });
    }

    test('a store that cannot be read gives the default; a failed save '
        'still applies the choice', () async {
      final container = _container(_BrokenStore());

      container.read(journeySelectionProvider);
      await _settle();
      expect(
        container.read(journeySelectionProvider)!.value,
        kDefaultJourneySelection,
      );
      expect(container.read(journeySelectionProvider)!.isStored, isFalse);

      await container
          .read(journeySelectionProvider.notifier)
          .set(_tuasMotorcycle);
      expect(container.read(journeySelectionProvider)!.value, _tuasMotorcycle);
    });

    test('a slow read never replaces a choice made in the meantime', () async {
      final store = _SlowStore()
        ..values[kJourneySelectionKey] = 'bus|SG_TO_MY|CAUSEWAY';
      final container = _container(store);
      container.read(journeySelectionProvider);

      await container
          .read(journeySelectionProvider.notifier)
          .set(_tuasMotorcycle);
      store.gate.complete();
      await _settle();

      expect(container.read(journeySelectionProvider)!.value, _tuasMotorcycle);
    });

    test('encode and decode; matches() compares the three codes', () {
      expect(
        encodeJourneySelection(kDefaultJourneySelection),
        'car|SG_TO_MY|CAUSEWAY',
      );
      expect(
        decodeJourneySelection('bus|MY_TO_SG|SECOND_LINK'),
        const JourneySelection(
          travelMode: 'bus',
          direction: 'MY_TO_SG',
          crossing: 'SECOND_LINK',
        ),
      );
      expect(decodeJourneySelection(null), isNull);

      // Rule (selection rule, contract 2.0): an answer is shown only when
      // it echoes the selection.
      final estimate = journeyEstimateSample(kJourneyEstimateReal);
      expect(
        kDefaultJourneySelection.matches(
          crossing: estimate.crossing,
          direction: estimate.direction,
          travelMode: estimate.travelMode,
        ),
        isTrue,
      );
      expect(
        _tuasMotorcycle.matches(
          crossing: estimate.crossing,
          direction: estimate.direction,
          travelMode: estimate.travelMode,
        ),
        isFalse,
      );
      expect(
        kDefaultJourneySelection
            .copyWith(travelMode: 'bus')
            .matches(
              crossing: estimate.crossing,
              direction: estimate.direction,
              travelMode: estimate.travelMode,
            ),
        isFalse,
      );
    });
  });

  group('FA-14 RequestPart', () {
    test('pending before anything arrived', () {
      final part = RequestPart<String>();

      expect(part.pending, isTrue);
      expect(part.shown, isNull);
      expect(part.error, isNull);
    });

    test('apply(answer): the answer is shown and an error is cleared', () {
      final part = RequestPart<String>()
        ..apply(const RequestOutcome<String>.failed(kNetworkError));
      expect(part.error, kNetworkError);

      final answer = live('MADEUP_A', at: kJourneyNow);
      part.apply(RequestOutcome<String>.answer(answer));

      expect(part.pending, isFalse);
      expect(part.shown, same(answer));
      expect(part.error, isNull);
    });

    test('apply(failure) with a previous answer: it stays, marked old, with '
        'its own receive time', () {
      final part = RequestPart<String>()
        ..apply(
          RequestOutcome<String>.answer(live('MADEUP_A', at: kJourneyNow)),
        )
        ..apply(const RequestOutcome<String>.failed(kNetworkError));

      expect(part.error, isNull);
      expect(part.shown!.data, 'MADEUP_A');
      expect(part.shown!.receivedAt, kJourneyNow);
      expect(part.shown!.isOld, isTrue);
      expect(part.shown!.oldBecause, kNetworkError);

      // A server error allows the old answer as well.
      part.apply(const RequestOutcome<String>.failed(_serverError));
      expect(part.shown!.oldBecause, _serverError);
    });

    test('apply(failure) without a previous answer: the error', () {
      final part = RequestPart<String>()
        ..apply(const RequestOutcome<String>.failed(kNetworkError));

      expect(part.pending, isFalse);
      expect(part.shown, isNull);
      expect(part.error, kNetworkError);
    });

    test('apply(failure) that allows no old answer drops the answer', () {
      final part = RequestPart<String>()
        ..apply(
          RequestOutcome<String>.answer(live('MADEUP_A', at: kJourneyNow)),
        )
        ..apply(const RequestOutcome<String>.failed(_notFound));

      expect(part.shown, isNull);
      expect(part.error, _notFound);
    });

    test('reset(): nothing of the other selection stays, also not as old '
        'data', () {
      final part = RequestPart<String>()
        ..apply(
          RequestOutcome<String>.answer(live('MADEUP_A', at: kJourneyNow)),
        )
        ..reset();

      expect(part.pending, isTrue);
      expect(part.shown, isNull);
      expect(part.error, isNull);

      // A failure after the reset shows the error, not the earlier answer.
      part.apply(const RequestOutcome<String>.failed(kNetworkError));
      expect(part.shown, isNull);
      expect(part.error, kNetworkError);
    });

    test('captureRequest keeps an answer or its error', () async {
      final answer = live('MADEUP_A', at: kJourneyNow);

      final ok = await captureRequest<String>(() async => answer);
      expect(ok.fetched, same(answer));
      expect(ok.error, isNull);

      final failed = await captureRequest<String>(
        () async => throw kNetworkError,
      );
      expect(failed.fetched, isNull);
      expect(failed.error, kNetworkError);

      // Anything else that is thrown becomes an AppError too (AE9-1a).
      final other = await captureRequest<String>(
        () async => throw StateError('MADEUP'),
      );
      expect(other.error, isA<AppError>());
      expect(other.fetched, isNull);
    });
  });
}
