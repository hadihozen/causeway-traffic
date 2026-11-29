// Planning tests: the list of stored plans and its paging (contract 6.13,
// PL9-8, PL9-8a, PL9-9; T9P-09 to T9P-12, T9P-25).
//
// EMPTY_TEST_DB__* answers come from the test-mode API on an empty test
// database and SYNTHETIC_DEMO__* answers from the demonstration API. Every
// answer changed with editedSample is MADE-UP. None of them is a result.

import 'dart:async';

import 'package:causeway_traffic/features/planner/plan_history_screen.dart';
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

const String _history = 'SYNTHETIC_DEMO__planner_history';
const String _historyLimit1 = 'SYNTHETIC_DEMO__planner_history_limit1';
const String _emptyHistory = 'EMPTY_TEST_DB__planner_history';
const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';
const String _emptyText =
    'No stored plans yet. A plan is stored each time the planner gives an '
    'estimate.';
const String _patternNote =
    'A pattern-based estimate from past traffic at this hour and day type: it '
    "does not react to today's traffic, weather or school holidays. It uses "
    'one-hour slots and four day types, and a public-holiday estimate often '
    'rests on few past dates.';

PlanHistoryPage _page(String name) =>
    PlanHistoryPage.fromJson(sampleBody(name));

/// A MADE-UP page made of the SYNTHETIC history items with these plan ids
/// (MADE-UP ids get a copy of item 10 with that id) and this cursor.
PlanHistoryPage _madeUpPage(List<int> planIds, int? nextBeforeId) {
  final items = sampleBody(_history)['items'] as List<dynamic>;
  Map<String, dynamic> itemFor(int id) {
    for (final item in items) {
      if ((item as Map<String, dynamic>)['plan_id'] == id) return item;
    }
    return Map<String, dynamic>.of(items.last as Map<String, dynamic>)
      ..['plan_id'] = id;
  }

  return PlanHistoryPage.fromJson({
    'items': [for (final id in planIds) itemFor(id)],
    'next_before_id': nextBeforeId,
  });
}

Future<void> _frames(WidgetTester tester, [int count = 6]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _pumpHistory(WidgetTester tester, TestApis apis) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: const PlanHistoryScreen(),
    location: AppRoutes.plannerHistory,
    apis: apis,
    clock: FakeClock(kTestNow),
  );
  await _frames(tester, 2);
}

Finder get _list => find.byType(Scrollable).first;

Future<void> _reveal(WidgetTester tester, Finder finder) async {
  await tester.scrollUntilVisible(finder, 300, scrollable: _list);
  await _frames(tester, 1);
}

/// Scrolls far down, so the end of the list is built.
Future<void> _toEnd(WidgetTester tester) async {
  await tester.drag(_list, const Offset(0, -3000));
  await _frames(tester, 3);
}

/// Pulls the list down to start a pull to refresh.
Future<void> _pullToRefresh(WidgetTester tester) async {
  await tester.fling(_list, const Offset(0, 400), 1000);
  await _frames(tester, 12);
}

List<String> _itemTexts(WidgetTester tester, int planId) => tester
    .widgetList<Text>(
      find.descendant(
        of: find.byKey(Key('history.item.$planId')),
        matching: find.byType(Text),
      ),
    )
    .map((text) => text.data ?? '')
    .toList();

FilledButton _moreButton(WidgetTester tester) =>
    tester.widget<FilledButton>(find.byKey(const Key('history.more')));

