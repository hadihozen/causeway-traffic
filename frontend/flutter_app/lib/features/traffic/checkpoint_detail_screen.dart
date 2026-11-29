import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/features/traffic/camera_images_view.dart';
import 'package:causeway_traffic/features/traffic/history_chart.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/confidence_badge.dart';
import 'package:causeway_traffic/widgets/counts_confidence_line.dart';
import 'package:causeway_traffic/widgets/estimate_labels.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:causeway_traffic/widgets/score_text.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:causeway_traffic/widgets/wait_text.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// A checkpoint code as the API writes it (TR9-1).
final RegExp _codePattern = RegExp(r'^[A-Z][A-Z0-9_]{0,19}$');

/// The history window asked for, in hours (TR9-2, 6 hours (P), the API
/// default).
const int _historyHours = 6;

/// One checkpoint in full (contract 6.9): what the cameras measured now,
/// every forecast step, the last 6 hours and the newest camera frames.
///
/// It refreshes every minute while it is visible and the app is in the
/// foreground (SCR9-6).
class CheckpointDetailScreen extends ConsumerStatefulWidget {
  const CheckpointDetailScreen({super.key, required this.code});

  final String code;

  @override
  ConsumerState<CheckpointDetailScreen> createState() =>
      _CheckpointDetailScreenState();
}

