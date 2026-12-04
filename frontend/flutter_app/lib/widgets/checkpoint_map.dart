import 'package:causeway_traffic/config/app_info.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:latlong2/latlong.dart';

/// The first view: the Causeway and the Second Link (MP9-2 (P)).
const LatLng kMapCenter = LatLng(1.41, 103.70);
const double kMapZoom = 10.5;

/// The highest level of the two directions of one checkpoint, from the
/// API's measured levels (or the paired estimate). Null when none is known.
String? worstLevel(CheckpointTraffic? traffic) {
  const order = ['LOW', 'MODERATE', 'HIGH', 'SEVERE'];
  String? worst;
  for (final d in traffic?.directions ?? const <DirectionTraffic>[]) {
    final level = d.congestionLevel ?? d.pairedEstimate?.congestionLevel;
    if (level == null || !order.contains(level)) continue;
    if (worst == null || order.indexOf(level) > order.indexOf(worst)) {
      worst = level;
    }
  }
  return worst;
}

/// A map of the checkpoints with one marker each, coloured by [levels]
/// (code -> level; grey when unknown) and always labelled with the name and
/// the level word. Glass zoom buttons; OpenStreetMap tiles (darkened in dark
/// mode, nothing stored for offline use).
class CheckpointMap extends ConsumerStatefulWidget {
  const CheckpointMap({
    super.key,
    required this.checkpoints,
    required this.levels,
    required this.onSelect,
    this.selected,
    this.interactive = true,
  });

  final List<CheckpointInfo> checkpoints;
  final Map<String, String?> levels;
  final ValueChanged<String> onSelect;
  final String? selected;

  /// False for a preview: no pan or zoom, taps on markers still work.
  final bool interactive;

  @override
  ConsumerState<CheckpointMap> createState() => _CheckpointMapState();
}

class _CheckpointMapState extends ConsumerState<CheckpointMap> {
  final MapController _controller = MapController();

  void _zoom(double by) {
    final camera = _controller.camera;
    _controller.move(camera.center, (camera.zoom + by).clamp(3, 18));
  }

  @override
  Widget build(BuildContext context) {
    final tilesEnabled = ref.watch(osmTilesEnabledProvider);
    final dark = Theme.of(context).brightness == Brightness.dark;
    final p = AppPalette.of(context);
    Widget tiles = TileLayer(
      urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
      userAgentPackageName: kAppId,
    );
    if (dark) {
      // Inverted and tinted navy, so the map matches the dark theme.
      tiles = ColorFiltered(
        colorFilter: const ColorFilter.matrix([
          -0.55, 0, 0, 0, 150, //
          0, -0.55, 0, 0, 165, //
          0, 0, -0.55, 0, 190, //
          0, 0, 0, 1, 0, //
        ]),
        child: tiles,
      );
    }
    return Stack(
      children: [
        ColoredBox(
          color: p.surface,
          child: FlutterMap(
            key: const Key('map.view'),
            mapController: _controller,
            options: MapOptions(
              initialCenter: kMapCenter,
              initialZoom: kMapZoom,
              interactionOptions: InteractionOptions(
                flags: widget.interactive
                    ? InteractiveFlag.all & ~InteractiveFlag.rotate
                    : InteractiveFlag.none,
              ),
            ),
            children: [
              if (tilesEnabled) tiles,
              MarkerLayer(
                markers: [
                  for (final c in widget.checkpoints)
                    Marker(
                      point: LatLng(c.latitude, c.longitude),
                      width: 150,
                      height: 64,
                      child: _Marker(
                        checkpoint: c,
                        level: widget.levels[c.code],
                        selected: c.code == widget.selected,
                        onTap: () => widget.onSelect(c.code),
                      ),
                    ),
                ],
              ),
              const Align(
                alignment: Alignment.bottomLeft,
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
        if (widget.interactive)
          Positioned(
            right: AppSpace.md,
            top: AppSpace.md,
            child: Column(
              children: [
                GlassIconButton(
                  key: const Key('map.zoomIn'),
                  icon: Icons.add,
                  tooltip: 'Zoom in',
                  onPressed: () => _zoom(1),
                ),
                const SizedBox(height: AppSpace.sm),
                GlassIconButton(
                  key: const Key('map.zoomOut'),
                  icon: Icons.remove,
                  tooltip: 'Zoom out',
                  onPressed: () => _zoom(-1),
                ),
                const SizedBox(height: AppSpace.sm),
                GlassIconButton(
                  key: const Key('map.recenter'),
                  icon: Icons.center_focus_strong_outlined,
                  tooltip: 'Back to all checkpoints',
                  onPressed: () => _controller.move(kMapCenter, kMapZoom),
                ),
              ],
            ),
          ),
      ],
    );
  }
}

class _Marker extends StatelessWidget {
  const _Marker({
    required this.checkpoint,
    required this.level,
    required this.selected,
    required this.onTap,
  });

  final CheckpointInfo checkpoint;
  final String? level;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    final color = levelColor(level);
    final label = level == null ? 'no level' : levelLabel(level);
    return Semantics(
      button: true,
      label: '${checkpoint.name}, congestion $label',
      excludeSemantics: true,
      child: GestureDetector(
        key: Key('map.marker.${checkpoint.code}'),
        behavior: HitTestBehavior.opaque,
        onTap: onTap,
        child: FittedBox(
          fit: BoxFit.scaleDown,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              AnimatedContainer(
                duration: AppMotion.base,
                width: selected ? 34 : 28,
                height: selected ? 34 : 28,
                decoration: BoxDecoration(
                  color: color,
                  shape: BoxShape.circle,
                  border: Border.all(
                    color: selected ? Colors.white : p.background,
                    width: selected ? 3 : 2,
                  ),
                  boxShadow: [
                    BoxShadow(
                      color: color.withValues(alpha: 0.6),
                      blurRadius: selected ? 18 : 10,
                    ),
                  ],
                ),
                child: Icon(
                  checkpoint.hasCameraCoverage ? Icons.videocam : Icons.place,
                  size: 16,
                  color: onLevelColor(level),
                ),
              ),
              const SizedBox(height: 3),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                decoration: BoxDecoration(
                  color: p.glassFillStrong,
                  borderRadius: BorderRadius.circular(6),
                  border: Border.all(color: p.glassBorder),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      checkpoint.code,
                      style: TextStyle(
                        fontSize: 11,
                        fontWeight: FontWeight.w700,
                        color: p.text,
                      ),
                    ),
                    if (level != null)
                      Text(
                        ' · $label',
                        style: TextStyle(fontSize: 11, color: p.textMuted),
                      ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