void _stubFirstPage(TestApis apis, PlanHistoryPage page) {
  when(() => apis.planner.history(limit: 20)).thenAnswer((_) async => page);
}

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  testWidgets('PL9-8: the first page is loading while history() is pending', (
    tester,
  ) async {
    // Rule (contract PL9-8, SCR9-1): first page loading -> LoadingState.
    await _pumpHistory(tester, apis);

    expect(find.text('My plans'), findsOneWidget);
    expect(find.byKey(const Key('state.loading')), findsOneWidget);
    verify(() => apis.planner.history(limit: 20)).called(1);
  });

  testWidgets('T9P-09 SYNTHETIC history: three items with their labels and '
      'stored times, demonstration banner, no Load more (cursor null)', (
    tester,
  ) async {
    _stubFirstPage(apis, _page(_history));
    // Rule (contract PL9-9, UI9-2, UI9-6): each item shows its figures with
    // timestamps and labels.
    await _pumpHistory(tester, apis);

    expect(
      find.descendant(
        of: find.byKey(const Key('banner.demo')),
        matching: find.text('Demonstration data - not real traffic'),
      ),
      findsOneWidget,
    );
    expect(_itemTexts(tester, 12), [
      'JB_CIQ - Malaysia to Singapore',
      'Arriving at the checkpoint: 22 Nov 2026, 00:59 SGT',
      'Congestion: Low',
      'Confidence: Unavailable',
      'Waiting time: not enough measured data yet (none is given for a paired '
          'estimate)',
      'Time saving: not given, because a paired estimate has no waiting time.',
      'Paired estimate copied from the Singapore side; no camera at this '
          'checkpoint',
      'Plan stored: 22 Nov 2026, 00:29 SGT',
    ]);
    await _reveal(tester, find.byKey(const Key('history.item.11')));
    expect(_itemTexts(tester, 11), [
      'TUAS - Singapore to Malaysia',
      'Arriving at the checkpoint: 22 Nov 2026, 05:29 SGT',
      'Congestion: Low',
      'Confidence: Unavailable',
      'Waiting time: 7.2 min',
      'Car waiting time at this checkpoint only; total journey time is not '
          'estimated.',
      'Saves about 7.2 min of checkpoint waiting time',
      "Pattern-based estimate: it does not react to today's traffic",
      _patternNote,
      'Plan stored: 22 Nov 2026, 00:29 SGT',
    ]);
    await _reveal(tester, find.byKey(const Key('history.item.10')));
    expect(_itemTexts(tester, 10), [
      'TUAS - Singapore to Malaysia',
      'Arriving at the checkpoint: 22 Nov 2026, 01:29 SGT',
      'Congestion: Low',
      'Confidence: Unavailable',
      'Waiting time: 10.8 min',
      'Car waiting time at this checkpoint only; total journey time is not '
          'estimated.',
      'Saves about 4.4 min of checkpoint waiting time',
      'Plan stored: 22 Nov 2026, 00:29 SGT',
    ]);
    await _toEnd(tester);
    expect(find.byKey(const Key('history.more')), findsNothing);
    expect(find.byKey(const Key('state.empty')), findsNothing);
  });

  testWidgets('T9P-10: cursor 12 shows Load more; it asks for before_id 12; '
      'an empty page ends the paging', (tester) async {
    _stubFirstPage(apis, _page(_historyLimit1));
    when(() => apis.planner.history(limit: 20, beforeId: 12))
        .thenAnswer((_) async => _page(_emptyHistory));
    await _pumpHistory(tester, apis);
    expect(find.byKey(const Key('history.item.12')), findsOneWidget);
    await _reveal(tester, find.byKey(const Key('history.more')));
    expect(find.text('Load more'), findsOneWidget);
    // Rule (contract PL9-8, trap T9): Load more sends the cursor; an empty
    // page ends the paging.
    await tester.tap(find.byKey(const Key('history.more')));
    await _frames(tester, 3);

    verify(() => apis.planner.history(limit: 20, beforeId: 12)).called(1);
    verify(() => apis.planner.history(limit: 20)).called(1);
    expect(find.byKey(const Key('history.more')), findsNothing);
    expect(find.byKey(const Key('history.item.12')), findsOneWidget);
    expect(find.byKey(const Key('state.empty')), findsNothing);
  });

  testWidgets('PL9-8a: MADE-UP pages are appended in order, a repeated plan '
      'is not added twice, next_before_id is followed', (tester) async {
    _stubFirstPage(apis, _page(_historyLimit1));
    when(() => apis.planner.history(limit: 20, beforeId: 12))
        .thenAnswer((_) async => _madeUpPage([12, 11, 10], 10));
    when(() => apis.planner.history(limit: 20, beforeId: 10))
        .thenAnswer((_) async => _madeUpPage([9], null));
    await _pumpHistory(tester, apis);
    await _reveal(tester, find.byKey(const Key('history.more')));
    // Rule (contract PL9-8a): only plans below the last shown planId are
    // appended.
    await tester.tap(find.byKey(const Key('history.more')));
    await _frames(tester, 3);

    expect(find.byKey(const Key('history.item.12')), findsOneWidget);
    await _reveal(tester, find.byKey(const Key('history.item.10')));
    expect(find.byKey(const Key('history.item.11')), findsOneWidget);
    expect(
      tester.getTopLeft(find.byKey(const Key('history.item.11'))).dy,
      lessThan(tester.getTopLeft(find.byKey(const Key('history.item.10'))).dy),
    );
    await _reveal(tester, find.byKey(const Key('history.more')));
    await tester.tap(find.byKey(const Key('history.more')));
    await _frames(tester, 3);

    verify(() => apis.planner.history(limit: 20, beforeId: 10)).called(1);
    await _reveal(tester, find.byKey(const Key('history.item.9')));
    await _toEnd(tester);
    expect(find.byKey(const Key('history.more')), findsNothing);
  });

  testWidgets('T9P-11 EMPTY history: the empty text', (tester) async {
    _stubFirstPage(apis, _page(_emptyHistory));
    // Rule (contract PL9-8): an empty first page -> EmptyState.
    await _pumpHistory(tester, apis);

    expect(
      find.descendant(
        of: find.byKey(const Key('state.empty')),
        matching: find.text(_emptyText),
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('history.more')), findsNothing);
    expect(find.byKey(const Key('banner.demo')), findsNothing);
  });

  testWidgets('T9P-12: tapping an item opens /planner/plan/<id>', (
    tester,
  ) async {
    _stubFirstPage(apis, _page(_history));
    await _pumpHistory(tester, apis);
    // Rule (contract PL9-9, NV9-6): context.push(AppRoutes.plan(planId)).
    await tester.tap(find.byKey(const Key('history.item.12')));
    await _frames(tester, 6);

    expect(find.text('route: /planner/plan/12'), findsOneWidget);
  });

  testWidgets('PL9-8: a failed first load shows the error; Try again loads '
      'the first page again', (tester) async {
    when(() => apis.planner.history(limit: 20))
        .thenAnswer((_) => Future<PlanHistoryPage>.error(kNetworkError));
    await _pumpHistory(tester, apis);
    expect(
      find.descendant(
        of: find.byKey(const Key('state.error')),
        matching: find.text(_networkText),
      ),
      findsOneWidget,
    );
    _stubFirstPage(apis, _page(_history));
    // Rule (contract PL9-8, SCR9-2): ErrorState with retry.
    await tester.tap(find.byKey(const Key('state.retry')));
    await _frames(tester, 3);

    verify(() => apis.planner.history(limit: 20)).called(2);
    expect(find.byKey(const Key('state.error')), findsNothing);
    expect(find.byKey(const Key('history.item.12')), findsOneWidget);
  });

  testWidgets('PL9-8: a failed pull to refresh drops the list and shows the '
      'error (history is never shown old)', (tester) async {
    _stubFirstPage(apis, _page(_history));
    await _pumpHistory(tester, apis);
    expect(find.byKey(const Key('history.item.12')), findsOneWidget);
    when(() => apis.planner.history(limit: 20))
        .thenAnswer((_) => Future<PlanHistoryPage>.error(kNetworkError));
    // Rule (contract PL9-8): history is not cached, so SCR9-8 case 1 never
    // applies.
    await _pullToRefresh(tester);

    verify(() => apis.planner.history(limit: 20)).called(2);
    expect(find.byKey(const Key('state.error')), findsOneWidget);
    expect(find.text(_networkText), findsOneWidget);
    expect(find.byKey(const Key('history.item.12')), findsNothing);
    expect(find.byKey(const Key('banner.old')), findsNothing);
  });

  testWidgets('T9P-25: while Load more is pending the button is disabled; '
      'its failure keeps the list, shows the error and the button again', (
    tester,
  ) async {
    _stubFirstPage(apis, _page(_historyLimit1));
    final pending = Completer<PlanHistoryPage>();
    when(() => apis.planner.history(limit: 20, beforeId: 12))
        .thenAnswer((_) => pending.future);
    await _pumpHistory(tester, apis);
    await _reveal(tester, find.byKey(const Key('history.more')));
    expect(_moreButton(tester).onPressed, isNotNull);
    await tester.tap(find.byKey(const Key('history.more')));
    await _frames(tester, 2);
    expect(_moreButton(tester).onPressed, isNull);
    // Rule (contract PL9-8a): a failed Load more keeps the list.
    pending.completeError(kNetworkError);
    await _frames(tester, 3);

    expect(find.byKey(const Key('history.item.12')), findsOneWidget);
    expect(
      tester.widget<Text>(find.byKey(const Key('history.moreError'))).data,
      _networkText,
    );
    expect(_moreButton(tester).onPressed, isNotNull);
    expect(find.byKey(const Key('state.error')), findsNothing);
  });

  testWidgets('PL9-8a: a pull to refresh discards the result of a Load more '
      'still running (MADE-UP plan 9)', (tester) async {
    var firstPageCalls = 0;
    when(() => apis.planner.history(limit: 20)).thenAnswer((_) async {
      firstPageCalls++;
      return firstPageCalls == 1 ? _page(_historyLimit1) : _page(_history);
    });
    final pending = Completer<PlanHistoryPage>();
    when(() => apis.planner.history(limit: 20, beforeId: 12))
        .thenAnswer((_) => pending.future);
    await _pumpHistory(tester, apis);
    await _reveal(tester, find.byKey(const Key('history.more')));
    await tester.tap(find.byKey(const Key('history.more')));
    await _frames(tester, 2);
    await tester.drag(_list, const Offset(0, 3000));
    await _frames(tester, 2);
    await _pullToRefresh(tester);
    expect(firstPageCalls, 2);
    // Rule (contract PL9-8a): a result whose generation is not the current
    // one is ignored.
    pending.complete(_madeUpPage([9], null));
    await _frames(tester, 3);

    await _reveal(tester, find.byKey(const Key('history.item.10')));
    await _toEnd(tester);
    expect(find.byKey(const Key('history.item.9')), findsNothing);
    expect(find.byKey(const Key('history.more')), findsNothing);
  });
  testWidgets('PL9-11: the plan list credits the LTA camera data at its end', (
    tester,
  ) async {
    _stubFirstPage(apis, _page(_history));
    // Rule (hard rule 6, PL9-11): the listed levels come from LTA camera
    // rows, so the list ends with the LTA attribution.
    await _pumpHistory(tester, apis);
    final footer = find.byKey(const Key('footer.attribution'));
    await _reveal(tester, footer);
    expect(
      find.descendant(
        of: footer,
        matching: find.text(
          'Traffic images: LTA DataMall / data.gov.sg (Singapore Open Data '
          'Licence version 1.0)',
        ),
      ),
      findsOneWidget,
    );
  });

  // The demonstration notice is fixed under the title bar (UI9-6 as changed
  // on 25 November 2026; rules PIN-1 to PIN-3 of that contract).
  group('the pinned demonstration notice (PIN-1)', () {
    final footer = find.byKey(const Key('footer.attribution'));

    /// A MADE-UP page of 12 plans (ids 30 down to 19), each a copy of the
    /// SYNTHETIC plan 10. The plans named in [syntheticIds] keep the mark
    /// and the notice of the sample; every other plan is marked as real
    /// (data_source 'real', notice null).
    PlanHistoryPage twelvePlans({required Set<int> syntheticIds}) {
      final items = sampleBody(_history)['items'] as List<dynamic>;
      final template = items.last as Map<String, dynamic>;
      return PlanHistoryPage.fromJson({
        'items': [
          for (var id = 30; id >= 19; id--)
            Map<String, dynamic>.of(template)
              ..['plan_id'] = id
              ..['data_source'] = syntheticIds.contains(id)
                  ? template['data_source']
                  : 'real'
              ..['notice'] = syntheticIds.contains(id)
                  ? template['notice']
                  : null,
        ],
        'next_before_id': null,
      });
    }

    final allIds = {for (var id = 30; id >= 19; id--) id};

    testWidgets('PIN-HI1 twelve SYNTHETIC plans (MADE-UP page): the notice '
        'stays under the title bar while the list is scrolled to its end', (
      tester,
    ) async {
      _stubFirstPage(apis, twelvePlans(syntheticIds: allIds));
      await _pumpHistory(tester, apis);

      // Rule PIN-1: pinned at every scroll position, exactly once.
      final notice = await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: footer,
      );
      await scrollListToEnd(tester);
      // The last row, with its figures, is in view together with the notice.
      expect(
        isInListView(tester, find.byKey(const Key('history.item.19')), notice),
        isTrue,
      );
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-HI2 twelve REAL plans (MADE-UP page): no notice at the '
        'top and none at the end of the list', (tester) async {
      _stubFirstPage(apis, twelvePlans(syntheticIds: const {}));
      await _pumpHistory(tester, apis);

      // Rule (hard rule 4): the notice is never shown for real data.
      expect(find.byKey(const Key('history.item.30')), findsOneWidget);
      expectNoDemoNotice(tester);
      await scrollListToEnd(tester);
      expect(find.byKey(const Key('history.item.19')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-HI3 MIXED (rule PIN-3): one SYNTHETIC plan at the end of '
        'eleven real plans: the notice is pinned from the top on', (
      tester,
    ) async {
      // MADE-UP mix: only plan 19, the last row, is demonstration data.
      _stubFirstPage(apis, twelvePlans(syntheticIds: const {19}));
      await _pumpHistory(tester, apis);

      // Rule PIN-3: one demonstration row marks the whole list, also while
      // only real rows are in view (single rows carry no mark). The row is
      // not even built yet.
      expect(
        find.byKey(const Key('history.item.19'), skipOffstage: false),
        findsNothing,
      );
      final notice = expectDemoNoticePinned(tester);
      await scrollListToEnd(tester);
      expect(find.byKey(const Key('history.item.19')), findsOneWidget);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-HI4 while the first page loads: no notice', (
      tester,
    ) async {
      await _pumpHistory(tester, apis);

      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-HI4 a failed first load: no notice', (tester) async {
      when(() => apis.planner.history(limit: 20))
          .thenAnswer((_) => Future<PlanHistoryPage>.error(kNetworkError));
      await _pumpHistory(tester, apis);

      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-HI4 an empty list: no notice', (tester) async {
      _stubFirstPage(apis, _page(_emptyHistory));
      await _pumpHistory(tester, apis);

      expect(find.byKey(const Key('state.empty')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-HI4 SYNTHETIC rows, then a FAILED pull to refresh: the '
        'rows go, the error shows, and the notice goes with the rows', (
      tester,
    ) async {
      _stubFirstPage(apis, _page(_history));
      await _pumpHistory(tester, apis);
      expectDemoNoticePinned(tester);

      when(() => apis.planner.history(limit: 20))
          .thenAnswer((_) => Future<PlanHistoryPage>.error(kNetworkError));
      await _pullToRefresh(tester);

      // Rule PIN-1: no figure on the screen, no notice.
      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expect(find.byKey(const Key('history.item.12')), findsNothing);
      expectNoDemoNotice(tester);
    });

    testWidgets('PIN-HI5 while a pull to refresh is running the SYNTHETIC '
        'rows stay, and the notice stays pinned', (tester) async {
      _stubFirstPage(apis, _page(_history));
      await _pumpHistory(tester, apis);
      final notice = expectDemoNoticePinned(tester);

      // MADE-UP: the refresh has no answer yet.
      final pending = Completer<PlanHistoryPage>();
      when(() => apis.planner.history(limit: 20))
          .thenAnswer((_) => pending.future);
      await _pullToRefresh(tester);

      verify(() => apis.planner.history(limit: 20)).called(2);
      expect(find.byKey(const Key('history.item.12')), findsOneWidget);
      expect(expectDemoNoticePinned(tester), notice);

      pending.complete(_page(_history));
      await _frames(tester, 12);
      expect(expectDemoNoticePinned(tester), notice);
    });

    testWidgets('PIN-HI5 after a failed Load more the SYNTHETIC rows stay, '
        'and the notice stays pinned', (tester) async {
      _stubFirstPage(apis, _page(_historyLimit1));
      when(() => apis.planner.history(limit: 20, beforeId: 12))
          .thenAnswer((_) => Future<PlanHistoryPage>.error(kNetworkError));
      await _pumpHistory(tester, apis);
      final notice = expectDemoNoticePinned(tester);

      await _reveal(tester, find.byKey(const Key('history.more')));
      await tester.tap(find.byKey(const Key('history.more')));
      await _frames(tester, 3);

      expect(find.byKey(const Key('history.moreError')), findsOneWidget);
      expect(find.byKey(const Key('history.item.12')), findsOneWidget);
      expect(expectDemoNoticePinned(tester), notice);
    });

    // PIN-HI6 and PIN-HI7 were added by the fix step of 25 November 2026
    // (review, lens "tests"). The rule has two halves, "a plan has a notice
    // text" OR "a plan is marked synthetic". The sample rows have both, so
    // no test saw one half alone, and none saw the API's own text.

    /// A MADE-UP page of 12 REAL plans (ids 30 down to 19, no notice); the
    /// plan with id 25 is changed by [edit].
    PlanHistoryPage realPlansWithOne(
      void Function(Map<String, dynamic> plan) edit,
    ) {
      final items = sampleBody(_history)['items'] as List<dynamic>;
      final template = items.last as Map<String, dynamic>;
      final plans = [
        for (var id = 30; id >= 19; id--)
          Map<String, dynamic>.of(template)
            ..['plan_id'] = id
            ..['data_source'] = 'real'
            ..['notice'] = null,
      ];
      edit(plans.singleWhere((plan) => plan['plan_id'] == 25));
      return PlanHistoryPage.fromJson({'items': plans, 'next_before_id': null});
    }

    testWidgets('PIN-HI6 REAL plans, one of them with a MADE-UP notice text: '
        'that text is shown inside the pinned notice (the half "has a '
        'notice text" alone)', (tester) async {
      _stubFirstPage(
        apis,
        realPlansWithOne((plan) => plan['notice'] = 'madeup_notice'),
      );
      await _pumpHistory(tester, apis);

      final notice = expectDemoNoticePinned(tester, text: 'madeup_notice');
      expect(find.text(kDemoNoticeText), findsNothing);
      await scrollListToEnd(tester);
      expect(expectDemoNoticePinned(tester, text: 'madeup_notice'), notice);
    });

    testWidgets('PIN-HI7 REAL plans, one of them marked synthetic with NO '
        'notice text: the fixed words are shown, pinned (the half "is '
        'marked synthetic" alone)', (tester) async {
      _stubFirstPage(
        apis,
        realPlansWithOne((plan) => plan['data_source'] = 'synthetic'),
      );
      await _pumpHistory(tester, apis);

      final notice = expectDemoNoticePinned(tester);
      await scrollListToEnd(tester);
      expect(expectDemoNoticePinned(tester), notice);
    });
  });
}
