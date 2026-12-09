import 'dart:async';

import 'package:causeway_traffic/config/app_info.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/request_part.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/features/home/alert_check.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/providers/user_settings_providers.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/journey/about_figures_sheet.dart';
import 'package:causeway_traffic/widgets/journey/checkpoint_waiting_card.dart';
import 'package:causeway_traffic/widgets/journey/journey_selection_panel.dart';
import 'package:causeway_traffic/widgets/journey/total_waiting_time_card.dart';
import 'package:causeway_traffic/widgets/journey/waiting_time_forecast_chart.dart';
import 'package:causeway_traffic/widgets/journey/weather_holiday_summary.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// Home (docs/ui_simplify_proposal.md, section 2.2): the estimated waiting
/// time of one journey. The user chooses a vehicle, a direction and a
/// crossing; the screen shows the two checkpoints of that journey, the
/// total, the forecast chart and the weather and holidays of today.
///
/// It reads GET /journey/estimate and GET /journey/context. It also reads
/// GET /predictions/current, which is not displayed: it feeds the alert
/// check only (NT9-5), and its failure shows nothing.
///
/// Rules this screen keeps:
///   - No request is sent before the stored selection has been read.
///   - An answer is shown only when it echoes the current selection. After
///     a change of the selection the screen shows skeletons or an error,
///     never the figures of the other journey, also not as "old data".
///   - While the dropdowns differ from the journey that was last checked,
///     no figure of that journey is shown: one line says to press the
///     button. Car minutes never stand under a panel that reads
///     "Motorcycle" (the Planner keeps the same rule).
///   - A time that is not on today's Singapore date is printed with its
///     day, and an answer from long ago is not shown as current while its
///     refresh runs.
///   - It shows API values only: nothing is added, averaged or converted. A
///     missing value is words; a level is never turned into minutes.
///   - It refreshes every minute while it is visible and the app is in the
///     foreground (SCR9-6): no request in the background, one on return.
class HomeScreen extends ConsumerStatefulWidget {
  const HomeScreen({super.key});

