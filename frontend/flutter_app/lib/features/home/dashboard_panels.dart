import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/checkpoint_map.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:causeway_traffic/widgets/level_timeline_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// The checkpoint list with positions (for the map preview).
final dashboardCheckpointsProvider =
    FutureProvider.autoDispose<Fetched<CheckpointList>>(
      (ref) => ref.watch(trafficApiProvider).checkpoints(),
    );

final _dashboardHistoryProvider = FutureProvider.autoDispose
    .family<Fetched<TrafficHistory>, String>(
      (ref, code) => ref.watch(trafficApiProvider).history(code),
    );

/// "Good morning" etc. by the Singapore clock (UTC+8, no daylight saving).
String greetingFor(DateTime utc) {
  final hour = utc.add(const Duration(hours: 8)).hour;
  if (hour < 5) return 'Good evening';
  if (hour < 12) return 'Good morning';
  if (hour < 18) return 'Good afternoon';
  return 'Good evening';
}

/// The welcome block at the top of the dashboard.
class DashboardHeader extends ConsumerWidget {
  const DashboardHeader({super.key, this.updatedAt});

  /// When the newest answer shown was received (null: nothing yet).
  final DateTime? updatedAt;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    final now = ref.read(clockProvider).nowUtc();
    final session = ref.watch(sessionProvider);
    final name = session is SignedIn && !session.isGuest
        ? session.user?.displayName?.trim()
        : null;
    final updated = updatedAt;
    return Padding(
      key: const Key('home.header'),
      padding: const EdgeInsets.only(top: 4, bottom: AppSpace.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            name == null || name.isEmpty
                ? '${greetingFor(now)}!'
                : '${greetingFor(now)}, $name!',
            style: t.headlineSmall,
            softWrap: true,
          ),
          const SizedBox(height: 2),
          Text(
            'Your Causeway traffic overview',
            style: t.bodyLarge?.copyWith(color: p.textMuted),
            softWrap: true,
          ),
          const SizedBox(height: AppSpace.sm),
          Row(
            children: [
              const _LiveDot(),
              const SizedBox(width: 8),
              Flexible(
                child: Text(
                  updated == null
                      ? 'Waiting for the first update'
                      : 'Updated ${formatSgClock(updated)} '
                            '(${_ago(now, updated)})',
                  style: t.bodySmall,
                  softWrap: true,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  static String _ago(DateTime now, DateTime then) {
    final minutes = now.difference(then).inMinutes;
    if (minutes < 1) return 'just now';
    if (minutes < 60) return '$minutes min ago';
    final hours = minutes ~/ 60;
    return '$hours h ago';
  }
}

/// A small cyan dot that shows the dashboard refreshes by itself.
class _LiveDot extends StatelessWidget {
  const _LiveDot();

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 8,
      height: 8,
      decoration: BoxDecoration(
        color: AppAccents.cyan,
        shape: BoxShape.circle,
        boxShadow: [
          BoxShadow(
            color: AppAccents.cyan.withValues(alpha: 0.7),
            blurRadius: 8,
          ),
        ],
      ),
    );
  }
}

/// The map preview: the four checkpoints coloured by their current level.
class DashboardMapCard extends ConsumerWidget {
  const DashboardMapCard({super.key, required this.traffic});

  final TrafficCurrent? traffic;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final list = ref.watch(dashboardCheckpointsProvider);
    final levels = <String, String?>{
      for (final c in traffic?.checkpoints ?? const <CheckpointTraffic>[])
        c.checkpointCode: worstLevel(c),
    };
    return GlassCard(
      key: const Key('home.map'),
      padding: const EdgeInsets.all(AppSpace.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SectionHeader(
            icon: Icons.map_outlined,
            title: 'Checkpoint map',
            subtitle: 'Colour = highest measured level of both directions',
            trailing: TextButton(
              key: const Key('home.openMap'),
              onPressed: () => context.go(AppRoutes.map),
              child: const Text('Live map'),
            ),
          ),
          ClipRRect(
            borderRadius: BorderRadius.circular(AppRadius.sm),
            child: SizedBox(
              height: 240,
              child: list.when(
                loading: () => const SkeletonBox(height: 240),
                error: (e, _) => Center(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Text(
                      'The map could not be loaded: '
                      '${asAppError(e).userMessage}',
                      softWrap: true,
                      textAlign: TextAlign.center,
                    ),
                  ),
                ),
                data: (f) => CheckpointMap(
                  checkpoints: f.data.checkpoints,
                  levels: levels,
                  interactive: false,
                  onSelect: (code) => context.push(AppRoutes.checkpoint(code)),
                ),
              ),
            ),
          ),
          const SizedBox(height: AppSpace.sm),
          Wrap(
            spacing: 12,
            runSpacing: 6,
            children: [
              for (final l in const ['LOW', 'MODERATE', 'HIGH', 'SEVERE', null])
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.circle, size: 10, color: levelColor(l)),
                    const SizedBox(width: 4),
                    Text(
                      l == null ? 'No level' : levelLabel(l),
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                  ],
                ),
            ],
          ),
        ],
      ),
    );
  }
}

/// The AI prediction overview: one checkpoint's next forecast, model
/// status and the measured-then-forecast chart.
class AiOverviewCard extends ConsumerStatefulWidget {
  const AiOverviewCard({super.key, required this.predictions});

