// The Analytics tab (docs/ui_simplify_proposal.md, section 2.3): the
// waiting times of one journey over the past 7 days, today, by time of day
// and by checkpoint.
//
// One request: GET /journey/analytics for the shared journey selection. It
// is loaded when the tab opens, on pull to refresh and after the selection
// changes. It is loaded again when the tab is shown again or the app
// resumes and the answer on screen is older than [kWaitsReloadAfter] or of
// another Singapore date. One timer runs while the tab is on screen: it
// fires at the next change of the Singapore date (00:00), marks the figures
// with their day and asks for the answer of the new day. Nothing is asked
// on a schedule otherwise.
//
// Two bases, decided by the API (`display_basis`):
//   observed_waits   the charts show minutes of reported waiting times;
//   level_fallback   the charts show the share of the MEASURED 5-minute
//                    camera periods at Heavy or Severe.
//
// Honesty rules of this screen:
//   - the app adds nothing and averages nothing; every mean, sum, share and
//     "busiest period" comes from the API;
//   - a missing value is words, never 0; a level is never turned into
//     minutes; the congestion score is not shown here;
//   - a title with "Waiting Time" stands only above minutes;
//   - every percentage stands next to its number of measured periods;
//   - with demonstration data every count reads "generated values", and no
//     generated value is called a report;
//   - "today" is the day of the answer. When that day is not the current
//     Singapore date, the page names the day in place of the word "today"
//     (cards, the Today card, a line above the figures, the receive time);
//   - an answer is shown only when it echoes the current selection: never
//     the figures of another journey.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/request_part.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/estimate_labels.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/journey/about_figures_sheet.dart';
import 'package:causeway_traffic/widgets/journey/analytics_summary_card.dart';
import 'package:causeway_traffic/widgets/journey/checkpoint_comparison_chart.dart';
import 'package:causeway_traffic/widgets/journey/journey_selection_panel.dart';
import 'package:causeway_traffic/widgets/journey/peak_hour_bar_chart.dart';
import 'package:causeway_traffic/widgets/journey/weekly_waiting_time_chart.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

/// An answer that does not echo the selection it was asked for is not
/// shown: the screen treats it as an answer it cannot read.
const AppError _wrongJourney = AppError(
  kind: AppErrorKind.badResponse,
  code: 'bad_response',
);

/// An answer older than this is asked again when the tab is shown again or
/// the app resumes. The age is checked at those two moments only; the one
/// timer of the screen is for the change of the Singapore date.
const Duration kWaitsReloadAfter = Duration(minutes: 5);

/// The day the "today" of an answer is ('Tue 8 Dec'), when it is NOT the
/// Singapore date of `now`; null when it is the current date. The day is
/// the API's `daily_end_date`; when that is not a date the app can read,
/// the Singapore date of `retrieved_at`.
String? waitsAnswerOtherDay(JourneyAnalytics analytics, DateTime now) {
  final wall = toSgWallClock(now);
  final parts = analytics.dailyEndDate.split('-').map(int.tryParse).toList();
  final label = AppTexts.apiDay(analytics.dailyEndDate);
  if (label != analytics.dailyEndDate && parts.length == 3) {
    final sameDay =
        parts[0] == wall.year && parts[1] == wall.month && parts[2] == wall.day;
    return sameDay ? null : label;
  }
  return AppTexts.sameSgDay(analytics.retrievedAt, now)
      ? null
      : AppTexts.sgDay(analytics.retrievedAt);
}

class WaitingAnalyticsScreen extends ConsumerStatefulWidget {
  const WaitingAnalyticsScreen({super.key});

  @override
  ConsumerState<WaitingAnalyticsScreen> createState() =>
      _WaitingAnalyticsScreenState();
}

