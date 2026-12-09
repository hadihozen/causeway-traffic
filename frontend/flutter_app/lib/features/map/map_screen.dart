import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/features/traffic/camera_images_view.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/checkpoint_map.dart';
import 'package:causeway_traffic/widgets/estimate_labels.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// The checkpoint list of the map, loaded once when the screen opens
/// (MP9-1). Private to the map feature (FL9-4).
final _checkpointListProvider =
    FutureProvider.autoDispose<Fetched<CheckpointList>>(
      (ref) => ref.watch(trafficApiProvider).checkpoints(),
    );

/// The measured traffic now (marker colours and the selected panel).
final _trafficProvider = FutureProvider.autoDispose<Fetched<TrafficCurrent>>(
  (ref) => ref.watch(trafficApiProvider).current(),
);

/// The Live traffic screen: the interactive checkpoint map coloured by the
/// measured level, the selected checkpoint's readings and its newest camera
/// frames. Markers show positions from OpenStreetMap and, when the traffic
/// answer is there, the measured level with its time (C9-17 now carries a
/// timestamp, "Levels measured at ...").
class MapScreen extends ConsumerStatefulWidget {
  const MapScreen({super.key});

  @override
  ConsumerState<MapScreen> createState() => _MapScreenState();
}

class _MapScreenState extends ConsumerState<MapScreen> {
  String? _selected;

  Future<void> _refresh() async {
    ref
      ..invalidate(_checkpointListProvider)
      ..invalidate(_trafficProvider);
    try {
      await ref.read(_trafficProvider.future);
    } catch (_) {
      // Shown in the panel.
    }
  }

  @override
  Widget build(BuildContext context) {
    final answer = ref.watch(_checkpointListProvider);
    final traffic = ref.watch(_trafficProvider);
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
          : _layout(context, fetched, traffic);
    }
    final shown = traffic.value;
    final canPop = context.canPop();
    return Scaffold(
      // A pushed page: its only top-bar control is the back arrow. Opened
      // directly (nothing below), the arrow goes to Home.
      appBar: AppBar(
        title: const Text('Live traffic'),
        leading: canPop
            ? null
            : IconButton(
                icon: const Icon(Icons.arrow_back),
                tooltip: 'Back',
                onPressed: () => context.go(AppRoutes.home),
              ),
      ),
      body: PinnedDemoNotice(
        show: shown != null && isSyntheticSource(shown.data.dataSource),
        child: body,
      ),
    );
  }

  Widget _layout(
    BuildContext context,
    Fetched<CheckpointList> list,
    AsyncValue<Fetched<TrafficCurrent>> traffic,
  ) {
    final checkpoints = list.data.checkpoints;
    final selected = _selected ?? checkpoints.first.code;
    final current = traffic.value;
    final levels = <String, String?>{
      for (final c in current?.data.checkpoints ?? const <CheckpointTraffic>[])
        c.checkpointCode: worstLevel(c),
    };
    CheckpointInfo info = checkpoints.first;
    for (final c in checkpoints) {
      if (c.code == selected) info = c;
    }
    CheckpointTraffic? selectedTraffic;
    for (final c in current?.data.checkpoints ?? const <CheckpointTraffic>[]) {
      if (c.checkpointCode == selected) selectedTraffic = c;
    }

    final map = ClipRRect(
      borderRadius: BorderRadius.circular(AppRadius.md),
      child: CheckpointMap(
        checkpoints: checkpoints,
        levels: levels,
        selected: selected,
        onSelect: (code) => setState(() => _selected = code),
      ),
    );

    final panel = <Widget>[
      if (list.isOld)
        OldDataBanner(subject: 'checkpoint list', receivedAt: list.receivedAt),
      if (current != null)
        TimestampLine(
          label: 'Levels measured, received',
          time: current.receivedAt,
          isOld: current.isOld,
        ),
      Padding(
        padding: const EdgeInsets.symmetric(vertical: AppSpace.sm),
        child: Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final c in checkpoints)
              ChoiceChip(
                key: Key('live.cp.${c.code}'),
                avatar: Icon(
                  Icons.circle,
                  size: 12,
                  color: levelColor(levels[c.code]),
                ),
                label: Text(c.name),
                selected: c.code == selected,
                onSelected: (_) => setState(() => _selected = c.code),
              ),
          ],
        ),
      ),
      _SelectedPanel(
        info: info,
        traffic: selectedTraffic,
        error: traffic.hasError ? asAppError(traffic.error!) : null,
        loading: traffic.isLoading,
        isOld: current?.isOld ?? false,
      ),
      GlassCard(
        key: const Key('live.cameras'),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const SectionHeader(
              icon: Icons.photo_camera_outlined,
              title: 'Camera images',
              subtitle: 'Newest stored LTA frame per camera',
            ),
            if (info.hasCameraCoverage)
              CameraImagesView(
                key: Key('live.images.$selected'),
                code: selected,
              )
            else
              PairedEstimateLabel(
                sourceCheckpoint: info.pairedCheckpoint?.code,
              ),
          ],
        ),
      ),
      const SizedBox(height: AppSpace.sm),
      const Text(AppTexts.mapPositionsNote, softWrap: true),
      const SizedBox(height: 4),
      const Text(
        'Tap a checkpoint to see its traffic. JB_CIQ and '
        'SECOND_LINK have no camera.',
        softWrap: true,
      ),
      const AttributionFooter(sources: [Attribution.openStreetMap]),
    ];

    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth >= 900) {
          return Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(flex: 3, child: map),
                const SizedBox(width: AppSpace.lg),
                Expanded(
                  flex: 2,
                  child: RefreshIndicator(
                    onRefresh: _refresh,
                    child: ListView(
                      physics: const AlwaysScrollableScrollPhysics(),
                      children: panel,
                    ),
                  ),
                ),
              ],
            ),
          );
        }
        return RefreshIndicator(
          key: const Key('live.refresh'),
          onRefresh: _refresh,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 24),
            children: [
              SizedBox(
                height: (constraints.maxHeight * 0.45).clamp(260, 420),
                child: map,
              ),
              ...panel,
            ],
          ),
        );
      },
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

