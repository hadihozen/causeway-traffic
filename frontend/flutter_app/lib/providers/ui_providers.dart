import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

// Values that tests change to make screens testable (contract 4.8).

/// How often Home and the checkpoint detail refresh while visible (SCR9-6,
/// 60 s (P)).
class RefreshIntervals {
  const RefreshIntervals({
    this.home = const Duration(seconds: 60),
    this.checkpointDetail = const Duration(seconds: 60),
  });

  final Duration home;
  final Duration checkpointDetail;
}

final refreshIntervalsProvider = Provider<RefreshIntervals>(
  (ref) => const RefreshIntervals(),
);

/// Whether the map loads OpenStreetMap tiles (tests: false, no network).
final osmTilesEnabledProvider = Provider<bool>((ref) => true);

/// Builds the image provider of a camera frame from its full URL.
typedef ImageProviderFactory = ImageProvider<Object> Function(String url);

/// Camera frames load with Flutter's NetworkImage: kept in memory only and
/// never written to the phone's storage (C9-35).
final imageProviderFactoryProvider = Provider<ImageProviderFactory>(
  (ref) =>
      (url) => NetworkImage(url),
);

/// The first route of the router (tests start on another one).
final initialLocationProvider = Provider<String>((ref) => AppRoutes.splash);