class _WaitingAnalyticsScreenState extends ConsumerState<WaitingAnalyticsScreen>
    with WidgetsBindingObserver {
  final RequestPart<JourneyAnalytics> _part = RequestPart<JourneyAnalytics>();

  /// The request that is running, or null.
  Future<void>? _running;

  /// Counts the requests started; only the latest one's answer is shown.
  int _generation = 0;

  /// The selection changed while this tab was hidden: it reloads when it
  /// is shown again.
  bool _reloadWhenShown = false;

  ValueListenable<TickerModeData>? _tickerMode;

  /// False while the app is in the background.
  bool _resumed = true;

  /// Fires at the next change of the Singapore date, while the tab is shown
  /// and the app is in the foreground: the page is then rebuilt, so nothing
  /// of the day that has ended stays under "today", and the answer of the
  /// new day is asked for. Null while the tab is hidden or the app is in
  /// the background (the day is checked again on return).
  Timer? _dayTimer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    final lifecycle = WidgetsBinding.instance.lifecycleState;
    _resumed = lifecycle == null || lifecycle == AppLifecycleState.resumed;
    // No request is sent before the stored selection has been read. When
    // it is known already, the first load starts here; otherwise the
    // listener in build starts it.
    if (ref.read(journeySelectionProvider) != null) {
      unawaited(_start());
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final notifier = TickerMode.getValuesNotifier(context);
    if (!identical(notifier, _tickerMode)) {
      _tickerMode?.removeListener(_onShownChanged);
      _tickerMode = notifier..addListener(_onShownChanged);
    }
    _armDayTimer();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _tickerMode?.removeListener(_onShownChanged);
    _dayTimer?.cancel();
    super.dispose();
  }

  /// The app came back to the front: an answer that is old by now is asked
  /// again (the tab keeps its state for the life of the process).
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _resumed = state == AppLifecycleState.resumed;
    _armDayTimer();
    if (_resumed) {
      _reloadIfOutdated();
    }
  }

  /// False while another tab or a pushed page covers this screen.
  bool get _shown => _tickerMode?.value.enabled ?? true;

  /// Sets the one timer of this screen: to the next 00:00 of the Singapore
  /// clock while the tab is shown and the app is in the foreground, none
  /// otherwise. When it fires the page is rebuilt (the figures then carry
  /// their day in place of "today"), the answer of the new day is asked
  /// for, and the timer is set for the following midnight.
  void _armDayTimer() {
    _dayTimer?.cancel();
    _dayTimer = null;
    if (!mounted || !_shown || !_resumed) {
      return;
    }
    final wall = toSgWallClock(ref.read(clockProvider).nowUtc());
    final nextDay = DateTime.utc(wall.year, wall.month, wall.day + 1);
    var wait = nextDay.difference(wall);
    if (wait < const Duration(milliseconds: 50)) {
      // Never a busy loop when a timer fires a moment early.
      wait = const Duration(milliseconds: 50);
    }
    _dayTimer = Timer(wait, () {
      if (!mounted) {
        return;
      }
      setState(() {});
      _reloadIfOutdated();
      _armDayTimer();
    });
  }

  void _onShownChanged() {
    if (!mounted) {
      return;
    }
    _armDayTimer();
    if (!_shown) {
      return;
    }
    if (_reloadWhenShown) {
      setState(() {
        _reloadWhenShown = false;
        unawaited(_start());
      });
      return;
    }
    _reloadIfOutdated();
  }

  /// True when the answer on screen is older than [kWaitsReloadAfter], was
  /// received on another Singapore date, or is an answer for another day
  /// than the current Singapore date. Such an answer must not stay under
  /// "Today" as if it were current.
  bool _answerOutdated() {
    final shown = _part.shown;
    if (shown == null) {
      return false;
    }
    final now = ref.read(clockProvider).nowUtc();
    return now.difference(shown.receivedAt) > kWaitsReloadAfter ||
        !AppTexts.sameSgDay(shown.receivedAt, now) ||
        waitsAnswerOtherDay(shown.data, now) != null;
  }

  /// The tab is shown again or the app resumed: an outdated answer is
  /// asked again, once. The figures stay until the new answer arrives, as
  /// on a pull to refresh; the rebuild marks them with their day when the
  /// date has changed. Nothing happens while the tab is hidden (it is
  /// checked again when it is shown) or while a request runs.
  void _reloadIfOutdated() {
    if (!mounted || !_shown || _running != null || !_answerOutdated()) {
      return;
    }
    setState(() {
      unawaited(_start());
    });
  }

  /// The shared selection changed (on this tab or on another one): no
  /// answer of the other journey stays on screen, a running request is
  /// dropped and one more load follows.
  void _onSelection(JourneySelection? previous, JourneySelection? next) {
    if (next == null || next == previous) {
      return;
    }
    setState(() {
      _part.reset();
      _generation++;
      _running = null;
      if (_shown) {
        unawaited(_start());
      } else {
        _reloadWhenShown = true;
      }
    });
  }

  /// Starts a request for the selection as it is now. The caller rebuilds
  /// the screen.
  Future<void> _start() {
    final selection = ref.read(journeySelectionProvider)?.value;
    if (selection == null) {
      return Future<void>.value();
    }
    final future = _load(++_generation, selection);
    _running = future;
    return future;
  }

  Future<void> _load(int generation, JourneySelection selection) async {
    final outcome = await captureRequest<JourneyAnalytics>(
      () => ref
          .read(journeyApiProvider)
          .analytics(
            crossing: selection.crossing,
            direction: selection.direction,
            travelMode: selection.travelMode,
          ),
    );
    if (!mounted || generation != _generation) {
      // The selection changed meanwhile: this result is dropped.
      return;
    }
    setState(() {
      _part.apply(_checked(outcome, selection));
      _running = null;
    });
  }

  /// The selection rule: an answer for another journey is never shown.
  static RequestOutcome<JourneyAnalytics> _checked(
    RequestOutcome<JourneyAnalytics> outcome,
    JourneySelection selection,
  ) {
    final answer = outcome.fetched?.data;
    if (answer != null && !_echoes(answer, selection)) {
      return const RequestOutcome<JourneyAnalytics>.failed(_wrongJourney);
    }
    return outcome;
  }

  static bool _echoes(JourneyAnalytics answer, JourneySelection selection) =>
      selection.matches(
        crossing: answer.crossing,
        direction: answer.direction,
        travelMode: answer.travelMode,
      );

  /// Pull to refresh: the figures stay until the answer arrives. One
  /// request at a time: a pull while one runs waits for it.
  Future<void> _onRefresh() {
    final running = _running;
    if (running != null) {
      return running;
    }
    late Future<void> future;
    setState(() {
      future = _start();
    });
    return future;
  }

  /// "Try again", and "Apply" with an unchanged selection: the skeletons
  /// show and the data is loaded again.
  void _reload() {
    setState(() {
      _part.reset();
      unawaited(_start());
    });
  }

  /// "Change": a sheet with the four dropdowns and the button "Apply".
  Future<void> _openChange() async {
    final current = ref.read(journeySelectionProvider)?.value;
    if (current == null) {
      return;
    }
    // The sheet covers the tab only: the bottom bar stays usable, so the
    // shared selection can change on another tab while the sheet is open.
    // The sheet follows it (see _ChangeSheet): "Apply" never writes back a
    // journey that is no longer the shared one unless the user chose it in
    // the sheet after the change.
    final chosen = await showModalBottomSheet<JourneySelection>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (context) => _ChangeSheet(initial: current),
    );
    if (!mounted || chosen == null) {
      return;
    }
    if (chosen == ref.read(journeySelectionProvider)?.value) {
      // Never a dead button: an unchanged selection reloads the data.
      _reload();
    } else {
      // The listener in build clears the screen and loads the new journey.
      unawaited(ref.read(journeySelectionProvider.notifier).set(chosen));
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<JourneySelectionState?>(
      journeySelectionProvider,
      (previous, next) => _onSelection(previous?.value, next?.value),
    );
    final selection = ref.watch(journeySelectionProvider)?.value;
    // Shown only when it is for the current selection (the listener has
    // cleared it already; this is the second lock).
    final held = _part.shown;
    final fetched =
        held != null && selection != null && _echoes(held.data, selection)
        ? held
        : null;
    final answer = fetched?.data;
    // The clock is read at each build. "Today" on this page is the day of
    // the answer; when that is not the current Singapore date the day is
    // named instead.
    final now = ref.read(clockProvider).nowUtc();
    final otherDay = answer == null ? null : waitsAnswerOtherDay(answer, now);
    // Demonstration data is on the screen when an answer is shown and it
    // has a notice or is synthetic. Worked out at each build; only the
    // pinned notice and the About sheet use it.
    final isDemo =
        answer != null &&
        (answer.notice != null || isSyntheticSource(answer.dataSource));
    final error = _part.error;
    return Scaffold(
      appBar: AppBar(
        title: const Text(AppTexts.navAnalytics),
        actions: const [AppTopActions()],
      ),
      // The demonstration notice is fixed above the list, so it stays on
      // the screen when the list is scrolled.
      body: PinnedDemoNotice(
        show: isDemo,
        notice: answer?.notice,
        child: RefreshIndicator(
          key: const Key('waits.refresh'),
          onRefresh: _onRefresh,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
            children: [
              if (fetched != null && fetched.isOld) ...[
                OldDataBanner(
                  subject: AppTexts.waitsSubject,
                  receivedAt: fetched.receivedAt,
                ),
                const SizedBox(height: AppSpace.sm),
              ],
              _SelectionLine(selection: selection, onChange: _openChange),
              if (fetched != null && otherDay != null) ...[
                const SizedBox(height: AppSpace.sm),
                _OtherDayLine(day: otherDay),
              ],
              if (fetched != null)
                ..._content(fetched.data, otherDay)
              else if (error != null && selection != null)
                ErrorState(
                  key: const Key('waits.error'),
                  error: error,
                  onRetry: _reload,
                )
              else
                const _Skeletons(),
              const SizedBox(height: AppSpace.sm),
              if (fetched != null) ...[
                _LatestLine(analytics: fetched.data, now: now),
                Text(
                  fetched.isOld
                      ? AppTexts.timestamp(
                          'Received',
                          fetched.receivedAt,
                          isOld: true,
                        )
                      // With the day when it was not received today.
                      : AppTexts.waitsReceived(fetched.receivedAt, now: now),
                  key: const Key('waits.updated'),
                  softWrap: true,
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ],
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton(
                  key: const Key('waits.about'),
                  onPressed: () => showAboutFigures(
                    context,
                    topic: AboutTopic.analytics,
                    demo: isDemo,
                    minObservations: answer?.minObservations,
                  ),
                  child: const Text(AppTexts.aboutFigures),
                ),
              ),
              const AttributionFooter(sources: [Attribution.lta]),
            ],
          ),
        ),
      ),
    );
  }

  /// Blocks 2 to 7 of the page, in the form the API's basis asks for.
  List<Widget> _content(JourneyAnalytics analytics, String? otherDay) => [
    _BasisLine(analytics: analytics),
    const SizedBox(height: AppSpace.sm),
    AnalyticsSummaryRow(analytics: analytics, otherDay: otherDay),
    const SizedBox(height: AppSpace.xs),
    WeeklyWaitingTimeChart(
      key: const Key('waits.weekly'),
      analytics: analytics,
    ),
    _TodayCard(analytics: analytics, otherDay: otherDay),
    PeakHourBarChart(key: const Key('waits.dayparts'), analytics: analytics),
    CheckpointComparisonChart(
      key: const Key('waits.comparison'),
      analytics: analytics,
    ),
  ];
}

