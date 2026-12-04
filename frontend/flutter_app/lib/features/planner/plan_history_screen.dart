// The list of the account's stored plans, newest first (contract PL9-8,
// PL9-8a, PL9-9).
//
// History answers are personal, so they are not cached and an old answer
// is never shown: a failed first load or a failed pull to refresh shows the
// error. 'Load more' asks for the next page; only one history request runs
// at a time.

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/confidence_badge.dart';
import 'package:causeway_traffic/widgets/estimate_labels.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:causeway_traffic/widgets/wait_text.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// Plans asked for per page.
const int _pageSize = 20;

class PlanHistoryScreen extends ConsumerStatefulWidget {
  const PlanHistoryScreen({super.key});

  @override
  ConsumerState<PlanHistoryScreen> createState() => _PlanHistoryScreenState();
}

class _PlanHistoryScreenState extends ConsumerState<PlanHistoryScreen> {
  /// Null until the first page has arrived.
  List<PlanSummary>? _items;
  int? _nextBeforeId;
  bool _lastPageHadItems = false;

  /// The error of a failed first load or pull to refresh (the list is gone).
  AppError? _error;

  /// The error of a failed 'Load more' (the list stays).
  AppError? _moreError;

  /// How many history requests are running. 'Load more' is disabled while
  /// any runs (PL9-8a).
  int _running = 0;

  /// Counts first loads and pulls to refresh. A 'Load more' result whose
  /// generation is not the current one is ignored (PL9-8a).
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    _loadFirstPage(keepList: false, rebuild: false);
  }

  /// Loads the first page. A pull to refresh keeps the list on screen until
  /// the answer arrives (keepList), then replaces it or shows the error.
  /// From initState no rebuild is asked for (rebuild false): the first build
  /// follows anyway.
  Future<void> _loadFirstPage({
    required bool keepList,
    bool rebuild = true,
  }) async {
    final generation = ++_generation;
    _running++;
    _moreError = null;
    if (!keepList) {
      _items = null;
      _error = null;
    }
    if (rebuild && mounted) setState(() {});
    try {
      // Future.sync: a call that fails at once still ends after this point.
      final page = await Future.sync(
        () => ref.read(plannerApiProvider).history(limit: _pageSize),
      );
      if (!mounted) return;
      setState(() {
        if (generation != _generation) return;
        _items = List<PlanSummary>.of(page.items);
        _nextBeforeId = page.nextBeforeId;
        _lastPageHadItems = page.items.isNotEmpty;
        _error = null;
      });
    } catch (error) {
      final appError = asAppError(error);
      if (!mounted) return;
      setState(() {
        if (generation != _generation) return;
        _items = null;
        _error = appError;
      });
    } finally {
      if (mounted) {
        setState(() => _running--);
      } else {
        _running--;
      }
    }
  }

  Future<void> _loadMore() async {
    final beforeId = _nextBeforeId;
    if (beforeId == null || _running > 0) return;
    final generation = _generation;
    setState(() {
      _running++;
      _moreError = null;
    });
    try {
      final page = await ref
          .read(plannerApiProvider)
          .history(limit: _pageSize, beforeId: beforeId);
      if (!mounted) return;
      setState(() {
        final items = _items;
        if (generation != _generation || items == null) return;
        // Only plans older than the last one shown are added (no duplicate).
        final lastId = items.isEmpty ? null : items.last.planId;
        items.addAll(
          page.items.where((item) => lastId == null || item.planId < lastId),
        );
        _nextBeforeId = page.nextBeforeId;
        _lastPageHadItems = page.items.isNotEmpty;
      });
    } catch (error) {
      final appError = asAppError(error);
      if (!mounted) return;
      setState(() {
        if (generation != _generation) return;
        _moreError = appError;
      });
    } finally {
      if (mounted) {
        setState(() => _running--);
      } else {
        _running--;
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final demoNotice = _demoNotice();
    return Scaffold(
      appBar: AppBar(title: const Text('My plans')),
      // UI9-6: the demonstration notice is fixed above the list, so it
      // stays on the screen when the list is scrolled.
      body: PinnedDemoNotice(
        show: demoNotice.show,
        notice: demoNotice.notice,
        child: RefreshIndicator(
          key: const Key('history.refresh'),
          onRefresh: () => _loadFirstPage(keepList: true),
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
            children: _children(),
          ),
        ),
      ),
    );
  }

  List<Widget> _children() {
    final error = _error;
    if (error != null) {
      return [
        ErrorState(
          error: error,
          onRetry: () => _loadFirstPage(keepList: false),
        ),
      ];
    }
    final items = _items;
    if (items == null) {
      return const [LoadingState()];
    }
    if (items.isEmpty) {
      return const [
        EmptyState(
          message:
              'No stored plans yet. A plan is stored each time the planner '
              'gives an estimate.',
        ),
      ];
    }
    final moreError = _moreError;
    final showMore = _lastPageHadItems && _nextBeforeId != null;
    return [
      for (final item in items)
        _HistoryItem(key: Key('history.item.${item.planId}'), item: item),
      if (moreError != null)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Text(
            moreError.userMessage,
            key: const Key('history.moreError'),
            softWrap: true,
          ),
        ),
      if (showMore)
        Padding(
          padding: const EdgeInsets.only(top: 12),
          child: FilledButton(
            key: const Key('history.more'),
            onPressed: _running > 0 ? null : _loadMore,
            child: const Text('Load more'),
          ),
        ),
      // The listed levels come from LTA camera rows (PL9-11).
      const AttributionFooter(sources: [Attribution.lta]),
    ];
  }

  /// Whether the pinned demonstration notice is shown, and its text (PL9-9,
  /// UI9-6). It is shown when plans are listed and any listed plan is
  /// synthetic or has a notice; the text is the first notice that is not
  /// null. One such plan marks the whole list (single rows carry no mark).
  /// With an error, while loading and with an empty list no plan is listed,
  /// so it is not shown (the same order as in _children). It is worked out
  /// from the listed plans at each build, and only the pinned notice uses
  /// it.
  ({bool show, String? notice}) _demoNotice() {
    final items = _items;
    if (_error != null || items == null || items.isEmpty) {
      return (show: false, notice: null);
    }
    var isDemo = false;
    String? notice;
    for (final item in items) {
      if (item.notice != null || isSyntheticSource(item.dataSource)) {
        isDemo = true;
        notice ??= item.notice;
      }
    }
    return (show: isDemo, notice: notice);
  }
}

