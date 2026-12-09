// The analytics screen (contract AN9-1 to AN9-7). Since the UI
// simplification of 9 December 2026 it is the page "Advanced analytics",
// opened from Profile (/settings/advanced-analytics). The Analytics tab is
// waiting_analytics_screen.dart.
//
// Analytics are counts of camera rows over the API's default date ranges.
// They carry no confidence level, so each figure says how many rows and
// 5-minute periods it rests on. Only one analytics request runs at a time:
// the selectors are disabled while it runs (the API allows only a few at
// once, F9-10).

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/features/analytics/analytics_chart.dart';
import 'package:causeway_traffic/models/analytics_models.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/estimate_labels.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

/// The subject of the old-data banner of this screen.
const String _oldSubject = 'analytics';

class AnalyticsScreen extends ConsumerStatefulWidget {
  const AnalyticsScreen({super.key});

  @override
  ConsumerState<AnalyticsScreen> createState() => _AnalyticsScreenState();
}

class _AnalyticsScreenState extends ConsumerState<AnalyticsScreen> {
  AnalyticsKind _kind = AnalyticsKind.daily;
  String? _checkpoint;
  String? _direction;

  /// The answer on screen (live or old), or null.
  Fetched<AnalyticsAnswer>? _fetched;

  /// The error of the latest request when nothing can be shown.
  AppError? _error;

  /// Counts the requests started; only the latest one's answer is shown.
  int _requestId = 0;

  /// The request that is running, or null.
  Future<void>? _running;

  bool get _busy => _running != null;

  @override
  void initState() {
    super.initState();
    _start(newRequest: true);
  }

  /// Starts a request with the selectors as they are now. A new request
  /// (newRequest) removes the figures on screen at once; a pull to refresh
  /// of the same request keeps them until the answer arrives (SCR9-1).
  /// The caller rebuilds the screen.
  Future<void> _start({required bool newRequest}) {
    final id = ++_requestId;
    if (newRequest) {
      _fetched = null;
    }
    _error = null;
    final future = _run(
      id: id,
      kind: _kind,
      checkpoint: _checkpoint,
      direction: _direction,
      previous: _fetched,
    );
    _running = future;
    return future;
  }

  Future<void> _run({
    required int id,
    required AnalyticsKind kind,
    required String? checkpoint,
    required String? direction,
    required Fetched<AnalyticsAnswer>? previous,
  }) async {
    try {
      // Future.sync: a call that fails at once still ends after _start has
      // stored this request as the running one.
      final fetched = await Future.sync(
        () => ref
            .read(analyticsApiProvider)
            .fetch(kind, checkpoint: checkpoint, direction: direction),
      );
      if (!mounted || id != _requestId) return;
      setState(() {
        _fetched = fetched;
        _error = null;
        _running = null;
      });
    } catch (error) {
      final appError = asAppError(error);
      if (!mounted || id != _requestId) return;
      setState(() {
        if (appError.allowsOldAnswer && previous != null) {
          // The same request failed: the last answer stays, marked old
          // (SCR9-8 case 1), with its own receive time.
          _fetched = Fetched(
            data: previous.data,
            receivedAt: previous.receivedAt,
            oldBecause: appError,
          );
        } else {
          _fetched = null;
          _error = appError;
        }
        _running = null;
      });
    }
  }

  void _newRequest() {
    // A block body: a setState callback must not return the Future.
    setState(() {
      _start(newRequest: true);
    });
  }

  Future<void> _onRefresh() {
    final running = _running;
    if (running != null) {
      // One request at a time: a pull while one runs waits for it.
      return running;
    }
    late Future<void> future;
    setState(() {
      future = _start(newRequest: false);
    });
    return future;
  }

  void _chooseKind(AnalyticsKind? kind) {
    if (kind == null || kind == _kind) return;
    _kind = kind;
    if (kind == AnalyticsKind.checkpointComparison) {
      _checkpoint = null;
    }
    _newRequest();
  }

  void _chooseCheckpoint(String? checkpoint) {
    if (checkpoint == _checkpoint) return;
    _checkpoint = checkpoint;
    _newRequest();
  }

  void _chooseDirection(String? direction) {
    if (direction == _direction) return;
    _direction = direction;
    _newRequest();
  }