class _CheckpointDetailScreenState extends ConsumerState<CheckpointDetailScreen>
    with WidgetsBindingObserver {
  final _Part<CheckpointTrafficAnswer> _traffic =
      _Part<CheckpointTrafficAnswer>();
  final _Part<CheckpointPredictionsAnswer> _predictions =
      _Part<CheckpointPredictionsAnswer>();
  final _Part<TrafficHistory> _history = _Part<TrafficHistory>();

  /// The refresh that is running (a pull and the timer share it).
  Future<void>? _running;

  /// Changes when the checkpoint changes; older answers are then ignored.
  int _generation = 0;

  Timer? _timer;
  ValueListenable<TickerModeData>? _tickerMode;
  bool _resumed = true;
  bool _active = false;
  bool _activityKnown = false;

  bool get _codeIsValid => _codePattern.hasMatch(widget.code);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    final lifecycle = WidgetsBinding.instance.lifecycleState;
    _resumed = lifecycle == null || lifecycle == AppLifecycleState.resumed;
    unawaited(_refresh());
  }

  @override
  void didUpdateWidget(CheckpointDetailScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.code != widget.code) {
      // Another checkpoint is a new request: nothing of the old one stays.
      _generation++;
      _running = null;
      _traffic.clear();
      _predictions.clear();
      _history.clear();
      unawaited(_refresh());
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final notifier = TickerMode.getValuesNotifier(context);
    if (!identical(notifier, _tickerMode)) {
      _tickerMode?.removeListener(_updateActivity);
      _tickerMode = notifier..addListener(_updateActivity);
    }
    if (!_activityKnown) {
      // The first load was started in initState; only the timer starts here.
      _activityKnown = true;
      _active = _isActive;
      if (_active) {
        _startTimer();
      }
    } else {
      _updateActivity();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _resumed = state == AppLifecycleState.resumed;
    _updateActivity();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _tickerMode?.removeListener(_updateActivity);
    _timer?.cancel();
    super.dispose();
  }

  bool get _isActive => (_tickerMode?.value.enabled ?? true) && _resumed;

  /// SCR9-6: off -> the timer stops; on again -> refresh at once and start
  /// the timer again.
  void _updateActivity() {
    if (!mounted) {
      return;
    }
    final active = _isActive;
    if (active == _active) {
      return;
    }
    _active = active;
    if (active) {
      unawaited(_refresh());
      _startTimer();
      // Rebuild now, so an answer from long ago is marked as updating while
      // this refresh runs (SCR9-9).
      setState(() {});
    } else {
      _timer?.cancel();
      _timer = null;
    }
  }

  void _startTimer() {
    _timer?.cancel();
    if (!_codeIsValid) {
      return;
    }
    final interval = ref.read(refreshIntervalsProvider).checkpointDetail;
    _timer = Timer.periodic(interval, (_) => unawaited(_refresh()));
  }

  Future<void> _refresh() {
    if (!_codeIsValid) {
      // TR9-1: no request for a code the API cannot have.
      return Future<void>.value();
    }
    return _running ??= _load();
  }

  Future<void> _load() async {
    final generation = _generation;
    try {
      await Future.wait<void>([
        _loadTrafficThenHistory(generation),
        _loadPredictions(generation),
      ]);
    } finally {
      if (generation == _generation) {
        _running = null;
      }
    }
  }

  bool _isCurrent(int generation) => mounted && generation == _generation;

  Future<void> _loadTrafficThenHistory(int generation) async {
    final code = widget.code;
    final outcome = await _capture(
      () => ref.read(trafficApiProvider).checkpoint(code),
    );
    if (!_isCurrent(generation)) {
      return;
    }
    setState(() => _traffic.apply(outcome));

    final shown = _traffic.shown;
    if (shown == null || !shown.data.checkpoint.hasCameraCoverage) {
      // No camera (or no traffic answer): no history call (TR9-2, TR9-5).
      setState(_history.clear);
      return;
    }
    final history = await _capture(
      () => ref.read(trafficApiProvider).history(code, hours: _historyHours),
    );
    if (!_isCurrent(generation)) {
      return;
    }
    setState(() => _history.apply(history));
  }

  Future<void> _loadPredictions(int generation) async {
    final code = widget.code;
    final outcome = await _capture(
      () => ref.read(predictionsApiProvider).checkpoint(code),
    );
    if (!_isCurrent(generation)) {
      return;
    }
    setState(() => _predictions.apply(outcome));
  }

  /// True when demonstration (synthetic) data is on this screen: the
  /// traffic, the forecasts or the history answer shown is synthetic
  /// (UI9-6). One synthetic answer marks the whole screen. False when the
  /// screen shows 'Checkpoint not found.' (a 404): no figure is shown then.
  /// It is worked out from the answers shown at each build, and only the
  /// pinned notice uses it.
  bool get _showsDemoData {
    if (_isNotFound(_traffic.error) || _isNotFound(_predictions.error)) {
      return false;
    }
    final traffic = _traffic.shown;
    final predictions = _predictions.shown;
    final history = _history.shown;
    return (traffic != null && isSyntheticSource(traffic.data.dataSource)) ||
        (predictions != null &&
            isSyntheticSource(predictions.data.dataSource)) ||
        (history != null && isSyntheticSource(history.data.dataSource));
  }

  @override
  Widget build(BuildContext context) {
    final title = _traffic.shown?.data.checkpoint.checkpointName ?? widget.code;
    final canPop = context.canPop();
    return Scaffold(
      appBar: AppBar(
        title: Text(title),
        leading: canPop
            ? null
            : IconButton(
                icon: const Icon(Icons.arrow_back),
                tooltip: 'Back',
                onPressed: () => context.go(AppRoutes.home),
              ),
      ),
      // UI9-6: the demonstration notice is fixed above the list, so it
      // stays on the screen when the list is scrolled.
      body: _codeIsValid
          ? PinnedDemoNotice(
              show: _showsDemoData,
              child: RefreshIndicator(
                key: const Key('detail.refresh'),
                onRefresh: _refresh,
                child: ListView(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.all(16),
                  children: _content(context),
                ),
              ),
            )
          : ListView(
              padding: const EdgeInsets.all(16),
              children: const [
                EmptyState(message: 'Checkpoint not found.'),
                AttributionFooter(sources: [Attribution.lta]),
              ],
            ),
    );
  }

  List<Widget> _content(BuildContext context) {
    final traffic = _traffic.shown;
    final predictions = _predictions.shown;
    final history = _history.shown;
    final trafficError = _traffic.error;
    final predictionsError = _predictions.error;
    final children = <Widget>[];

    if (_isNotFound(trafficError) || _isNotFound(predictionsError)) {
      return const [
        EmptyState(message: 'Checkpoint not found.'),
        AttributionFooter(sources: [Attribution.lta]),
      ];
    }

    if (traffic != null && traffic.isOld) {
      children.add(
        OldDataBanner(
          subject: 'checkpoint traffic',
          receivedAt: traffic.receivedAt,
        ),
      );
    }
    if (predictions != null && predictions.isOld) {
      children.add(
        OldDataBanner(
          subject: 'checkpoint forecasts',
          receivedAt: predictions.receivedAt,
        ),
      );
    }
    if (history != null && history.isOld) {
      children.add(
        OldDataBanner(
          subject: 'traffic history',
          receivedAt: history.receivedAt,
        ),
      );
    }
    // SCR9-9: after a long pause the answers shown are marked as updating
    // until the refresh that started on return ends.
    final now = ref.read(clockProvider).nowUtc();
    final interval = ref.read(refreshIntervalsProvider).checkpointDetail;
    for (final (subject, part) in <(String, Fetched<Object?>?)>[
      ('checkpoint traffic', traffic),
      ('checkpoint forecasts', predictions),
      ('traffic history', history),
    ]) {
      if (part != null &&
          needsUpdatingMark(
            receivedAt: part.receivedAt,
            isOld: part.isOld,
            refreshing: _running != null,
            now: now,
            interval: interval,
          )) {
        children.add(
          UpdatingBanner(subject: subject, receivedAt: part.receivedAt),
        );
      }
    }

    if (_traffic.pending && _predictions.pending) {
      children.add(const LoadingState());
      return children;
    }
    if (traffic == null &&
        predictions == null &&
        trafficError != null &&
        predictionsError != null) {
      children
        ..add(
          ErrorState(error: trafficError, onRetry: () => unawaited(_refresh())),
        )
        ..add(const AttributionFooter(sources: [Attribution.lta]));
      return children;
    }

    final textTheme = Theme.of(context).textTheme;
    final hasCamera =
        traffic?.data.checkpoint.hasCameraCoverage ??
        predictions?.data.checkpoint.hasCameraCoverage ??
        false;

    // Measured now.
    if (trafficError != null) {
      children.add(
        _ErrorLine(
          key: const Key('detail.trafficError'),
          text:
              'Checkpoint traffic could not be loaded: '
              '${trafficError.userMessage}',
        ),
      );
    } else if (traffic == null) {
      children.add(const LoadingState());
    } else {
      final checkpoint = traffic.data.checkpoint;
      if (!checkpoint.hasCameraCoverage) {
        children.addAll(_pairedPart(context, checkpoint.pairedCheckpoint));
      }
      children.add(_Heading('Measured now', style: textTheme.titleMedium));
      for (final direction in Directions.all) {
        final d = _trafficDirection(checkpoint, direction);
        if (d != null) {
          children.add(
            _Section(
              key: Key('detail.dir.$direction'),
              title: directionLabel(direction),
              children: _measuredNow(
                d,
                camera: checkpoint.hasCameraCoverage,
                isOld: traffic.isOld,
              ),
            ),
          );
        }
      }
    }

    // Forecasts.
    children.add(_Heading('Forecasts', style: textTheme.titleMedium));
    if (predictionsError != null) {
      children.add(
        _ErrorLine(
          key: const Key('detail.forecastError'),
          text:
              'Forecasts could not be loaded: '
              '${predictionsError.userMessage}',
        ),
      );
    } else if (predictions == null) {
      children.add(const LoadingState());
    } else {
      final checkpoint = predictions.data.checkpoint;
      for (final direction in Directions.all) {
        final dp = _predictionDirection(checkpoint, direction);
        if (dp != null) {
          children.add(
            _Section(
              key: Key('detail.forecast.$direction'),
              title: directionLabel(direction),
              children: _forecasts(dp, isOld: predictions.isOld),
            ),
          );
        }
      }
    }

    // Last 6 hours: camera checkpoints with a traffic answer only.
    if (traffic != null && traffic.data.checkpoint.hasCameraCoverage) {
      children.add(_Heading('Last 6 hours', style: textTheme.titleMedium));
      final historyError = _history.error;
      if (historyError != null) {
        children.add(
          _ErrorLine(
            key: const Key('detail.historyError'),
            text:
                'Traffic history could not be loaded: '
                '${historyError.userMessage}',
          ),
        );
      } else if (history == null) {
        children.add(const LoadingState());
      } else {
        for (final direction in Directions.all) {
          final dh = _historyDirection(history.data, direction);
          if (dh != null) {
            children.add(
              _Section(
                key: Key('detail.history.$direction'),
                title: directionLabel(direction),
                children: _historyPart(history.data, dh, isOld: history.isOld),
              ),
            );
          }
        }
      }
    }

    // Camera images: camera checkpoints only.
    if (hasCamera) {
      children
        ..add(_Heading('Camera images', style: textTheme.titleMedium))
        ..add(
          CameraImagesView(key: const Key('detail.images'), code: widget.code),
        );
    }

    children.add(const AttributionFooter(sources: [Attribution.lta]));
    return children;
  }

  /// TR9-5: a checkpoint without cameras and its paired checkpoint.
  List<Widget> _pairedPart(BuildContext context, PairedCheckpoint? paired) {
    if (paired == null) {
      return const [PairedEstimateLabel(sourceCheckpoint: null)];
    }
    return [
      Text(
        'No camera at this checkpoint. Its level is a paired estimate copied '
        'from ${paired.name} (${paired.code}).',
        key: const Key('detail.noCamera'),
        softWrap: true,
      ),
      Align(
        alignment: Alignment.centerLeft,
        child: TextButton(
          key: const Key('detail.openPaired'),
          onPressed: () => context.push(AppRoutes.checkpoint(paired.code)),
          child: Text('Open ${paired.name}'),
        ),
      ),
    ];
  }
}

