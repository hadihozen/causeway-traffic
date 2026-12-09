// A dry run, under 'flutter test', of the steps the two Phase 10
// integration tests use on the emulator (integration_test/p10_steps.dart;
// contract IT10-1, IT10-2, rule MK10). It tries the marker lines, the way
// from Home to the page "All checkpoints" and back, the scrolling of that
// page and of Profile, the server-mode check and the typed time picker
// BEFORE the first emulator run. No network, no emulator.
//
// Since the UI simplification of 9 December 2026 the four checkpoint cards
// (home.card.*, home.dir.*) are on the page "All checkpoints". The marker
// step opens it and stays there; p10BackToHome returns to Home.
//
// It is NOT the integration test: the API is a mock, and the account, the
// tokens and the waiting-time report are MADE-UP. SYNTHETIC_DEMO__* answers
// are synthetic demonstration data. Nothing here is a result.

import 'dart:async';
import 'dart:convert';

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/observations/report_screen.dart';
import 'package:causeway_traffic/features/overview/overview_screen.dart';
import 'package:causeway_traffic/features/settings/settings_screen.dart';
import 'package:causeway_traffic/models/health_models.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/models/observation_models.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/services/observations_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../../integration_test/p10_steps.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

/// Collects the marker lines instead of printing them.
List<String> _captureMarkers() {
  final lines = <String>[];
  final before = p10Output;
  p10Output = lines.add;
  addTearDown(() => p10Output = before);
  return lines;
}

/// The two answers of the page "All checkpoints" (the old dashboard). The
/// journey requests of the new Home stay pending: the steps need only its
/// button "All checkpoints" and its account button.
void _stubHome(TestApis apis) {
  when(() => apis.traffic.current()).thenAnswer(
    (_) async => live(
      TrafficCurrent.fromJson(sampleBody('SYNTHETIC_DEMO__traffic_current')),
    ),
  );
  when(() => apis.predictions.current()).thenAnswer(
    (_) async => live(
      PredictionsCurrent.fromJson(
        sampleBody('SYNTHETIC_DEMO__predictions_current'),
      ),
    ),
  );
}