/// Block 1: the journey in one line, with "Change".
class _SelectionLine extends StatelessWidget {
  const _SelectionLine({required this.selection, required this.onChange});

  /// Null until the stored selection has been read.
  final JourneySelection? selection;
  final VoidCallback onChange;

  @override
  Widget build(BuildContext context) {
    final value = selection;
    return GlassCard(
      key: const Key('waits.selection'),
      padding: const EdgeInsets.symmetric(horizontal: AppSpace.md),
      child: Row(
        children: [
          Expanded(
            child: value == null
                ? const Padding(
                    padding: EdgeInsets.symmetric(vertical: 14),
                    child: SkeletonBox(),
                  )
                // The folded panel of the shared widget, without its own
                // button: the button of this screen has the key
                // `waits.change`.
                : JourneySelectionPanel(
                    value: value,
                    onChanged: (_) {},
                    folded: true,
                  ),
          ),
          TextButton(
            key: const Key('waits.change'),
            style: TextButton.styleFrom(
              minimumSize: const Size(0, 44),
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
            ),
            onPressed: value == null ? null : onChange,
            child: const Text(AppTexts.journeyChange),
          ),
        ],
      ),
    );
  }
}

/// The line above the figures when the answer's day is not the current
/// Singapore date (key `waits.otherDay`): the answer was kept on screen
/// over midnight, or the new one has not arrived yet.
class _OtherDayLine extends StatelessWidget {
  const _OtherDayLine({required this.day});