bool _isNotFound(AppError? error) => error?.code == 'not_found';

DirectionTraffic? _trafficDirection(CheckpointTraffic c, String direction) {
  for (final d in c.directions) {
    if (d.direction == direction) {
      return d;
    }
  }
  return null;
}

DirectionPredictions? _predictionDirection(
  CheckpointPredictions c,
  String direction,
) {
  for (final d in c.directions) {
    if (d.direction == direction) {
      return d;
    }
  }
  return null;
}

DirectionHistory? _historyDirection(TrafficHistory h, String direction) {
  for (final d in h.directions) {
    if (d.direction == direction) {
      return d;
    }
  }
  return null;
}

/// TR9-4: what the cameras measured in one direction (or the paired
/// estimate). Density, spacing, saturated share and detection confidence
/// are not shown (design R46, R47).
List<Widget> _measuredNow(
  DirectionTraffic d, {
  required bool camera,
  required bool isOld,
}) {
  final pe = d.pairedEstimate;
  if (pe != null) {
    final level = pe.congestionLevel;
    final observedTo = pe.observedTo;
    return [
      if (level != null) ...[
        LevelChip(level: level),
        if (pe.levelIsProvisional) const ProvisionalLabel(),
      ] else
        Text(AppTexts.noLevel(pe.levelUnavailableReason), softWrap: true),
      ConfidenceBadge(level: pe.confidence),
      if (observedTo != null)
        TimestampLine(
          label: 'Observed at ${pe.sourceCheckpoint}',
          time: observedTo,
          isOld: isOld,
        ),
    ];
  }

  final level = d.congestionLevel;
  final counts = d.counts;
  final observedTo = d.observedTo;
  final observedFrom = d.observedFrom;
  final score = d.congestionScore;
  final thresholds = d.thresholdsVersion;
  return [
    if (level != null) ...[
      LevelChip(level: level),
      if (d.levelIsProvisional) const ProvisionalLabel(),
    ] else
      Text(AppTexts.noLevel(d.levelUnavailableReason), softWrap: true),
    if (camera || counts == null)
      Text(trafficStatusText(d.status), softWrap: true),
    if (counts != null) ...[
      Text(
        AppTexts.vehicles(
          counts.total,
          lowerBound: d.countsAreLowerBound == true,
        ),
      ),
      if (camera) Text(AppTexts.vehiclesByType(counts), softWrap: true),
      if (camera && d.countsAreLowerBound == true)
        const Text(AppTexts.lowerBoundNote, softWrap: true),
    ],
    if (camera && d.regionsConfirmed > 0)
      Text(AppTexts.regionsReporting(d.regionsReporting, d.regionsConfirmed)),
    if (score != null) ScoreText(score: score),
    if (observedTo != null)
      TimestampLine(label: 'Observed', time: observedTo, isOld: isOld),
    if (camera && observedFrom != null && observedFrom != observedTo)
      TimestampLine(
        label: 'Earliest camera image',
        time: observedFrom,
        isOld: isOld,
      ),
    if (level != null && thresholds != null)
      Text('Level thresholds: $thresholds', softWrap: true),
    if (counts != null || level != null)
      CountsConfidenceLine(
        detectorStatus: d.detectorStatus,
        detectorAccuracy: d.detectorAccuracy,
      ),
  ];
}

