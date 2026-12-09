// Planning tests: the planner form, its request and its states (contract
// 6.11, PL9-1 to PL9-4, SCR9-1, SCR9-8, UI9-6; T9P-01 to T9P-03, T9P-08,
// T9P-23, T9P-26).
//
// EMPTY_TEST_DB__* answers come from the test-mode API on an empty test
// database and SYNTHETIC_DEMO__* answers from the demonstration API. Every
// answer changed with editedSample is MADE-UP. None of them is a result.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/features/planner/planner_screen.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/demo_notice.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _noEstimateSample =
    'EMPTY_TEST_DB__planner_recommend_SG_TO_MY_plus60_no_estimate';
const String _forecastSample =
    'SYNTHETIC_DEMO__planner_recommend_SG_TO_MY_plus60_forecast';
const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';

Fetched<PlanAnswer> _plan(String name, {DateTime? at}) =>
    live(PlanAnswer.fromJson(sampleBody(name)), at: at);

Preferences _preferences(void Function(Map<String, dynamic>) edit) =>
    Preferences.fromJson(
      editedSample('EMPTY_TEST_DB__users_preferences', edit),
    );

/// Short frames, never pumpAndSettle: LoadingState animates for ever and
/// unstubbed calls stay pending (TST9-8).
Future<void> _frames(WidgetTester tester, [int count = 6]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _pumpPlanner(WidgetTester tester, TestApis apis) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: const PlannerScreen(),
    location: AppRoutes.plannerCompare,
    apis: apis,
    clock: FakeClock(kTestNow),
  );
  await _frames(tester, 2);
}

Future<void> _submit(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('planner.submit')));
  await _frames(tester, 2);
}

/// Opens a dropdown and taps one of its menu items (the menu is the last
/// copy of the label in the tree).
Future<void> _choose(WidgetTester tester, String key, String label) async {
  await tester.tap(find.byKey(Key(key)));
  await _frames(tester, 5);
  await tester.tap(find.text(label).last);
  await _frames(tester, 5);
}

Set<String> _direction(WidgetTester tester) => tester
    .widget<SegmentedButton<String>>(find.byKey(const Key('planner.direction')))
    .selected;

DropdownButton<String?> _preferred(WidgetTester tester) =>
    tester.widget<DropdownButton<String?>>(
      find.byKey(const Key('planner.preferred')),
    );

List<String?> _preferredLabels(WidgetTester tester) => [
  for (final item in _preferred(tester).items!) (item.child as Text).data,
];

List<String?> _preferredValues(WidgetTester tester) => [
  for (final item in _preferred(tester).items!) item.value,
];

/// The requests sent to plannerApi.recommend, oldest first, as JSON.
List<Map<String, Object?>> _sentRequests(TestApis apis) =>
    verify(() => apis.planner.recommend(captureAny())).captured
        .map((request) => (request as PlanRequest).toJson())
        .toList();