  /// 'Tue 8 Dec'.
  final String day;

  @override
  Widget build(BuildContext context) => Container(
    key: const Key('waits.otherDay'),
    width: double.infinity,
    color: const Color(0xFFFFE082),
    padding: const EdgeInsets.all(12),
    child: IconTextLine(
      icon: Icons.event,
      color: Colors.black,
      text: AppTexts.waitsOtherDay(day),
      style: const TextStyle(color: Colors.black),
    ),
  );
}

/// The sheet behind "Change": the expanded selection panel with the button
/// "Apply". It edits a draft; the shared selection changes only when
/// "Apply" is pressed.
///
/// The draft follows the shared selection (contract 2.1): the bottom bar
/// stays usable while the sheet is open, so another tab can change the
/// selection. The draft is then reset to the new value, and "Apply" never
/// writes back the journey the sheet was opened with.
class _ChangeSheet extends ConsumerStatefulWidget {
  const _ChangeSheet({required this.initial});

  final JourneySelection initial;

  @override
  ConsumerState<_ChangeSheet> createState() => _ChangeSheetState();
}

class _ChangeSheetState extends ConsumerState<_ChangeSheet> {
  late JourneySelection _draft = widget.initial;

  @override
  Widget build(BuildContext context) {
    // A listener of this kind also runs while the tab is hidden.
    ref.listen<JourneySelectionState?>(journeySelectionProvider, (
      previous,
      next,
    ) {
      final value = next?.value;
      if (value != null && value != previous?.value && value != _draft) {
        setState(() => _draft = value);
      }
    });
    return SafeArea(
      child: SingleChildScrollView(
        key: const Key('waits.sheet'),
        padding: const EdgeInsets.fromLTRB(
          AppSpace.lg,
          0,
          AppSpace.lg,
          AppSpace.xl,
        ),
        child: JourneySelectionPanel(
          value: _draft,
          onChanged: (value) => setState(() => _draft = value),
          folded: false,
          actionLabel: AppTexts.journeyApply,
          onAction: () => Navigator.of(context).pop(_draft),
        ),
      ),
    );
  }
}

