// The Planner tab (docs/ui_simplify_proposal.md, section 2.4).
//
// The user picks a journey (vehicle, direction, crossing) and the time of
// arrival at the first checkpoint. Each press of "Calculate Journey" sends
// one POST /journey/plan. The server stores the plan (always as a car plan)
// and counts it against the daily limit, so this screen never sends a
// request on its own: not on a change of the selection and not on a timer.
//
// The selection rule: an answer is on screen only when its echoed crossing,
// direction and vehicle equal the shared selection AND what the panel shows.
// So the figures of one journey never stand under the name of another, and
// car minutes never stand under "Motorcycle" or "Bus".
//
// The planner does not estimate the drive to or between the checkpoints, or
// the total journey time.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/request_part.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/features/planner/journey_plan_view.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/journey/about_figures_sheet.dart';
import 'package:causeway_traffic/widgets/journey/journey_selection_panel.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// How many days ahead the date picker allows (the API refuses more than
/// 31 days ahead). The same limit as the old planner form.
const int _maxDaysAhead = 31;

/// The API refuses an arrival time more than 5 minutes in the past. The
/// same limit as the old planner form.
const Duration _pastTolerance = Duration(minutes: 5);

/// An answer older than this is marked as possibly out of date (the rule
/// PL9-3a of the old planner form: forecasts are written every 5 minutes).
const Duration _answerFreshFor = Duration(minutes: 15);

/// How often the screen checks the age of the answer it shows.
const Duration _ageCheckEvery = Duration(minutes: 1);

/// The Planner tab: one journey at one time, with three later departures.
class JourneyPlannerScreen extends ConsumerStatefulWidget {
  const JourneyPlannerScreen({super.key});

  @override
  ConsumerState<JourneyPlannerScreen> createState() =>
      _JourneyPlannerScreenState();
}

