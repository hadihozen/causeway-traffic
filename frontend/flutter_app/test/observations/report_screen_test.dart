// The report screen (Phase 10 contract RP10-1 to RP10-19; tests T10R-11 to
// T10R-29). No network: the endpoint is a mock, or the real client on the
// fake HTTP adapter (T10R-26).
//
// EVERYTHING typed into the form here is MADE-UP test data. The saved
// answers MADEUP_TEST_DB__observations_* come from the test-mode API of
// 24 November 2026: their accounts and their waiting-time reports are
// MADE-UP, never a measured waiting time. EMPTY_TEST_DB__* and
// SYNTHETIC_DEMO__* are the Phase 9 samples; a body changed with
// editedSample is MADE-UP. None of them is a result.
//
// The fixed "now" of these tests is kTestNow: 22 Nov 2026, 00:30 SGT
// (21 Nov 2026, 16:30 UTC).

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/features/observations/report_screen.dart';
import 'package:causeway_traffic/features/settings/settings_screen.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/health_models.dart';
import 'package:causeway_traffic/models/observation_models.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/services/observations_api.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/misc.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/report_form.dart';
import '../helpers/samples.dart';

const String _guestSample = 'MADEUP_TEST_DB__observations_post_guest_201';
const String _registeredSample =
    'MADEUP_TEST_DB__observations_post_registered_201';
const String _againSample = 'MADEUP_TEST_DB__observations_post_again_200';
const String _flaggedSample = 'MADEUP_TEST_DB__observations_post_flagged_201';
const String _limitSample = 'MADEUP_TEST_DB__observations_post_limit_429';
const String _inFutureSample =
    'MADEUP_TEST_DB__observations_post_in_future_422';
const String _tooOldSample = 'MADEUP_TEST_DB__observations_post_too_old_422';
const String _closedSample = 'EMPTY_TEST_DB__observations_post_as_guest';
const String _demoSample =
    'SYNTHETIC_DEMO__err_observations_post_demo_read_only_403';

// The texts of the screen, typed here word for word (TST9-5): a changed
// word in lib/core/texts.dart fails a test.
const String _introText =
    'What you enter and what is sent: the checkpoint, the direction, how you '
    'travelled, the time you joined the queue and the minutes you waited. The '
    'app adds nothing from the phone: no position, no photo and no free text. '
    'Send only a waiting time you measured yourself.';
const String _meaningText =
    'A waiting time is measured at one checkpoint: from the moment you joined '
    'the back of the queue until you passed its last control point. A full '
    'crossing passes two checkpoints; send one report for each one you '
    'measured.';
const String _useText =
    'The report is stored on the project server with your account and the '
    'time it arrived. The student who runs this project may check it, and a '
    'report from a guest account always waits for that check. Accepted '
    'reports are used to train and to check waiting-time estimates. The '
    'status shown after sending can change after a check; this app cannot '
    'show a later change. A sent report cannot be changed or deleted in the '
    'app, and it stays on the server if you log out.';
const String _closedNoteText =
    'The server may be closed for reports. The app learns that only when you '
    'tap Send report; then nothing is stored.';
const String _safetyText =
    'Do not use the phone while driving. Send the report after the crossing, '
    'or let a passenger do it.';
const String _ownFigureText =
    'This is the waiting time you reported yourself. It is not an estimate of '
    'the app, so it has no confidence rating.';
const String _entryClosedText =
    'The server is not accepting waiting-time reports at the moment. Nothing '
    'was stored.';
const String _demoServerText =
    'This is the demonstration server. It does not store waiting-time '
    'reports. Nothing was stored.';
const String _dailyLimitText =
    'This account has reached the daily limit of waiting-time reports. '
    'Nothing was stored. Try again tomorrow (Singapore time).';
const String _serverInFutureText =
    'The server did not accept the times: the join time or the end of the '
    "wait is later than the server's clock. Nothing was stored.";
const String _serverTooOldText =
    'The server did not accept the join time: it is too long ago. Nothing '
    'was stored.';
const String _storedDiffersText =
    'An earlier report for this checkpoint, direction and join time is '
    'stored. The values below are the stored ones; what you entered now was '
    'not saved.';
const String _acceptedByPersonText =
    'Status: stored and accepted after a check by a person.';
const String _unknownOutcomeTail =
    ' The app cannot tell whether the server stored the report. It is not '
    'kept on this phone and it is not sent again by itself. Your entries are '
    'still in the form; sending the same entries again does not store a '
    'second copy.';
const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';
const String _acceptedText =
    'Status: stored and accepted by the automatic check.';
const String _pendingText =
    'Status: stored, waiting for a check by a person (every report from a '
    'guest account is checked by a person).';
const String _flaggedText = 'Status: stored, marked for a check by a person.';
const String _minutesError =
    'Enter the minutes you waited as a whole number from 0 to 600.';

/// The body the default form of these tests must send: WOODLANDS, Singapore
/// to Malaysia, car, joined 21 Nov 2026 23:50 SGT (15:50 UTC), 30 minutes.
const Map<String, Object?> _defaultBody = {
  'checkpoint': 'WOODLANDS',
  'direction': 'SG_TO_MY',
  'travel_mode': 'car',
  'observed_at': '2026-11-21T15:50:00.000Z',
  'wait_minutes': 30,
};

/// Short frames, never pumpAndSettle: the progress indicator animates for
/// ever and unstubbed calls stay pending (TST9-8).
Future<void> _frames(WidgetTester tester, [int count = 6]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _pumpReport(
  WidgetTester tester,
  TestApis apis, {
  SessionState? session = const SignedIn(isGuest: true),
  MemoryKeyValueStore? keyValues,
  MemorySecureStore? secure,
  List<Override> extra = const [],
}) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: const ReportScreen(),
    location: AppRoutes.settingsReport,
    apis: apis,
    session: session,
    clock: FakeClock(kTestNow),
    keyValues: keyValues,
    secure: secure,
    extra: extra,
  );
  await _frames(tester, 3);
}

/// Fills the default MADE-UP form (see _defaultBody).
Future<void> _fillDefault(WidgetTester tester, {String minutes = '30'}) =>
    reportFillForm(
      tester,
      checkpoint: 'WOODLANDS',
      direction: 'SG_TO_MY',
      mode: 'car',
      day: 21,
      hour: 23,
      minute: 50,
      minutes: minutes,
    );

Future<void> _send(WidgetTester tester) async {
  await reportTapSend(tester);
  await _frames(tester, 3);
}

String? _text(WidgetTester tester, String key) =>
    tester.widget<Text>(find.byKey(Key(key))).data;

/// The keys of the chips that are selected, in screen order.
List<String> _selectedChips(WidgetTester tester) => [
  for (final chip in tester.widgetList<ChoiceChip>(find.byType(ChoiceChip)))
    if (chip.selected) (chip.key! as ValueKey<String>).value,
];

String _minutesText(WidgetTester tester) => tester
    .widget<TextField>(find.byKey(const Key('report.minutes')))
    .controller!
    .text;

bool _sendEnabled(WidgetTester tester) =>
    tester
        .widget<FilledButton>(find.byKey(const Key('report.send')))
        .onPressed !=
    null;