  @override
  Widget build(BuildContext context) {
    final fetched = _fetched;
    final answer = fetched?.data;
    // UI9-6: demonstration data is on the screen when an answer is shown
    // and it has a notice or is synthetic. Worked out here at each build;
    // only the pinned notice uses it.
    final isDemo =
        answer != null &&
        (answer.notice != null || isSyntheticSource(answer.dataSource));
    return Scaffold(
      appBar: AppBar(
        title: const Text(AppTexts.advancedAnalyticsTitle),
        actions: const [AppTopActions()],
      ),
      // The demonstration notice is fixed above the list, so it stays on
      // the screen when the list is scrolled.
      body: PinnedDemoNotice(
        show: isDemo,
        notice: answer?.notice,
        child: RefreshIndicator(
          key: const Key('analytics.refresh'),
          onRefresh: _onRefresh,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
            children: [
              if (fetched != null) ..._banners(fetched),
              _selectors(),
              const SizedBox(height: 12),
              ..._content(fetched),
              AttributionFooter(sources: _footerSources(_kind)),
            ],
          ),
        ),
      ),
    );
  }

  /// The old-data banner of an old answer (the first item of the list).
  List<Widget> _banners(Fetched<AnalyticsAnswer> fetched) {
    return [
      if (fetched.isOld)
        OldDataBanner(subject: _oldSubject, receivedAt: fetched.receivedAt),
      if (fetched.isOld) const SizedBox(height: 8),
    ];
  }

  Widget _selectors() {
    final enabled = !_busy;
    final comparison = _kind == AnalyticsKind.checkpointComparison;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        DropdownButton<AnalyticsKind>(
          key: const Key('analytics.kind'),
          isExpanded: true,
          value: _kind,
          items: [
            for (final kind in AnalyticsKind.values)
              DropdownMenuItem<AnalyticsKind>(
                value: kind,
                child: Text(kind.label),
              ),
          ],
          onChanged: enabled ? _chooseKind : null,
        ),
        DropdownButton<String?>(
          key: const Key('analytics.checkpoint'),
          isExpanded: true,
          value: comparison ? null : _checkpoint,
          items: [
            const DropdownMenuItem<String?>(
              value: null,
              child: Text('All camera checkpoints'),
            ),
            for (final code in kCheckpointCodes)
              DropdownMenuItem<String?>(
                value: code,
                child: Text(checkpointLabel(code)),
              ),
          ],
          onChanged: (enabled && !comparison) ? _chooseCheckpoint : null,
        ),
        DropdownButton<String?>(
          key: const Key('analytics.direction'),
          isExpanded: true,
          value: _direction,
          items: [
            const DropdownMenuItem<String?>(
              value: null,
              child: Text('Both directions'),
            ),
            for (final direction in Directions.all)
              DropdownMenuItem<String?>(
                value: direction,
                child: Text(directionLabel(direction)),
              ),
          ],
          onChanged: enabled ? _chooseDirection : null,
        ),
      ],
    );
  }

  List<Widget> _content(Fetched<AnalyticsAnswer>? fetched) {
    if (fetched == null) {
      final error = _error;
      if (error != null && !_busy) {
        return [ErrorState(error: error, onRetry: _newRequest)];
      }
      return const [LoadingState()];
    }
    final answer = fetched.data;
    return [
      TimestampLine(
        label: 'Received',
        time: fetched.receivedAt,
        isOld: fetched.isOld,
      ),
      Text(
        'Dates: ${formatApiDate(answer.startDate)} to '
        '${formatApiDate(answer.endDate)} (Singapore dates)',
        key: const Key('analytics.dates'),
        softWrap: true,
      ),
      const SizedBox(height: 8),
      Text(
        answer.levelRule.note,
        key: const Key('analytics.levelRule'),
        softWrap: true,
      ),
      Text(answer.scoreNote, softWrap: true),
      Text(answer.waitNote, softWrap: true),
      Text(answer.groupingNote, softWrap: true),
      const SizedBox(height: 12),
      if (answer.pairs.isEmpty)
        const EmptyState(message: 'No checkpoint pairs in this answer.')
      else
        for (final pair in answer.pairs)
          _PairCard(
            key: Key('analytics.pair.${pair.checkpointCode}.${pair.direction}'),
            pair: pair,
            kind: answer.kind,
            minBucketsPerFigure: answer.minBucketsPerFigure,
          ),
    ];
  }

  static List<Attribution> _footerSources(AnalyticsKind kind) {
    switch (kind) {
      case AnalyticsKind.weatherImpact:
        return const [Attribution.lta, Attribution.openMeteo];
      case AnalyticsKind.holidayImpact:
        return const [Attribution.lta, Attribution.holidays];
      default:
        return const [Attribution.lta];
    }
  }
}

/// One checkpoint and direction of an analytics answer (AN9-4).
class _PairCard extends StatelessWidget {
  const _PairCard({
    super.key,
    required this.pair,
    required this.kind,
    required this.minBucketsPerFigure,
  });

