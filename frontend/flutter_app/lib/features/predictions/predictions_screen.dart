import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/confidence_badge.dart';
import 'package:causeway_traffic/widgets/estimate_labels.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:causeway_traffic/widgets/level_timeline_chart.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:causeway_traffic/widgets/wait_text.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// GET /predictions/current, for this screen.
final _predictionsProvider =
    FutureProvider.autoDispose<Fetched<PredictionsCurrent>>(
      (ref) => ref.watch(predictionsApiProvider).current(),
    );

/// The last 6 hours of one checkpoint (for the chart).
final _historyProvider = FutureProvider.autoDispose
    .family<Fetched<TrafficHistory>, String>(
      (ref, code) => ref.watch(trafficApiProvider).history(code),
    );

/// The AI prediction screen: the backend's current forecasts for one
/// checkpoint and direction, by horizon, with the measured levels before
/// them. Every value is the API's; a later date or time goes to the planner
/// (the only endpoint that forecasts for a chosen departure time).
class PredictionsScreen extends ConsumerStatefulWidget {
  const PredictionsScreen({super.key});

  @override
  ConsumerState<PredictionsScreen> createState() => _PredictionsScreenState();
}

class _PredictionsScreenState extends ConsumerState<PredictionsScreen> {
  String? _code;
  String _direction = Directions.myToSg;
  int? _horizon;

  Future<void> _refresh() async {
    ref.invalidate(_predictionsProvider);
    final code = _code;
    if (code != null) ref.invalidate(_historyProvider(code));
    try {
      await ref.read(_predictionsProvider.future);
    } catch (_) {
      // The error is shown by the screen itself.
    }
  }