/// TR9-6: every forecast step of one direction, in the API's order.
List<Widget> _forecasts(DirectionPredictions dp, {required bool isOld}) {
  switch (dp.status) {
    case PredictionStatuses.noForecastYet:
      return const [Text(AppTexts.noForecastYet, softWrap: true)];
    case PredictionStatuses.stale:
      return [Text(AppTexts.staleForecast(dp.generatedAt), softWrap: true)];
    case PredictionStatuses.ok:
      break;
    default:
      return [Text(AppTexts.forecastStatus(dp.status), softWrap: true)];
  }
  if (dp.horizons.isEmpty) {
    return [Text(AppTexts.forecastStatus(dp.status), softWrap: true)];
  }
  final generatedAt = dp.generatedAt;
  final first = dp.horizons.first;
  return [
    for (final h in dp.horizons)
      _HorizonRow(
        key: Key('detail.horizon.${dp.direction}.${h.horizonMinutes}'),
        horizon: h,
        direction: dp,
        isOld: isOld,
      ),
    if (generatedAt != null)
      TimestampLine(label: 'Forecast made', time: generatedAt, isOld: isOld),
    Text(
      'Method: ${methodLabel(first.method)}; model '
      '${first.modelType}/${first.modelVersion}',
      softWrap: true,
    ),
  ];
}