  final PairAnalytics pair;

  /// The answer's kind with underscores (trap T16).
  final String kind;
  final int minBucketsPerFigure;

  @override
  Widget build(BuildContext context) {
    final p = pair;
    final weatherArea = p.weatherArea;
    final peakHours = p.peakHours;
    final peakMeasure = p.peakMeasure;
    final score = AnalyticsChart.usesScore(p);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              '${p.checkpointName} - ${directionLabel(p.direction)}',
              softWrap: true,
              style: Theme.of(context).textTheme.titleMedium,
            ),
            if (p.isPairedEstimate)
              PairedEstimateLabel(sourceCheckpoint: p.sourceCheckpoint),
            if (p.status != 'ok')
              Text(analyticsStatusText(p.status), softWrap: true),
            if (weatherArea != null)
              Text(weatherAreaLabel(weatherArea), softWrap: true),
            if (peakHours != null) ...[
              if (peakMeasure != null)
                Text(peakMeasureLabel(peakMeasure), softWrap: true),
              Text(_peakHoursText(peakHours), softWrap: true),
            ],
            const SizedBox(height: 4),
            const Text(AppTexts.analyticsConfidence, softWrap: true),
            const SizedBox(height: 8),
            if (p.figures.isEmpty)
              const Text('No figures for these dates.', softWrap: true)
            else ...[
              AnalyticsChart(pair: p, kind: kind),
              const SizedBox(height: 8),
              for (final figure in p.figures)
                _FigureRow(
                  key: Key(
                    'analytics.figure.${p.checkpointCode}.${p.direction}.'
                    '${figure.key}',
                  ),
                  figure: figure,
                  kind: kind,
                  usesScore: score,
                  minBucketsPerFigure: minBucketsPerFigure,
                ),
            ],
          ],
        ),
      ),
    );
  }

  static String _peakHoursText(List<int> hours) {
    if (hours.isEmpty) {
      return 'Peak hours: no hour has enough data yet.';
    }
    final names = hours.map((h) => '${h.toString().padLeft(2, '0')}:00');
    return 'Peak hours (SGT): ${names.join(', ')}';
  }
}

/// One figure of a pair: its value or why there is none, and what it rests
/// on (AN9-6).
class _FigureRow extends StatelessWidget {
  const _FigureRow({
    super.key,
    required this.figure,
    required this.kind,
    required this.usesScore,
    required this.minBucketsPerFigure,
  });

  final AnalyticsFigure figure;
  final String kind;
  final bool usesScore;
  final int minBucketsPerFigure;

  @override
  Widget build(BuildContext context) {
    final f = figure;
    final shares = f.levelShares;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            analyticsFigureLabel(kind, f.key),
            softWrap: true,
            style: Theme.of(context).textTheme.titleSmall,
          ),
          Text(_valueText(), softWrap: true),
          for (final entry in f.levelUnavailable.entries)
            Text(
              'No level for ${entry.value} periods: '
              '${levelUnavailableText(entry.key)}',
              softWrap: true,
            ),
          Text(
            'Rows: ${f.recordRows}; 5-minute periods: ${f.buckets} '
            '(${f.completeBuckets} complete); days: ${f.distinctDates}',
            softWrap: true,
          ),
          if (shares != null)
            Text(
              'Levels: low ${formatPercent(shares.low)}, '
              'moderate ${formatPercent(shares.moderate)}, '
              'high ${formatPercent(shares.high)}, '
              'severe ${formatPercent(shares.severe)}',
              softWrap: true,
            ),
          Text(
            'Dates: ${formatApiDate(f.firstDate)} to '
            '${formatApiDate(f.lastDate)}',
            softWrap: true,
          ),
        ],
      ),
    );
  }

  /// The figure's value by the measure of the pair, or why it is withheld.
  /// The API withholds the score on level_buckets and the vehicle mean on
  /// complete_buckets.
  String _valueText() {
    final f = figure;
    if (usesScore) {
      final score = f.meanCongestionScore;
      return score != null
          ? 'Mean congestion score: ${formatOneDecimal(score)} of 100'
          : 'No score: ${f.levelBuckets} periods with a level, '
                '$minBucketsPerFigure needed';
    }
    final vehicles = f.meanVehicleCount;
    return vehicles != null
        ? 'Mean vehicles in view per 5-minute period (all camera regions '
              'added up): ${formatOneDecimal(vehicles)}'
        : 'Not enough data: ${f.completeBuckets} complete 5-minute periods, '
              '$minBucketsPerFigure needed';
  }
}