FilledButton _submitButton(WidgetTester tester) =>
    tester.widget<FilledButton>(find.byKey(const Key('planner.submit')));

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  group('form', () {
    testWidgets('PL9-1: title, intro text and the My plans button', (
      tester,
    ) async {
      // Rule (contract PL9-1): the intro says what the planner does not do.
      await _pumpPlanner(tester, apis);

      expect(find.text('Plan a crossing'), findsOneWidget);
      expect(
        tester.widget<Text>(find.byKey(const Key('planner.intro'))).data,
        'The planner compares checkpoints for the time you expect to reach '
        'the checkpoint. It does not estimate the travel time to the '
        'checkpoint or the total journey time.',
      );
      expect(
        tester
            .widget<IconButton>(find.byKey(const Key('planner.history')))
            .tooltip,
        'My plans',
      );
      await tester.tap(find.byKey(const Key('planner.history')));
      await _frames(tester, 5);
      expect(find.text('route: /planner/history'), findsOneWidget);
    });

    testWidgets('T9P-01 EMPTY preferences: SG_TO_MY by default, the preferred '
        'list of the Singapore side', (tester) async {
      // Rule (contract PL9-2): default direction SG_TO_MY when the
      // preferences name none.
      await _pumpPlanner(tester, apis);

      expect(_direction(tester), {'SG_TO_MY'});
      expect(_preferredLabels(tester), [
        'No preference',
        'Woodlands (Singapore)',
        'Tuas (Singapore)',
      ]);
      expect(_preferredValues(tester), [null, 'WOODLANDS', 'TUAS']);
      expect(_preferred(tester).value, isNull);
      expect(
        tester
            .widget<DropdownButton<int>>(find.byKey(const Key('planner.later')))
            .value,
        0,
      );
      expect(find.text('Only this time'), findsWidgets);
      expect(
        tester
            .widget<ChoiceChip>(find.byKey(const Key('planner.time.now')))
            .selected,
        isTrue,
      );
      expect(find.byKey(const Key('planner.time.value')), findsNothing);
    });

    testWidgets('T9P-01 MADE-UP preferences MY_TO_SG and SECOND_LINK: those '
        'defaults and the Malaysian list', (tester) async {
      when(() => apis.users.getPreferences()).thenAnswer(
        (_) async => _preferences((body) {
          body['usual_direction'] = 'MY_TO_SG';
          body['preferred_checkpoint_code'] = 'SECOND_LINK';
        }),
      );
      // Rule (contract PL9-2): the defaults come from the travel preferences.
      await _pumpPlanner(tester, apis);

      expect(_direction(tester), {'MY_TO_SG'});
      expect(_preferredLabels(tester), [
        'No preference',
        'Johor Bahru CIQ (BSI)',
        'Sultan Abu Bakar Complex (KSAB)',
      ]);
      expect(_preferred(tester).value, 'SECOND_LINK');
    });

    testWidgets('PL9-2: a MADE-UP preferred checkpoint that is not on the '
        'side you leave from is not used', (tester) async {
      when(() => apis.users.getPreferences()).thenAnswer(
        (_) async => _preferences((body) {
          body['usual_direction'] = 'SG_TO_MY';
          body['preferred_checkpoint_code'] = 'JB_CIQ';
        }),
      );
      // Rule (contract PL9-2): default preferred only when it is in the list.
      await _pumpPlanner(tester, apis);

      expect(_direction(tester), {'SG_TO_MY'});
      expect(_preferred(tester).value, isNull);
    });

    testWidgets('PL9-2: preferences that fail to load leave SG_TO_MY and '
        'show no error', (tester) async {
      when(() => apis.users.getPreferences())
          .thenAnswer((_) => Future<Preferences>.error(kNetworkError));
      // Rule (contract PL9-2): loading or error -> SG_TO_MY.
      await _pumpPlanner(tester, apis);

      expect(_direction(tester), {'SG_TO_MY'});
      expect(find.byKey(const Key('state.error')), findsNothing);
      expect(find.text(_networkText), findsNothing);
    });

    testWidgets('PL9-2: a direction chosen by the user is not replaced by '
        'preferences that arrive later', (tester) async {
      final pending = Completer<Preferences>();
      when(() => apis.users.getPreferences()).thenAnswer((_) => pending.future);
      await _pumpPlanner(tester, apis);
      await tester.tap(
        find.descendant(
          of: find.byKey(const Key('planner.direction')),
          matching: find.text('Malaysia to Singapore'),
        ),
      );
      await _frames(tester, 3);
      // Rule (contract PL9-2): the default is applied when the value
      // arrives, unless the user has already changed the direction.
      pending.complete(
        _preferences((body) => body['usual_direction'] = 'SG_TO_MY'),
      );
      await _frames(tester, 3);

      expect(_direction(tester), {'MY_TO_SG'});
    });

    testWidgets('PL9-2: changing the direction resets a preferred checkpoint '
        'of the other side', (tester) async {
      await _pumpPlanner(tester, apis);
      await _choose(tester, 'planner.preferred', 'Tuas (Singapore)');
      expect(_preferred(tester).value, 'TUAS');
      // Rule (contract PL9-2): reset to null when the direction changes and
      // the checkpoint is not in the new list.
      await tester.tap(
        find.descendant(
          of: find.byKey(const Key('planner.direction')),
          matching: find.text('Malaysia to Singapore'),
        ),
      );
      await _frames(tester, 3);

      expect(_direction(tester), {'MY_TO_SG'});
      expect(_preferred(tester).value, isNull);
      expect(_preferredValues(tester), [null, 'JB_CIQ', 'SECOND_LINK']);
    });
  });

  group('request', () {
    testWidgets('T9P-02: Now + submit sends no time and no checkpoint list; '
        'the later choice and the preferred checkpoint are sent', (
      tester,
    ) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => _plan(_noEstimateSample));
      await _pumpPlanner(tester, apis);
      // Rule (contract PL9-3, C9-34): departure_time null for Now,
      // checkpoint_codes always null.
      await _submit(tester);

      await _choose(tester, 'planner.later', 'Also up to 2 hours later');
      await _choose(tester, 'planner.preferred', 'Woodlands (Singapore)');
      await _submit(tester);

      expect(_sentRequests(apis), [
        {
          'direction': 'SG_TO_MY',
          'departure_time': null,
          'checkpoint_codes': null,
          'preferred_checkpoint_code': null,
          'compare_later_hours': 0,
        },
        {
          'direction': 'SG_TO_MY',
          'departure_time': null,
          'checkpoint_codes': null,
          'preferred_checkpoint_code': 'WOODLANDS',
          'compare_later_hours': 2,
        },
      ]);
    });

    testWidgets('PL9-2, PL9-3: a picked Singapore date and time is shown in '
        'SGT and sent as its UTC instant', (tester) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => _plan(_noEstimateSample));
      await _pumpPlanner(tester, apis);
      await tester.tap(find.byKey(const Key('planner.time.pick')));
      await _frames(tester, 6);
      // The date picker opens on the Singapore date (22 Nov, kTestNow is
      // 00:30 SGT); 23 Nov is chosen, then the time picker keeps 00:30.
      await tester.tap(find.text('23'));
      await _frames(tester, 2);
      await tester.tap(find.text('OK'));
      await _frames(tester, 6);
      await tester.tap(find.text('OK'));
      await _frames(tester, 6);

      expect(
        tester.widget<Text>(find.byKey(const Key('planner.time.value'))).data,
        'Arriving at the checkpoint: 23 Nov 2026, 00:30 SGT',
      );
      // Rule (contract PL9-2, TF9-3): the SGT wall time is converted with
      // sgWallClockToUtc (23 Nov 00:30 SGT = 22 Nov 16:30 UTC).
      await _submit(tester);
      await tester.tap(find.byKey(const Key('planner.time.now')));
      await _frames(tester, 2);
      expect(find.byKey(const Key('planner.time.value')), findsNothing);
      await _submit(tester);

      final sent = _sentRequests(apis);
      expect(sent.map((r) => r['departure_time']).toList(), [
        '2026-11-22T16:30:00.000Z',
        null,
      ]);
    });

    testWidgets('T9P-03: before any request the hint shows; while recommend '
        'is pending the button is disabled and loading shows under it', (
      tester,
    ) async {
      final pending = Completer<Fetched<PlanAnswer>>();
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) => pending.future);
      await _pumpPlanner(tester, apis);
      expect(
        tester.widget<Text>(find.byKey(const Key('planner.empty'))).data,
        'Choose your trip and tap Get recommendation.',
      );
      expect(find.byKey(const Key('state.loading')), findsNothing);
      // Rule (contract PL9-3, SCR9-1): a running request disables the button
      // and shows LoadingState under it.
      await _submit(tester);

      expect(_submitButton(tester).onPressed, isNull);
      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expect(find.byKey(const Key('planner.empty')), findsNothing);
      expect(
        tester.getTopLeft(find.byKey(const Key('state.loading'))).dy,
        greaterThan(
          tester.getTopLeft(find.byKey(const Key('planner.submit'))).dy,
        ),
      );
      verify(() => apis.planner.recommend(any())).called(1);

      pending.complete(_plan(_forecastSample));
      await _frames(tester, 2);
      expect(_submitButton(tester).onPressed, isNotNull);
      expect(find.byKey(const Key('state.loading')), findsNothing);
      expect(find.byKey(const Key('planner.answer')), findsOneWidget);
    });

    testWidgets('PL9-4: the answer shows the receive time of its Fetched', (
      tester,
    ) async {
      when(() => apis.planner.recommend(any())).thenAnswer(
        (_) async =>
            _plan(_noEstimateSample, at: DateTime.utc(2026, 11, 21, 16, 31)),
      );
      await _pumpPlanner(tester, apis);
      // Rule (contract PL9-4): PlanAnswerView(receivedAt: fetched.receivedAt).
      await _submit(tester);

      expect(
        find.descendant(
          of: find.byKey(const Key('planner.answer')),
          matching: find.text('Answer received: 22 Nov 2026, 00:31 SGT'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('planner.answer')),
          matching: find.text('No estimate available'),
        ),
        findsOneWidget,
      );
    });
  });

  group('errors', () {
    testWidgets('T9P-08: a 422 shows the API detail sentence', (tester) async {
      final body =
          sampleBody('SYNTHETIC_DEMO__err_planner_past_departure_422')['error']
              as Map<String, dynamic>;
      final error = AppError(
        kind: AppErrorKind.api,
        code: body['code'] as String,
        statusCode: 422,
        message: body['message'] as String,
        details: [
          for (final detail in body['details'] as List<dynamic>)
            ErrorDetail.fromJson(detail as Map<String, dynamic>),
        ],
      );
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) => Future<Fetched<PlanAnswer>>.error(error));
      await _pumpPlanner(tester, apis);
      // Rule (contract PL9-3, AE9-3): validation_error shows details[0].msg.
      await _submit(tester);

      expect(
        find.descendant(
          of: find.byKey(const Key('state.error')),
          matching: find.text(
            'Some values are not valid: departure_time must not be more than '
            '5 minutes in the past',
          ),
        ),
        findsOneWidget,
      );
      expect(find.text('The request is not valid.'), findsNothing);
      expect(find.byKey(const Key('planner.answer')), findsNothing);
    });

    testWidgets('T9P-08: a 429 shows the daily-limit text', (tester) async {
      when(() => apis.planner.recommend(any())).thenAnswer(
        (_) => Future<Fetched<PlanAnswer>>.error(
          const AppError(
            kind: AppErrorKind.api,
            code: 'daily_limit_reached',
            statusCode: 429,
          ),
        ),
      );
      await _pumpPlanner(tester, apis);
      // Rule (contract PL9-3, AE9-3): 429 daily_limit_reached.
      await _submit(tester);

      expect(
        find.text(
          'The daily limit of stored travel plans for this account has been '
          'reached. Try again tomorrow.',
        ),
        findsOneWidget,
      );
    });

    testWidgets('T9P-08: a network error shows its text and Try again sends '
        'the same request again', (tester) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) => Future<Fetched<PlanAnswer>>.error(kNetworkError));
      await _pumpPlanner(tester, apis);
      await _choose(tester, 'planner.later', 'Also 1 hour later');
      await _submit(tester);
      expect(
        find.descendant(
          of: find.byKey(const Key('state.error')),
          matching: find.text(_networkText),
        ),
        findsOneWidget,
      );
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => _plan(_forecastSample));
      // Rule (contract PL9-3, SCR9-2): ErrorState(onRetry: <send again>).
      await tester.tap(find.byKey(const Key('state.retry')));
      await _frames(tester, 2);

      final sent = _sentRequests(apis);
      expect(sent, hasLength(2));
      expect(sent[1], sent[0]);
      expect(sent[0]['compare_later_hours'], 1);
      expect(find.byKey(const Key('state.error')), findsNothing);
      expect(find.byKey(const Key('plan.recommendation')), findsOneWidget);
    });

    testWidgets('T9P-23: after a forecast answer, a failed second request '
        'shows the error and none of the earlier answer', (tester) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => _plan(_forecastSample));
      await _pumpPlanner(tester, apis);
      await _submit(tester);
      expect(find.byKey(const Key('plan.recommendation')), findsOneWidget);
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) => Future<Fetched<PlanAnswer>>.error(kNetworkError));
      // Rule (contract PL9-3, SCR9-8): an error shows NO earlier answer.
      await _submit(tester);

      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expect(find.text(_networkText), findsOneWidget);
      expect(find.byKey(const Key('plan.recommendation')), findsNothing);
      expect(find.byKey(const Key('planner.answer')), findsNothing);
      expect(find.text('Recommended: Tuas Checkpoint (TUAS)'), findsNothing);
      expect(find.byKey(const Key('banner.demo')), findsNothing);
      expect(find.byKey(const Key('banner.old')), findsNothing);
    });

    testWidgets('SCR9-1: a second request removes the earlier answer at once', (
      tester,
    ) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => _plan(_forecastSample));
      await _pumpPlanner(tester, apis);
      await _submit(tester);
      expect(find.byKey(const Key('plan.recommendation')), findsOneWidget);
      final pending = Completer<Fetched<PlanAnswer>>();
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) => pending.future);
      // Rule (contract SCR9-1, PL9-3): each tap is a NEW request.
      await _submit(tester);

      expect(find.byKey(const Key('plan.recommendation')), findsNothing);
      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      pending.complete(_plan(_noEstimateSample));
      await _frames(tester, 2);
      expect(find.byKey(const Key('plan.noEstimate')), findsOneWidget);
    });
  });

  // T9P-26 was rewritten on 25 November 2026. Its old rule was "the banner
  // is inside planner.answer, below the submit button". The owner's decision
  // of that day replaces it (UI9-6, changed 25 November 2026: the notice is
  // fixed under the title bar, so it stays on the screen when the list is
  // scrolled; rules PIN-1 and PIN-L7).
  testWidgets('T9P-26: after an answer the demonstration notice is fixed '
      'under the title bar, above the form, exactly once and not inside '
      'planner.answer; it stays there while the answer is scrolled', (
    tester,
  ) async {
    when(() => apis.planner.recommend(any()))
        .thenAnswer((_) async => _plan(_forecastSample));
    await _pumpPlanner(tester, apis);
    expectNoDemoNotice(tester);
    await _submit(tester);

    // Rule (UI9-6 as changed, PIN-1): exactly one notice, pinned.
    final notice = expectDemoNoticePinned(tester);
    // Rule PIN-L7: the answer view itself builds no second notice.
    expect(
      find.descendant(
        of: find.byKey(const Key('planner.answer'), skipOffstage: false),
        matching: find.byKey(kDemoNoticeKey, skipOffstage: false),
        skipOffstage: false,
      ),
      findsNothing,
    );
    // The notice is above the form: the intro text starts below it.
    expect(
      tester.getTopLeft(find.byKey(const Key('planner.intro'))).dy,
      greaterThanOrEqualTo(notice.bottom),
    );
    expect(
      await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: find.byKey(const Key('footer.attribution')),
      ),
      notice,
    );
    // The compared options, with their minutes, are in view at the end.
    await scrollListToEnd(tester);
    expect(
      isInListView(tester, findKeyStartingWith('plan.option.'), notice),
      isTrue,
    );
    expect(expectDemoNoticePinned(tester), notice);
  });

  // The demonstration notice on the planner (rules PIN-1, PIN-2 and PIN-L5
  // of the contract of 25 November 2026): it is there only while an answer
  // with demonstration data is the thing shown.
  group('the pinned demonstration notice (PIN-1)', () {
    Fetched<PlanAnswer> realPlan() => live(
      PlanAnswer.fromJson(
        // MADE-UP: the SYNTHETIC answer marked as real, with no notice.
        editedSample(_forecastSample, (body) {
          body['data_source'] = 'real';
          body['notice'] = null;
        }),
      ),
    );

    testWidgets('PIN-PL1 before the first request and while it is sent: no '
        'notice', (tester) async {
      final pending = Completer<Fetched<PlanAnswer>>();
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) => pending.future);
      await _pumpPlanner(tester, apis);

      // Rule PIN-1: no figure on the screen, no notice.
      expect(find.byKey(const Key('planner.empty')), findsOneWidget);
      expectNoDemoNotice(tester);

      await _submit(tester);
      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expectNoDemoNotice(tester);

      pending.complete(_plan(_forecastSample));
      await _frames(tester, 2);
      expectDemoNoticePinned(tester);
    });

    testWidgets('PIN-PL1 on an error, also after a SYNTHETIC answer: no '
        'notice', (tester) async {
      var calls = 0;
      when(() => apis.planner.recommend(any())).thenAnswer((_) async {
        calls++;
        if (calls == 1) return _plan(_forecastSample);
        throw kNetworkError;
      });
      await _pumpPlanner(tester, apis);
      await _submit(tester);
      expectDemoNoticePinned(tester);

      await _submit(tester);

      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expect(find.byKey(const Key('planner.answer')), findsNothing);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-PL1 on a time error, after a SYNTHETIC answer: no '
        'notice', (tester) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => _plan(_forecastSample));
      final clock = FakeClock(kTestNow);
      setPhoneSize(tester);
      await pumpScreen(
        tester,
        screen: const PlannerScreen(),
        location: AppRoutes.plannerCompare,
        apis: apis,
        clock: clock,
      );
      await _frames(tester, 2);
      await _submit(tester);
      expectDemoNoticePinned(tester);

      // Today (22 Nov SGT) at the time the picker opens with (00:30 SGT);
      // 6 minutes later that time is past the API's limit (PL9-1a).
      await tester.tap(find.byKey(const Key('planner.time.pick')));
      await _frames(tester, 6);
      await tester.tap(find.text('OK'));
      await _frames(tester, 6);
      await tester.tap(find.text('OK'));
      await _frames(tester, 6);
      clock.advance(const Duration(minutes: 6));
      await _submit(tester);

      expect(find.byKey(const Key('planner.timeError')), findsOneWidget);
      expect(find.byKey(const Key('planner.answer')), findsNothing);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-PL2 a second request: the notice is gone at once while '
        'it is sent and is back with the new SYNTHETIC answer', (tester) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => _plan(_forecastSample));
      await _pumpPlanner(tester, apis);
      await _submit(tester);
      expectDemoNoticePinned(tester);

      final pending = Completer<Fetched<PlanAnswer>>();
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) => pending.future);
      await _submit(tester);

      // Rule PIN-1: the earlier answer was removed at once (SCR9-1), so no
      // figure is on the screen and no notice.
      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expect(find.byKey(const Key('planner.answer')), findsNothing);
      expectNoDemoNotice(tester);

      pending.complete(_plan(_forecastSample));
      await _frames(tester, 2);
      expect(find.byKey(const Key('planner.answer')), findsOneWidget);
      expectDemoNoticePinned(tester);
    });

    testWidgets('PIN-PL3 a REAL answer (MADE-UP): no notice at the top and '
        'none at the end of the list', (tester) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => realPlan());
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      // Rule (hard rule 4): the notice is never shown for real data.
      expect(find.byKey(const Key('planner.answer')), findsOneWidget);
      expectNoDemoNotice(tester);
      await scrollListToEnd(tester);
      expect(find.byKey(const Key('footer.attribution')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-PL4 an answer older than 15 minutes: the notice is '
        'pinned; the yellow box stays in the list, above the answer', (
      tester,
    ) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => _plan(_forecastSample));
      final clock = FakeClock(kTestNow);
      setPhoneSize(tester);
      await pumpScreen(
        tester,
        screen: const PlannerScreen(),
        location: AppRoutes.plannerCompare,
        apis: apis,
        clock: clock,
      );
      await _frames(tester, 2);
      await _submit(tester);
      final notice = expectDemoNoticePinned(tester);

      clock.advance(const Duration(minutes: 16));
      await tester.pump(const Duration(minutes: 1));

      // Rule (contract section 3): planner.answerOld keeps its place.
      final oldBox = find.byKey(
        const Key('planner.answerOld'),
        skipOffstage: false,
      );
      expect(oldBox, findsOneWidget);
      expect(
        find.ancestor(of: oldBox, matching: find.byType(Scrollable)),
        findsWidgets,
      );
      expect(
        tester.getTopLeft(oldBox).dy,
        lessThan(
          tester
              .getTopLeft(
                find.byKey(const Key('planner.answer'), skipOffstage: false),
              )
              .dy,
        ),
      );
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-PL5 the list was scrolled down before the answer came: '
        'when the notice appears the scroll position is the same', (
      tester,
    ) async {
      // A short view (411 x 400), so the form alone already scrolls.
      tester.view.physicalSize = const Size(411, 400);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      final pending = Completer<Fetched<PlanAnswer>>();
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) => pending.future);
      await pumpScreen(
        tester,
        screen: const PlannerScreen(),
        location: AppRoutes.plannerCompare,
        apis: apis,
        clock: FakeClock(kTestNow),
      );
      await _frames(tester, 2);
      // The submit button is at the end of the form: scroll there first.
      await scrollListToEnd(tester, atLeast: 50);
      await _submit(tester);
      final before = await scrollListToEnd(tester, atLeast: 50);
      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expectNoDemoNotice(tester);

      pending.complete(_plan(_forecastSample));
      await _frames(tester, 2);

      // Rule PIN-L5: the list keeps its state when the notice appears.
      expectDemoNoticePinned(tester);
      expect(listPosition(tester).pixels, before);
    });

    // PIN-PL6 was added by the fix step of 25 November 2026 (review, lens
    // "tests": every saved sample carries the fixed words, so no test saw
    // the API's own notice text on this screen).
    testWidgets('PIN-PL6 a REAL answer with a MADE-UP notice text of the '
        'API: that text is shown inside the pinned notice', (tester) async {
      when(() => apis.planner.recommend(any())).thenAnswer(
        (_) async => live(
          PlanAnswer.fromJson(
            editedSample(_forecastSample, (body) {
              body['data_source'] = 'real';
              body['notice'] = 'madeup_notice';
            }),
          ),
        ),
      );
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      // Rule PIN-2 (unchanged rule): a notice that is not null shows the
      // notice, with the API's text.
      final notice = expectDemoNoticePinned(tester, text: 'madeup_notice');
      expect(find.text(kDemoNoticeText), findsNothing);
      await scrollListToEnd(tester);
      expect(expectDemoNoticePinned(tester, text: 'madeup_notice'), notice);
    });
  });
  group('review fixes (fix9)', () {
    late TestApis apis;
    setUp(() => apis = TestApis());

    Future<FakeClock> pumpWithClock(WidgetTester tester) async {
      final clock = FakeClock(kTestNow);
      setPhoneSize(tester);
      await pumpScreen(
        tester,
        screen: const PlannerScreen(),
        location: AppRoutes.plannerCompare,
        apis: apis,
        clock: clock,
      );
      await _frames(tester, 2);
      return clock;
    }

    testWidgets('PL9-1a: a picked time that is now more than 5 minutes ago is '
        'never sent; the screen says why', (tester) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => _plan(_noEstimateSample));
      final clock = await pumpWithClock(tester);
      // Today (22 Nov SGT) at the time the picker opens with (00:30 SGT).
      await tester.tap(find.byKey(const Key('planner.time.pick')));
      await _frames(tester, 6);
      await tester.tap(find.text('OK'));
      await _frames(tester, 6);
      await tester.tap(find.text('OK'));
      await _frames(tester, 6);
      // The screen stays open: the picked time goes past the API's limit.
      clock.advance(const Duration(minutes: 6));
      await _submit(tester);

      expect(
        tester.widget<Text>(find.byKey(const Key('planner.timeError'))).data,
        'Pick a time no earlier than 5 minutes ago and no more than 31 days '
        'ahead.',
      );
      verifyNever(() => apis.planner.recommend(any()));
      // 'Now' is always sent.
      await tester.tap(find.byKey(const Key('planner.time.now')));
      await _frames(tester, 2);
      await _submit(tester);
      verify(() => apis.planner.recommend(any())).called(1);
      expect(find.byKey(const Key('planner.timeError')), findsNothing);
    });

    for (final (status, code) in const [
      (422, 'validation_error'),
      (429, 'daily_limit_reached'),
    ]) {
      testWidgets('PL9-3b: a $status $code offers no Try again (the same '
          'request would fail the same way)', (tester) async {
        when(() => apis.planner.recommend(any())).thenAnswer(
          (_) => Future<Fetched<PlanAnswer>>.error(
            AppError(kind: AppErrorKind.api, code: code, statusCode: status),
          ),
        );
        await pumpWithClock(tester);
        await _submit(tester);
        expect(find.byKey(const Key('state.error')), findsOneWidget);
        expect(find.byKey(const Key('state.retry')), findsNothing);
      });
    }

    testWidgets('PL9-3a: an answer kept on screen for more than 15 minutes is '
        'marked as possibly out of date', (tester) async {
      when(() => apis.planner.recommend(any()))
          .thenAnswer((_) async => _plan(_forecastSample));
      final clock = await pumpWithClock(tester);
      await _submit(tester);
      expect(find.byKey(const Key('plan.recommendation')), findsOneWidget);
      expect(find.byKey(const Key('planner.answerOld')), findsNothing);

      clock.advance(const Duration(minutes: 14));
      await tester.pump(const Duration(minutes: 1));
      expect(find.byKey(const Key('planner.answerOld')), findsNothing);

      clock.advance(const Duration(minutes: 2));
      await tester.pump(const Duration(minutes: 1));
      expect(
        find.descendant(
          of: find.byKey(const Key('planner.answerOld')),
          matching: find.text(
            'This answer was received at 22 Nov 2026, 00:30 SGT and may no '
            'longer be current. Tap Get recommendation for a new one.',
          ),
        ),
        findsOneWidget,
      );
      // The answer itself is still there.
      expect(find.byKey(const Key('plan.recommendation')), findsOneWidget);
    });
  });
}