/// One forecast step (TR9-6).
class _HorizonRow extends StatelessWidget {
  const _HorizonRow({
    super.key,
    required this.horizon,
    required this.direction,
    required this.isOld,
  });

  final HorizonPrediction horizon;
  final DirectionPredictions direction;
  final bool isOld;

  @override
  Widget build(BuildContext context) {
    final h = horizon;
    final level = h.congestionLevel;
    final trend = h.trend;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            horizonLabel(h.horizonMinutes),
            style: Theme.of(context).textTheme.labelLarge,
          ),
          TimestampLine(label: 'For', time: h.targetTime, isOld: isOld),
          if (level != null)
            LevelChip(level: level)
          else
            Text(AppTexts.noLevel(null), softWrap: true),
          if (trend != null) Text(trendLabel(trend)),
          ConfidenceBadge(level: h.confidenceLevel),
          Text(h.confidenceBasis, softWrap: true),
          WaitText(
            minutes: h.predictedWaitMinutes,
            lower: h.waitLowerMinutes,
            upper: h.waitUpperMinutes,
            unavailableReason: h.waitUnavailableReason,
          ),
          if (direction.isPairedEstimate)
            PairedEstimateLabel(sourceCheckpoint: direction.sourceCheckpoint),
        ],
      ),
    );
  }
}

