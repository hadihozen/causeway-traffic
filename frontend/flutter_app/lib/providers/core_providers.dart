import 'dart:async';

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/clock.dart';
import 'package:causeway_traffic/services/api_client.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/key_value_store.dart';
import 'package:causeway_traffic/services/local_notifier.dart';
import 'package:causeway_traffic/services/response_cache.dart';
import 'package:causeway_traffic/services/secure_store.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

// The basic objects of the app (contract 4.8). Tests replace the stores,
// the clock, the notifier and the HTTP adapter with doubles.

/// ProviderScope.retry: Riverpod's automatic retry of failed providers is
/// off, so an error shows at once (PV9-2).
Duration? noAutomaticRetry(int retryCount, Object error) => null;

final apiConfigProvider = Provider<ApiConfig>(
  (ref) => ApiConfig.fromEnvironment(),
);

final clockProvider = Provider<Clock>((ref) => const SystemClock());

final secureStoreProvider = Provider<SecureStore>(
  (ref) => const FlutterSecureStore(),
);

final keyValueStoreProvider = Provider<KeyValueStore>(
  (ref) => throw StateError('keyValueStoreProvider is overridden in main()'),
);

final tokenStorageProvider = Provider<TokenStorage>(
  // AU9-2b: tokens are tied to the API origin this build talks to.
  (ref) => TokenStorage(
    ref.watch(secureStoreProvider),
    origin: ref.watch(apiConfigProvider).originText,
  ),
);

final authEventsProvider = Provider<AuthEvents>((ref) {
  final events = AuthEvents();
  ref.onDispose(() => unawaited(events.dispose()));
  return events;
});

final responseCacheProvider = Provider<ResponseCache>(
  (ref) => ResponseCache(ref.watch(keyValueStoreProvider)),
);

/// Tests only: a fake HTTP adapter. Null in the app (dio's own adapter).
final httpAdapterProvider = Provider<HttpClientAdapter?>((ref) => null);

final apiClientProvider = Provider<ApiClient>((ref) {
  final client = ApiClient(
    config: ref.watch(apiConfigProvider),
    tokens: ref.watch(tokenStorageProvider),
    events: ref.watch(authEventsProvider),
    cache: ref.watch(responseCacheProvider),
    clock: ref.watch(clockProvider),
    adapter: ref.watch(httpAdapterProvider),
  );
  ref.onDispose(client.close);
  return client;
});

final localNotifierProvider = Provider<LocalNotifier>(
  (ref) => FlutterLocalNotifier(),
);

/// True while the report screen waits for the server's answer to a report
/// it has sent (Phase 10 contract RP10-9). The bottom bar reads it: a
/// second tap on the tab that is already selected goes back to the first
/// screen of that tab, which would remove the report screen and lose the
/// answer. While this flag is true that tap does nothing.
class ReportSendingFlag extends Notifier<bool> {
  @override
  bool build() => false;

  /// Called by the report screen only. Nothing is changed once the
  /// provider is gone (an answer that arrives after the app was closed).
  void set({required bool sending}) {
    if (ref.mounted) {
      state = sending;
    }
  }
}

final reportSendingProvider = NotifierProvider<ReportSendingFlag, bool>(
  ReportSendingFlag.new,
);