/// Block 2: which figures the page shows.
class _BasisLine extends StatelessWidget {
  const _BasisLine({required this.analytics});

  final JourneyAnalytics analytics;

  /// The text for this answer.
  static String textOf(JourneyAnalytics analytics) {
    if (waitsShowMinutes(analytics)) {
      return waitsIsSynthetic(analytics)
          ? AppTexts.waitsBasisObservedDemo
          : AppTexts.waitsBasisObserved;
    }
    if (!waitsNoLevelRule(analytics)) {
      return AppTexts.waitsBasisFallback;
    }
    // No rule gives a level. "No waiting times" is said only when the
    // answer holds none at all: no count today, none in the 7 days and no
    // time of a latest one (that time covers the whole pattern window).
    return hasNoWaits(analytics)
        ? AppTexts.waitsBasisNothing
        : AppTexts.waitsBasisFewNoLevels;
  }

  /// True when the answer holds no waiting time of this journey at all.
  static bool hasNoWaits(JourneyAnalytics analytics) =>
      analytics.today.observationCount == 0 &&
      analytics.week.observationCount == 0 &&
      analytics.latestObservedAt == null;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: AppSpace.xs),
    child: Text(
      textOf(analytics),
      key: const Key('waits.basis'),
      softWrap: true,
      style: Theme.of(context).textTheme.bodyMedium,
    ),
  );
}

/// Block 5: today. Three forms:
///   - basis `observed_waits` with waiting times of today: their rows,
///     under the title "Today's Waiting Time";
///   - no waiting time today: today's congestion from the cameras, under
///     the title "Today's Congestion" (no "Waiting Time" above a level);
///   - basis `level_fallback` WITH waiting times of today: the card says
///     how many there are and shows the API's figure of each checkpoint
///     with its count and its "few reports" mark, then the congestion row.
///     It never says that nothing was recorded. Its title is "Today".
///
/// [otherDay] names the day of the answer when it is not the current
/// Singapore date; the texts then say that day in place of "today".
class _TodayCard extends StatelessWidget {
  const _TodayCard({required this.analytics, required this.otherDay});

  final JourneyAnalytics analytics;
  final String? otherDay;

  /// True when the card lists waiting times: the basis is `observed_waits`
  /// and today has at least one counted waiting time.
  static bool showsMinutes(JourneyAnalytics analytics) =>
      waitsShowMinutes(analytics) && analytics.today.observationCount > 0;

  /// The title of the card for this answer.
  static String titleOf(JourneyAnalytics analytics, {String? otherDay}) {
    if (showsMinutes(analytics)) {
      return AppTexts.waitsTodayTitle(day: otherDay);
    }
    return analytics.today.observationCount > 0
        ? AppTexts.waitsTodayMixedTitle(day: otherDay)
        : AppTexts.waitsTodayLevelTitle(day: otherDay);
  }