/// One stored plan (PL9-9). A tap opens the plan.
class _HistoryItem extends StatelessWidget {
  const _HistoryItem({super.key, required this.item});

  final PlanSummary item;

  @override
  Widget build(BuildContext context) {
    final i = item;
    return Card(
      child: InkWell(
        onTap: () => context.push(AppRoutes.plan(i.planId)),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                '${i.checkpointCode} - ${directionLabel(i.direction)}',
                softWrap: true,
                style: Theme.of(context).textTheme.titleSmall,
              ),
              TimestampLine(
                label: 'Arriving at the checkpoint',
                time: i.departureAt,
              ),
              const SizedBox(height: 6),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                children: [
                  LevelChip(level: i.congestionLevel),
                  ConfidenceBadge(level: i.confidenceLevel),
                ],
              ),
              const SizedBox(height: 6),
              WaitText(
                minutes: i.predictedWaitMinutes,
                unavailableReason: i.waitUnavailableReason,
              ),
              SavingText(
                minutes: i.checkpointWaitSavingMinutes,
                unavailableReason: i.waitSavingUnavailableReason,
              ),
              if (i.estimateBasis == EstimateBases.historicalPattern)
                PatternLabel(patternNote: i.patternNote),
              // A PlanSummary names no source checkpoint.
              if (i.isPairedEstimate)
                const PairedEstimateLabel(sourceCheckpoint: null),
              TimestampLine(label: 'Plan stored', time: i.createdAt),
            ],
          ),
        ),
      ),
    );
  }
}
