// The planner screen (contract PL9-1 to PL9-4).
//
// The user picks a direction, a time of arrival at the checkpoint, an
// optional preferred checkpoint and how many later hours to compare. Each
// tap on 'Get recommendation' is a new request: the answer of the previous
// request is removed at once (SCR9-1). The planner compares checkpoints only;
// it does not estimate the travel time to the checkpoint or the journey time.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/features/planner/plan_answer_view.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/user_settings_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// The labels of the 'compare later hours' choices (0 to 3).
const Map<int, String> _laterLabels = {
  0: 'Only this time',
  1: 'Also 1 hour later',
  2: 'Also up to 2 hours later',
  3: 'Also up to 3 hours later',
};

/// How many days ahead the date picker allows (the API refuses more than
/// 31 days ahead).
const int _maxDaysAhead = 31;

/// The API refuses an arrival time more than 5 minutes in the past
/// (backend PR-3, PAST_TOLERANCE 300 s).
const Duration _pastTolerance = Duration(minutes: 5);

/// An answer older than this is marked as possibly out of date (PL9-3a,
/// 15 minutes (P): forecasts are written every 5 minutes).
const Duration _answerFreshFor = Duration(minutes: 15);

/// How often the screen checks the age of the answer it shows.
const Duration _ageCheckEvery = Duration(minutes: 1);

class PlannerScreen extends ConsumerStatefulWidget {
  const PlannerScreen({super.key});

  @override
  ConsumerState<PlannerScreen> createState() => _PlannerScreenState();
}