void main() {
  setUpAll(registerFallbacks);

  group('MK10 marker lines', () {
    test('p10Json writes plain ASCII that decodes to the same text', () {
      // Rule (contract MK10): single ASCII lines.
      // MADE-UP text with two characters outside ASCII (written as Dart
      // escapes, so this file stays ASCII) and a line break.
      final text =
          'Forecast made: 25 Nov 2026, 00:20 SGT "x" '
          '${String.fromCharCodes([0xe9, 0x2014])}\nsecond line';
      final encoded = p10Json(text);

      expect(encoded.codeUnits.every((u) => u >= 0x20 && u < 0x7f), isTrue);
      expect(jsonDecode(encoded), text);
      expect(jsonDecode(p10Json({'id': 7, 'title': 'Report stored.'})), {
        'id': 7,
        'title': 'Report stored.',
      });
    });

    test('p10Mark starts every line with P10-MARK and refuses a line over '
        '800 characters', () {
      final lines = _captureMarkers();

      // Rule (contract MK10): at most 800 characters, never cut.
      p10Mark('shot home');
      expect(lines, ['P10-MARK shot home']);
      expect(() => p10Mark('x' * 800), throwsA(isA<TestFailure>()));
      expect(lines, hasLength(1));
      p10Mark('x' * (800 - 'P10-MARK '.length));
      expect(lines.last.length, 800);
    });
  });

  group('the MADE-UP report of the integration tests', () {
    test('half an hour ago, 12 minutes', () {
      // Rule (contract IT10-1): the later of (now minus 30 minutes) and
      // (today 00:00 SGT); the smaller of 12 and the minutes since then.
      // 25 Nov 2026, 10:20:45 SGT.
      final report = p10MadeUpReport(at: DateTime.utc(2026, 11, 25, 2, 20, 45));

      expect(report.joinedAtUtc, DateTime.utc(2026, 11, 25, 1, 50));
      expect(report.minutes, 12);
    });

    test('just after midnight in Singapore the join time is 00:00 SGT and '
        'the wait is shorter', () {
      // 25 Nov 2026, 00:07:30 SGT.
      final report = p10MadeUpReport(at: DateTime.utc(2026, 11, 24, 16, 7, 30));

      expect(report.joinedAtUtc, DateTime.utc(2026, 11, 24, 16));
      expect(report.minutes, 7);
    });

    test('exactly at midnight the wait is 0 minutes', () {
      final report = p10MadeUpReport(at: DateTime.utc(2026, 11, 24, 16));

      expect(report.joinedAtUtc, DateTime.utc(2026, 11, 24, 16));
      expect(report.minutes, 0);
    });

    test('the wait has always ended and the join time has no seconds', () {
      for (var minute = 0; minute < 24 * 60; minute += 7) {
        final now = DateTime.utc(2026, 11, 24, 0, minute, 31);
        final report = p10MadeUpReport(at: now);

        expect(report.joinedAtUtc.second, 0);
        expect(report.minutes, inInclusiveRange(0, 12));
        expect(
          report.joinedAtUtc
              .add(Duration(minutes: report.minutes))
              .isAfter(now),
          isFalse,
          reason: '$now',
        );
        expect(now.difference(report.joinedAtUtc).inMinutes, lessThan(31));
      }
    });
  });

  testWidgets('dry run of IT10-1 on mocks: home markers, server mode, the '
      'typed MADE-UP report and its marker', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    _stubHome(apis);
    final pending = Completer<SentReport>();
    when(() => apis.observations.send(any())).thenAnswer((_) => pending.future);
    final lines = _captureMarkers();
    await pumpApp(tester, apis: apis, clock: FakeClock(kTestNow));
    await p10WaitFor(tester, find.byKey(const Key(p10HomeKey)));
    expect(p10HomeKey, 'home.selection');
    // The cards are not on Home any more.
    expect(find.byKey(const Key('home.card.WOODLANDS')), findsNothing);

    // Rule (contract MK10): four 'home' lines, each after its 'hometext'
    // lines, with the number of lines just printed. The step opens the
    // page "All checkpoints" itself and does not go back.
    await p10PrintHomeMarkers(tester);
    expect(find.byType(OverviewScreen), findsOneWidget);
    expect(find.byType(HomeScreen), findsNothing);

    final homeLines = lines
        .where((l) => l.startsWith('P10-MARK home '))
        .toList();
    expect(homeLines.map((l) => l.split(' ').sublist(2, 4).join(' ')), [
      'WOODLANDS SG_TO_MY',
      'WOODLANDS MY_TO_SG',
      'TUAS SG_TO_MY',
      'TUAS MY_TO_SG',
    ]);
    var index = 0;
    for (final home in homeLines) {
      final parts = home.split(' ');
      final count = int.parse(parts[4]);
      expect(count, greaterThan(3));
      final texts = <String>[];
      for (var n = 1; n <= count; n++) {
        final line = lines[index++];
        final prefix =
            'P10-MARK hometext ${parts[2]} ${parts[3]} '
            '${n.toString().padLeft(2, '0')} ';
        expect(line, startsWith(prefix));
        texts.add(jsonDecode(line.substring(prefix.length)) as String);
      }
      expect(lines[index++], home);
      // The texts are the lines of that Home section, as on screen.
      expect(texts.where((t) => t.startsWith('Vehicles: ')), hasLength(1));
      expect(texts.where((t) => t.startsWith('Observed: ')), hasLength(1));
      expect(texts.where((t) => t.startsWith('Forecast made: ')), hasLength(1));
    }
    expect(index, lines.length);
    await p10ScrollTo(
      tester,
      find.byKey(const Key('home.dir.WOODLANDS.SG_TO_MY')),
    );
    await p10Shot(tester, 'home');
    expect(lines.last, 'P10-MARK shot home');
    // The section the emulator test taps next is on screen, on this page.
    expect(
      find.byKey(const Key('home.dir.WOODLANDS.SG_TO_MY')).hitTestable(),
      findsOneWidget,
    );

    // A second call finds the page open: it reads the same lines again and
    // opens nothing new.
    final before = lines.length;
    await p10PrintHomeMarkers(tester);
    expect(find.byType(OverviewScreen), findsOneWidget);
    expect(
      lines.sublist(before).where((l) => l.startsWith('P10-MARK home ')),
      hasLength(4),
    );

    // The pushed page has no account button: the step goes back to Home
    // before the server-mode check.
    expect(find.byKey(const Key('nav.settings')), findsNothing);
    await p10BackToHome(tester);
    expect(find.byType(OverviewScreen), findsNothing);
    expect(find.byType(HomeScreen), findsOneWidget);
    // On Home the step changes nothing.
    await p10BackToHome(tester);
    expect(find.byType(HomeScreen), findsOneWidget);

    // Rule (contract IT10-1): the server-mode check passes for the saved
    // test-mode /health answer ('Server mode: test').
    await p10ExpectTestServer(tester);
    expect(find.byType(SettingsScreen), findsOneWidget);

    // The report screen, the typed MADE-UP report (kTestNow is 00:30 SGT,
    // so the join time is 00:00 SGT = 16:00 UTC and the wait 12 minutes).
    await p10ScrollAndTap(tester, find.byKey(const Key('settings.report')));
    await p10WaitFor(tester, find.byKey(const Key('report.intro')));
    expect(find.byType(ReportScreen), findsOneWidget);
    final report = p10MadeUpReport(at: kTestNow);
    await p10FillMadeUpReport(tester, report);
    // Rule (contract IT10-1, integration fix): the steps close the
    // on-screen keyboard before 'Send report' is tapped. On the emulator
    // the open keyboard covered the button and the tap missed (first try
    // of run A). Here the test keyboard stands in for the real one.
    expect(tester.testTextInput.isVisible, isFalse);
    await tester.tap(find.byKey(const Key('report.send')));
    await tester.pump(const Duration(milliseconds: 250));

    final sent =
        verify(() => apis.observations.send(captureAny())).captured.single
            as WaitReportRequest;
    expect(sent.toJson(), {
      'checkpoint': 'WOODLANDS',
      'direction': 'SG_TO_MY',
      'travel_mode': 'car',
      'observed_at': '2026-11-21T16:00:00.000Z',
      'wait_minutes': 12,
    });

    // MADE-UP answer: the stored sample with the values this test typed.
    pending.complete(
      SentReport(
        report: WaitReport.fromJson(
          editedSample('MADEUP_TEST_DB__observations_post_registered_201', (b) {
            b['observed_at'] = '2026-11-21T16:00:00Z';
            b['wait_minutes'] = 12.0;
          }),
        ),
        created: true,
      ),
    );
    await p10WaitFor(tester, find.byKey(const Key('report.result.id')));
    expect(p10TextOf(tester, 'report.result.title'), 'Report stored.');
    expect(
      p10TextOf(tester, 'report.result.wait'),
      'Waiting time you reported: ${report.minutes}.0 min',
    );
  });

  testWidgets('the server-mode check FAILS on the demonstration server, '
      'before anything is typed', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    _stubHome(apis);
    when(() => apis.health.health()).thenAnswer(
      (_) async => HealthInfo.fromJson(sampleBody('SYNTHETIC_DEMO__health')),
    );
    await pumpApp(tester, apis: apis, clock: FakeClock(kTestNow));
    await p10WaitFor(tester, find.byKey(const Key(p10HomeKey)));

    // Rule (contract IT10-1): FAIL unless exactly 'Server mode: test'.
    Object? failure;
    try {
      await p10ExpectTestServer(tester);
    } on TestFailure catch (error) {
      failure = error;
    }

    expect(failure, isA<TestFailure>());
    expect(find.byType(ReportScreen), findsNothing);
    verifyNever(() => apis.observations.send(any()));
  });

  testWidgets('p10BackToHome returns from a page opened on "All '
      'checkpoints" (the checkpoint details) to Home', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    _stubHome(apis);
    _captureMarkers();
    await pumpApp(tester, apis: apis, clock: FakeClock(kTestNow));
    await p10WaitFor(tester, find.byKey(const Key(p10HomeKey)));
    await p10OpenOverview(tester);

    // The emulator test taps this section; the details open over the page.
    await p10ScrollAndTap(
      tester,
      find.byKey(const Key('home.dir.WOODLANDS.SG_TO_MY')),
    );
    for (var i = 0; i < 4; i++) {
      await tester.pump(const Duration(milliseconds: 250));
    }
    expect(find.byType(OverviewScreen), findsNothing);
    expect(find.byType(HomeScreen), findsNothing);

    await p10BackToHome(tester);
    expect(find.byType(HomeScreen), findsOneWidget);
    expect(find.byType(OverviewScreen, skipOffstage: false), findsNothing);
    expect(find.byKey(const Key('nav.settings')), findsOneWidget);
  });

  // R24 (review of 9 December 2026). On a first run Home asks for its
  // estimate and its context by itself. When the answers arrive after the
  // step has scrolled to "All checkpoints" and before it taps, the content
  // above the button grows and the button moves, here below the end of the
  // list: a tap at its place then lands on the bottom bar and opens nothing.
  for (final size in const [Size(360, 640), Size(411, 891)]) {
    testWidgets('R24: p10OpenOverview opens "All checkpoints" at '
        '${size.width.round()} x ${size.height.round()} although the '
        'answers of Home (MADE-UP) arrive between its scroll and its tap', (
      tester,
    ) async {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      final apis = TestApis();
      _stubHome(apis);
      final estimate = Completer<Fetched<JourneyEstimate>>();
      final context = Completer<Fetched<JourneyContext>>();
      when(
        () => apis.journey.estimate(
          crossing: any(named: 'crossing'),
          direction: any(named: 'direction'),
          travelMode: any(named: 'travelMode'),
        ),
      ).thenAnswer((_) => estimate.future);
      when(() => apis.journey.context()).thenAnswer((_) => context.future);
      await pumpApp(tester, apis: apis, clock: FakeClock(kJourneyNow));
      await p10WaitFor(tester, find.byKey(const Key(p10HomeKey)));
      // Nothing of the estimate is on Home yet.
      expect(find.byKey(const Key('home.total')), findsNothing);

      // 300 ms from now: after the step's scroll to the button (its first
      // 250 ms) and before its tap (after 500 ms).
      Timer(const Duration(milliseconds: 300), () {
        estimate.complete(
          live(journeyEstimateSample(kJourneyEstimateDemo), at: kJourneyNow),
        );
        context.complete(
          live(journeyContextSample(kJourneyContextDemo), at: kJourneyNow),
        );
      });
      await p10OpenOverview(tester);

      expect(find.byType(OverviewScreen), findsOneWidget);
      expect(find.byType(HomeScreen), findsNothing);
      // The answers did arrive in between: Home (still built under the
      // pushed page) holds the total of the estimate now.
      expect(estimate.isCompleted, isTrue);
      expect(context.isCompleted, isTrue);
      expect(
        find.byKey(const Key('home.total'), skipOffstage: false),
        findsOneWidget,
      );
    });
  }

  // The two guards below are all that keeps an integration test that was
  // started by hand WITHOUT --dart-define away from the REAL API: the
  // default address of the app is the owner's API on port 8000, and the
  // test registers a MADE-UP account before it sends a report.
  test('p10Guard refuses the default address: the real API on port 8000', () {
    // A unit test gets no --dart-define, so the address is the default of
    // lib/config/app_info.dart.
    expect(ApiConfig.fromEnvironment().origin.port, 8000);

    // Rule (contract IT9-2 / IT10-1): only port 8011 is accepted.
    expect(p10Guard, throwsA(isA<TestFailure>()));
  });

  testWidgets('the server-mode check FAILS on a development (real) server, '
      'before anything is typed', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    _stubHome(apis);
    // MADE-UP: the saved test-mode /health answer with the mode of a real
    // server.
    when(() => apis.health.health()).thenAnswer(
      (_) async => HealthInfo.fromJson(
        editedSample('EMPTY_TEST_DB__health', (b) {
          b['app_env'] = 'development';
          b['database_mode'] = 'real';
        }),
      ),
    );
    await pumpApp(tester, apis: apis, clock: FakeClock(kTestNow));
    await p10WaitFor(tester, find.byKey(const Key(p10HomeKey)));

    // Rule (contract IT10-1): FAIL unless exactly 'Server mode: test'.
    Object? failure;
    try {
      await p10ExpectTestServer(tester);
    } on TestFailure catch (error) {
      failure = error;
    }

    expect(failure, isA<TestFailure>());
    expect(
      (failure! as TestFailure).message,
      contains('Server mode: development'),
    );
    expect(find.byType(ReportScreen), findsNothing);
    verifyNever(() => apis.observations.send(any()));
  });
}