/// The requests given to observations.send so far, oldest first, as JSON.
List<Map<String, Object?>> _sentBodies(TestApis apis) =>
    verify(() => apis.observations.send(captureAny())).captured
        .map((request) => (request as WaitReportRequest).toJson())
        .toList();

SentReport _stored(String sample, {required bool created}) => SentReport(
  report: WaitReport.fromJson(sampleBody(sample)),
  created: created,
);

void _answer(TestApis apis, SentReport sent) {
  when(() => apis.observations.send(any())).thenAnswer((_) async => sent);
}

void _fail(TestApis apis, AppError error) {
  when(() => apis.observations.send(any()))
      .thenAnswer((_) async => throw error);
}

/// The AppError the real client makes from an error answer (a saved sample
/// or a MADE-UP body).
AppError _apiError(int status, Object? body) {
  final options = RequestOptions(path: '/observations');
  return appErrorFromDio(
    DioException.badResponse(
      statusCode: status,
      requestOptions: options,
      response: Response<Object?>(
        requestOptions: options,
        statusCode: status,
        data: body,
      ),
    ),
  );
}

AppError _sampleError(String name) =>
    _apiError(sampleFile(name)['status'] as int, sampleBody(name));

void _expectFormError(WidgetTester tester, TestApis apis, String text) {
  expect(_text(tester, 'report.formError'), text);
  expect(find.byKey(const Key('report.refusal')), findsNothing);
  expect(find.byKey(const Key('report.result')), findsNothing);
  verifyNever(() => apis.observations.send(any()));
}