class _JourneyPlannerScreenState extends ConsumerState<JourneyPlannerScreen>
    with WidgetsBindingObserver {
  /// What the panel shows: the shared selection, until the user changes a
  /// dropdown. Null until the shared selection has been read.
  JourneySelection? _draft;

  /// The shared selection the draft was last set from.
  JourneySelection? _followed;

  /// True after "Change": the panel is expanded although a selection is
  /// stored.
  bool _changeOpen = false;

  /// Null means "Leave now"; otherwise the instant (UTC) the user picked.
  DateTime? _pickedTime;

  bool _sending = false;

  /// Counts the requests. An answer that arrives for an older count is
  /// dropped (the selection changed while it was on its way).
  int _generation = 0;

  JourneyPlanRequest? _lastRequest;

  /// The answer or the error of the latest request.
  final RequestPart<JourneyPlan> _plan = RequestPart<JourneyPlan>();

  /// The picked time is outside what the API accepts: the app's own check
  /// before sending, or the API's 422 message for the time.
  String? _timeError;

  /// Rebuilds the screen now and then, so the age mark of the answer is up
  /// to date. Runs only while an answer is held.
  Timer? _ageTimer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _plan.shown != null && mounted) {
      setState(() {});
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _ageTimer?.cancel();
    super.dispose();
  }

  static JourneySelection _selectionOf(JourneyPlanRequest request) =>
      JourneySelection(
        travelMode: request.travelMode,
        direction: request.direction,
        crossing: request.crossing,
      );

  static bool _answerIsFor(JourneyPlan plan, JourneySelection selection) =>
      selection.matches(
        crossing: plan.crossing,
        direction: plan.direction,
        travelMode: plan.travelMode,
      );

  /// The shared selection was read or changed (by this screen or by another
  /// tab). The draft follows it, and nothing of another journey stays: not
  /// its answer, not its error and not a request that is still on its way.
  ///
  /// It is called from the listener of the shared selection and, as a
  /// safety net, at the start of every build (a hidden tab may hear of a
  /// change only when it is shown again). The caller rebuilds the screen.
  void _followSelection(JourneySelection value) {
    if (value == _followed) {
      return;
    }
    _followed = value;
    _draft = value;
    _changeOpen = false;
    final request = _lastRequest;
    if (request == null || _selectionOf(request) == value) {
      return;
    }
    // The latest request was made for another journey.
    if (_sending) {
      _generation++;
      _sending = false;
    }
    _lastRequest = null;
    _plan.reset();
    _timeError = null;
    _stopAgeTimer();
  }

  /// A date picker (Singapore dates, today to 31 days ahead), then a 24-hour
  /// time picker. The Singapore wall time is turned into an instant. The
  /// same rules as the old planner form.
  Future<void> _pickTime() async {
    final nowSg = toSgWallClock(ref.read(clockProvider).nowUtc());
    final firstDate = DateTime(nowSg.year, nowSg.month, nowSg.day);
    final lastDate = DateTime(
      nowSg.year,
      nowSg.month,
      nowSg.day + _maxDaysAhead,
    );
    final current = _pickedTime == null ? null : toSgWallClock(_pickedTime!);
    var initialDate = current == null
        ? firstDate
        : DateTime(current.year, current.month, current.day);
    if (initialDate.isBefore(firstDate) || initialDate.isAfter(lastDate)) {
      initialDate = firstDate;
    }
    final date = await showDatePicker(
      context: context,
      initialDate: initialDate,
      firstDate: firstDate,
      lastDate: lastDate,
      // 'Today' is the Singapore date, not the phone's own date.
      currentDate: firstDate,
      helpText: AppTexts.tripDateHelp,
    );
    if (!mounted || date == null) return;
    final startClock = current ?? nowSg;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: startClock.hour, minute: startClock.minute),
      helpText: AppTexts.tripTimeHelp,
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
        child: child ?? const SizedBox.shrink(),
      ),
    );
    if (!mounted || time == null) return;
    setState(() {
      // An error about the earlier time does not stand under a new time.
      _timeError = null;
      _pickedTime = sgWallClockToUtc(
        date.year,
        date.month,
        date.day,
        time.hour,
        time.minute,
      );
    });
  }

  void _submit() {
    final stored = ref.read(journeySelectionProvider);
    if (stored == null || _sending) {
      return;
    }
    final selection = _draft ?? stored.value;
    final picked = _pickedTime;
    if (picked != null) {
      // The API refuses a time more than 5 minutes ago or more than 31 days
      // ahead, so such a time is never sent.
      final now = ref.read(clockProvider).nowUtc();
      if (picked.isBefore(now.subtract(_pastTolerance)) ||
          picked.isAfter(now.add(const Duration(days: _maxDaysAhead)))) {
        setState(() {
          _timeError = AppTexts.tripTimeRangeError;
          _plan.reset();
          _stopAgeTimer();
        });
        return;
      }
    }
    final request = JourneyPlanRequest(
      crossing: selection.crossing,
      direction: selection.direction,
      travelMode: selection.travelMode,
      departureTime: picked,
    );
    // The request is noted first, so the selection listener sees that the
    // new shared selection is the one of this request.
    _lastRequest = request;
    // The draft becomes the shared selection (and the panel folds) when the
    // plan is requested. A failed save is ignored by the provider.
    unawaited(ref.read(journeySelectionProvider.notifier).set(selection));
    unawaited(_send(request));
  }

  /// Sends one request. An earlier answer stays (dimmed) only when it is an
  /// answer for the same journey; an earlier error goes at once.
  Future<void> _send(JourneyPlanRequest request) async {
    final selection = _selectionOf(request);
    final generation = ++_generation;
    setState(() {
      _sending = true;
      _lastRequest = request;
      _draft = selection;
      _changeOpen = false;
      _timeError = null;
      _plan.error = null;
      final kept = _plan.shown;
      if (kept != null && !_answerIsFor(kept.data, selection)) {
        _plan.shown = null;
        _stopAgeTimer();
      }
    });
    final outcome = await captureRequest<JourneyPlan>(
      () => ref.read(journeyApiProvider).plan(request),
    );
    if (!mounted || generation != _generation) {
      // The selection changed while the request was on its way: its result
      // is dropped.
      return;
    }
    setState(() {
      _sending = false;
      _stopAgeTimer();
      final fetched = outcome.fetched;
      if (fetched != null) {
        if (_answerIsFor(fetched.data, selection)) {
          _plan.shown = fetched;
          _plan.error = null;
          _ageTimer = Timer.periodic(_ageCheckEvery, (_) {
            if (mounted) setState(() {});
          });
        } else {
          // An answer for another journey is never shown.
          _plan.shown = null;
          _plan.error = const AppError(
            kind: AppErrorKind.badResponse,
            code: 'bad_response',
            statusCode: 200,
          );
        }
        return;
      }
      final error = outcome.error!;
      _plan.shown = null;
      if (_isTimeRefusal(error)) {
        _timeError = error.userMessage;
        _plan.error = null;
      } else {
        _plan.error = error;
      }
    });
  }

  /// True for the API's 422 about the time. The other three keys of the
  /// request come from fixed lists, so a 422 without a named field is taken
  /// as one about the time too.
  static bool _isTimeRefusal(AppError error) {
    if (error.statusCode != 422) {
      return false;
    }
    return error.details.isEmpty ||
        error.details.any((detail) => detail.loc.contains('departure_time'));
  }

  static bool _isDailyLimit(AppError error) =>
      error.statusCode == 429 || error.code == 'daily_limit_reached';

  void _stopAgeTimer() {
    _ageTimer?.cancel();
    _ageTimer = null;
  }

  /// The answer that may be on screen for [selection] and the panel's
  /// [draft], or null. The answer view, the links, the footer and the pinned
  /// demonstration notice all use it, so the notice is there exactly while
  /// demonstration figures are.
  Fetched<JourneyPlan>? _answerFor(
    JourneySelection selection,
    JourneySelection draft,
  ) {
    final answer = _plan.shown;
    if (answer == null ||
        !_answerIsFor(answer.data, selection) ||
        !_answerIsFor(answer.data, draft)) {
      return null;
    }
    return answer;
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<JourneySelectionState?>(journeySelectionProvider, (_, next) {
      if (next != null && next.value != _followed && mounted) {
        setState(() => _followSelection(next.value));
      }
    });
    final stored = ref.watch(journeySelectionProvider);
    if (stored != null) {
      _followSelection(stored.value);
    }
    final draft = _draft ?? stored?.value;
    final answer = stored == null || draft == null
        ? null
        : _answerFor(stored.value, draft);
    final shown = answer?.data;
    final isDemo = shown != null && JourneyPlanView.isDemoAnswer(shown);
    return Scaffold(
      appBar: AppBar(
        title: const Text(AppTexts.navPlanner),
        actions: [
          IconButton(
            key: const Key('trip.history'),
            tooltip: AppTexts.tripHistory,
            icon: const Icon(Icons.history),
            onPressed: () => context.push(AppRoutes.plannerHistory),
          ),
          const AppTopActions(),
        ],
      ),
      // The demonstration notice is fixed above the list, so it stays on
      // the screen when the answer is scrolled. It is there only while an
      // answer with demonstration data is shown.
      body: PinnedDemoNotice(
        show: isDemo,
        notice: shown?.notice,
        child: ListView(
          // Room at the bottom for the floating navigation bar.
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
          children: [
            PageWidth(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                mainAxisSize: MainAxisSize.min,
                children: [
                  _selectionCard(stored, draft),
                  const SizedBox(height: AppSpace.sm),
                  _timeRow(),
                  const SizedBox(height: AppSpace.sm),
                  _submitButton(ready: stored != null),
                  if (_timeError != null) ...[
                    const SizedBox(height: AppSpace.sm),
                    Text(
                      _timeError!,
                      key: const Key('trip.timeError'),
                      softWrap: true,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ],
                  const SizedBox(height: AppSpace.md),
                  _result(answer),
                  JourneyPlanLinks(plan: _sending ? null : shown),
                  _footer(answer, isDemo: isDemo),
                  const AttributionFooter(sources: [Attribution.lta]),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  /// Block 1: the journey panel without a button of its own. Folded once a
  /// selection is stored; expanded on a first run or after "Change".
  Widget _selectionCard(
    JourneySelectionState? stored,
    JourneySelection? draft,
  ) {
    if (stored == null || draft == null) {
      // The saved selection is not read yet: no request can be made.
      return const SkeletonBox(
        key: Key('trip.selection.loading'),
        height: 44,
        radius: AppRadius.md,
      );
    }
    final folded = stored.isStored && !_changeOpen;
    return GlassCard(
      key: const Key('trip.selection'),
      margin: EdgeInsets.zero,
      padding: folded
          ? const EdgeInsets.symmetric(horizontal: AppSpace.md)
          : const EdgeInsets.all(AppSpace.lg),
      child: JourneySelectionPanel(
        value: draft,
        onChanged: (value) => setState(() => _draft = value),
        folded: folded,
        onChange: _sending ? null : () => setState(() => _changeOpen = true),
      ),
    );
  }

  /// Block 2: "Leave now" or a picked date and time.
  Widget _timeRow() {
    final picked = _pickedTime;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Wrap(
          spacing: AppSpace.sm,
          runSpacing: AppSpace.xs,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            ChoiceChip(
              key: const Key('trip.time.now'),
              label: const Text(AppTexts.tripLeaveNow),
              selected: picked == null,
              // An error about the earlier time goes with that time.
              onSelected: (_) => setState(() {
                _pickedTime = null;
                _timeError = null;
              }),
            ),
            ChoiceChip(
              key: const Key('trip.time.pick'),
              label: const Text(AppTexts.tripPickTime),
              selected: picked != null,
              onSelected: (_) => _pickTime(),
            ),
            if (picked != null)
              Text(
                AppTexts.sgDayClock(picked),
                key: const Key('trip.time.value'),
                softWrap: true,
              ),
          ],
        ),
        Text(
          AppTexts.tripTimeCaption,
          softWrap: true,
          style: Theme.of(context).textTheme.bodySmall,
        ),
      ],
    );
  }

  /// Block 3. While a request runs the button is disabled and shows a small
  /// spinner; otherwise every press sends a request.
  Widget _submitButton({required bool ready}) {
    return FilledButton(
      key: const Key('trip.submit'),
      onPressed: _sending || !ready ? null : _submit,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          if (_sending) ...[
            const SizedBox(
              key: Key('trip.submit.busy'),
              width: 16,
              height: 16,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
            const SizedBox(width: AppSpace.sm),
          ],
          const Flexible(
            child: Text(
              AppTexts.tripSubmit,
              softWrap: true,
              textAlign: TextAlign.center,
            ),
          ),
        ],
      ),
    );
  }

  /// Blocks 5 to 7, or what stands in their place.
  Widget _result(Fetched<JourneyPlan>? answer) {
    final now = ref.read(clockProvider).nowUtc();
    if (_sending) {
      if (answer == null) {
        return const _AnswerSkeleton();
      }
      // The earlier answer of the same journey stays, dimmed, until the new
      // one arrives.
      return IgnorePointer(
        child: Opacity(
          key: const Key('trip.answerDimmed'),
          opacity: 0.45,
          child: JourneyPlanView(
            key: const Key('trip.answer'),
            plan: answer.data,
            now: now,
          ),
        ),
      );
    }
    final error = _plan.error;
    if (error != null) {
      if (_isDailyLimit(error)) {
        return Padding(
          padding: const EdgeInsets.symmetric(vertical: AppSpace.md),
          child: Text(
            AppTexts.tripLimit,
            key: const Key('trip.limit'),
            softWrap: true,
            textAlign: TextAlign.center,
          ),
        );
      }
      final request = _lastRequest;
      // The same request is sent again only when the failure can pass
      // (network, timeout, 5xx); a 4xx answer would be the same again.
      return KeyedSubtree(
        key: const Key('trip.error'),
        child: ErrorState(
          error: error,
          onRetry: request == null || !error.allowsOldAnswer
              ? null
              : () => unawaited(_send(request)),
        ),
      );
    }
    if (answer != null) {
      final age = now.difference(answer.receivedAt);
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          // An answer kept on screen for a long time is never shown as
          // current.
          if (age > _answerFreshFor)
            Container(
              key: const Key('trip.answerOld'),
              color: const Color(0xFFFFE082),
              padding: const EdgeInsets.all(AppSpace.md),
              margin: const EdgeInsets.only(bottom: AppSpace.sm),
              child: Text(
                AppTexts.tripAnswerOld(answer.receivedAt),
                softWrap: true,
                style: const TextStyle(color: Colors.black),
              ),
            ),
          JourneyPlanView(
            key: const Key('trip.answer'),
            plan: answer.data,
            now: now,
          ),
        ],
      );
    }
    return const KeyedSubtree(
      key: Key('trip.empty'),
      child: EmptyState(message: AppTexts.tripEmpty),
    );
  }

  /// Block 9: when the answer reached the phone, and the About sheet.
  Widget _footer(Fetched<JourneyPlan>? answer, {required bool isDemo}) {
    return Wrap(
      spacing: AppSpace.sm,
      crossAxisAlignment: WrapCrossAlignment.center,
      alignment: WrapAlignment.spaceBetween,
      children: [
        if (answer != null)
          Text(
            AppTexts.receivedDated(answer.receivedAt),
            key: const Key('trip.received'),
            softWrap: true,
            style: Theme.of(context).textTheme.bodySmall,
          ),
        TextButton.icon(
          key: const Key('trip.about'),
          onPressed: () => showAboutFigures(
            context,
            topic: AboutTopic.planner,
            demo: isDemo,
          ),
          icon: const Icon(Icons.info_outline, size: 18),
          label: const Text(AppTexts.aboutFigures),
        ),
      ],
    );
  }
}

/// Placeholders while the first answer of a journey is on its way. No text
/// that looks like data.
class _AnswerSkeleton extends StatelessWidget {
  const _AnswerSkeleton();

  @override
  Widget build(BuildContext context) {
    return const Column(
      key: Key('trip.loading'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        SkeletonBox(height: 20, width: 140),
        SizedBox(height: AppSpace.sm),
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
        SkeletonBox(height: 160, radius: AppRadius.md),
      ],
    );
  }
}
