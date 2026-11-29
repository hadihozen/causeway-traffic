import 'package:causeway_traffic/config/app_info.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:latlong2/latlong.dart';

/// The map's first view: the Causeway and the Second Link (MP9-2 (P)).
const LatLng _initialCenter = LatLng(1.41, 103.70);
const double _initialZoom = 10.5;

/// The checkpoint list of the map, loaded once when the screen opens
/// (MP9-1). Private to the map feature (FL9-4).
final _checkpointListProvider =
    FutureProvider.autoDispose<Fetched<CheckpointList>>(
      (ref) => ref.watch(trafficApiProvider).checkpoints(),
    );

/// Where the four checkpoints are (contract 6.10). The map shows positions
/// only, no figure, so it needs no timestamp (C9-17). Tiles come from
/// OpenStreetMap with the app's own User-Agent; nothing is pre-loaded or
/// stored for offline use.
class MapScreen extends ConsumerWidget {
  const MapScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final answer = ref.watch(_checkpointListProvider);
    final Widget body;
    if (answer.isLoading) {
      body = const _Centered(child: LoadingState());
    } else if (answer.hasError) {
      body = _Centered(
        child: ErrorState(
          error: asAppError(answer.error!),
          onRetry: () => ref.invalidate(_checkpointListProvider),
        ),
      );
    } else {
      final fetched = answer.requireValue;
      body = fetched.data.checkpoints.isEmpty
          ? const _Centered(
              child: EmptyState(
                message: 'No checkpoints are set up on the server.',
              ),
            )
          : _MapView(fetched: fetched);
    }
    return Scaffold(
      appBar: AppBar(title: const Text('Map')),
      body: body,
    );
  }
}

class _Centered extends StatelessWidget {
  const _Centered({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        child,
        const AttributionFooter(sources: [Attribution.openStreetMap]),
      ],
    );
  }
}

/// The map with one marker per checkpoint, and the notes under it.
class _MapView extends ConsumerWidget {
  const _MapView({required this.fetched});

  final Fetched<CheckpointList> fetched;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tilesEnabled = ref.watch(osmTilesEnabledProvider);
    final checkpoints = fetched.data.checkpoints;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (fetched.isOld)
          OldDataBanner(
            subject: 'checkpoint list',
            receivedAt: fetched.receivedAt,
          ),
        Expanded(
          flex: 3,
          child: FlutterMap(
            key: const Key('map.view'),
            options: const MapOptions(
              initialCenter: _initialCenter,
              initialZoom: _initialZoom,
            ),
            children: [
              if (tilesEnabled)
                TileLayer(
                  urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
                  userAgentPackageName: kAppId,
                ),
              MarkerLayer(
                markers: [
                  for (final checkpoint in checkpoints)
                    Marker(
                      point: LatLng(checkpoint.latitude, checkpoint.longitude),
                      width: 120,
                      height: 56,
                      child: _MarkerBody(checkpoint: checkpoint),
                    ),
                ],
              ),
              // Always visible: scaled down on a narrow screen, never cut off.
              const Align(
                alignment: Alignment.bottomRight,
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: SimpleAttributionWidget(
                    source: Text('OpenStreetMap contributors'),
                  ),
                ),
              ),
            ],
          ),
        ),
        Flexible(
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: const [
                Text(AppTexts.mapPositionsNote, softWrap: true),
                SizedBox(height: 4),
                Text(
                  'Tap a checkpoint to see its traffic. JB_CIQ and '
                  'SECOND_LINK have no camera.',
                  softWrap: true,
                ),
                AttributionFooter(sources: [Attribution.openStreetMap]),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

/// A checkpoint marker: a camera icon where cameras exist, a pin where they
/// do not, and the checkpoint code. Tap to open the checkpoint.
class _MarkerBody extends StatelessWidget {
  const _MarkerBody({required this.checkpoint});

  final CheckpointInfo checkpoint;

  @override
  Widget build(BuildContext context) {
    final code = checkpoint.code;
    final colors = Theme.of(context).colorScheme;
    return GestureDetector(
      key: Key('map.marker.$code'),
      behavior: HitTestBehavior.opaque,
      onTap: () => context.push(AppRoutes.checkpoint(code)),
      // Scaled down, never cut off, when a large font does not fit the box.
      child: FittedBox(
        fit: BoxFit.scaleDown,
        child: _markerColumn(code, colors),
      ),
    );
  }

  Widget _markerColumn(String code, ColorScheme colors) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(
          checkpoint.hasCameraCoverage ? Icons.videocam : Icons.place,
          size: 28,
          color: colors.primary,
        ),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.85),
            borderRadius: BorderRadius.circular(4),
          ),
          child: Text(
            code,
            style: const TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.bold,
              color: Colors.black,
            ),
          ),
        ),
      ],
    );
  }
}