class _PlannerScreenState extends ConsumerState<PlannerScreen>
    with WidgetsBindingObserver {
  String _direction = Directions.sgToMy;
  String? _preferred;

  /// Null means 'Now'; otherwise the instant (UTC) the user picked.
  DateTime? _pickedTime;
  int _laterHours = 0;

  /// True once the user chose a direction or a preferred checkpoint, so the
  /// defaults from the travel preferences no longer replace the choice.
  bool _directionTouched = false;
  bool _preferredTouched = false;

  bool _sending = false;
  PlanRequest? _lastRequest;
  Fetched<PlanAnswer>? _answer;
  AppError? _error;

  /// The picked time is outside what the API accepts (PL9-1a).
  String? _timeError;

  /// Rebuilds the screen now and then, so the age mark of the answer is
  /// up to date (PL9-3a). Runs only while an answer is shown.
  Timer? _ageTimer;

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _answer != null && mounted) {
      setState(() {});
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _ageTimer?.cancel();
    super.dispose();
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    // A failed earlier load of the preferences is tried again now, instead
    // of lasting the whole session (PV9-3).
    final current = ref.read(preferencesProvider);
    if (current.hasError) {
      ref.invalidate(preferencesProvider);
    } else {
      final preferences = current.value;
      if (preferences != null) {
        _applyDefaults(preferences);
      }
    }
    ref.listenManual<AsyncValue<Preferences>>(preferencesProvider, (
      previous,
      next,
    ) {
      // An error (or loading) keeps the built-in defaults (PV9-5: the value
      // of an error state is never used).
      if (next.hasError) return;
      final preferences = next.value;
      if (preferences == null || !mounted) return;
      setState(() => _applyDefaults(preferences));
    });
  }

  /// Applies the travel preferences as defaults, unless the user has already
  /// changed the choice (PL9-2). The caller rebuilds the screen.
  void _applyDefaults(Preferences preferences) {
    final usual = preferences.usualDirection;
    if (!_directionTouched && usual != null && Directions.all.contains(usual)) {
      _direction = usual;
    }
    final choices = kDepartureCheckpoints[_direction] ?? const <String>[];
    if (!_preferredTouched) {
      final code = preferences.preferredCheckpointCode;
      _preferred = (code != null && choices.contains(code)) ? code : null;
    } else if (!choices.contains(_preferred)) {
      _preferred = null;
    }
  }

  void _changeDirection(String direction) {
    setState(() {
      _directionTouched = true;
      _direction = direction;
      final choices = kDepartureCheckpoints[direction] ?? const <String>[];
      if (!choices.contains(_preferred)) {
        _preferred = null;
      }
    });
  }

  /// A date picker (Singapore dates, today to 31 days ahead), then a 24-hour
  /// time picker. The Singapore wall time is turned into an instant.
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
      // 'Today' is the Singapore date, not the phone's own date (the
      // emulator runs on UTC; integration note I9-6).
      currentDate: firstDate,
      helpText: 'Date of arrival at the checkpoint (Singapore)',
    );
    if (!mounted || date == null) return;
    final startClock = current ?? nowSg;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: startClock.hour, minute: startClock.minute),
      helpText: 'Time of arrival at the checkpoint (SGT)',
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
        child: child ?? const SizedBox.shrink(),
      ),
    );
    if (!mounted || time == null) return;
    setState(() {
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
    final picked = _pickedTime;
    if (picked != null) {
      // PL9-1a: the API refuses a time more than 5 minutes ago or more than
      // 31 days ahead, so such a time is never sent.
      final now = ref.read(clockProvider).nowUtc();
      if (picked.isBefore(now.subtract(_pastTolerance)) ||
          picked.isAfter(now.add(const Duration(days: _maxDaysAhead)))) {
        setState(() {
          _timeError =
              'Pick a time no earlier than 5 minutes ago and no more than '
              '31 days ahead.';
          _answer = null;
          _error = null;
          _stopAgeTimer();
        });
        return;
      }
    }
    _send(
      PlanRequest(
        direction: _direction,
        departureTime: _pickedTime,
        checkpointCodes: null,
        preferredCheckpointCode: _preferred,
        compareLaterHours: _laterHours,
      ),
    );
  }

  /// Sends one request. The earlier answer or error is removed at once.
  Future<void> _send(PlanRequest request) async {
    setState(() {
      _sending = true;
      _lastRequest = request;
      _answer = null;
      _error = null;
      _timeError = null;
      _stopAgeTimer();
    });
    try {
      final answer = await ref.read(plannerApiProvider).recommend(request);
      if (!mounted) return;
      setState(() {
        _answer = answer;
        _sending = false;
        _ageTimer = Timer.periodic(_ageCheckEvery, (_) {
          if (mounted) setState(() {});
        });
      });
    } catch (error) {
      final appError = asAppError(error);
      if (!mounted) return;
      setState(() {
        _error = appError;
        _sending = false;
      });
    }
  }

  void _stopAgeTimer() {
    _ageTimer?.cancel();
    _ageTimer = null;
  }

  /// The answer that is the thing shown below the form, or null: while a
  /// request is sent, on a time error and on an error no answer is on the
  /// screen. _result and the pinned demonstration notice both use it, so
  /// the notice is there exactly while an answer is.
  Fetched<PlanAnswer>? get _shownAnswer {
    if (_sending || _timeError != null || _error != null) {
      return null;
    }
    return _answer;
  }

  @override
  Widget build(BuildContext context) {
    final shown = _shownAnswer?.data;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Plan a crossing'),
        actions: [
          IconButton(
            key: const Key('planner.history'),
            tooltip: 'My plans',
            icon: const Icon(Icons.history),
            onPressed: () => context.push(AppRoutes.plannerHistory),
          ),
          const AppTopActions(),
        ],
      ),
      // UI9-6: the demonstration notice is fixed above the list (above the
      // form), so it stays on the screen when the answer is scrolled. It is
      // there only while an answer with demonstration data is shown.
      body: PinnedDemoNotice(
        show: shown != null && PlanAnswerView.isDemoAnswer(shown),
        notice: shown?.notice,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          children: [
            const Text(
              'The planner compares checkpoints for the time you expect to '
              'reach the checkpoint. It does not estimate the travel time to '
              'the checkpoint or the total journey time.',
              key: Key('planner.intro'),
              softWrap: true,
            ),
            const SizedBox(height: 16),
            _directionPicker(),
            const SizedBox(height: 12),
            _timePicker(),
            const SizedBox(height: 12),
            _preferredPicker(),
            const SizedBox(height: 8),
            _laterPicker(),
            const SizedBox(height: 16),
            FilledButton(
              key: const Key('planner.submit'),
              onPressed: _sending ? null : _submit,
              child: const Text('Get recommendation'),
            ),
            const SizedBox(height: 16),
            _result(),
          ],
        ),
      ),
    );
  }

  Widget _directionPicker() {
    return SegmentedButton<String>(
      key: const Key('planner.direction'),
      showSelectedIcon: false,
      segments: [
        for (final direction in Directions.all)
          ButtonSegment<String>(
            value: direction,
            label: Text(directionLabel(direction), softWrap: true),
          ),
      ],
      selected: {_direction},
      onSelectionChanged: (selection) {
        if (selection.isEmpty) return;
        _changeDirection(selection.first);
      },
    );
  }

  Widget _timePicker() {
    final picked = _pickedTime;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 6,
          children: [
            ChoiceChip(
              key: const Key('planner.time.now'),
              label: const Text('Now'),
              selected: picked == null,
              onSelected: (_) => setState(() => _pickedTime = null),
            ),
            ChoiceChip(
              key: const Key('planner.time.pick'),
              label: const Text('Pick a time'),
              selected: picked != null,
              onSelected: (_) => _pickTime(),
            ),
          ],
        ),
        if (picked != null)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text(
              'Arriving at the checkpoint: ${formatSg(picked)}',
              key: const Key('planner.time.value'),
              softWrap: true,
            ),
          ),
      ],
    );
  }

  Widget _preferredPicker() {
    final choices = kDepartureCheckpoints[_direction] ?? const <String>[];
    return DropdownButton<String?>(
      key: const Key('planner.preferred'),
      isExpanded: true,
      value: _preferred,
      items: [
        const DropdownMenuItem<String?>(
          value: null,
          child: Text('No preference'),
        ),
        for (final code in choices)
          DropdownMenuItem<String?>(
            value: code,
            child: Text(checkpointLabel(code)),
          ),
      ],
      onChanged: (value) => setState(() {
        _preferredTouched = true;
        _preferred = value;
      }),
    );
  }

  Widget _laterPicker() {
    return DropdownButton<int>(
      key: const Key('planner.later'),
      isExpanded: true,
      value: _laterHours,
      items: [
        for (final entry in _laterLabels.entries)
          DropdownMenuItem<int>(value: entry.key, child: Text(entry.value)),
      ],
      onChanged: (value) {
        if (value == null) return;
        setState(() => _laterHours = value);
      },
    );
  }

  Widget _result() {
    if (_sending) {
      return const LoadingState();
    }
    final timeError = _timeError;
    if (timeError != null) {
      return Text(
        timeError,
        key: const Key('planner.timeError'),
        softWrap: true,
        style: TextStyle(color: Theme.of(context).colorScheme.error),
      );
    }
    final error = _error;
    if (error != null) {
      final request = _lastRequest;
      // PL9-3b: the same request is sent again only when the failure can
      // pass (network, timeout, 5xx); a 4xx answer would be the same again.
      return ErrorState(
        error: error,
        onRetry: request == null || !error.allowsOldAnswer
            ? null
            : () => _send(request),
      );
    }
    final answer = _shownAnswer;
    if (answer != null) {
      final age = ref
          .read(clockProvider)
          .nowUtc()
          .difference(answer.receivedAt);
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          // PL9-3a: an answer kept on screen for a long time is never shown
          // as current.
          if (age > _answerFreshFor)
            Container(
              key: const Key('planner.answerOld'),
              color: const Color(0xFFFFE082),
              padding: const EdgeInsets.all(12),
              margin: const EdgeInsets.only(bottom: 8),
              child: Text(
                AppTexts.oldPlan(answer.receivedAt),
                softWrap: true,
                style: const TextStyle(color: Colors.black),
              ),
            ),
          PlanAnswerView(
            key: const Key('planner.answer'),
            answer: answer.data,
            receivedAt: answer.receivedAt,
            // The screen shows the notice itself, fixed under the title bar.
            showDemoBanner: false,
          ),
        ],
      );
    }
    return const Text(
      'Choose your trip and tap Get recommendation.',
      key: Key('planner.empty'),
      softWrap: true,
    );
  }
}