  @override
  Widget build(BuildContext context) {
    final answer = ref.watch(_predictionsProvider);
    final shown = answer.value;
    final demo = shown != null && isSyntheticSource(shown.data.dataSource);
    final canPop = context.canPop();
    return Scaffold(
      // A pushed page: its only top-bar control is the back arrow. Opened
      // directly (nothing below), the arrow goes to Home.
      appBar: AppBar(
        title: const Text('AI predictions'),
        leading: canPop
            ? null
            : IconButton(
                icon: const Icon(Icons.arrow_back),
                tooltip: 'Back',
                onPressed: () => context.go(AppRoutes.home),
              ),
      ),
      body: PinnedDemoNotice(
        show: demo,
        child: RefreshIndicator(
          key: const Key('predictions.refresh'),
          onRefresh: _refresh,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
            children: answer.when(
              loading: () => const [_PredictionsSkeleton()],
              error: (e, _) => [
                ErrorState(
                  error: asAppError(e),
                  onRetry: () => ref.invalidate(_predictionsProvider),
                ),
              ],
              data: (fetched) => _content(context, fetched),
            ),
          ),
        ),
      ),
    );
  }

  List<Widget> _content(
    BuildContext context,
    Fetched<PredictionsCurrent> fetched,
  ) {
    final data = fetched.data;
    if (data.checkpoints.isEmpty) {
      return const [
        EmptyState(message: 'No checkpoints are set up on the server.'),
      ];
    }
    final code = _code ?? data.checkpoints.first.checkpointCode;
    final checkpoint = data.checkpoints.firstWhere(
      (c) => c.checkpointCode == code,
      orElse: () => data.checkpoints.first,
    );
    DirectionPredictions? dir;
    for (final d in checkpoint.directions) {
      if (d.direction == _direction) dir = d;
    }
    final steps =
        dir?.horizons.where((h) => !h.isObservation).toList() ??
        const <HorizonPrediction>[];
    HorizonPrediction? chosen;
    for (final h in steps) {
      if (h.horizonMinutes == _horizon) chosen = h;
    }
    chosen ??= steps.isEmpty ? null : steps.first;

    final t = Theme.of(context).textTheme;
    return [
      if (fetched.isOld)
        OldDataBanner(subject: 'forecasts', receivedAt: fetched.receivedAt),
      Text(
        'Forecasts are estimates and can differ from real conditions.',
        key: const Key('predictions.disclaimer'),
        style: t.bodySmall,
        softWrap: true,
      ),
      const SizedBox(height: AppSpace.md),
      GlassCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Checkpoint', style: t.labelLarge),
            const SizedBox(height: AppSpace.sm),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final c in data.checkpoints)
                  ChoiceChip(
                    key: Key('predictions.cp.${c.checkpointCode}'),
                    label: Text(c.checkpointName),
                    selected: c.checkpointCode == checkpoint.checkpointCode,
                    onSelected: (_) => setState(() {
                      _code = c.checkpointCode;
                      _horizon = null;
                    }),
                  ),
              ],
            ),
            const SizedBox(height: AppSpace.lg),
            Text('Direction', style: t.labelLarge),
            const SizedBox(height: AppSpace.sm),
            SegmentedButton<String>(
              key: const Key('predictions.direction'),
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
              onSelectionChanged: (s) => setState(() {
                _direction = s.first;
                _horizon = null;
              }),
            ),
            if (steps.isNotEmpty) ...[
              const SizedBox(height: AppSpace.lg),
              Text('Horizon', style: t.labelLarge),
              const SizedBox(height: AppSpace.sm),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final h in steps)
                    ChoiceChip(
                      key: Key('predictions.h.${h.horizonMinutes}'),
                      label: Text('+${h.horizonMinutes} min'),
                      selected: h.horizonMinutes == chosen?.horizonMinutes,
                      onSelected: (_) =>
                          setState(() => _horizon = h.horizonMinutes),
                    ),
                ],
              ),
            ],
            const SizedBox(height: AppSpace.md),
            TextButton.icon(
              key: const Key('predictions.planLater'),
              onPressed: () => context.go(AppRoutes.planner),
              icon: const Icon(Icons.event_outlined),
              label: const Text('Plan for another date or time'),
            ),
          ],
        ),
      ),
      _ResultCard(
        checkpoint: checkpoint,
        direction: dir,
        horizon: chosen,
        isOld: fetched.isOld,
      ),
      _ChartCard(
        code: checkpoint.checkpointCode,
        direction: _direction,
        forecast: steps,
        hasCamera: checkpoint.hasCameraCoverage,
      ),
      _ModelCard(model: data.servingModel, receivedAt: fetched.receivedAt),
    ];
  }
}

class _ResultCard extends StatelessWidget {
  const _ResultCard({
    required this.checkpoint,
    required this.direction,
    required this.horizon,
    required this.isOld,
  });

  final CheckpointPredictions checkpoint;
  final DirectionPredictions? direction;
  final HorizonPrediction? horizon;
  final bool isOld;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final d = direction;
    final h = horizon;
    final List<Widget> body;
    if (d == null) {
      body = [const Text(AppTexts.noForecastYet, softWrap: true)];
    } else if (d.status == PredictionStatuses.noForecastYet) {
      body = [const Text(AppTexts.noForecastYet, softWrap: true)];
    } else if (d.status == PredictionStatuses.stale) {
      body = [Text(AppTexts.staleForecast(d.generatedAt), softWrap: true)];
    } else if (h == null) {
      body = [Text(AppTexts.forecastStatus(d.status), softWrap: true)];
    } else {
      final generatedAt = d.generatedAt;
      body = [
        Text(horizonLabel(h.horizonMinutes), style: t.bodySmall),
        const SizedBox(height: AppSpace.sm),
        if (h.congestionLevel != null)
          LevelChip(level: h.congestionLevel, large: true)
        else
          Text(AppTexts.noLevel(null), softWrap: true),
        const SizedBox(height: AppSpace.sm),
        Wrap(
          spacing: 8,
          runSpacing: 6,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            ConfidenceBadge(level: h.confidenceLevel),
            if (h.trend != null) Text(trendLabel(h.trend!), style: t.bodySmall),
          ],
        ),
        const SizedBox(height: AppSpace.sm),
        WaitText(
          minutes: h.predictedWaitMinutes,
          lower: h.waitLowerMinutes,
          upper: h.waitUpperMinutes,
          unavailableReason: h.waitUnavailableReason,
        ),
        Text('Basis: ${methodLabel(h.method)}', style: t.bodySmall),
        if (d.isPairedEstimate)
          PairedEstimateLabel(sourceCheckpoint: d.sourceCheckpoint),
        TimestampLine(label: 'For', time: h.targetTime, isOld: isOld),
        if (generatedAt != null)
          TimestampLine(
            label: 'Forecast made',
            time: generatedAt,
            isOld: isOld,
          ),
      ];
    }
    return GlassCard(
      key: const Key('predictions.result'),
      accent: levelColor(h?.congestionLevel),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SectionHeader(
            icon: Icons.auto_awesome,
            title: checkpoint.checkpointName,
            subtitle: d == null ? null : directionLabel(d.direction),
          ),
          ...body,
        ],
      ),
    );
  }
}