  @override
  Widget build(BuildContext context) {
    final minutes = showsMinutes(analytics);
    final t = Theme.of(context).textTheme;
    return GlassCard(
      key: const Key('waits.today'),
      padding: const EdgeInsets.all(AppSpace.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            titleOf(analytics, otherDay: otherDay),
            key: const Key('waits.today.title'),
            softWrap: true,
            style: t.titleSmall,
          ),
          const SizedBox(height: AppSpace.sm),
          if (minutes) ..._observed() else ..._fallback(context),
        ],
      ),
    );
  }

  List<Widget> _observed() {
    final synthetic = waitsIsSynthetic(analytics);
    final today = analytics.today;
    final none = AppTexts.waitsNoneYet(synthetic: synthetic);
    final combined = today.combinedMeanWaitMinutes;
    final shortest = today.minWaitMinutes;
    final longest = today.maxWaitMinutes;
    return [
      // One row per checkpoint, in the travel order of the API answer.
      for (final leg in analytics.legs)
        _legRow(leg, waitsFigureOf(today, leg.checkpointCode), synthetic),
      _TodayRow(
        id: 'both',
        label: AppTexts.waitsRowBothSides,
        value: combined == null ? none : formatMinutes(combined),
        // A sum of two averages: no report measured a whole journey. The
        // mark of few reports names the weak checkpoint with its own
        // count, never the count of both sides together.
        note: combined == null
            ? null
            : today.lowSample
            ? '${AppTexts.waitsNoteSum}, '
                  '${AnalyticsSummaryData.fewWords(analytics, today)}'
            : AppTexts.waitsNoteSum,
        muted: combined == null || today.lowSample,
      ),
      _TodayRow(
        id: 'shortest',
        // With demonstration data the label says "value": a generated
        // value is not a report.
        label: AppTexts.waitsRowShortest(synthetic: synthetic),
        value: shortest == null ? none : formatMinutes(shortest),
        // One report at one checkpoint, not the shortest total.
        note: shortest == null ? null : AppTexts.waitsNoteOneCheckpoint,
        muted: shortest == null,
      ),
      _TodayRow(
        id: 'longest',
        label: AppTexts.waitsRowLongest(synthetic: synthetic),
        value: longest == null ? none : formatMinutes(longest),
        note: longest == null ? null : AppTexts.waitsNoteOneCheckpoint,
        muted: longest == null,
      ),
      _TodayRow(
        id: 'count',
        label: AppTexts.waitsRowCount(synthetic: synthetic),
        value: AppTexts.count(today.observationCount),
        note: null,
        muted: false,
      ),
    ];
  }

  Widget _legRow(JourneyAnalyticsLeg leg, WaitFigure? figure, bool synthetic) {
    final mean = figure?.meanWaitMinutes;
    final label = switch (leg.countryCode) {
      'SG' => AppTexts.waitsRowSgSide,
      'MY' => AppTexts.waitsRowMySide,
      _ => leg.checkpointCode,
    };
    return _TodayRow(
      id: leg.countryCode == 'SG'
          ? 'sg'
          : leg.countryCode == 'MY'
          ? 'my'
          : leg.checkpointCode,
      label: label,
      value: mean == null || figure == null
          ? AppTexts.waitsNoneYet(synthetic: synthetic)
          : AppTexts.waitsMinutesCount(
              mean,
              figure.observationCount,
              synthetic: synthetic,
            ),
      note: mean != null && figure != null && figure.lowSample
          ? AppTexts.waitsFew(figure.observationCount, synthetic: synthetic)
          : null,
      muted: mean == null || (figure?.lowSample ?? true),
    );
  }

  List<Widget> _fallback(BuildContext context) {
    final levels = analytics.levelFallback.today;
    final synthetic = waitsIsSynthetic(analytics);
    final count = analytics.today.observationCount;
    return [
      if (count == 0)
        // Only a count of 0 says that nothing was recorded.
        Text(
          AppTexts.waitsNoneToday(day: otherDay),
          key: const Key('waits.today.none'),
          softWrap: true,
        )
      else ...[
        // Waiting times of today exist, but the basis is the level block
        // (too few in the past 7 days): they are shown as the API gives
        // them, each with its count and its "few reports" mark.
        Text(
          AppTexts.waitsTodayFew(count, synthetic: synthetic, day: otherDay),
          key: const Key('waits.today.few'),
          softWrap: true,
        ),
        const SizedBox(height: AppSpace.xs),
        for (final leg in analytics.legs)
          _legRow(
            leg,
            waitsFigureOf(analytics.today, leg.checkpointCode),
            synthetic,
          ),
      ],
      const SizedBox(height: AppSpace.xs),
      Text(
        waitsNoLevelRule(analytics)
            ? AppTexts.waitsNoLevels
            : AppTexts.waitsTodayShare(
                share: levels.highOrSevereShare,
                levelBuckets: levels.levelBuckets,
                windowBuckets: levels.windowBuckets,
                day: otherDay,
              ),
        key: const Key('waits.today.share'),
        softWrap: true,
      ),
    ];
  }
}

