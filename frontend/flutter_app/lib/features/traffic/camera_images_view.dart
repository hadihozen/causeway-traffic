import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:causeway_traffic/features/traffic/frame_viewer_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

/// The newest stored camera frame of each camera of a checkpoint (contract
/// TR9-9). Frames load only when the user taps the button (C9-18). They are
/// loaded from the API's own file URL without any Authorization header
/// (F9-2) and are held in memory only (C9-35).
class CameraImagesView extends ConsumerStatefulWidget {
  const CameraImagesView({super.key, required this.code});

  final String code;

  @override
  ConsumerState<CameraImagesView> createState() => _CameraImagesViewState();
}

class _CameraImagesViewState extends ConsumerState<CameraImagesView>
    with AutomaticKeepAliveClientMixin<CameraImagesView> {
  bool _requested = false;
  bool _loading = false;
  CheckpointImages? _images;
  AppError? _error;

  /// Counts the requests, so only the answer of the latest one is shown.
  int _generation = 0;

  /// TR9-9a: once the frames were asked for, they stay when the section
  /// scrolls out of the detail list and back.
  @override
  bool get wantKeepAlive => _requested;

  @override
  void didUpdateWidget(CameraImagesView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.code != widget.code) {
      _generation++;
      _requested = false;
      _loading = false;
      _images = null;
      _error = null;
      updateKeepAlive();
    }
  }

  /// TR9-9a: asks for the list again and drops the frames shown, so a
  /// frame that failed or hung is loaded again.
  Future<void> _reload() async {
    final images = _images;
    if (images != null) {
      final config = ref.read(apiConfigProvider);
      final imageFor = ref.read(imageProviderFactoryProvider);
      for (final camera in images.cameras) {
        for (final image in camera.images) {
          final url = config.resolveFileUrl(image.fileUrl);
          if (url != null) {
            await imageFor(url).evict();
          }
        }
      }
    }
    if (!mounted) {
      return;
    }
    await _load();
  }

  Future<void> _load() async {
    final generation = ++_generation;
    setState(() {
      _requested = true;
      _loading = true;
      _images = null;
      _error = null;
    });
    updateKeepAlive();
    CheckpointImages? images;
    AppError? error;
    try {
      images = await ref
          .read(trafficApiProvider)
          .images(widget.code, perCamera: 1);
    } catch (caught) {
      error = asAppError(caught);
    }
    if (!mounted || generation != _generation) {
      return;
    }
    setState(() {
      _loading = false;
      _images = images;
      _error = error;
    });
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: _content(context),
    );
  }

  List<Widget> _content(BuildContext context) {
    if (!_requested) {
      return [
        Align(
          alignment: Alignment.centerLeft,
          child: FilledButton(
            key: const Key('images.show'),
            onPressed: _load,
            child: const Text('Show latest camera images'),
          ),
        ),
      ];
    }
    final error = _error;
    final images = _images;
    if (_loading) {
      return const [LoadingState()];
    }
    if (error != null) {
      return [ErrorState(error: error, onRetry: _load)];
    }
    if (images == null) {
      return const [];
    }
    if (images.cameras.isEmpty) {
      return const [Text('No cameras at this checkpoint.')];
    }
    return [
      for (final camera in images.cameras) _CameraTile(camera: camera),
      Align(
        alignment: Alignment.centerLeft,
        child: TextButton(
          key: const Key('images.reload'),
          onPressed: _reload,
          child: const Text('Reload images'),
        ),
      ),
      const AttributionFooter(sources: [Attribution.lta]),
      const Text(AppTexts.notEndorsed, softWrap: true),
    ];
  }
}

/// One camera: its description and its newest stored frame.
class _CameraTile extends ConsumerWidget {
  const _CameraTile({required this.camera});

  final CheckpointCamera camera;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final config = ref.watch(apiConfigProvider);
    final imageFor = ref.watch(imageProviderFactoryProvider);
    return Padding(
      key: Key('images.camera.${camera.cameraId}'),
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            camera.description,
            softWrap: true,
            style: Theme.of(context).textTheme.titleSmall,
          ),
          if (camera.images.isEmpty)
            const Text('No stored image from this camera yet.')
          else
            for (final image in camera.images) ...[
              _tappable(
                context,
                image,
                config.resolveFileUrl(image.fileUrl),
                _frame(config.resolveFileUrl(image.fileUrl), imageFor),
              ),
              TimestampLine(label: 'Captured', time: image.capturedAt),
            ],
        ],
      ),
    );
  }

  /// A tap opens the frame with its stored YOLO detections (UI redesign D3).
  Widget _tappable(
    BuildContext context,
    CameraImage image,
    String? url,
    Widget child,
  ) {
    if (url == null) return child;
    return Stack(
      children: [
        child,
        Positioned.fill(
          child: Material(
            type: MaterialType.transparency,
            child: InkWell(
              key: Key('images.open.${image.id}'),
              onTap: () => Navigator.of(context).push(
                MaterialPageRoute<void>(
                  builder: (_) => FrameViewerScreen(
                    image: image,
                    imageUrl: url,
                    cameraName: camera.description,
                  ),
                ),
              ),
            ),
          ),
        ),
        const Positioned(
          right: 8,
          bottom: 12,
          child: IgnorePointer(
            child: Chip(
              avatar: Icon(Icons.center_focus_weak, size: 16),
              label: Text('Detections'),
              visualDensity: VisualDensity.compact,
            ),
          ),
        ),
      ],
    );
  }

  Widget _frame(String? url, ImageProviderFactory imageFor) {
    if (url == null) {
      return const Text('Image not available.');
    }
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Image(
        image: imageFor(url),
        fit: BoxFit.contain,
        // TR9-9a: a plain text (no animation) until the first frame is
        // drawn; a frame that fails says so.
        frameBuilder: (context, child, frame, wasSynchronouslyLoaded) =>
            (wasSynchronouslyLoaded || frame != null)
            ? child
            : const Text('Loading image...', key: Key('images.frameLoading')),
        errorBuilder: (context, error, stackTrace) =>
            const Text('Image not available.'),
      ),
    );
  }
}