/// A MemorySecureStore holding a MADE-UP guest token set of the test API.
MemorySecureStore _storedGuest() {
  final secure = MemorySecureStore();
  secure.values['auth.access_token'] = 'madeup_access_1';
  secure.values['auth.refresh_token'] = 'madeup_refresh_1';
  secure.values['auth.account_kind'] = 'guest';
  secure.values['auth.api_origin'] = 'http://10.0.2.2:8011';
  return secure;
}

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  group('the form before any input', () {
    testWidgets('T10R-11 the five information texts, word for word and in '
        'order', (tester) async {
      // Rule (contract RP10-17): the five texts are shown above the form
      // before the user enters anything.
      await _pumpReport(tester, apis);

      expect(
        find.descendant(
          of: find.byType(AppBar),
          matching: find.text('Report a waiting time'),
        ),
        findsOneWidget,
      );
      const expected = {
        'report.intro': _introText,
        'report.meaning': _meaningText,
        'report.use': _useText,
        'report.closedNote': _closedNoteText,
        'report.safety': _safetyText,
      };
      var lastY = double.negativeInfinity;
      for (final entry in expected.entries) {
        expect(_text(tester, entry.key), entry.value, reason: entry.key);
        final y = tester.getTopLeft(find.byKey(Key(entry.key))).dy;
        expect(y, greaterThan(lastY), reason: '${entry.key} is out of order');
        lastY = y;
      }
      // They stand above the first input of the form.
      expect(
        tester
            .getTopLeft(find.byKey(const Key('report.checkpoint.WOODLANDS')))
            .dy,
        greaterThan(lastY),
      );
      verifyNever(() => apis.observations.send(any()));
    });

    testWidgets('RP10-5: the inputs, their keys and their labels', (
      tester,
    ) async {
      // Rule (contract RP10-5): four checkpoints, two directions, four
      // travel modes, the join-time button and the minutes field.
      await _pumpReport(tester, apis);

      const chips = {
        'report.checkpoint.WOODLANDS': 'Woodlands (Singapore)',
        'report.checkpoint.TUAS': 'Tuas (Singapore)',
        'report.checkpoint.JB_CIQ': 'Johor Bahru CIQ (BSI)',
        'report.checkpoint.SECOND_LINK': 'Sultan Abu Bakar Complex (KSAB)',
        'report.direction.SG_TO_MY': 'Singapore to Malaysia',
        'report.direction.MY_TO_SG': 'Malaysia to Singapore',
        'report.mode.car': 'Car',
        'report.mode.motorcycle': 'Motorcycle',
        'report.mode.bus': 'Bus',
        'report.mode.other': 'Other',
      };
      expect(
        tester
            .widgetList<ChoiceChip>(find.byType(ChoiceChip))
            .map((chip) => (chip.key! as ValueKey<String>).value)
            .toList(),
        chips.keys.toList(),
      );
      for (final entry in chips.entries) {
        expect(
          find.descendant(
            of: find.byKey(Key(entry.key)),
            matching: find.text(entry.value),
          ),
          findsOneWidget,
          reason: entry.key,
        );
      }
      for (final heading in const [
        'Checkpoint',
        'Direction',
        'How you travelled',
        'When you joined the queue',
      ]) {
        expect(find.text(heading), findsOneWidget, reason: heading);
      }
      expect(
        find.descendant(
          of: find.byKey(const Key('report.joined.pick')),
          matching: find.text('Pick date and time'),
        ),
        findsOneWidget,
      );
      final minutes = tester.widget<TextField>(
        find.byKey(const Key('report.minutes')),
      );
      expect(
        minutes.decoration!.labelText,
        'Minutes you waited (whole minutes, 0 to 600)',
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('report.send')),
          matching: find.text('Send report'),
        ),
        findsOneWidget,
      );
      // The form asks for nothing else: one text field only.
      expect(find.byType(TextField), findsOneWidget);
      expect(find.byKey(const Key('report.sending')), findsNothing);
    });

    testWidgets('T10R-12 nothing is pre-selected or pre-filled, even with '
        'stored preferences, traffic and forecasts available', (tester) async {
      // MADE-UP preferences: preferred checkpoint TUAS, usual direction
      // MY_TO_SG. SYNTHETIC traffic and forecasts are available.
      when(() => apis.users.getPreferences()).thenAnswer(
        (_) async => Preferences.fromJson(
          editedSample('EMPTY_TEST_DB__users_preferences', (b) {
            b['preferred_checkpoint_code'] = 'TUAS';
            b['usual_direction'] = 'MY_TO_SG';
          }),
        ),
      );
      when(() => apis.traffic.current()).thenAnswer(
        (_) async => live(
          TrafficCurrent.fromJson(
            sampleBody('SYNTHETIC_DEMO__traffic_current'),
          ),
        ),
      );
      when(() => apis.predictions.current()).thenAnswer(
        (_) async => live(
          PredictionsCurrent.fromJson(
            sampleBody('SYNTHETIC_DEMO__predictions_current'),
          ),
        ),
      );

      // Rule (contract RP10-4): a fresh form is empty; no value comes from
      // the preferences, a forecast, a count or a score.
      await _pumpReport(tester, apis);
      await _frames(tester, 5);

      expect(_selectedChips(tester), isEmpty);
      expect(find.byKey(const Key('report.joined.value')), findsNothing);
      expect(_minutesText(tester), '');
      expect(find.byKey(const Key('report.formError')), findsNothing);
      expect(find.byKey(const Key('report.refusal')), findsNothing);
      // The screen does not even ask for them.
      verifyNever(() => apis.users.getPreferences());
      verifyNever(() => apis.traffic.current());
      verifyNever(() => apis.predictions.current());
      verifyNever(() => apis.observations.send(any()));
    });

    testWidgets('RP10-6: the pickers offer the Singapore dates of the last 24 '
        'hours and a typed 24-hour time; cancelling sets nothing', (
      tester,
    ) async {
      await _pumpReport(tester, apis);

      // Rule (contract RP10-6): the date picker.
      await reportTap(tester, 'report.joined.pick');
      await _frames(tester, 5);
      final dates = tester.widget<DatePickerDialog>(
        find.byType(DatePickerDialog),
      );
      // Now is 22 Nov 00:30 SGT (the UTC date is still 21 Nov).
      expect(dates.firstDate, DateTime(2026, 11, 21));
      expect(dates.lastDate, DateTime(2026, 11, 22));
      expect(dates.initialDate, DateTime(2026, 11, 22));
      expect(dates.currentDate, DateTime(2026, 11, 22));
      expect(dates.helpText, 'Date you joined the queue (Singapore)');
      await tester.tap(find.text('OK'));
      await _frames(tester, 5);

      // Rule (contract RP10-6): the time picker opens in typing mode at now
      // in Singapore time.
      final times = tester.widget<TimePickerDialog>(
        find.byType(TimePickerDialog),
      );
      expect(times.initialTime, const TimeOfDay(hour: 0, minute: 30));
      expect(times.initialEntryMode, TimePickerEntryMode.input);
      expect(times.helpText, 'Time you joined the queue (SGT)');

      // Rule (contract RP10-4): no time until the pickers are confirmed.
      await tester.tap(find.text('Cancel'));
      await _frames(tester, 5);
      expect(find.byType(TimePickerDialog), findsNothing);
      expect(find.byKey(const Key('report.joined.value')), findsNothing);
    });

    testWidgets('RP10-5: a confirmed join time is shown in Singapore time', (
      tester,
    ) async {
      await _pumpReport(tester, apis);

      // Rule (contract RP10-5): 'Joined the queue: <time in SGT>'.
      await reportPickJoinTime(tester, day: 21, hour: 23, minute: 50);
      await _frames(tester, 3);

      expect(
        _text(tester, 'report.joined.value'),
        'Joined the queue: 21 Nov 2026, 23:50 SGT',
      );
    });
  });

  group('T10R-13 the checks before sending', () {
    testWidgets('the eight checks, in order; nothing is sent', (tester) async {
      await _pumpReport(tester, apis);

      // Rule (contract RP10-7): (1) no checkpoint.
      await _send(tester);
      _expectFormError(tester, apis, 'Choose the checkpoint.');

      // Rule (contract RP10-7): (2) no direction.
      await reportChoose(tester, checkpoint: 'WOODLANDS');
      expect(find.byKey(const Key('report.formError')), findsNothing);
      await _send(tester);
      _expectFormError(tester, apis, 'Choose the direction.');

      // Rule (contract RP10-7): (3) no travel mode.
      await reportChoose(tester, direction: 'SG_TO_MY');
      await _send(tester);
      _expectFormError(tester, apis, 'Choose how you travelled.');

      // Rule (contract RP10-7): (4) no join time.
      await reportChoose(tester, mode: 'car');
      await _send(tester);
      _expectFormError(tester, apis, 'Pick the time you joined the queue.');

      // Rule (contract RP10-7): (5) minutes empty. The join time picked
      // here (today 00:45 SGT) is in the future, so this also shows that
      // check 5 comes before check 6.
      await reportPickJoinTime(tester, hour: 0, minute: 45);
      await _send(tester);
      _expectFormError(tester, apis, _minutesError);

      // Rule (contract RP10-7): (6) join time later than now.
      await reportEnterMinutes(tester, '0');
      await _send(tester);
      _expectFormError(
        tester,
        apis,
        'The time you joined the queue cannot be in the future.',
      );

      // Rule (contract RP10-7): (7) more than 24 hours ago (21 Nov 00:15
      // SGT is 24 h 15 min before now).
      await reportPickJoinTime(tester, day: 21, hour: 0, minute: 15);
      await _send(tester);
      _expectFormError(
        tester,
        apis,
        'The time you joined the queue must be within the last 24 hours.',
      );

      // Rule (contract RP10-7): (8) the wait has not ended (23:50 plus 41
      // minutes is 00:31, one minute after now).
      await reportPickJoinTime(tester, day: 21, hour: 23, minute: 50);
      await reportEnterMinutes(tester, '41');
      await _send(tester);
      _expectFormError(
        tester,
        apis,
        'This wait has not ended yet: the join time plus the minutes waited '
        'is later than now. Send the report after you are through.',
      );
      expect(_sendEnabled(tester), isTrue);
    });

    testWidgets('0 minutes is accepted', (tester) async {
      await _pumpReport(tester, apis);
      await _fillDefault(tester, minutes: '0');

      // Rule (contract RP10-7): the lower limit is 0.
      await _send(tester);

      expect(find.byKey(const Key('report.formError')), findsNothing);
      expect(_sentBodies(apis).single['wait_minutes'], 0);
    });

    testWidgets('600 minutes is accepted', (tester) async {
      await _pumpReport(tester, apis);
      // Joined 21 Nov 14:00 SGT: 600 minutes later is 22 Nov 00:00 SGT.
      await reportFillForm(
        tester,
        checkpoint: 'WOODLANDS',
        direction: 'SG_TO_MY',
        mode: 'car',
        day: 21,
        hour: 14,
        minute: 0,
        minutes: '600',
      );

      // Rule (contract RP10-7): the upper limit is 600.
      await _send(tester);

      expect(find.byKey(const Key('report.formError')), findsNothing);
      final body = _sentBodies(apis).single;
      expect(body['wait_minutes'], 600);
      expect(body['observed_at'], '2026-11-21T06:00:00.000Z');
    });

    testWidgets('601 minutes is refused', (tester) async {
      await _pumpReport(tester, apis);
      await reportFillForm(
        tester,
        checkpoint: 'WOODLANDS',
        direction: 'SG_TO_MY',
        mode: 'car',
        day: 21,
        hour: 14,
        minute: 0,
        minutes: '601',
      );

      // Rule (contract RP10-7): more than 600 is never sent.
      await _send(tester);

      _expectFormError(tester, apis, _minutesError);
    });

    testWidgets('a fourth digit, a letter, a sign or a decimal point cannot '
        'be typed', (tester) async {
      await _pumpReport(tester, apis);

      // Rule (contract RP10-5): digits only, at most three.
      await reportEnterMinutes(tester, '6001');
      expect(_minutesText(tester), '600');
      await reportEnterMinutes(tester, '1a2');
      expect(_minutesText(tester), '12');
      await reportEnterMinutes(tester, '-5');
      expect(_minutesText(tester), '5');
      await reportEnterMinutes(tester, '1.5');
      expect(_minutesText(tester), '15');
    });

    testWidgets('join time plus minutes exactly equal to now is accepted', (
      tester,
    ) async {
      await _pumpReport(tester, apis);
      // 23:50 plus 40 minutes is 00:30 SGT, exactly now.
      await _fillDefault(tester, minutes: '40');

      // Rule (contract RP10-7): exactly now is accepted.
      await _send(tester);

      expect(find.byKey(const Key('report.formError')), findsNothing);
      expect(_sentBodies(apis).single['wait_minutes'], 40);
    });

    testWidgets('a join time exactly now with 0 minutes is accepted', (
      tester,
    ) async {
      await _pumpReport(tester, apis);
      await reportFillForm(
        tester,
        checkpoint: 'WOODLANDS',
        direction: 'SG_TO_MY',
        mode: 'car',
        hour: 0,
        minute: 30,
        minutes: '0',
      );

      // Rule (contract RP10-7): only a time LATER than now is refused.
      await _send(tester);

      expect(find.byKey(const Key('report.formError')), findsNothing);
      expect(
        _sentBodies(apis).single['observed_at'],
        '2026-11-21T16:30:00.000Z',
      );
    });

    testWidgets('exactly 24 hours ago is accepted; one minute more is '
        'refused', (tester) async {
      await _pumpReport(tester, apis);
      await reportFillForm(
        tester,
        checkpoint: 'WOODLANDS',
        direction: 'SG_TO_MY',
        mode: 'car',
        day: 21,
        hour: 0,
        minute: 29,
        minutes: '0',
      );

      // Rule (contract RP10-7): more than 24 hours before now is refused.
      await _send(tester);
      _expectFormError(
        tester,
        apis,
        'The time you joined the queue must be within the last 24 hours.',
      );

      await reportPickJoinTime(tester, day: 21, hour: 0, minute: 30);
      await _send(tester);
      expect(find.byKey(const Key('report.formError')), findsNothing);
      expect(
        _sentBodies(apis).single['observed_at'],
        '2026-11-20T16:30:00.000Z',
      );
    });
  });

  group('sending', () {
    testWidgets('T10R-14 a complete form sends ONE request with the five '
        'values; while it is pending nothing else can be sent', (tester) async {
      final pending = Completer<SentReport>();
      when(() => apis.observations.send(any()))
          .thenAnswer((_) => pending.future);
      await _pumpReport(tester, apis);
      await _fillDefault(tester);
      expect(find.byKey(const Key('report.sending')), findsNothing);
      expect(_sendEnabled(tester), isTrue);

      // Rule (contract RP10-8): one request; 23:50 SGT of 21 Nov is sent as
      // 15:50 UTC.
      await _send(tester);

      // Rule (contract RP10-9): the button and every input are disabled
      // and the progress indicator shows.
      expect(_sendEnabled(tester), isFalse);
      expect(find.byKey(const Key('report.sending')), findsOneWidget);
      for (final chip in tester.widgetList<ChoiceChip>(
        find.byType(ChoiceChip),
      )) {
        expect(chip.onSelected, isNull, reason: '${chip.key}');
      }
      expect(
        tester
            .widget<OutlinedButton>(find.byKey(const Key('report.joined.pick')))
            .onPressed,
        isNull,
      );
      expect(
        tester
            .widget<TextField>(find.byKey(const Key('report.minutes')))
            .enabled,
        isFalse,
      );

      // Rule (contract RP10-9): a second tap cannot send, and the app
      // never sends by itself (five minutes pass).
      await _send(tester);
      await tester.pump(const Duration(minutes: 5));
      expect(_sentBodies(apis), [_defaultBody]);

      pending.complete(_stored(_registeredSample, created: true));
      await _frames(tester, 3);
      expect(find.byKey(const Key('report.result')), findsOneWidget);
      expect(find.byKey(const Key('report.sending')), findsNothing);
    });

    testWidgets('T10R-15 the result card shows the values of the ANSWER, not '
        'of the form', (tester) async {
      _answer(apis, _stored(_registeredSample, created: true));
      await _pumpReport(tester, apis);
      // The form: TUAS, Malaysia to Singapore, bus, 5 minutes. The sample
      // answer: WOODLANDS, Singapore to Malaysia, car, 12.5 minutes.
      await reportFillForm(
        tester,
        checkpoint: 'TUAS',
        direction: 'MY_TO_SG',
        mode: 'bus',
        day: 21,
        hour: 23,
        minute: 50,
        minutes: '5',
      );

      // Rule (contract RP10-10): 201 -> the result card replaces the form.
      await _send(tester);

      const lines = {
        'report.result.title': 'Report stored.',
        'report.result.id': 'Report number: 2',
        'report.result.status': _acceptedText,
        'report.result.place':
            'Woodlands (Singapore), Singapore to Malaysia, Car',
        'report.result.joined': 'Joined the queue: 24 Nov 2026, 23:50 SGT',
        'report.result.wait': 'Waiting time you reported: 12.5 min',
        'report.result.created': 'Stored: 25 Nov 2026, 00:20 SGT',
        'report.result.own': _ownFigureText,
      };
      final card = find.byKey(const Key('report.result'));
      var lastY = double.negativeInfinity;
      for (final entry in lines.entries) {
        final line = find.byKey(Key(entry.key));
        expect(_text(tester, entry.key), entry.value, reason: entry.key);
        expect(
          find.descendant(of: card, matching: line),
          findsOneWidget,
          reason: '${entry.key} is not inside the card',
        );
        final y = tester.getTopLeft(line).dy;
        expect(y, greaterThan(lastY), reason: '${entry.key} is out of order');
        lastY = y;
      }
      expect(
        find.descendant(
          of: find.byKey(const Key('report.again')),
          matching: find.text('Report another waiting time'),
        ),
        findsOneWidget,
      );
      // Nothing of the form's own values is on the card.
      expect(find.textContaining('Tuas'), findsNothing);
      expect(find.textContaining('Bus'), findsNothing);
      expect(find.textContaining('5.0 min'), findsNothing);
      // The form is gone.
      expect(find.byKey(const Key('report.send')), findsNothing);
      expect(find.byKey(const Key('report.minutes')), findsNothing);
      expect(find.byKey(const Key('report.refusal')), findsNothing);
      verify(() => apis.observations.send(any())).called(1);
    });

    testWidgets('T10R-16 a guest report shows the pending sentence', (
      tester,
    ) async {
      _answer(apis, _stored(_guestSample, created: true));
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-11): pending.
      await _send(tester);

      expect(_text(tester, 'report.result.status'), _pendingText);
      expect(_text(tester, 'report.result.title'), 'Report stored.');
      expect(_text(tester, 'report.result.id'), 'Report number: 1');
      expect(
        _text(tester, 'report.result.wait'),
        'Waiting time you reported: 10.0 min',
      );
    });

    testWidgets('T10R-16 a flagged report shows the flagged sentence', (
      tester,
    ) async {
      _answer(apis, _stored(_flaggedSample, created: true));
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-11): flagged.
      await _send(tester);

      expect(_text(tester, 'report.result.status'), _flaggedText);
      expect(_text(tester, 'report.result.id'), 'Report number: 3');
    });

    testWidgets('RP10-11: a status the app does not know is shown as sent', (
      tester,
    ) async {
      // MADE-UP status value.
      _answer(
        apis,
        SentReport(
          report: WaitReport.fromJson(
            editedSample(
              _registeredSample,
              (b) => b['quality_status'] = 'rejected',
            ),
          ),
          created: true,
        ),
      );
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-11): any other value -> 'Status: <value>'.
      await _send(tester);

      expect(_text(tester, 'report.result.status'), 'Status: rejected');
    });

    testWidgets('T10R-17 an answer 200 is shown as already stored, never as '
        'a new report', (tester) async {
      _answer(apis, _stored(_againSample, created: false));
      await _pumpReport(tester, apis);
      await reportFillForm(
        tester,
        checkpoint: 'TUAS',
        direction: 'MY_TO_SG',
        mode: 'bus',
        day: 21,
        hour: 23,
        minute: 50,
        minutes: '5',
      );

      // Rule (contract RP10-12): the same card with another title.
      await _send(tester);

      expect(
        _text(tester, 'report.result.title'),
        'This report was already stored. Nothing new was saved.',
      );
      expect(find.text('Report stored.'), findsNothing);
      expect(_text(tester, 'report.result.id'), 'Report number: 2');
      expect(_text(tester, 'report.result.status'), _acceptedText);
      expect(
        _text(tester, 'report.result.place'),
        'Woodlands (Singapore), Singapore to Malaysia, Car',
      );
      expect(
        _text(tester, 'report.result.joined'),
        'Joined the queue: 24 Nov 2026, 23:50 SGT',
      );
      expect(
        _text(tester, 'report.result.wait'),
        'Waiting time you reported: 12.5 min',
      );
      expect(
        _text(tester, 'report.result.created'),
        'Stored: 25 Nov 2026, 00:20 SGT',
      );
    });

    testWidgets('T10R-25 Report another waiting time shows an empty form', (
      tester,
    ) async {
      _answer(apis, _stored(_registeredSample, created: true));
      await _pumpReport(tester, apis);
      await _fillDefault(tester);
      await _send(tester);
      expect(find.byKey(const Key('report.result')), findsOneWidget);

      // Rule (contract RP10-10): the button shows an empty form again.
      await reportTap(tester, 'report.again');
      await _frames(tester, 3);

      expect(find.byKey(const Key('report.result')), findsNothing);
      expect(_selectedChips(tester), isEmpty);
      expect(find.byKey(const Key('report.joined.value')), findsNothing);
      expect(_minutesText(tester), '');
      expect(find.byKey(const Key('report.formError')), findsNothing);
      expect(find.byKey(const Key('report.refusal')), findsNothing);
      expect(_text(tester, 'report.intro'), _introText);
      expect(_sendEnabled(tester), isTrue);
      // Nothing was sent by the button itself.
      verify(() => apis.observations.send(any())).called(1);
    });
  });

  group('refusals', () {
    /// After a refusal: no result card, the entries as typed, Send enabled.
    void expectFormKept(WidgetTester tester) {
      expect(find.byKey(const Key('report.result')), findsNothing);
      expect(find.byKey(const Key('report.formError')), findsNothing);
      expect(_selectedChips(tester), [
        'report.checkpoint.WOODLANDS',
        'report.direction.SG_TO_MY',
        'report.mode.car',
      ]);
      expect(
        _text(tester, 'report.joined.value'),
        'Joined the queue: 21 Nov 2026, 23:50 SGT',
      );
      expect(_minutesText(tester), '30');
      expect(_sendEnabled(tester), isTrue);
      expect(find.byKey(const Key('report.sending')), findsNothing);
    }

    testWidgets('T10R-18 entry closed (403 observation_entry_closed)', (
      tester,
    ) async {
      _fail(apis, _sampleError(_closedSample));
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-13): the screen's own sentence, never the
      // backend's.
      await _send(tester);

      expect(_text(tester, 'report.refusal'), _entryClosedText);
      expect(find.textContaining('Entering observations'), findsNothing);
      expect(find.text('This action is not allowed.'), findsNothing);
      expectFormKept(tester);
      verify(() => apis.observations.send(any())).called(1);

      // Send report works again (and sends the same entries).
      await _send(tester);
      expect(_sentBodies(apis), [_defaultBody]);
    });

    testWidgets('T10R-19 the demonstration server (403 demo_mode_read_only)', (
      tester,
    ) async {
      _fail(apis, _sampleError(_demoSample));
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-13): demo_mode_read_only.
      await _send(tester);

      expect(_text(tester, 'report.refusal'), _demoServerText);
      expect(find.textContaining('demonstration API'), findsNothing);
      expectFormKept(tester);
    });

    testWidgets('T10R-20 the daily limit (429 daily_limit_reached)', (
      tester,
    ) async {
      _fail(apis, _sampleError(_limitSample));
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-13): the report text, not the travel-plan text.
      await _send(tester);

      expect(_text(tester, 'report.refusal'), _dailyLimitText);
      expect(find.textContaining('travel plans'), findsNothing);
      expect(
        find.textContaining(
          'The daily limit of waiting-time reports for this account has been '
          'reached.',
        ),
        findsNothing,
      );
      expectFormKept(tester);
    });

    testWidgets('T10R-21 422 in_future has its own sentence', (tester) async {
      _fail(apis, _sampleError(_inFutureSample));
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-13): detail type in_future.
      await _send(tester);

      expect(_text(tester, 'report.refusal'), _serverInFutureText);
      expect(find.textContaining('This time is in the future.'), findsNothing);
      expectFormKept(tester);
    });

    testWidgets('T10R-21 422 too_old has its own sentence', (tester) async {
      _fail(apis, _sampleError(_tooOldSample));
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-13): detail type too_old.
      await _send(tester);

      expect(_text(tester, 'report.refusal'), _serverTooOldText);
      expectFormKept(tester);
    });

    testWidgets('T10R-21 another 422 shows the general text plus Nothing was '
        'stored.', (tester) async {
      // MADE-UP 422: the in_future sample with another detail.
      _fail(
        apis,
        _apiError(
          422,
          editedSample(_inFutureSample, (b) {
            final error = b['error'] as Map<String, dynamic>;
            final detail =
                (error['details'] as List<dynamic>).first
                    as Map<String, dynamic>;
            detail['type'] = 'madeup_rule';
            detail['msg'] = 'Made-up detail sentence.';
            detail['loc'] = ['body', 'checkpoint'];
          }),
        ),
      );
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-13, decision R-4): the Phase 9 text of a 422.
      await _send(tester);

      expect(
        _text(tester, 'report.refusal'),
        'Some values are not valid: Made-up detail sentence. Nothing was '
        'stored.',
      );
      expectFormKept(tester);
    });

    testWidgets('RP10-13: any other 4xx answer of the API says Nothing was '
        'stored.', (tester) async {
      // MADE-UP error answer: 404 not_found.
      _fail(
        apis,
        const AppError(
          kind: AppErrorKind.api,
          code: 'not_found',
          statusCode: 404,
        ),
      );
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-13): status 400 to 499.
      await _send(tester);

      expect(_text(tester, 'report.refusal'), 'Not found. Nothing was stored.');
      expectFormKept(tester);
    });

    testWidgets('T10R-29 signed out: Nothing was sent.', (tester) async {
      _fail(apis, AppError.signedOut);
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-14): kind signedOut means the call was never
      // made.
      await _send(tester);

      expect(
        _text(tester, 'report.refusal'),
        'You are not signed in. Nothing was sent.',
      );
      expect(find.textContaining('cannot tell whether'), findsNothing);
      expectFormKept(tester);
    });

    group('T10R-22 an unknown outcome', () {
      // MADE-UP errors; the text after the colon is AppError.userMessage,
      // typed here.
      const cases = <String, (AppError, String)>{
        'no connection': (kNetworkError, _networkText),
        'a time-out': (
          AppError(kind: AppErrorKind.timeout, code: 'timeout'),
          'The server took too long to answer. Try again.',
        ),
        '500 internal_error': (
          AppError(
            kind: AppErrorKind.api,
            code: 'internal_error',
            statusCode: 500,
          ),
          'The server had a problem. Try again later.',
        ),
        '503 database_unavailable': (
          AppError(
            kind: AppErrorKind.api,
            code: 'database_unavailable',
            statusCode: 503,
          ),
          'The server cannot reach its database right now. Try again in a '
              'minute.',
        ),
        'an unreadable 200 answer': (
          AppError(
            kind: AppErrorKind.badResponse,
            code: 'bad_response',
            statusCode: 200,
          ),
          'The server sent an answer the app cannot read.',
        ),
        'an unreadable 404 answer (not the API error shape)': (
          AppError(
            kind: AppErrorKind.badResponse,
            code: 'bad_response',
            statusCode: 404,
          ),
          'The server sent an answer the app cannot read.',
        ),
        'code unexpected': (
          AppError(kind: AppErrorKind.badResponse, code: 'unexpected'),
          'The request failed.',
        ),
        'an API error without a status': (
          AppError(kind: AppErrorKind.api, code: 'madeup_code'),
          'The request failed.',
        ),
        'a cancelled request': (
          AppError(kind: AppErrorKind.cancelled, code: 'cancelled'),
          'The request was cancelled.',
        ),
        'a storage failure': (
          AppError(kind: AppErrorKind.storage, code: 'storage_error'),
          'The app could not save your sign-in on this phone.',
        ),
      };

      for (final entry in cases.entries) {
        testWidgets(entry.key, (tester) async {
          _fail(apis, entry.value.$1);
          await _pumpReport(tester, apis);
          await _fillDefault(tester);

          // Rule (contract RP10-14): the app does not claim that nothing
          // was stored.
          await _send(tester);

          expect(
            _text(tester, 'report.refusal'),
            '${entry.value.$2}$_unknownOutcomeTail',
          );
          expect(find.textContaining('Nothing was stored'), findsNothing);
          expect(find.textContaining('Nothing was sent'), findsNothing);
          expectFormKept(tester);

          // Rule (contract RP10-9): nothing is sent again by itself.
          await tester.pump(const Duration(minutes: 5));
          verify(() => apis.observations.send(any())).called(1);

          // Rule (contract RP10-14): a later tap sends the SAME body, and
          // the server's 200 is then shown as already stored.
          _answer(apis, _stored(_againSample, created: false));
          await _send(tester);

          expect(_sentBodies(apis), [_defaultBody]);
          expect(
            _text(tester, 'report.result.title'),
            'This report was already stored. Nothing new was saved.',
          );
        });
      }
    });
  });

  group('answer 200: what is stored is not always what was typed (review)', () {
    testWidgets('other minutes or another travel mode than the stored ones: '
        'the card says that what was entered now was not saved', (
      tester,
    ) async {
      // The saved 200 answer: Car, 12.5 minutes.
      _answer(apis, _stored(_againSample, created: false));
      await _pumpReport(tester, apis);
      // MADE-UP entry: the same slot, but Bus and 35 minutes.
      await reportFillForm(
        tester,
        checkpoint: 'WOODLANDS',
        direction: 'SG_TO_MY',
        mode: 'bus',
        day: 21,
        hour: 23,
        minute: 50,
        minutes: '35',
      );

      // Rule (contract RP10-12): the stored values, and a plain sentence.
      await _send(tester);

      expect(
        _text(tester, 'report.result.title'),
        'This report was already stored. Nothing new was saved.',
      );
      expect(_text(tester, 'report.result.differs'), _storedDiffersText);
      // The card still shows the SERVER's values, never the typed ones.
      expect(
        _text(tester, 'report.result.place'),
        'Woodlands (Singapore), Singapore to Malaysia, Car',
      );
      expect(
        _text(tester, 'report.result.wait'),
        'Waiting time you reported: 12.5 min',
      );
      expect(find.textContaining('35'), findsNothing);
    });

    testWidgets('the same travel mode and minutes as the stored ones: no '
        'extra sentence', (tester) async {
      // MADE-UP: the 200 answer with whole minutes, as the form sends them.
      _answer(
        apis,
        SentReport(
          report: WaitReport.fromJson(
            editedSample(_againSample, (b) => b['wait_minutes'] = 30.0),
          ),
          created: false,
        ),
      );
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-12): nothing differs -> only the title.
      await _send(tester);

      expect(
        _text(tester, 'report.result.title'),
        'This report was already stored. Nothing new was saved.',
      );
      expect(find.byKey(const Key('report.result.differs')), findsNothing);
    });

    testWidgets('a NEW report (201) never shows the sentence, and Report '
        'another forgets what was sent', (tester) async {
      _answer(apis, _stored(_registeredSample, created: true));
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-10): 201 -> 'Report stored.' only.
      await _send(tester);

      expect(_text(tester, 'report.result.title'), 'Report stored.');
      expect(find.byKey(const Key('report.result.differs')), findsNothing);
    });

    testWidgets('a stored report that a PERSON accepted is not called '
        'accepted by the automatic check', (tester) async {
      // MADE-UP: the 200 answer of a row the admin has accepted.
      _answer(
        apis,
        SentReport(
          report: WaitReport.fromJson(
            editedSample(_againSample, (b) {
              b['quality_status'] = 'accepted';
              b['reviewed_at'] = '2026-11-24T16:25:00Z';
            }),
          ),
          created: false,
        ),
      );
      await _pumpReport(tester, apis);
      await _fillDefault(tester);

      // Rule (contract RP10-11): reviewed_at has a value -> a person.
      await _send(tester);

      expect(_text(tester, 'report.result.status'), _acceptedByPersonText);
      expect(find.text(_acceptedText), findsNothing);
    });
  });

  group('no form', () {
    testWidgets('RP10-15: a TEST server with demo_mode true still stores '
        'reports, so the form is shown (review finding)', (tester) async {
      // MADE-UP: APP_ENV=test with DEMO_MODE=true. The API refuses writes
      // on database_mode 'demo' only, and here it is 'test'.
      when(() => apis.health.health()).thenAnswer(
        (_) async => HealthInfo.fromJson(
          editedSample('EMPTY_TEST_DB__health', (b) {
            b['demo_mode'] = true;
            b['database_mode'] = 'test';
          }),
        ),
      );

      // Rule (contract RP10-15): the key is database_mode.
      await _pumpReport(tester, apis);

      expect(find.byKey(const Key('report.demoNotice')), findsNothing);
      expect(find.byKey(const Key('report.send')), findsOneWidget);
    });

    testWidgets('RP10-15: database_mode demo shows the notice whatever '
        'demo_mode says', (tester) async {
      // MADE-UP: the other way round.
      when(() => apis.health.health()).thenAnswer(
        (_) async => HealthInfo.fromJson(
          editedSample('EMPTY_TEST_DB__health', (b) {
            b['demo_mode'] = false;
            b['database_mode'] = 'demo';
          }),
        ),
      );

      // Rule (contract RP10-15): database_mode 'demo' -> no form.
      await _pumpReport(tester, apis);

      expect(
        _text(tester, 'report.demoNotice'),
        'Reports cannot be sent to the demonstration server.',
      );
      expect(find.byKey(const Key('report.send')), findsNothing);
    });

    testWidgets('T10R-23 the demonstration server shows a notice and no form', (
      tester,
    ) async {
      when(() => apis.health.health()).thenAnswer(
        (_) async => HealthInfo.fromJson(sampleBody('SYNTHETIC_DEMO__health')),
      );

      // Rule (contract RP10-15): /health says demonstration.
      await _pumpReport(tester, apis);

      expect(
        _text(tester, 'report.demoNotice'),
        'Reports cannot be sent to the demonstration server.',
      );
      expect(find.byKey(const Key('report.send')), findsNothing);
      expect(find.byKey(const Key('report.minutes')), findsNothing);
      expect(find.byType(ChoiceChip), findsNothing);
      expect(find.byKey(const Key('report.intro')), findsNothing);
      verifyNever(() => apis.observations.send(any()));
    });

    testWidgets('RP10-15: while /health is loading the form is shown', (
      tester,
    ) async {
      final pending = Completer<HealthInfo>();
      when(() => apis.health.health()).thenAnswer((_) => pending.future);

      // Rule (contract RP10-15): loading -> the form.
      await _pumpReport(tester, apis);

      expect(find.byKey(const Key('report.demoNotice')), findsNothing);
      expect(find.byKey(const Key('report.send')), findsOneWidget);
    });

    testWidgets('RP10-15: when /health failed the form is shown', (
      tester,
    ) async {
      when(() => apis.health.health()).thenAnswer((_) async {
        throw kNetworkError;
      });

      // Rule (contract RP10-15): failed -> the form (the server's refusal
      // is shown after Send report instead).
      await _pumpReport(tester, apis);

      expect(find.byKey(const Key('report.demoNotice')), findsNothing);
      expect(find.byKey(const Key('report.send')), findsOneWidget);
    });

    testWidgets('T10R-24 a field surveyor account shows a notice and no form', (
      tester,
    ) async {
      // MADE-UP profile: the registered sample with the role changed.
      final surveyor = UserProfile.fromJson(
        editedSample(
          'EMPTY_TEST_DB__auth_me_after_register',
          (b) => b['role'] = 'field_surveyor',
        ),
      );

      // Rule (contract RP10-16): role field_surveyor.
      await _pumpReport(
        tester,
        apis,
        session: SignedIn(isGuest: false, user: surveyor),
      );

      expect(
        _text(tester, 'report.surveyorNotice'),
        'This account is a field surveyor account. Field timings are entered '
        'with the paper-sheet helper on the PC, not in the app.',
      );
      expect(find.byKey(const Key('report.send')), findsNothing);
      expect(find.byKey(const Key('report.minutes')), findsNothing);
      expect(find.byType(ChoiceChip), findsNothing);
      verifyNever(() => apis.observations.send(any()));
    });

    testWidgets('RP10-16, RP10-3: every other account gets the form (a guest, '
        'an unknown profile, a user, an admin)', (tester) async {
      UserProfile withRole(String role) => UserProfile.fromJson(
        editedSample(
          'EMPTY_TEST_DB__auth_me_after_register',
          (b) => b['role'] = role,
        ),
      );
      final sessions = <SessionState>[
        const SignedIn(isGuest: true),
        const SignedIn(isGuest: false),
        SignedIn(isGuest: false, user: withRole('user')),
        SignedIn(isGuest: false, user: withRole('admin')),
        SignedIn(
          isGuest: true,
          user: UserProfile.fromJson(sampleBody('EMPTY_TEST_DB__auth_me')),
        ),
      ];
      for (final session in sessions) {
        // Rule (contract RP10-3, RP10-16): the form, with nothing extra
        // asked of a guest.
        await _pumpReport(tester, TestApis(), session: session);

        expect(find.byKey(const Key('report.surveyorNotice')), findsNothing);
        expect(find.byKey(const Key('report.send')), findsOneWidget);
        expect(find.byType(TextField), findsOneWidget);
        await tester.pumpWidget(const SizedBox.shrink());
      }
    });
  });

  group('T10R-26 nothing is kept on the phone', () {
    /// The real ObservationsApi and ApiClient on the fake HTTP adapter, with
    /// a stored MADE-UP guest session.
    Future<
      ({
        FakeHttpAdapter http,
        MemoryKeyValueStore keyValues,
        MemorySecureStore secure,
      })
    >
    pumpWithRealClient(WidgetTester tester) async {
      final http = FakeHttpAdapter();
      final keyValues = MemoryKeyValueStore();
      final secure = _storedGuest();
      when(() => apis.auth.me()).thenAnswer(
        (_) async => UserProfile.fromJson(sampleBody('EMPTY_TEST_DB__auth_me')),
      );
      await _pumpReport(
        tester,
        apis,
        session: null,
        keyValues: keyValues,
        secure: secure,
        extra: [
          httpAdapterProvider.overrideWithValue(http),
          observationsApiProvider.overrideWith(
            (ref) => ObservationsApi(ref.watch(apiClientProvider)),
          ),
        ],
      );
      return (http: http, keyValues: keyValues, secure: secure);
    }

    testWidgets('after a stored report: no cache entry, no queue', (
      tester,
    ) async {
      final h = await pumpWithRealClient(tester);
      final secureBefore = Map<String, String>.of(h.secure.values);
      h.http.reply('POST', '/observations', 201, sampleBody(_registeredSample));
      await _fillDefault(tester);

      // Rule (contract RP10-8, RP10-9): never cached, nothing written to
      // the phone's storage.
      await _send(tester);
      await _frames(tester, 5);

      expect(_text(tester, 'report.result.id'), 'Report number: 2');
      final request = h.http.requestsFor('POST', '/observations').single;
      expect(request.data, _defaultBody);
      expect(request.headers['Authorization'], 'Bearer madeup_access_1');
      expect(h.keyValues.values, isEmpty);
      expect(h.secure.values, secureBefore);
    });

    testWidgets('after a failed send: nothing kept, nothing sent again', (
      tester,
    ) async {
      final h = await pumpWithRealClient(tester);
      final secureBefore = Map<String, String>.of(h.secure.values);
      h.http.fail('POST', '/observations');
      await _fillDefault(tester);

      // Rule (contract RP10-9): no automatic retry, no queue.
      await _send(tester);
      await _frames(tester, 5);
      await tester.pump(const Duration(minutes: 5));

      expect(
        _text(tester, 'report.refusal'),
        '$_networkText$_unknownOutcomeTail',
      );
      expect(h.http.requestsFor('POST', '/observations'), hasLength(1));
      expect(h.keyValues.values, isEmpty);
      expect(h.secure.values, secureBefore);
    });
  });

  testWidgets('T10R-27 phone size 411 x 891: the form, the longest refusal '
      'and the result card lay out without an overflow', (tester) async {
    _fail(apis, kNetworkError);
    // Rule (contract RP10-17, UI9-0): nothing overflows on a phone.
    await _pumpReport(tester, apis);
    expect(tester.view.physicalSize, const Size(411, 891));
    expect(tester.takeException(), isNull);

    await _fillDefault(tester);
    await _send(tester);
    expect(
      _text(tester, 'report.refusal'),
      '$_networkText$_unknownOutcomeTail',
    );
    expect(tester.takeException(), isNull);
    // The refusal was scrolled into view.
    final refusal = tester.getRect(find.byKey(const Key('report.refusal')));
    expect(refusal.top, greaterThanOrEqualTo(0));
    expect(refusal.bottom, lessThanOrEqualTo(891));

    _answer(apis, _stored(_registeredSample, created: true));
    await _send(tester);
    expect(find.byKey(const Key('report.result')), findsOneWidget);
    expect(tester.takeException(), isNull);
    // Every line of the card is inside the screen width.
    for (final key in const [
      'report.result.title',
      'report.result.status',
      'report.result.place',
      'report.result.own',
    ]) {
      final rect = tester.getRect(find.byKey(Key(key)));
      expect(rect.left, greaterThanOrEqualTo(0), reason: key);
      expect(rect.right, lessThanOrEqualTo(411), reason: key);
    }
    // The card starts at the top of the page (nothing left scrolled away).
    expect(
      tester.getRect(find.byKey(const Key('report.result.title'))).top,
      lessThan(300),
    );
  });

  testWidgets('T10R-28 Back while a send is pending leaves the screen in '
      'place; the result card appears when the call completes', (tester) async {
    final pending = Completer<SentReport>();
    when(() => apis.observations.send(any())).thenAnswer((_) => pending.future);
    setPhoneSize(tester);
    // The real router: the report screen lies over Settings.
    await pumpApp(
      tester,
      apis: apis,
      clock: FakeClock(kTestNow),
      initialLocation: AppRoutes.settingsReport,
    );
    await _frames(tester, 3);
    expect(find.byType(ReportScreen), findsOneWidget);
    await _fillDefault(tester);
    await _send(tester);
    expect(find.byKey(const Key('report.sending')), findsOneWidget);

    // Rule (contract RP10-9): the phone's Back does not leave the screen
    // while the report is being sent.
    await tester.binding.handlePopRoute();
    await _frames(tester, 5);
    expect(find.byType(ReportScreen), findsOneWidget);
    expect(find.byKey(const Key('report.sending')), findsOneWidget);

    // Rule (contract RP10-9): nor does the back arrow of the app bar.
    await tester.tap(find.byType(BackButton));
    await _frames(tester, 5);
    expect(find.byType(ReportScreen), findsOneWidget);

    pending.complete(_stored(_registeredSample, created: true));
    await _frames(tester, 5);
    expect(_text(tester, 'report.result.title'), 'Report stored.');
    expect(_text(tester, 'report.result.id'), 'Report number: 2');
    verify(() => apis.observations.send(any())).called(1);

    // Once the answer is there, Back works again and opens Settings.
    await tester.binding.handlePopRoute();
    await _frames(tester, 8);
    expect(find.byType(ReportScreen), findsNothing);
    expect(find.byType(SettingsScreen), findsOneWidget);
  });

  testWidgets('RP10-9: a change of tab while a send is pending keeps the '
      'screen, and the answer is shown when the user comes back', (
    tester,
  ) async {
    final pending = Completer<SentReport>();
    when(() => apis.observations.send(any())).thenAnswer((_) => pending.future);
    setPhoneSize(tester);
    await pumpApp(
      tester,
      apis: apis,
      clock: FakeClock(kTestNow),
      initialLocation: AppRoutes.settingsReport,
    );
    await _frames(tester, 3);
    await _fillDefault(tester);
    await _send(tester);
    expect(find.byKey(const Key('report.sending')), findsOneWidget);

    // Rule (contract RP10-9): another tab is opened; the report screen
    // stays alive under it (indexed stack) and receives the answer.
    await tester.tap(find.byKey(const Key('nav.home')));
    await _frames(tester, 5);
    expect(find.byType(ReportScreen), findsNothing);
    pending.complete(_stored(_registeredSample, created: true));
    await _frames(tester, 5);

    await tester.tap(find.byKey(const Key('nav.settings')));
    await _frames(tester, 5);
    expect(find.byType(ReportScreen), findsOneWidget);
    expect(_text(tester, 'report.result.title'), 'Report stored.');
    expect(_text(tester, 'report.result.id'), 'Report number: 2');
    verify(() => apis.observations.send(any())).called(1);
  });

  testWidgets('RP10-9: a second tap on the selected Settings tab while a send '
      'is pending does not remove the screen; the answer is shown', (
    tester,
  ) async {
    final pending = Completer<SentReport>();
    when(() => apis.observations.send(any())).thenAnswer((_) => pending.future);
    setPhoneSize(tester);
    await pumpApp(
      tester,
      apis: apis,
      clock: FakeClock(kTestNow),
      initialLocation: AppRoutes.settingsReport,
    );
    await _frames(tester, 3);
    await _fillDefault(tester);
    await _send(tester);
    expect(find.byKey(const Key('report.sending')), findsOneWidget);

    // Rule (contract RP10-9): the tab that is already selected is tapped
    // again. Without the guard in the bottom bar this opens the first
    // screen of the tab, and the report screen is gone with the answer.
    await tester.tap(find.byKey(const Key('nav.settings')));
    await _frames(tester, 8);
    expect(find.byType(ReportScreen), findsOneWidget);
    expect(find.byKey(const Key('report.sending')), findsOneWidget);

    // Another tab, that tab again, back to Settings and Settings again:
    // the report screen is still there.
    await tester.tap(find.byKey(const Key('nav.home')));
    await _frames(tester, 5);
    await tester.tap(find.byKey(const Key('nav.home')));
    await _frames(tester, 5);
    await tester.tap(find.byKey(const Key('nav.settings')));
    await _frames(tester, 5);
    await tester.tap(find.byKey(const Key('nav.settings')));
    await _frames(tester, 8);
    expect(find.byType(ReportScreen), findsOneWidget);

    pending.complete(_stored(_registeredSample, created: true));
    await _frames(tester, 5);
    expect(_text(tester, 'report.result.title'), 'Report stored.');
    expect(_text(tester, 'report.result.id'), 'Report number: 2');
    verify(() => apis.observations.send(any())).called(1);

    // Once the answer is there the second tap works as before: it opens
    // the first screen of the tab (Settings).
    await tester.tap(find.byKey(const Key('nav.settings')));
    await _frames(tester, 8);
    expect(find.byType(ReportScreen), findsNothing);
    expect(find.byType(SettingsScreen), findsOneWidget);
  });

  testWidgets('RP10-9: after a FAILED send the second tap on the selected tab '
      'works again', (tester) async {
    final pending = Completer<SentReport>();
    when(() => apis.observations.send(any())).thenAnswer((_) => pending.future);
    setPhoneSize(tester);
    await pumpApp(
      tester,
      apis: apis,
      clock: FakeClock(kTestNow),
      initialLocation: AppRoutes.settingsReport,
    );
    await _frames(tester, 3);
    await _fillDefault(tester);
    await _send(tester);

    await tester.tap(find.byKey(const Key('nav.settings')));
    await _frames(tester, 8);
    expect(find.byType(ReportScreen), findsOneWidget);

    pending.completeError(kNetworkError);
    await _frames(tester, 5);
    expect(find.byKey(const Key('report.refusal')), findsOneWidget);

    // Rule (contract RP10-9): the guard ends with the send, also a failed
    // one; the tab is not locked for good.
    await tester.tap(find.byKey(const Key('nav.settings')));
    await _frames(tester, 8);
    expect(find.byType(ReportScreen), findsNothing);
    expect(find.byType(SettingsScreen), findsOneWidget);
  });
}