/// The selected checkpoint: what the cameras measured per direction.
class _SelectedPanel extends StatelessWidget {
  const _SelectedPanel({
    required this.info,
    required this.traffic,
    required this.error,
    required this.loading,
    required this.isOld,
  });

  final CheckpointInfo info;
  final CheckpointTraffic? traffic;
  final AppError? error;
  final bool loading;
  final bool isOld;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    final List<Widget> body;
    if (loading) {
      body = const [SkeletonBox(height: 90)];
    } else if (error != null) {
      body = [
        Text(
          'Measured traffic could not be loaded: ${error!.userMessage}',
          softWrap: true,
        ),
      ];
    } else if (traffic == null) {
      body = [const Text('No measured traffic for this checkpoint.')];
    } else {
      body = [
        ResponsiveGrid(
          minItemWidth: 220,
          spacing: AppSpace.sm,
          children: [
            for (final d in traffic!.directions)
              _DirectionTile(d: d, isOld: isOld),
          ],
        ),
      ];
    }
    return GlassCard(
      key: Key('live.panel.${info.code}'),
      accent: levelColor(worstLevel(traffic)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(info.name, style: t.titleMedium, softWrap: true),
                    Text(
                      '${info.code} · ${info.crossing == 'CAUSEWAY'
                          ? 'Causeway'
                          : info.crossing == 'SECOND_LINK'
                          ? 'Second Link'
                          : info.crossing}',
                      style: t.bodySmall?.copyWith(color: p.textMuted),
                    ),
                  ],
                ),
              ),
              TextButton.icon(
                key: Key('live.details.${info.code}'),
                onPressed: () => context.push(AppRoutes.checkpoint(info.code)),
                icon: const Icon(Icons.arrow_forward_rounded, size: 18),
                iconAlignment: IconAlignment.end,
                label: const Text('Details'),
              ),
            ],
          ),
          const SizedBox(height: AppSpace.sm),
          ...body,
        ],
      ),
    );
  }
}

class _DirectionTile extends StatelessWidget {
  const _DirectionTile({required this.d, required this.isOld});

  final DirectionTraffic d;
  final bool isOld;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    final pe = d.pairedEstimate;
    final level = d.congestionLevel ?? pe?.congestionLevel;
    final counts = d.counts;
    final density = d.vehicleDensity;
    final observedTo = d.observedTo ?? pe?.observedTo;
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: p.glassFill,
        borderRadius: BorderRadius.circular(AppRadius.sm),
        border: Border.all(color: p.glassBorder),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            directionLabel(d.direction),
            style: t.titleSmall,
            softWrap: true,
          ),
          const SizedBox(height: 6),
          if (level != null)
            LevelChip(level: level)
          else
            Text(
              AppTexts.noLevel(
                d.levelUnavailableReason ?? pe?.levelUnavailableReason,
              ),
              softWrap: true,
            ),
          if (pe != null)
            PairedEstimateLabel(sourceCheckpoint: pe.sourceCheckpoint),
          if (counts != null) ...[
            const SizedBox(height: 6),
            Text(
              AppTexts.vehicles(
                counts.total,
                lowerBound: d.countsAreLowerBound == true,
              ),
            ),
            Text(AppTexts.vehiclesByType(counts), style: t.bodySmall),
          ],
          if (density != null) ...[
            const SizedBox(height: 6),
            Text(
              'Road covered by vehicles: ${(density * 100).round()}%',
              style: t.bodySmall,
            ),
            const SizedBox(height: 4),
            ClipRRect(
              borderRadius: BorderRadius.circular(4),
              child: LinearProgressIndicator(
                value: density.clamp(0, 1),
                minHeight: 6,
                color: levelColor(level),
                backgroundColor: p.glassBorder,
              ),
            ),
          ],
          if (observedTo != null)
            TimestampLine(label: 'Observed', time: observedTo, isOld: isOld),
        ],
      ),
    );
  }
}
