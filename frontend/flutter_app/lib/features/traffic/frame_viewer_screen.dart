import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/detection_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

final _detectionsProvider = FutureProvider.autoDispose
    .family<ImageDetections, int>(
      (ref, id) => ref.watch(trafficApiProvider).detections(id),
    );

/// The colour of a vehicle type's boxes (always named in the legend too).
Color vehicleColor(String type) => switch (type) {
  'car' => AppAccents.cyan,
  'motorcycle' => const Color(0xFFF5C542),
  'bus' => AppAccents.purple,
  'heavy_vehicle' => const Color(0xFFFF8A3D),
  _ => Colors.white,
};

String vehicleLabel(String type) => switch (type) {
  'car' => 'Car',
  'motorcycle' => 'Motorcycle',
  'bus' => 'Bus',
  'heavy_vehicle' => 'Heavy vehicle',
  _ => type,
};

/// One stored LTA frame, zoomable, with the detector's stored vehicle boxes
/// and the camera regions drawn over it (they can be switched off). The
/// picture is the real stored frame; the boxes are the worker's stored
/// result for that frame, never made in the app.
class FrameViewerScreen extends ConsumerStatefulWidget {
  const FrameViewerScreen({
    super.key,
    required this.image,
    required this.imageUrl,
    required this.cameraName,
  });

  final CameraImage image;
  final String imageUrl;
  final String cameraName;

  @override
  ConsumerState<FrameViewerScreen> createState() => _FrameViewerScreenState();
}

class _FrameViewerScreenState extends ConsumerState<FrameViewerScreen> {
  bool _showBoxes = true;

  @override
  Widget build(BuildContext context) {
    final detections = ref.watch(_detectionsProvider(widget.image.id));
    final imageFor = ref.watch(imageProviderFactoryProvider);
    final t = Theme.of(context).textTheme;
    final aspect = widget.image.height == 0
        ? 16 / 9
        : widget.image.width / widget.image.height;
    final shown = detections.value;

    return Scaffold(
      appBar: AppBar(
        title: Text(widget.cameraName, overflow: TextOverflow.ellipsis),
        actions: [
          IconButton(
            key: const Key('frame.toggleBoxes'),
            tooltip: _showBoxes ? 'Hide detections' : 'Show detections',
            icon: Icon(
              _showBoxes ? Icons.layers_outlined : Icons.layers_clear_outlined,
            ),
            onPressed: () => setState(() => _showBoxes = !_showBoxes),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
        children: [
          ClipRRect(
            borderRadius: BorderRadius.circular(AppRadius.md),
            child: InteractiveViewer(
              key: const Key('frame.viewer'),
              maxScale: 5,
              child: AspectRatio(
                aspectRatio: aspect,
                child: Stack(
                  fit: StackFit.expand,
                  children: [
                    Image(
                      image: imageFor(widget.imageUrl),
                      fit: BoxFit.fill,
                      errorBuilder: (_, _, _) =>
                          const Center(child: Text('Image not available.')),
                    ),
                    if (_showBoxes && shown != null && shown.analysed)
                      CustomPaint(
                        key: const Key('frame.overlay'),
                        painter: DetectionPainter(shown),
                      ),
                  ],
                ),
              ),
            ),
          ),
          const SizedBox(height: AppSpace.sm),
          TimestampLine(label: 'Captured', time: widget.image.capturedAt),
          Text('Pinch to zoom.', style: t.bodySmall),
          GlassCard(
            child: detections.when(
              loading: () => const SkeletonBox(height: 80),
              error: (e, _) => Text(
                'Detections could not be loaded: ${asAppError(e).userMessage}',
                softWrap: true,
              ),
              data: (d) => _Summary(d: d),
            ),
          ),
          const Text(AppTexts.attributionLtaShort, softWrap: true),
        ],
      ),
    );
  }
}

class _Summary extends StatelessWidget {
  const _Summary({required this.d});

  final ImageDetections d;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    if (!d.analysed) {
      return const Text(
        'This frame has not been analysed by the detector yet, or its '
        'boxes were not kept.',
        key: Key('frame.notAnalysed'),
        softWrap: true,
      );
    }
    final byType = <String, int>{};
    for (final r in d.regions) {
      for (final b in r.boxes) {
        byType[b.vehicleType] = (byType[b.vehicleType] ?? 0) + 1;
      }
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const SectionHeader(
          icon: Icons.center_focus_weak,
          title: 'YOLO detections',
          subtitle: 'Boxes stored by the detector for this frame',
        ),
        Text(
          '${d.boxCount} vehicles in ${d.regions.length} '
          'region${d.regions.length == 1 ? '' : 's'}',
          key: const Key('frame.summary'),
          style: t.titleSmall,
        ),
        if (d.detectorVersion != null)
          Text('Detector: ${d.detectorVersion}', style: t.bodySmall),
        const SizedBox(height: AppSpace.sm),
        Wrap(
          spacing: 12,
          runSpacing: 6,
          children: [
            for (final type in const [
              'car',
              'motorcycle',
              'bus',
              'heavy_vehicle',
            ])
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(
                    width: 12,
                    height: 12,
                    decoration: BoxDecoration(
                      border: Border.all(color: vehicleColor(type), width: 2),
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
                  const SizedBox(width: 6),
                  Text(
                    '${vehicleLabel(type)}: ${byType[type] ?? 0}',
                    style: t.bodySmall,
                  ),
                ],
              ),
          ],
        ),
        const Divider(),
        for (final r in d.regions)
          Padding(
            padding: const EdgeInsets.only(bottom: 4),
            child: Text(
              '${r.regionName} (${directionLabel(r.direction)}): '
              '${r.vehicleCount} counted'
              '${r.isConfirmed ? '' : ' · region not confirmed'}',
              style: t.bodySmall?.copyWith(color: p.textMuted),
              softWrap: true,
            ),
          ),
        Text(
          'Dashed outline = camera region. Counts are what the detector '
          'saw, which can miss or double-count vehicles.',
          style: t.bodySmall,
          softWrap: true,
        ),
      ],
    );
  }
}

/// Draws region outlines (dashed) and vehicle boxes, scaled to the frame.
class DetectionPainter extends CustomPainter {
  DetectionPainter(this.detections);

  final ImageDetections detections;

  @override
  void paint(Canvas canvas, Size size) {
    final region = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.5
      ..color = Colors.white.withValues(alpha: 0.85);
    for (final r in detections.regions) {
      if (r.polygon.length < 3) continue;
      final pts = [
        for (final p in r.polygon)
          Offset(p[0] * size.width, p[1] * size.height),
      ];
      for (var i = 0; i < pts.length; i++) {
        _dash(canvas, pts[i], pts[(i + 1) % pts.length], region);
      }
    }
    for (final r in detections.regions) {
      for (final b in r.boxes) {
        final paint = Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2
          ..color = vehicleColor(b.vehicleType);
        canvas.drawRect(
          Rect.fromLTRB(
            b.x1 * size.width,
            b.y1 * size.height,
            b.x2 * size.width,
            b.y2 * size.height,
          ),
          paint,
        );
      }
    }
  }

  void _dash(Canvas canvas, Offset a, Offset b, Paint paint) {
    const dash = 6.0;
    const gap = 4.0;
    final d = b - a;
    final length = d.distance;
    if (length == 0) return;
    final dir = d / length;
    var at = 0.0;
    while (at < length) {
      final end = (at + dash).clamp(0, length).toDouble();
      canvas.drawLine(a + dir * at, a + dir * end, paint);
      at += dash + gap;
    }
  }

  @override
  bool shouldRepaint(DetectionPainter old) => old.detections != detections;
}