/// TR9-7: the last 6 hours of one direction. An old answer marks its own
/// window line '(old data)' too (UI9-7).
List<Widget> _historyPart(
  TrafficHistory history,
  DirectionHistory dh, {
  required bool isOld,
}) {
  if (dh.status != 'ok') {
    return [Text(historyStatusText(dh.status), softWrap: true)];
  }
  if (dh.buckets.isEmpty) {
    return const [Text('No camera data in this window.')];
  }
  var newest = dh.buckets.first;
  for (final bucket in dh.buckets) {
    if (bucket.bucketStart.isAfter(newest.bucketStart)) {
      newest = bucket;
    }
  }
  return [
    HistoryChart(
      history: dh,
      windowStart: history.windowStart,
      windowEnd: history.windowEnd,
    ),
    Text(
      'Five-minute periods with camera data between '
      '${formatSg(history.windowStart)} and ${formatSg(history.windowEnd)}'
      '${isOld ? ' (old data)' : ''}. '
      'Each point is the vehicles in view in the latest image of that '
      'period (all camera regions added up), not the vehicles that passed. '
      'Missing periods are left empty, not filled in.',
      softWrap: true,
    ),
    CountsConfidenceLine(
      detectorStatus: newest.detectorStatus,
      detectorAccuracy: newest.detectorAccuracy,
    ),
  ];
}

/// A section heading of the screen.
class _Heading extends StatelessWidget {
  const _Heading(this.text, {this.style});

  final String text;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 16, bottom: 4),
      child: Text(text, style: style),
    );
  }
}

/// A card holding one direction of one part.
class _Section extends StatelessWidget {
  const _Section({super.key, required this.title, required this.children});

  final String title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: const EdgeInsets.symmetric(vertical: 4),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: Theme.of(context).textTheme.titleSmall),
            const SizedBox(height: 4),
            ...children,
          ],
        ),
      ),
    );
  }
}

/// A one-line error of one call while the other parts are still shown.
class _ErrorLine extends StatelessWidget {
  const _ErrorLine({super.key, required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Text(
        text,
        softWrap: true,
        style: TextStyle(color: Theme.of(context).colorScheme.error),
      ),
    );
  }
}

/// The result of one endpoint call: an answer or the error it threw.
class _Outcome<T> {
  const _Outcome.answer(Fetched<T> this.fetched) : error = null;
  const _Outcome.failed(AppError this.error) : fetched = null;

  final Fetched<T>? fetched;
  final AppError? error;
}

/// Runs one call and keeps its error as an AppError (AE9-1a).
Future<_Outcome<T>> _capture<T>(Future<Fetched<T>> Function() call) async {
  try {
    return _Outcome<T>.answer(await call());
  } catch (error) {
    return _Outcome<T>.failed(asAppError(error));
  }
}

/// What the screen shows for one call (SCR9-8).
class _Part<T> {
  Fetched<T>? shown;
  AppError? error;

  /// Nothing received yet and no error yet (the first load runs).
  bool get pending => shown == null && error == null;

  void clear() {
    shown = null;
    error = null;
  }

  void apply(_Outcome<T> outcome) {
    final fetched = outcome.fetched;
    if (fetched != null) {
      shown = fetched;
      error = null;
      return;
    }
    final failure = outcome.error!;
    final previous = shown;
    if (failure.allowsOldAnswer && previous != null) {
      // Case 1: keep the previous answer of the same request, marked old,
      // with its own receive time.
      shown = Fetched<T>(
        data: previous.data,
        receivedAt: previous.receivedAt,
        oldBecause: failure,
      );
      error = null;
    } else {
      // Case 2: drop it and show the error.
      shown = null;
      error = failure;
    }
  }
}