  @override
  ConsumerState<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends ConsumerState<HomeScreen>
    with WidgetsBindingObserver {
  final RequestPart<JourneyEstimate> _estimate = RequestPart<JourneyEstimate>();
  final RequestPart<JourneyContext> _context = RequestPart<JourneyContext>();

  /// The shared selection this screen follows: the estimate part belongs
  /// to it. Null until the stored selection has been read.
  JourneySelection? _selection;

  /// What the dropdowns show. It is written to the shared selection only
  /// when "Check Waiting Time" is pressed.
  JourneySelection? _draft;

  /// "Change" was pressed: the panel is expanded until the button is
  /// pressed.
  bool _changeOpen = false;

  /// The requests that are running, one field for each request, so a pull
  /// and the timer never start a second copy of the same request. Each
  /// request is on its own: a slow answer of one never holds up the next
  /// refresh of the others.
  Future<void>? _estimateRunning;
  Future<void>? _contextRunning;
  Future<void>? _predictionsRunning;

  Timer? _timer;

  /// Fires at the next change of the minute: the clock line then shows the
  /// new minute. It runs only while the refresh timer runs.
  Timer? _clockTimer;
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
    // With the stored selection not read yet nothing is sent here: the
    // first load starts when the selection arrives.
    _followSelection();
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
    _clockTimer?.cancel();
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
      // Another tab may have changed the selection while this one was
      // hidden: the new journey is loaded, never the old one refreshed.
      _followSelection();
      unawaited(_refresh());
      _startTimer();
      // Rebuild now, so an answer from long ago is marked as updating while
      // this refresh runs (SCR9-9).
      setState(() {});
    } else {
      _timer?.cancel();
      _timer = null;
      _clockTimer?.cancel();
      _clockTimer = null;
    }
  }

  void _startTimer() {
    _timer?.cancel();
    final interval = ref.read(refreshIntervalsProvider).home;
    _timer = Timer.periodic(interval, (_) => unawaited(_refresh()));
    _armClock();
  }

  /// The clock line ticks: one timer to the next full minute of the clock,
  /// then a rebuild and the next timer. It is stopped with the refresh
  /// timer (hidden screen, app in the background); on return the screen is
  /// rebuilt at once and the timer starts again.
  void _armClock() {
    _clockTimer?.cancel();
    final now = ref.read(clockProvider).nowUtc();
    final intoMinute = Duration(
      seconds: now.second,
      milliseconds: now.millisecond,
      microseconds: now.microsecond,
    );
    var wait = const Duration(minutes: 1) - intoMinute;
    if (wait < const Duration(milliseconds: 50)) {
      // Never a busy loop when a timer fires a moment early.
      wait = const Duration(milliseconds: 50);
    }
    _clockTimer = Timer(wait, () {
      if (!mounted) {
        return;
      }
      // The whole screen is rebuilt: the clock line, and every time that
      // is compared with today's date.
      setState(() {});
      _armClock();
    });
  }

  /// Takes over the shared selection when it differs from the one this
  /// screen follows: the draft is reset to it, the panel folds and the
  /// estimate of the other journey is forgotten. Returns true when it
  /// changed. The caller rebuilds.
  bool _followSelection() {
    final value = ref.read(journeySelectionProvider)?.value;
    if (value == null || value == _selection) {
      return false;
    }
    _selection = value;
    _draft = value;
    _changeOpen = false;
    _estimate.reset();
    return true;
  }

  /// The shared selection was read from the store, or changed (here or on
  /// another tab).
  void _onSelectionChanged() {
    if (!mounted) {
      return;
    }
    final first = _selection == null;
    if (!_followSelection()) {
      return;
    }
    setState(() {});
    if (!_isActive) {
      // A hidden screen reloads when it is shown again.
      return;
    }
    unawaited(first ? _refresh() : _refreshEstimate());
  }

  /// One refresh of the three requests. A request that is still running
  /// is joined, not started a second time. The returned future ends with
  /// the two answers that are shown; GET /predictions/current feeds the
  /// alert check only, so a pull does not wait for it.
  Future<void> _refresh() {
    if (_selection == null) {
      // The stored selection has not been read yet: no request is sent.
      return Future<void>.value();
    }
    unawaited(_refreshPredictions());
    return Future.wait<void>([_refreshEstimate(), _refreshContext()]);
  }

  Future<void> _refreshContext() {
    final running = _contextRunning;
    if (running != null) {
      return running;
    }
    final started = _loadContext();
    _contextRunning = started;
    unawaited(
      started.whenComplete(() {
        if (identical(_contextRunning, started)) {
          _contextRunning = null;
        }
      }),
    );
    return started;
  }

  Future<void> _refreshPredictions() {
    final running = _predictionsRunning;
    if (running != null) {
      return running;
    }
    final started = _loadPredictions();
    _predictionsRunning = started;
    unawaited(
      started.whenComplete(() {
        if (identical(_predictionsRunning, started)) {
          _predictionsRunning = null;
        }
      }),
    );
    return started;
  }

  Future<void> _refreshEstimate() {
    final running = _estimateRunning;
    if (running != null) {
      return running;
    }
    if (_selection == null) {
      return Future<void>.value();
    }
    final started = _loadEstimate();
    _estimateRunning = started;
    unawaited(
      started.whenComplete(() {
        if (identical(_estimateRunning, started)) {
          _estimateRunning = null;
          if (mounted) {
            // The button is enabled again.
            setState(() {});
          }
        }
      }),
    );
    return started;
  }

  Future<void> _loadEstimate() async {
    while (mounted) {
      final selection = _selection;
      if (selection == null) {
        return;
      }
      final outcome = await captureRequest(
        () => ref
            .read(journeyApiProvider)
            .estimate(
              crossing: selection.crossing,
              direction: selection.direction,
              travelMode: selection.travelMode,
            ),
      );
      if (!mounted) {
        return;
      }
      final changed = _followSelection();
      if (changed || _selection != selection) {
        // The selection changed while this request ran: its answer is for
        // another journey and is dropped. One more load follows while the
        // screen is visible; a hidden screen reloads when it is shown again.
        if (changed) {
          setState(() {});
        }
        if (!_isActive) {
          return;
        }
        continue;
      }
      setState(() => _estimate.apply(_checked(outcome, selection)));
      return;
    }
  }

  /// The selection rule: an answer that does not echo the selection it was
  /// asked for is not shown. It counts as an answer the app cannot use.
  RequestOutcome<JourneyEstimate> _checked(
    RequestOutcome<JourneyEstimate> outcome,
    JourneySelection selection,
  ) {
    final fetched = outcome.fetched;
    if (fetched == null || _echoes(fetched.data, selection)) {
      return outcome;
    }
    return const RequestOutcome<JourneyEstimate>.failed(
      AppError(
        kind: AppErrorKind.badResponse,
        code: 'bad_response',
        statusCode: 200,
      ),
    );
  }

  static bool _echoes(JourneyEstimate answer, JourneySelection selection) =>
      selection.matches(
        crossing: answer.crossing,
        direction: answer.direction,
        travelMode: answer.travelMode,
      );

  Future<void> _loadContext() async {
    final outcome = await captureRequest(
      () => ref.read(journeyApiProvider).context(),
    );
    if (!mounted) {
      return;
    }
    setState(() => _context.apply(outcome));
  }

  /// GET /predictions/current is not displayed. It feeds the alert check
  /// only; its failure shows nothing.
  Future<void> _loadPredictions() async {
    final outcome = await captureRequest(
      () => ref.read(predictionsApiProvider).current(),
    );
    if (!mounted) {
      return;
    }
    final fetched = outcome.fetched;
    if (fetched != null) {
      // The alert check runs on its own; a slow settings read never holds
      // up the next refresh.
      unawaited(_checkAlerts(fetched));
    }
  }

  /// NT9-5: the settings and the preferences are read by PV9-3; an error
  /// gives null (then no alert is raised).
  Future<void> _checkAlerts(Fetched<PredictionsCurrent> fetched) async {
    final settings = await _readSettings();
    if (!mounted || settings == null) {
      return;
    }
    final preferences = await _readPreferences();
    if (!mounted) {
      return;
    }
    try {
      await ref
          .read(alertCheckProvider)
          .run(
            predictions: fetched,
            settings: settings,
            preferences: preferences,
          );
    } catch (_) {
      // An alert that cannot be shown never breaks Home.
    }
  }

  Future<NotificationSettings?> _readSettings() async {
    try {
      if (ref.read(notificationSettingsProvider).hasError) {
        ref.invalidate(notificationSettingsProvider);
      }
      return await ref.read(notificationSettingsProvider.future);
    } catch (_) {
      return null;
    }
  }

  Future<Preferences?> _readPreferences() async {
    try {
      if (ref.read(preferencesProvider).hasError) {
        ref.invalidate(preferencesProvider);
      }
      return await ref.read(preferencesProvider.future);
    } catch (_) {
      return null;
    }
  }

  /// "Check Waiting Time": the draft becomes the shared selection and the
  /// panel folds. With an unchanged draft the data is loaded again, so the
  /// button is never dead.
  void _check() {
    final draft = _draft;
    if (draft == null) {
      return;
    }
    setState(() => _changeOpen = false);
    // The state changes at once; saving it runs on.
    unawaited(ref.read(journeySelectionProvider.notifier).set(draft));
    if (_followSelection()) {
      setState(() {});
    }
    unawaited(_refresh());
  }

  /// The estimate that may be shown under [selection]: the answer of this
  /// screen's part, only while the part belongs to that selection and the
  /// answer echoes it.
  Fetched<JourneyEstimate>? _shownEstimate(JourneySelection? selection) {
    final shown = _estimate.shown;
    if (selection == null || selection != _selection || shown == null) {
      return null;
    }
    return _echoes(shown.data, selection) ? shown : null;
  }

  /// True while the dropdowns are open and differ from the journey that was
  /// last checked ([state]). The figures of that journey are then not
  /// shown: they would stand under a panel that names another vehicle,
  /// direction or crossing. They return when the dropdowns are set back.
  bool _selectionIsPending(JourneySelectionState? state) {
    final draft = _draft;
    if (state == null || draft == null) {
      return false;
    }
    final folded = state.isStored && !_changeOpen;
    return !folded && draft != state.value;
  }

  /// True while the weather and holiday answer was received long ago and
  /// its refresh runs (the same rule as for the estimate, SCR9-9). The line
  /// is then not shown: "No public holiday today" from yesterday never
  /// stands as today's.
  bool _contextIsUpdating(DateTime now) {
    final shown = _context.shown;
    return shown != null &&
        needsUpdatingMark(
          receivedAt: shown.receivedAt,
          isOld: shown.isOld,
          refreshing: _contextRunning != null,
          now: now,
          interval: ref.read(refreshIntervalsProvider).home,
        );
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(journeySelectionProvider);
    ref.listen<JourneySelectionState?>(
      journeySelectionProvider,
      (_, _) => _onSelectionChanged(),
    );
    final selection = state?.value;
    final now = ref.read(clockProvider).nowUtc();
    // Everything below follows these two values: the cards, the total, the
    // chart, the banners, the "Received" line and the demonstration notice
    // belong to an answer only while it is on the screen.
    final pending = _selectionIsPending(state);
    final estimate = pending ? null : _shownEstimate(selection);
    final contextUpdating = _contextIsUpdating(now);
    final contextAnswer = contextUpdating ? null : _context.shown;
    // UI9-6: one synthetic answer on the screen marks the whole screen. It
    // is worked out from the answers shown at each build.
    final showsDemoData =
        (estimate != null && isSyntheticSource(estimate.data.dataSource)) ||
        (contextAnswer != null &&
            isSyntheticSource(contextAnswer.data.dataSource));
    final t = Theme.of(context).textTheme;
    return Scaffold(
      appBar: AppBar(
        title: Row(
          children: [
            const GradientIcon(icon: Icons.traffic_rounded),
            const SizedBox(width: AppSpace.sm),
            Flexible(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    kAppName,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: t.titleMedium,
                  ),
                  // The current Singapore minute: _armClock rebuilds the
                  // screen at every change of the minute.
                  Text(
                    AppTexts.homeClock(now),
                    key: const Key('home.clock'),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: t.bodySmall,
                  ),
                ],
              ),
            ),
          ],
        ),
        actions: const [AppTopActions()],
      ),
      // UI9-6: the demonstration notice is fixed above the list, so it
      // stays on the screen when the list is scrolled.
      body: PinnedDemoNotice(
        show: showsDemoData,
        child: RefreshIndicator(
          key: const Key('home.refresh'),
          onRefresh: _refresh,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            // Room at the bottom for the floating navigation bar.
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
            children: [
              PageWidth(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: _content(
                    context,
                    state: state,
                    now: now,
                    pending: pending,
                    estimate: estimate,
                    contextAnswer: contextAnswer,
                    contextUpdating: contextUpdating,
                    showsDemoData: showsDemoData,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  List<Widget> _content(
    BuildContext context, {
    required JourneySelectionState? state,
    required DateTime now,
    required bool pending,
    required Fetched<JourneyEstimate>? estimate,
    required Fetched<JourneyContext>? contextAnswer,
    required bool contextUpdating,
    required bool showsDemoData,
  }) {
    final t = Theme.of(context).textTheme;
    final selection = state?.value;
    final synced = selection != null && selection == _selection;
    final estimateError = synced ? _estimate.error : null;
    final contextError = _context.error;
    const gap = SizedBox(height: AppSpace.md);
    final children = <Widget>[];

    // The amber banners belong to the list and scroll with it.
    if (estimate != null && estimate.isOld) {
      children.add(
        OldDataBanner(
          subject: AppTexts.homeEstimateSubject,
          receivedAt: estimate.receivedAt,
        ),
      );
    }
    if (contextAnswer != null && contextAnswer.isOld) {
      children.add(
        OldDataBanner(
          subject: AppTexts.homeContextSubject,
          receivedAt: contextAnswer.receivedAt,
        ),
      );
    }
    // SCR9-9: after a long pause the estimate shown is marked as updating
    // until the refresh that started on return ends.
    if (estimate != null &&
        needsUpdatingMark(
          receivedAt: estimate.receivedAt,
          isOld: estimate.isOld,
          refreshing: _estimateRunning != null,
          now: now,
          interval: ref.read(refreshIntervalsProvider).home,
        )) {
      children.add(
        UpdatingBanner(
          subject: AppTexts.homeEstimateSubject,
          receivedAt: estimate.receivedAt,
        ),
      );
    }

    // 1. Heading.
    children.add(
      Padding(
        key: const Key('home.heading'),
        padding: const EdgeInsets.only(top: AppSpace.xs),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(AppTexts.homeHeading, softWrap: true, style: t.titleLarge),
            Text(AppTexts.homeSubheading, softWrap: true, style: t.bodySmall),
          ],
        ),
      ),
    );
    children.add(gap);

    // 2. The journey panel: one line once a selection is stored, the four
    // dropdowns on a first run or after "Change".
    final draft = _draft;
    if (state == null || draft == null) {
      children.add(const SkeletonBox(key: Key('home.selection'), height: 44));
    } else {
      final folded = state.isStored && !_changeOpen;
      children.add(
        GlassCard(
          key: const Key('home.selection'),
          margin: EdgeInsets.zero,
          padding: folded
              ? const EdgeInsets.only(left: AppSpace.md, right: AppSpace.xs)
              : const EdgeInsets.all(AppSpace.lg),
          child: JourneySelectionPanel(
            value: folded ? state.value : draft,
            onChanged: (value) => setState(() => _draft = value),
            folded: folded,
            onChange: () => setState(() {
              _draft = state.value;
              _changeOpen = true;
            }),
            actionLabel: AppTexts.homeCheck,
            onAction: _check,
            busy: _estimateRunning != null,
          ),
        ),
      );
    }
    children.add(gap);

    // 3 to 5. The two checkpoint cards, the total and the chart; or their
    // skeletons; or one error panel; or, while the dropdowns differ from
    // the journey that was last checked, one line that says what to do.
    // Nothing is loading then and nothing failed for the journey in the
    // dropdowns, so neither the skeleton nor the error is shown.
    if (pending) {
      children.add(const _PendingSelectionHint());
    } else if (estimate != null && selection != null) {
      children.addAll(_answerBlocks(context, estimate.data, selection, now));
    } else if (estimateError != null) {
      children.add(
        KeyedSubtree(
          key: const Key('home.estimateError'),
          child: ErrorState(
            error: estimateError,
            onRetry: () => unawaited(_refresh()),
          ),
        ),
      );
    } else {
      children.add(const _AnswerSkeleton());
    }
    children.add(gap);

    // 6. Weather and holidays. While an answer from long ago is being
    // refreshed the placeholder stands in its place (SCR9-9).
    if (contextAnswer != null) {
      children.add(WeatherHolidaySummary(data: contextAnswer.data, now: now));
    } else if (contextError != null && !contextUpdating) {
      children.add(
        Text(
          AppTexts.homeContextError,
          key: const Key('home.contextError'),
          softWrap: true,
          style: t.bodySmall,
        ),
      );
    } else {
      children.add(
        const SkeletonBox(key: Key('home.context.loading'), height: 40),
      );
    }
    children.add(const SizedBox(height: AppSpace.sm));

    // 7. The three pushed pages. Home stays below them.
    children.add(
      Wrap(
        spacing: AppSpace.xs,
        children: [
          TextButton.icon(
            key: const Key('home.openMap'),
            onPressed: () => context.push(AppRoutes.map),
            icon: const Icon(Icons.videocam_outlined, size: 18),
            label: const Text(AppTexts.homeOpenMap),
          ),
          TextButton.icon(
            key: const Key('home.openPredictions'),
            onPressed: () => context.push(AppRoutes.predictions),
            icon: const Icon(Icons.insights_outlined, size: 18),
            label: const Text(AppTexts.homeOpenPredictions),
          ),
          TextButton.icon(
            key: const Key('home.openOverview'),
            onPressed: () => context.push(AppRoutes.overview),
            icon: const Icon(Icons.space_dashboard_outlined, size: 18),
            label: const Text(AppTexts.homeOpenOverview),
          ),
        ],
      ),
    );

    // 8. When the estimate reached the phone, and the About sheet.
    children.add(
      Wrap(
        alignment: WrapAlignment.spaceBetween,
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: AppSpace.sm,
        children: [
          if (estimate != null)
            Text(
              AppTexts.received(estimate.receivedAt, now: now),
              key: const Key('home.updated'),
              softWrap: true,
              style: t.bodySmall,
            ),
          TextButton.icon(
            key: const Key('home.about'),
            onPressed: () => unawaited(
              showAboutFigures(
                context,
                topic: AboutTopic.home,
                demo: showsDemoData,
              ),
            ),
            icon: const Icon(Icons.info_outline, size: 18),
            label: const Text(AppTexts.aboutFigures),
          ),
        ],
      ),
    );

    // 9. Credits. The weather provider is credited while a weather value
    // is on the screen.
    children.add(
      AttributionFooter(
        sources: [
          Attribution.lta,
          Attribution.holidays,
          if (contextAnswer != null &&
              WeatherHolidaySummary.showsWeatherValue(contextAnswer.data))
            Attribution.openMeteo,
        ],
      ),
    );
    return children;
  }

  /// The two checkpoint cards in travel order (the order of the answer),
  /// the total and the chart.
  List<Widget> _answerBlocks(
    BuildContext context,
    JourneyEstimate data,
    JourneySelection selection,
    DateTime now,
  ) {
    final isCar = selection.travelMode == TravelModes.car;
    JourneyTotal? totalNow;
    for (final total in data.totals) {
      if (total.horizonMinutes == 0) {
        totalNow = total;
        break;
      }
    }
    final legs = data.legs;
    return [
      IntrinsicHeight(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (var i = 0; i < legs.length; i++) ...[
              if (i > 0) const SizedBox(width: AppSpace.md),
              Expanded(
                child: CheckpointWaitingCard(
                  keyPrefix: 'home.leg.${legs[i].checkpointCode}',
                  data: WaitingCardData.fromLeg(
                    legs[i],
                    travelMode: selection.travelMode,
                    now: now,
                  ),
                  onTap: () => unawaited(
                    context.push(AppRoutes.checkpoint(legs[i].checkpointCode)),
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
      const SizedBox(height: AppSpace.md),
      TotalWaitingTimeCard(
        keyPrefix: 'home.total',
        // The total is the server's. The stored waits are car waits: a car
        // total is never shown for another vehicle.
        minutes: isCar ? totalNow?.totalWaitMinutes : null,
        reason: isCar
            ? totalNow?.totalUnavailableReason
            : JourneyTotalReasons.travelModeNotModelled,
      ),
      const SizedBox(height: AppSpace.md),
      WaitingTimeForecastChart(
        legs: legs,
        travelMode: selection.travelMode,
        now: now,
      ),
    ];
  }
}

/// Stands in place of the cards, the total and the chart while the
/// dropdowns differ from the journey that was last checked. Words only: no
/// figure of the other journey and nothing that looks like data.
class _PendingSelectionHint extends StatelessWidget {
  const _PendingSelectionHint();

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    return GlassCard(
      margin: EdgeInsets.zero,
      padding: const EdgeInsets.all(AppSpace.lg),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 2, right: AppSpace.sm),
            child: Icon(Icons.touch_app_outlined, size: 18, color: p.textMuted),
          ),
          Expanded(
            child: Text(
              AppTexts.homePendingSelection,
              key: const Key('home.pendingSelection'),
              softWrap: true,
              style: t.bodyMedium,
            ),
          ),
        ],
      ),
    );
  }
}

/// The placeholders of the two cards, the total and the chart while the
/// first answer of a selection is loading. No text that looks like data.
class _AnswerSkeleton extends StatelessWidget {
  const _AnswerSkeleton();

  @override
  Widget build(BuildContext context) {
    return const Column(
      key: Key('home.loading'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        Row(
          children: [
            Expanded(child: SkeletonBox(height: 150, radius: AppRadius.md)),
            SizedBox(width: AppSpace.md),
            Expanded(child: SkeletonBox(height: 150, radius: AppRadius.md)),
          ],
        ),
        SizedBox(height: AppSpace.md),
        SkeletonBox(height: 88, radius: AppRadius.md),
        SizedBox(height: AppSpace.md),
        SkeletonBox(height: 200, radius: AppRadius.md),
      ],
    );
  }
}