class _ChartCard extends ConsumerWidget {
  const _ChartCard({
    required this.code,
    required this.direction,
    required this.forecast,
    required this.hasCamera,
  });

  final String code;
  final String direction;
  final List<HorizonPrediction> forecast;
  final bool hasCamera;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final history = ref.watch(_historyProvider(code));
    final now = ref.read(clockProvider).nowUtc();
    final t = Theme.of(context).textTheme;
    Widget chart(List<HistoryBucket> buckets) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        LevelTimelineChart(observed: buckets, forecast: forecast, now: now),
        const SizedBox(height: AppSpace.sm),
        const LevelTimelineLegend(),
      ],
    );
    return GlassCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const SectionHeader(
            icon: Icons.show_chart,
            title: 'Trend',
            subtitle: 'Last 6 hours measured, then the forecast',
          ),
          if (!hasCamera)
            Text(
              'No camera here: only the forecast is drawn.',
              style: t.bodySmall,
              softWrap: true,
            ),
          history.when(
            loading: () => const SkeletonBox(height: 200),
            error: (e, _) => hasCamera
                ? Text(
                    'Measured history could not be loaded: '
                    '${asAppError(e).userMessage}',
                    softWrap: true,
                  )
                : chart(const []),
            data: (h) {
              var buckets = const <HistoryBucket>[];
              for (final d in h.data.directions) {
                if (d.direction == direction) buckets = d.buckets;
              }
              return chart(buckets);
            },
          ),
        ],
      ),
    );
  }
}

class _ModelCard extends StatelessWidget {
  const _ModelCard({required this.model, required this.receivedAt});

  final ServingModel? model;
  final DateTime receivedAt;

  @override
  Widget build(BuildContext context) {
    final m = model;
    return GlassCard(
      key: const Key('predictions.model'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const SectionHeader(icon: Icons.memory, title: 'Model'),
          if (m == null)
            const Text('No forecasting model is serving yet.', softWrap: true)
          else ...[
            Text(
              '${methodLabel(m.modelType)} · version ${m.version}',
              softWrap: true,
            ),
            Text(
              'Trained on ${m.trainingDataSource} data',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
          TimestampLine(label: 'Forecasts received', time: receivedAt),
        ],
      ),
    );
  }
}

class _PredictionsSkeleton extends StatelessWidget {
  const _PredictionsSkeleton();

  @override
  Widget build(BuildContext context) {
    return const Column(
      key: Key('state.loading'),
      children: [
        GlassCard(child: SkeletonBox(height: 120)),
        GlassCard(child: SkeletonBox(height: 160)),
        GlassCard(child: SkeletonBox(height: 200)),
      ],
    );
  }
}