/// One row of the Today card: a label, its value and an optional note.
class _TodayRow extends StatelessWidget {
  const _TodayRow({
    required this.id,
    required this.label,
    required this.value,
    required this.note,
    required this.muted,
  });

  final String id;
  final String label;
  final String value;
  final String? note;
  final bool muted;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    final words = note;
    return Padding(
      key: Key('waits.today.$id'),
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            flex: 5,
            child: Text(label, softWrap: true, style: t.bodyMedium),
          ),
          const SizedBox(width: AppSpace.sm),
          Expanded(
            flex: 6,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.end,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  value,
                  key: Key('waits.today.$id.value'),
                  softWrap: true,
                  textAlign: TextAlign.end,
                  style: t.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                    color: muted ? p.textMuted : null,
                  ),
                ),
                if (words != null)
                  Text(
                    words,
                    key: Key('waits.today.$id.note'),
                    softWrap: true,
                    textAlign: TextAlign.end,
                    style: t.bodySmall,
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// Block 8, first line: how fresh the figures are. With waiting times it
/// is the time of the latest report; in the level fallback the latest
/// camera period.
class _LatestLine extends StatelessWidget {
  const _LatestLine({required this.analytics, required this.now});

  final JourneyAnalytics analytics;

  /// The clock at this build.
  final DateTime now;

  /// The text for this answer.
  static String textOf(JourneyAnalytics analytics, DateTime now) {
    final synthetic = waitsIsSynthetic(analytics);
    final report = AppTexts.waitsLatestReport(
      analytics.latestObservedAt,
      synthetic: synthetic,
    );
    if (waitsShowMinutes(analytics)) {
      return report;
    }
    final bucketAt = analytics.levelFallback.latestBucketAt;
    // A camera period of another day than the current one is given with
    // its day, so an old period never reads as one of today.
    final camera = AppTexts.waitsLatestCameraPeriod(bucketAt, now: now);
    if (analytics.latestObservedAt == null) {
      return camera;
    }
    // The few waiting times that exist keep their own time. Two sentences:
    // the first one ends with a full stop ("No camera period yet" has none
    // of its own).
    final first = camera.endsWith('.') ? camera : '$camera.';
    return '$first $report';
  }

  @override
  Widget build(BuildContext context) => Text(
    textOf(analytics, now),
    key: const Key('waits.latest'),
    softWrap: true,
    style: Theme.of(context).textTheme.bodySmall,
  );
}

/// The placeholders of the first load: blocks only, no text that looks
/// like data.
class _Skeletons extends StatelessWidget {
  const _Skeletons();

  @override
  Widget build(BuildContext context) {
    return const Padding(
      key: Key('waits.loading'),
      padding: EdgeInsets.only(top: AppSpace.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          SkeletonBox(height: 20),
          SizedBox(height: AppSpace.md),
          Row(
            children: [
              Expanded(child: SkeletonBox(height: 104, radius: AppRadius.md)),
              SizedBox(width: AppSpace.sm),
              Expanded(child: SkeletonBox(height: 104, radius: AppRadius.md)),
              SizedBox(width: AppSpace.sm),
              Expanded(child: SkeletonBox(height: 104, radius: AppRadius.md)),
            ],
          ),
          SizedBox(height: AppSpace.md),
          SkeletonBox(height: 200, radius: AppRadius.md),
          SizedBox(height: AppSpace.md),
          SkeletonBox(height: 132, radius: AppRadius.md),
        ],
      ),
    );
  }
}
