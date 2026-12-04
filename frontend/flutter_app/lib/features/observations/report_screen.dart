// The report screen (Phase 10 contract RP10-1 to RP10-19): the user sends
// ONE waiting time they measured themself to POST /observations.
//
// What the screen asks for is exactly what the API needs: the checkpoint,
// the direction, how the user travelled, the time they joined the queue and
// the whole minutes they waited. Nothing is filled in for the user and
// nothing is taken from a forecast, a count or a score (RP10-4). The app
// cannot know beforehand whether the server accepts reports, so the form is
// shown and a refusal appears after 'Send report' (RP10-17). Nothing is kept
// on the phone and nothing is sent again by itself (RP10-9).

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/observation_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/providers/user_settings_providers.dart';
import 'package:causeway_traffic/services/observations_api.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

/// The API accepts 0 to 600 minutes (ObservationCreate.wait_minutes).
const int _maxWaitMinutes = 600;

/// The API accepts a report for 24 hours after the join time (a server
/// setting; the form applies the same limit, RP10-7).
const Duration _maxReportAge = Duration(hours: 24);

class ReportScreen extends ConsumerStatefulWidget {
  const ReportScreen({super.key});

  @override
  ConsumerState<ReportScreen> createState() => _ReportScreenState();
}

class _ReportScreenState extends ConsumerState<ReportScreen> {
  // The five entries. All start empty (RP10-4).
  String? _checkpoint;
  String? _direction;
  String? _mode;

  /// The instant (UTC) the user joined the queue; null until both pickers
  /// were confirmed.
  DateTime? _joinedAt;
  final TextEditingController _minutes = TextEditingController();

  /// True from the tap on 'Send report' until the answer (RP10-9).
  bool _sending = false;

  /// A check of the form failed; nothing was sent (RP10-7).
  String? _formError;

  /// The text for a failed send (RP10-13, RP10-14).
  String? _refusal;

  /// The server's answer to a stored report (RP10-10, RP10-12).
  SentReport? _result;

  /// What was sent for that answer. Kept only to tell the user when the
  /// server answered with OTHER stored values (answer 200, RP10-12).
  WaitReportRequest? _sentRequest;

  /// Marks the place of the error texts, so they can be scrolled into view.
  final GlobalKey _messagesKey = GlobalKey();

  /// Tells the bottom bar that a send is pending (RP10-9). Read once in
  /// initState, so it can still be switched off if the answer arrives
  /// after this screen is gone.
  late final ReportSendingFlag _sendingFlag;

  @override
  void initState() {
    super.initState();
    _sendingFlag = ref.read(reportSendingProvider.notifier);
  }

  @override
  void dispose() {
    _minutes.dispose();
    super.dispose();
  }

  /// A change of an entry removes the form error of the last tap. The
  /// refusal of the last send stays until the next send.
  void _entryChanged(VoidCallback change) {
    setState(() {
      change();
      _formError = null;
    });
  }

