import 'dart:async';

import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/request_part.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/features/home/checkpoint_summary_card.dart';
import 'package:causeway_traffic/features/overview/overview_panels.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// The page "All checkpoints" (docs/ui_simplify_proposal.md, 2.6): the old
/// Home dashboard, pushed from the new Home. It shows what the cameras
/// measured now and the forecasts, for every checkpoint. It reads
/// GET /traffic/current and GET /predictions/current only (owner decision
/// O8-1), never the planner.
///
/// It refreshes every minute while it is visible and the app is in the
/// foreground (SCR9-6), with the same interval as Home. It has a back arrow
/// and no bell and no avatar (contract 5.5). It runs no alert check: the
/// new Home does that (NT9-5).
class OverviewScreen extends ConsumerStatefulWidget {
  const OverviewScreen({super.key});

  @override
  ConsumerState<OverviewScreen> createState() => _OverviewScreenState();
}

class _OverviewScreenState extends ConsumerState<OverviewScreen>
    with WidgetsBindingObserver {
  final RequestPart<TrafficCurrent> _traffic = RequestPart<TrafficCurrent>();
  final RequestPart<PredictionsCurrent> _predictions =
      RequestPart<PredictionsCurrent>();

  /// The refresh that is running, so a pull and the timer never start a
  /// second one at the same time.
  Future<void>? _running;

  Timer? _timer;
  ValueListenable<TickerModeData>? _tickerMode;
  bool _resumed = true;
  bool _active = false;
  bool _activityKnown = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    final lifecycle = WidgetsBinding.instance.lifecycleState;
    _resumed = lifecycle == null || lifecycle == AppLifecycleState.resumed;
    unawaited(_refresh());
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

  /// Visible (not under a hidden branch or a pushed screen) and in the
  /// foreground.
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
    final interval = ref.read(refreshIntervalsProvider).home;
    _timer = Timer.periodic(interval, (_) => unawaited(_refresh()));
  }

  Future<void> _refresh() => _running ??= _load();

  Future<void> _load() async {
    try {
      await Future.wait<void>([_loadTraffic(), _loadPredictions()]);
    } finally {
      _running = null;
    }
  }

  Future<void> _loadTraffic() async {
    final outcome = await captureRequest(
      () => ref.read(trafficApiProvider).current(),
    );
    if (!mounted) {
      return;
    }
    setState(() => _traffic.apply(outcome));
  }

  Future<void> _loadPredictions() async {
    final outcome = await captureRequest(
      () => ref.read(predictionsApiProvider).current(),
    );
    if (!mounted) {
      return;
    }
    setState(() => _predictions.apply(outcome));
  }

  /// True when demonstration (synthetic) data is on this screen: the traffic
  /// answer shown or the predictions answer shown is synthetic (UI9-6). One
  /// synthetic answer marks the whole screen. It is worked out from the
  /// answers shown at each build, and only the pinned notice uses it.
  bool get _showsDemoData {
    final traffic = _traffic.shown;
    final predictions = _predictions.shown;
    return (traffic != null && isSyntheticSource(traffic.data.dataSource)) ||
        (predictions != null && isSyntheticSource(predictions.data.dataSource));
  }

  @override
  Widget build(BuildContext context) {
    final canPop = context.canPop();
    return Scaffold(
      // A pushed page: its only top-bar control is the back arrow. Opened
      // directly (nothing below), the arrow goes to Home.
      appBar: AppBar(
        title: const Text(AppTexts.overviewTitle),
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
      body: PinnedDemoNotice(
        show: _showsDemoData,
        child: RefreshIndicator(
          key: const Key('overview.refresh'),
          onRefresh: _refresh,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
            children: [
              PageWidth(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: _content(context),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  List<Widget> _content(BuildContext context) {
    final traffic = _traffic.shown;
    final predictions = _predictions.shown;
    final trafficError = _traffic.error;
    final predictionsError = _predictions.error;
    final children = <Widget>[];

    if (traffic != null && traffic.isOld) {
      children.add(
        OldDataBanner(
          subject: 'measured traffic',
          receivedAt: traffic.receivedAt,
        ),
      );
    }
    if (predictions != null && predictions.isOld) {
      children.add(
        OldDataBanner(subject: 'forecasts', receivedAt: predictions.receivedAt),
      );
    }
    // SCR9-9: after a long pause the answers shown are marked as updating
    // until the refresh that started on return ends.
    final now = ref.read(clockProvider).nowUtc();
    final interval = ref.read(refreshIntervalsProvider).home;
    bool updating(Fetched<Object?>? part) =>
        part != null &&
        needsUpdatingMark(
          receivedAt: part.receivedAt,
          isOld: part.isOld,
          refreshing: _running != null,
          now: now,
          interval: interval,
        );
    if (updating(traffic)) {
      children.add(
        UpdatingBanner(
          subject: 'measured traffic',
          receivedAt: traffic!.receivedAt,
        ),
      );
    }
    if (updating(predictions)) {
      children.add(
        UpdatingBanner(
          subject: 'forecasts',
          receivedAt: predictions!.receivedAt,
        ),
      );
    }

    if (_traffic.pending && _predictions.pending) {
      children.add(const LoadingState());
      return children;
    }
    if (traffic == null &&
        predictions == null &&
        trafficError != null &&
        predictionsError != null) {
      children.add(
        ErrorState(error: trafficError, onRetry: () => unawaited(_refresh())),
      );
      return children;
    }

    if (trafficError != null) {
      children.add(
        _ErrorLine(
          key: const Key('overview.trafficError'),
          text:
              'Measured traffic could not be loaded: '
              '${trafficError.userMessage}',
        ),
      );
    }
    if (predictionsError != null) {
      children.add(
        _ErrorLine(
          key: const Key('overview.forecastError'),
          text:
              'Forecasts could not be loaded: ${predictionsError.userMessage}',
        ),
      );
    }

    children.add(ResponsiveGrid(children: _cards(traffic, predictions)));
    children.add(
      LayoutBuilder(
        builder: (context, constraints) {
          final map = DashboardMapCard(traffic: traffic?.data);
          final ai = AiOverviewCard(predictions: predictions);
          if (constraints.maxWidth < 900) {
            return Column(children: [map, ai]);
          }
          return Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: map),
              const SizedBox(width: 12),
              Expanded(child: ai),
            ],
          );
        },
      ),
    );

    final textTheme = Theme.of(context).textTheme;
    if (traffic != null) {
      children
        ..add(const SizedBox(height: 16))
        ..add(Text('How levels are worked out', style: textTheme.titleMedium))
        ..add(
          Text(
            traffic.data.levelRule.note,
            key: const Key('overview.levelRule'),
            softWrap: true,
          ),
        );
    }
    if (predictions != null) {
      children
        ..add(const SizedBox(height: 8))
        ..add(
          Text(
            _modelText(predictions.data.servingModel),
            key: const Key('overview.model'),
            softWrap: true,
          ),
        );
    }
    children.add(const SizedBox(height: 8));
    if (traffic != null) {
      children.add(
        TimestampLine(
          label: 'Measured traffic received',
          time: traffic.receivedAt,
          isOld: traffic.isOld,
        ),
      );
    }
    if (predictions != null) {
      children.add(
        TimestampLine(
          label: 'Forecasts received',
          time: predictions.receivedAt,
          isOld: predictions.isOld,
        ),
      );
    }
    children.add(const AttributionFooter(sources: [Attribution.lta]));
    return children;
  }

  /// One card per checkpoint, in the order of the traffic answer, then any
  /// checkpoint only the predictions answer has (matched by code).
  List<Widget> _cards(
    Fetched<TrafficCurrent>? traffic,
    Fetched<PredictionsCurrent>? predictions,
  ) {
    final trafficByCode = <String, CheckpointTraffic>{
      for (final c in traffic?.data.checkpoints ?? const <CheckpointTraffic>[])
        c.checkpointCode: c,
    };
    final predictionsByCode = <String, CheckpointPredictions>{
      for (final c
          in predictions?.data.checkpoints ?? const <CheckpointPredictions>[])
        c.checkpointCode: c,
    };
    final codes = <String>[
      ...trafficByCode.keys,
      ...predictionsByCode.keys.where((c) => !trafficByCode.containsKey(c)),
    ];
    if (codes.isEmpty) {
      if (traffic == null && predictions == null) {
        return const [];
      }
      return const [
        EmptyState(message: 'No checkpoints are set up on the server.'),
      ];
    }
    return [
      for (final code in codes)
        CheckpointSummaryCard(
          code: code,
          name:
              trafficByCode[code]?.checkpointName ??
              predictionsByCode[code]!.checkpointName,
          traffic: trafficByCode[code],
          predictions: predictionsByCode[code],
          trafficIsOld: traffic?.isOld ?? false,
          predictionsIsOld: predictions?.isOld ?? false,
        ),
    ];
  }

  String _modelText(ServingModel? model) {
    if (model == null) {
      return 'Forecasting model: none is serving yet.';
    }
    return 'Forecasting model: ${model.modelType}/${model.version}, '
        'trained on ${model.trainingDataSource} data.';
  }
}

/// A one-line error of one call while the other part is still shown.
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