  final Fetched<PredictionsCurrent>? predictions;

  @override
  ConsumerState<AiOverviewCard> createState() => _AiOverviewCardState();
}

class _AiOverviewCardState extends ConsumerState<AiOverviewCard> {
  String? _code;
  String _direction = Directions.myToSg;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    final fetched = widget.predictions;
    final data = fetched?.data;
    final cameraCheckpoints =
        data?.checkpoints.where((c) => c.hasCameraCoverage).toList() ??
        const <CheckpointPredictions>[];
    final options = cameraCheckpoints.isEmpty
        ? (data?.checkpoints ?? const <CheckpointPredictions>[])
        : cameraCheckpoints;

    final List<Widget> body;
    if (data == null) {
      body = [Text('Forecasts are not loaded yet.', style: t.bodyMedium)];
    } else if (options.isEmpty) {
      body = [Text('No forecasts to show yet.', style: t.bodyMedium)];
    } else {
      final cp = options.firstWhere(
        (c) => c.checkpointCode == _code,
        orElse: () => options.first,
      );
      DirectionPredictions? dir;
      for (final d in cp.directions) {
        if (d.direction == _direction) dir = d;
      }
      final steps =
          dir?.horizons.where((h) => !h.isObservation).toList() ??
          const <HorizonPrediction>[];
      final next = steps.isEmpty ? null : steps.first;
      final model = data.servingModel;
      final history = ref.watch(_dashboardHistoryProvider(cp.checkpointCode));
      final now = ref.read(clockProvider).nowUtc();
      body = [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            for (final c in options)
              ChoiceChip(
                key: Key('home.ai.cp.${c.checkpointCode}'),
                label: Text(c.checkpointName),
                selected: c.checkpointCode == cp.checkpointCode,
                onSelected: (_) => setState(() => _code = c.checkpointCode),
              ),
            SegmentedButton<String>(
              key: const Key('home.ai.direction'),
              showSelectedIcon: false,
              segments: [
                for (final d in Directions.all)
                  ButtonSegment(
                    value: d,
                    label: Text(d == Directions.sgToMy ? 'SG → MY' : 'MY → SG'),
                    tooltip: directionLabel(d),
                  ),
              ],
              selected: {_direction},
              onSelectionChanged: (s) => setState(() => _direction = s.first),
            ),
          ],
        ),
        const SizedBox(height: AppSpace.md),
        ResponsiveGrid(
          minItemWidth: 150,
          spacing: AppSpace.sm,
          children: [
            _Figure(
              label: next == null
                  ? 'Next forecast'
                  : '+${next.horizonMinutes} min forecast',
              child: next?.congestionLevel == null
                  ? Text(
                      dir?.status == PredictionStatuses.ok
                          ? 'No level'
                          : 'Not available yet',
                      style: t.titleSmall,
                    )
                  : LevelChip(level: next!.congestionLevel),
            ),
            _Figure(
              label: 'Confidence',
              child: Text(
                next == null ? '—' : confidenceLabel(next.confidenceLevel),
                style: t.titleSmall,
              ),
            ),
            _Figure(
              label: 'Waiting time',
              child: Text(
                next?.predictedWaitMinutes == null
                    ? 'Not available yet'
                    : '${next!.predictedWaitMinutes!.toStringAsFixed(1)} min',
                style: t.titleSmall,
                softWrap: true,
              ),
            ),
            _Figure(
              label: 'Model status',
              child: Text(
                model == null
                    ? 'None serving'
                    : 'Serving · ${methodLabel(model.modelType)}',
                style: t.titleSmall,
                softWrap: true,
              ),
            ),
          ],
        ),
        const SizedBox(height: AppSpace.md),
        history.when(
          loading: () => const SkeletonBox(height: 180),
          error: (_, _) => LevelTimelineChart(
            observed: const [],
            forecast: steps,
            now: now,
            height: 180,
          ),
          data: (h) {
            var buckets = const <HistoryBucket>[];
            for (final d in h.data.directions) {
              if (d.direction == _direction) buckets = d.buckets;
            }
            return LevelTimelineChart(
              observed: buckets,
              forecast: steps,
              now: now,
              height: 180,
            );
          },
        ),
        const SizedBox(height: AppSpace.sm),
        const LevelTimelineLegend(),
        const SizedBox(height: AppSpace.sm),
        Text(
          dir?.generatedAt == null
              ? 'No forecast made yet for this direction.'
              : 'Last forecast ${formatSgClock(dir!.generatedAt!)}. '
                    'Forecasts are estimates.',
          style: t.bodySmall?.copyWith(color: p.textMuted),
          softWrap: true,
        ),
      ];
    }
    return GlassCard(
      key: const Key('home.ai'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SectionHeader(
            icon: Icons.auto_awesome,
            title: 'AI prediction overview',
            trailing: TextButton(
              key: const Key('home.openPredictions'),
              onPressed: () => context.go(AppRoutes.predictions),
              child: const Text('More'),
            ),
          ),
          ...body,
        ],
      ),
    );
  }
}

class _Figure extends StatelessWidget {
  const _Figure({required this.label, required this.child});

  final String label;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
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
            label,
            style: Theme.of(context).textTheme.labelSmall,
            softWrap: true,
          ),
          const SizedBox(height: 6),
          child,
        ],
      ),
    );
  }
}