  /// A date picker and then a time picker, both in Singapore time (RP10-6).
  /// The dates offered are the Singapore dates of the last 24 hours.
  Future<void> _pickJoinTime() async {
    final now = ref.read(clockProvider).nowUtc();
    final nowSg = toSgWallClock(now);
    final earliestSg = toSgWallClock(now.subtract(_maxReportAge));
    final today = DateTime(nowSg.year, nowSg.month, nowSg.day);
    final firstDate = DateTime(
      earliestSg.year,
      earliestSg.month,
      earliestSg.day,
    );
    final date = await showDatePicker(
      context: context,
      initialDate: today,
      firstDate: firstDate,
      lastDate: today,
      // 'Today' is the Singapore date, not the phone's own date.
      currentDate: today,
      helpText: 'Date you joined the queue (Singapore)',
    );
    if (!mounted || date == null) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: nowSg.hour, minute: nowSg.minute),
      // The time can be typed (hour and minute fields).
      initialEntryMode: TimePickerEntryMode.input,
      helpText: 'Time you joined the queue (SGT)',
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
        child: child ?? const SizedBox.shrink(),
      ),
    );
    if (!mounted || time == null) return;
    _entryChanged(() {
      _joinedAt = sgWallClockToUtc(
        date.year,
        date.month,
        date.day,
        time.hour,
        time.minute,
      );
    });
  }

  /// The checks before sending, in the order of RP10-7. Returns the text of
  /// the first check that fails, or null when the form may be sent. They are
  /// the API's limits without the server's clock tolerance, so the app is
  /// never looser than the API.
  String? _checkForm(DateTime now) {
    if (_checkpoint == null) return AppTexts.reportNeedCheckpoint;
    if (_direction == null) return AppTexts.reportNeedDirection;
    if (_mode == null) return AppTexts.reportNeedMode;
    final joinedAt = _joinedAt;
    if (joinedAt == null) return AppTexts.reportNeedJoinTime;
    final minutes = int.tryParse(_minutes.text);
    if (minutes == null || minutes < 0 || minutes > _maxWaitMinutes) {
      return AppTexts.reportNeedMinutes;
    }
    if (joinedAt.isAfter(now)) return AppTexts.reportJoinInFuture;
    if (joinedAt.isBefore(now.subtract(_maxReportAge))) {
      return AppTexts.reportJoinTooOld;
    }
    // A wait that has not ended cannot be reported. Exactly now is allowed.
    if (joinedAt.add(Duration(minutes: minutes)).isAfter(now)) {
      return AppTexts.reportWaitNotEnded;
    }
    return null;
  }

  /// One tap on 'Send report': the checks, then ONE request (RP10-8,
  /// RP10-9). There is no automatic retry and nothing is stored on the
  /// phone.
  Future<void> _submit() async {
    if (_sending) return;
    final now = ref.read(clockProvider).nowUtc();
    final formError = _checkForm(now);
    if (formError != null) {
      setState(() {
        _formError = formError;
        _refusal = null;
      });
      _showMessages();
      return;
    }
    final request = WaitReportRequest(
      checkpoint: _checkpoint!,
      direction: _direction!,
      travelMode: _mode!,
      joinedAt: _joinedAt!,
      waitMinutes: int.parse(_minutes.text),
    );
    setState(() {
      _sending = true;
      _formError = null;
      _refusal = null;
    });
    _sendingFlag.set(sending: true);
    try {
      final sent = await ref.read(observationsApiProvider).send(request);
      _sendingFlag.set(sending: false);
      if (!mounted) return;
      setState(() {
        _result = sent;
        _sentRequest = request;
        _sending = false;
      });
    } catch (error) {
      _sendingFlag.set(sending: false);
      final appError = asAppError(error);
      if (!mounted) return;
      setState(() {
        _refusal = _refusalText(appError);
        _sending = false;
      });
      _showMessages();
    }
  }

  /// The text for a failed send (RP10-13, RP10-14). Chosen by the error's
  /// kind, status and code only; the backend's own message is never shown.
  String _refusalText(AppError error) {
    if (error.kind == AppErrorKind.signedOut) {
      // The call was never made.
      return '${error.userMessage} Nothing was sent.';
    }
    final status = error.statusCode;
    final serverRefused =
        error.kind == AppErrorKind.api &&
        status != null &&
        status >= 400 &&
        status <= 499;
    if (!serverRefused) {
      // No answer, an unreadable answer or a server fault: the app does not
      // know whether the report was stored, and does not claim it was not.
      return AppTexts.reportOutcomeUnknown(error.userMessage);
    }
    switch (error.code) {
      case 'observation_entry_closed':
        return AppTexts.reportEntryClosed;
      case 'demo_mode_read_only':
        return AppTexts.reportDemoServer;
      case 'daily_limit_reached':
        // Not AppError.userMessage: that text speaks of travel plans.
        return AppTexts.reportDailyLimit;
      case 'validation_error':
        final type = error.details.isEmpty ? '' : error.details.first.type;
        if (type == 'in_future') return AppTexts.reportServerInFuture;
        if (type == 'too_old') return AppTexts.reportServerTooOld;
    }
    return '${error.userMessage} Nothing was stored.';
  }

  /// Scrolls the error text into view after the next frame.
  void _showMessages() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final target = _messagesKey.currentContext;
      if (target != null && target.mounted) {
        unawaited(Scrollable.ensureVisible(target, alignment: 0.5));
      }
    });
  }

  /// 'Report another waiting time': an empty form again (RP10-10).
  void _startAgain() {
    setState(() {
      _checkpoint = null;
      _direction = null;
      _mode = null;
      _joinedAt = null;
      _minutes.clear();
      _formError = null;
      _refusal = null;
      _result = null;
      _sentRequest = null;
    });
  }

  /// True when the server answered 200 with a stored report whose travel
  /// mode or minutes are not what was typed now (RP10-12).
  bool _storedValuesDiffer(SentReport sent) {
    final request = _sentRequest;
    if (sent.created || request == null) return false;
    return sent.report.travelMode != request.travelMode ||
        sent.report.waitMinutes != request.waitMinutes.toDouble();
  }

  @override
  Widget build(BuildContext context) {
    final health = ref.watch(healthProvider);
    final session = ref.watch(sessionProvider);
    // RP10-15: only a loaded /health answer counts; while it is loading or
    // failed the form is shown and the server's refusal is shown instead.
    // The key is database_mode, the one the API itself uses to refuse a
    // write (demo_mode can be true on a test server that still stores).
    final isDemo =
        health.hasValue &&
        !health.hasError &&
        health.value!.databaseMode == DatabaseModes.demo;
    // RP10-16: with an unknown profile the form is shown.
    final isSurveyor =
        session is SignedIn && session.user?.role == Roles.fieldSurveyor;

    final result = _result;
    final List<Widget> children;
    if (result != null) {
      children = [_resultCard(context, result)];
    } else if (isDemo && !_sending) {
      children = const [
        Text(
          AppTexts.reportDemoNotice,
          key: Key('report.demoNotice'),
          softWrap: true,
        ),
      ];
    } else if (isSurveyor && !_sending) {
      children = const [
        Text(
          AppTexts.reportSurveyorNotice,
          key: Key('report.surveyorNotice'),
          softWrap: true,
        ),
      ];
    } else {
      children = _form(context);
    }

    // RP10-9: while a report is being sent the screen cannot be left with
    // Back, so the answer is never lost.
    return PopScope(
      canPop: !_sending,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('Report a waiting time'),
          actions: const [AppTopActions()],
        ),
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: children,
          ),
        ),
      ),
    );
  }

  /// The five information texts (RP10-17) and the form (RP10-5).
  List<Widget> _form(BuildContext context) {
    final joinedAt = _joinedAt;
    final formError = _formError;
    final refusal = _refusal;
    final errorStyle = TextStyle(color: Theme.of(context).colorScheme.error);
    return [
      const _Info(AppTexts.reportCollected, Key('report.intro')),
      const _Info(AppTexts.reportMeaning, Key('report.meaning')),
      const _Info(AppTexts.reportUse, Key('report.use')),
      const _Info(AppTexts.reportMayBeClosed, Key('report.closedNote')),
      const _Info(AppTexts.reportSafety, Key('report.safety')),
      const Divider(),
      const _Heading('Checkpoint'),
      _chips(
        keyPrefix: 'report.checkpoint',
        values: kCheckpointCodes,
        selected: _checkpoint,
        label: checkpointLabel,
        onChosen: (value) => _checkpoint = value,
      ),
      const _Heading('Direction'),
      _chips(
        keyPrefix: 'report.direction',
        values: Directions.all,
        selected: _direction,
        label: directionLabel,
        onChosen: (value) => _direction = value,
      ),
      const _Heading('How you travelled'),
      _chips(
        keyPrefix: 'report.mode',
        values: TravelModes.all,
        selected: _mode,
        label: travelModeLabel,
        onChosen: (value) => _mode = value,
      ),
      const _Heading('When you joined the queue'),
      Align(
        alignment: Alignment.centerLeft,
        child: OutlinedButton(
          key: const Key('report.joined.pick'),
          onPressed: _sending ? null : _pickJoinTime,
          child: const Text('Pick date and time'),
        ),
      ),
      if (joinedAt != null)
        Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Text(
            AppTexts.timestamp('Joined the queue', joinedAt),
            key: const Key('report.joined.value'),
            softWrap: true,
          ),
        ),
      const SizedBox(height: 16),
      TextField(
        key: const Key('report.minutes'),
        controller: _minutes,
        enabled: !_sending,
        keyboardType: TextInputType.number,
        // Whole minutes only: digits, at most three of them.
        inputFormatters: [
          FilteringTextInputFormatter.digitsOnly,
          LengthLimitingTextInputFormatter(3),
        ],
        onChanged: (_) => _entryChanged(() {}),
        decoration: const InputDecoration(
          labelText: 'Minutes you waited (whole minutes, 0 to 600)',
        ),
      ),
      const SizedBox(height: 16),
      Column(
        key: _messagesKey,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          if (formError != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Text(
                formError,
                key: const Key('report.formError'),
                softWrap: true,
                style: errorStyle,
              ),
            ),
          if (refusal != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Text(
                refusal,
                key: const Key('report.refusal'),
                softWrap: true,
                style: errorStyle,
              ),
            ),
        ],
      ),
      FilledButton(
        key: const Key('report.send'),
        onPressed: _sending ? null : _submit,
        child: const Text('Send report'),
      ),
      if (_sending)
        const Padding(
          padding: EdgeInsets.only(top: 16),
          child: Center(
            child: CircularProgressIndicator(key: Key('report.sending')),
          ),
        ),
    ];
  }

  /// One row of choice chips. Nothing is selected until the user taps one;
  /// every chip is disabled while a report is being sent.
  Widget _chips({
    required String keyPrefix,
    required List<String> values,
    required String? selected,
    required String Function(String) label,
    required void Function(String) onChosen,
  }) {
    return Wrap(
      spacing: 8,
      runSpacing: 6,
      children: [
        for (final value in values)
          ChoiceChip(
            key: Key('$keyPrefix.$value'),
            label: Text(label(value)),
            selected: selected == value,
            onSelected: _sending
                ? null
                : (_) => _entryChanged(() => onChosen(value)),
          ),
      ],
    );
  }

  /// The stored report as the server returned it (RP10-10 to RP10-12).
  /// Every value comes from the answer, never from the form.
  Widget _resultCard(BuildContext context, SentReport sent) {
    final report = sent.report;
    return Card(
      key: const Key('report.result'),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              // 200 means the same report was stored before: it is never
              // shown as a new report.
              sent.created
                  ? AppTexts.reportStoredTitle
                  : AppTexts.reportAlreadyStoredTitle,
              key: const Key('report.result.title'),
              softWrap: true,
              style: Theme.of(context).textTheme.titleMedium,
            ),
            if (_storedValuesDiffer(sent)) ...[
              const SizedBox(height: 8),
              const Text(
                AppTexts.reportStoredValuesDiffer,
                key: Key('report.result.differs'),
                softWrap: true,
              ),
            ],
            const SizedBox(height: 8),
            Text(
              'Report number: ${report.id}',
              key: const Key('report.result.id'),
              softWrap: true,
            ),
            Text(
              AppTexts.reportStatus(
                report.qualityStatus,
                reviewedAt: report.reviewedAt,
              ),
              key: const Key('report.result.status'),
              softWrap: true,
            ),
            const SizedBox(height: 8),
            Text(
              '${checkpointLabel(report.checkpoint)}, '
              '${directionLabel(report.direction)}, '
              '${travelModeLabel(report.travelMode)}',
              key: const Key('report.result.place'),
              softWrap: true,
            ),
            Text(
              AppTexts.timestamp('Joined the queue', report.observedAt),
              key: const Key('report.result.joined'),
              softWrap: true,
            ),
            Text(
              'Waiting time you reported: '
              '${formatMinutes(report.waitMinutes)}',
              key: const Key('report.result.wait'),
              softWrap: true,
            ),
            Text(
              AppTexts.timestamp('Stored', report.createdAt),
              key: const Key('report.result.created'),
              softWrap: true,
            ),
            const SizedBox(height: 8),
            const Text(
              AppTexts.reportOwnFigure,
              key: Key('report.result.own'),
              softWrap: true,
            ),
            const SizedBox(height: 16),
            OutlinedButton(
              key: const Key('report.again'),
              onPressed: _startAgain,
              child: const Text('Report another waiting time'),
            ),
          ],
        ),
      ),
    );
  }
}

/// One information text above the form, never shortened. The key is put
/// on the Text itself, so a test can read its words.
class _Info extends StatelessWidget {
  const _Info(this.text, this.textKey);

  final String text;
  final Key textKey;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Text(text, key: textKey, softWrap: true),
    );
  }
}

/// The heading of one part of the form.
class _Heading extends StatelessWidget {
  const _Heading(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 12, bottom: 6),
      child: Text(
        text,
        softWrap: true,
        style: Theme.of(context).textTheme.titleSmall,
      ),
    );
  }
}
