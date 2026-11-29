// Planning tests: one stored plan read back by its id (contract 6.14,
// PL9-10, R67; T9P-13).
//
// SYNTHETIC_DEMO__* answers come from the demonstration API: the saved
// GET /planner/10 body is the same JSON as the POST /planner/recommend
// answer that stored plan 10. None of them is a result.

import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/features/planner/plan_answer_view.dart';
import 'package:causeway_traffic/features/planner/plan_detail_screen.dart';
import 'package:causeway_traffic/features/planner/planner_screen.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/demo_notice.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _byIdSample = 'SYNTHETIC_DEMO__planner_plan_by_id';
const String _forecastSample =
    'SYNTHETIC_DEMO__planner_recommend_SG_TO_MY_plus60_forecast';
const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';

PlanAnswer _byId() => PlanAnswer.fromJson(sampleBody(_byIdSample));

Future<void> _frames(WidgetTester tester, [int count = 4]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _pumpDetail(
  WidgetTester tester,
  TestApis apis,
  String planIdText,
) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: PlanDetailScreen(planIdText: planIdText),
    location: '/planner/plan/$planIdText',
    apis: apis,
    clock: FakeClock(kTestNow),
  );
  await _frames(tester);
}

List<String> _textsUnder(WidgetTester tester, Finder within) => tester
    .widgetList<Text>(find.descendant(of: within, matching: find.byType(Text)))
    .map((text) => text.data ?? '')
    .toList();

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  testWidgets('T9P-13 SYNTHETIC plan 10: title, plan number and the '
      'explanation', (tester) async {
    when(() => apis.planner.plan(10)).thenAnswer((_) async => _byId());
    // Rule (contract PL9-10): plannerApi.plan(id) -> AppBar 'Plan {id}' and
    // PlanAnswerView(receivedAt: null).
    await _pumpDetail(tester, apis, '10');

    verify(() => apis.planner.plan(10)).called(1);
    expect(
      find.descendant(of: find.byType(AppBar), matching: find.text('Plan 10')),
      findsOneWidget,
    );
    expect(find.text('Plan number 10'), findsOneWidget);
    expect(
      tester.widget<Text>(find.byKey(const Key('plan.explanation'))).data,
      sampleBody(_byIdSample)['explanation'],
    );
    expect(find.text('Recommended: Tuas Checkpoint (TUAS)'), findsOneWidget);
    expect(find.text('Demonstration data - not real traffic'), findsOneWidget);
    final texts = _textsUnder(tester, find.byType(PlanAnswerView));
    expect(texts.where((t) => t.startsWith('Answer received')), isEmpty);
  });

  for (final text in ['abc', '0', '-3', '']) {
    testWidgets('T9P-13: plan id text "$text" shows Plan not found. with no '
        'request', (tester) async {
      // Rule (contract PL9-10): int.tryParse null or below 1 -> EmptyState,
      // no request.
      setPhoneSize(tester);
      await pumpScreen(
        tester,
        screen: PlanDetailScreen(planIdText: text),
        location: AppRoutes.planner,
        apis: apis,
        clock: FakeClock(kTestNow),
      );
      await _frames(tester);

      expect(
        find.descendant(
          of: find.byKey(const Key('state.empty')),
          matching: find.text('Plan not found.'),
        ),
        findsOneWidget,
      );
      verifyNever(() => apis.planner.plan(any()));
    });
  }

  testWidgets('T9P-13: a 404 not_found shows Plan not found.', (tester) async {
    when(() => apis.planner.plan(999999999)).thenAnswer(
      (_) => Future<PlanAnswer>.error(
        const AppError(
          kind: AppErrorKind.api,
          code: 'not_found',
          statusCode: 404,
        ),
      ),
    );
    // Rule (contract PL9-10, SCR9-8 case 2): a 404 -> EmptyState.
    await _pumpDetail(tester, apis, '999999999');

    expect(
      find.descendant(
        of: find.byKey(const Key('state.empty')),
        matching: find.text('Plan not found.'),
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('state.error')), findsNothing);
  });

  testWidgets('PL9-10: loading while plan() is pending, then the answer', (
    tester,
  ) async {
    final pending = Completer<PlanAnswer>();
    when(() => apis.planner.plan(10)).thenAnswer((_) => pending.future);
    await _pumpDetail(tester, apis, '10');
    expect(find.byKey(const Key('state.loading')), findsOneWidget);
    // Rule (contract SCR9-1): the first load shows LoadingState.
    pending.complete(_byId());
    await _frames(tester);

    expect(find.byKey(const Key('state.loading')), findsNothing);
    expect(find.text('Plan number 10'), findsOneWidget);
  });

  testWidgets('PL9-10: another error shows ErrorState; Try again asks again', (
    tester,
  ) async {
    var calls = 0;
    when(() => apis.planner.plan(10)).thenAnswer((_) async {
      calls++;
      if (calls == 1) throw kNetworkError;
      return _byId();
    });
    await _pumpDetail(tester, apis, '10');
    expect(
      find.descendant(
        of: find.byKey(const Key('state.error')),
        matching: find.text(_networkText),
      ),
      findsOneWidget,
    );
    expect(find.text('Plan not found.'), findsNothing);
    // Rule (contract PL9-10, SCR9-2): other errors -> ErrorState with retry.
    await tester.tap(find.byKey(const Key('state.retry')));
    await _frames(tester);

    expect(calls, 2);
    expect(find.byKey(const Key('state.error')), findsNothing);
    expect(find.text('Plan number 10'), findsOneWidget);
  });

  testWidgets('R67, PL9-10: plan 10 read back shows exactly the texts the '
      'planner showed when it was made', (tester) async {
    when(() => apis.planner.recommend(any())).thenAnswer(
      (_) async => live(PlanAnswer.fromJson(sampleBody(_forecastSample))),
    );
    setPhoneSize(tester);
    await pumpScreen(
      tester,
      screen: const PlannerScreen(),
      location: AppRoutes.planner,
      apis: apis,
      clock: FakeClock(kTestNow),
    );
    await _frames(tester, 2);
    await tester.tap(find.byKey(const Key('planner.submit')));
    await _frames(tester, 2);
    final shown = _textsUnder(tester, find.byKey(const Key('planner.answer')));
    expect(shown, contains('Plan number 10'));
    await tester.pumpWidget(const SizedBox.shrink());

    when(() => apis.planner.plan(10)).thenAnswer((_) async => _byId());
    // Rule (contract PL9-10, design R67): GET /planner/{id} returns what the
    // user was told; the app shows it the same way.
    await _pumpDetail(tester, apis, '10');

    final readBack = _textsUnder(tester, find.byType(PlanAnswerView));
    expect(readBack, shown);
    expect(readBack, hasLength(greaterThan(20)));
  });

  // The demonstration notice is fixed under the title bar (UI9-6 as changed
  // on 25 November 2026; rules PIN-1 and PIN-2 of that contract).
  group('the pinned demonstration notice (PIN-1)', () {
    final footer = find.byKey(const Key('footer.attribution'));

    testWidgets('PIN-PD1 SYNTHETIC plan 10: exactly one notice, fixed under '
        'the title bar while the plan is scrolled, none inside the answer', (
      tester,
    ) async {
      when(() => apis.planner.plan(10)).thenAnswer((_) async => _byId());
      await _pumpDetail(tester, apis, '10');

      // Rule PIN-1: pinned at every scroll position, exactly once.
      final notice = await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: footer,
      );
      // Rule PIN-L7: the answer view itself builds no second notice.
      expect(
        find.descendant(
          of: find.byType(PlanAnswerView),
          matching: find.byKey(kDemoNoticeKey, skipOffstage: false),
          skipOffstage: false,
        ),
        findsNothing,
      );
      await scrollListToEnd(tester);
      // The compared options, with their figures, are in view at the end.
      expect(
        isInListView(tester, findKeyStartingWith('plan.option.'), notice),
        isTrue,
      );
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-PD2 a REAL plan (MADE-UP: the sample marked real, no '
        'notice): no notice at the top and none at the end', (tester) async {
      final real = PlanAnswer.fromJson(
        editedSample(_byIdSample, (body) {
          body['data_source'] = 'real';
          body['notice'] = null;
        }),
      );
      when(() => apis.planner.plan(10)).thenAnswer((_) async => real);
      await _pumpDetail(tester, apis, '10');

      // Rule (hard rule 4): the notice is never shown for real data.
      expect(find.text('Plan number 10'), findsOneWidget);
      expectNoDemoNotice(tester);
      await scrollListToEnd(tester);
      expect(footer, findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-PD3 while the plan loads: no notice', (tester) async {
      await _pumpDetail(tester, apis, '10');

      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-PD3 an error: no notice', (tester) async {
      when(() => apis.planner.plan(10))
          .thenAnswer((_) => Future<PlanAnswer>.error(kNetworkError));
      await _pumpDetail(tester, apis, '10');

      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-PD3 "Plan not found." (404) and a bad plan number: no '
        'notice', (tester) async {
      when(() => apis.planner.plan(10)).thenAnswer(
        (_) => Future<PlanAnswer>.error(
          const AppError(
            kind: AppErrorKind.api,
            code: 'not_found',
            statusCode: 404,
          ),
        ),
      );
      await _pumpDetail(tester, apis, '10');
      expect(find.text('Plan not found.'), findsOneWidget);
      expectNoDemoNotice(tester);

      await tester.pumpWidget(const SizedBox.shrink());
      await _pumpDetail(tester, apis, 'abc');
      expect(find.text('Plan not found.'), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    // PIN-PD4 was added by the fix step of 25 November 2026 (review, lens
    // "tests": no test saw the API's own notice text on this screen).
    testWidgets('PIN-PD4 a REAL plan with a MADE-UP notice text of the API: '
        'that text is shown inside the pinned notice', (tester) async {
      final plan = PlanAnswer.fromJson(
        editedSample(_byIdSample, (body) {
          body['data_source'] = 'real';
          body['notice'] = 'madeup_notice';
        }),
      );
      when(() => apis.planner.plan(10)).thenAnswer((_) async => plan);
      await _pumpDetail(tester, apis, '10');

      // Rule PIN-2 (unchanged rule): a notice that is not null shows the
      // notice, with the API's text.
      final notice = expectDemoNoticePinned(tester, text: 'madeup_notice');
      expect(find.text(kDemoNoticeText), findsNothing);
      await scrollListToEnd(tester);
      expect(expectDemoNoticePinned(tester, text: 'madeup_notice'), notice);
    });
  });
}
