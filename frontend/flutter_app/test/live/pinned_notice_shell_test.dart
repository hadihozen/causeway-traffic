// The pinned demonstration notice in the WHOLE app (test PIN-S1 of the
// contract of 25 November 2026; rule UI9-6 as changed that day, PIN-1).
//
// One screen alone cannot show this: in the real app Home sits above the
// bottom bar, the other tabs stay in the tree, and the pages "Live cameras"
// and the checkpoint screen are pushed above all of them. Each of those
// screens has its own notice, so the checks here count only what is on
// stage (wholeApp: true).
//
// Since the simplification (docs/ui_simplify_proposal.md, 2.2 and 2.6) Home
// shows one journey from GET /journey/estimate, and Live cameras is a page
// pushed from Home's link, not a tab.
//
// Inputs: SYNTHETIC = answers of the demonstration API; MADEUP_SHAPE =
// hand-written journey answers in the shape of the contract with
// data_source "synthetic" (every value in them is MADE-UP). None of them is
// a project result.

import 'package:causeway_traffic/features/analytics/waiting_analytics_screen.dart';
import 'package:causeway_traffic/features/overview/overview_screen.dart';
import 'package:causeway_traffic/features/planner/journey_planner_screen.dart';
import 'package:causeway_traffic/features/settings/settings_screen.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/demo_notice.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

/// Short frames, never pumpAndSettle: a loading indicator may spin for
/// ever (TST9-8). Twelve frames of 100 ms end every page change.
Future<void> _frames(WidgetTester tester, [int count = 12]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

void _stubSynthetic(TestApis apis) {
  when(
    () => apis.journey.estimate(
      crossing: any(named: 'crossing'),
      direction: any(named: 'direction'),
      travelMode: any(named: 'travelMode'),
    ),
  ).thenAnswer(
    (invocation) async => live(
      JourneyEstimate.fromJson(
        journeyVariant(
          kJourneyEstimateDemo,
          crossing: invocation.namedArguments[#crossing] as String,
          direction: invocation.namedArguments[#direction] as String,
          travelMode: invocation.namedArguments[#travelMode] as String,
        ),
      ),
    ),
  );
  when(() => apis.journey.context())
      .thenAnswer((_) async => live(journeyContextSample(kJourneyContextDemo)));
  when(
    () => apis.journey.analytics(
      crossing: any(named: 'crossing'),
      direction: any(named: 'direction'),
      travelMode: any(named: 'travelMode'),
    ),
  ).thenAnswer(
    (invocation) async => live(
      JourneyAnalytics.fromJson(
        journeyVariant(
          kJourneyWaitsObserved,
          crossing: invocation.namedArguments[#crossing] as String,
          direction: invocation.namedArguments[#direction] as String,
          travelMode: invocation.namedArguments[#travelMode] as String,
        ),
      ),
    ),
  );
  when(() => apis.journey.plan(any())).thenAnswer((invocation) async {
    final request = invocation.positionalArguments.first as JourneyPlanRequest;
    return live(
      JourneyPlan.fromJson(
        journeyVariant(
          kJourneyPlanDemo,
          crossing: request.crossing,
          direction: request.direction,
          travelMode: request.travelMode,
        ),
      ),
    );
  });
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
  when(() => apis.traffic.checkpoints()).thenAnswer(
    (_) async => live(
      CheckpointList.fromJson(
        sampleBody('SYNTHETIC_DEMO__traffic_checkpoints'),
      ),
    ),
  );
  when(() => apis.traffic.checkpoint('WOODLANDS')).thenAnswer(
    (_) async => live(
      CheckpointTrafficAnswer.fromJson(
        sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS'),
      ),
    ),
  );
  when(() => apis.predictions.checkpoint('WOODLANDS')).thenAnswer(
    (_) async => live(
      CheckpointPredictionsAnswer.fromJson(
        sampleBody('SYNTHETIC_DEMO__predictions_WOODLANDS'),
      ),
    ),
  );
  when(() => apis.traffic.history('WOODLANDS', hours: 6)).thenAnswer(
    (_) async => live(
      TrafficHistory.fromJson(
        sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h'),
      ),
    ),
  );
}

void main() {
  setUpAll(registerFallbacks);

  testWidgets('PIN-S1 the whole app on SYNTHETIC data: the notice is pinned '
      'on Home above the bottom bar, is pinned on the pushed page Live '
      'cameras, and is pinned on the checkpoint screen opened from a '
      'scrolled Home', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    _stubSynthetic(apis);
    await pumpApp(tester, apis: apis, clock: FakeClock(kTestNow));
    await _frames(tester);
    final card = find.byKey(const Key('home.leg.WOODLANDS'));
    expect(card, findsOneWidget);
    final bottomBar = find.byType(NavigationBar);
    expect(bottomBar, findsOneWidget);

    // (1) Home: pinned while the list is scrolled to its end and back, and
    // the notice and the end of the list lie above the bottom bar.
    final footer = find.byKey(const Key('footer.attribution'));
    final homeNotice = await expectDemoNoticeStaysWhenScrolled(
      tester,
      endOfList: footer,
      wholeApp: true,
    );
    await scrollListToEnd(tester);
    final barTop = tester.getRect(bottomBar).top;
    expect(homeNotice.bottom, lessThan(barTop));
    expect(tester.getRect(footer).bottom, lessThanOrEqualTo(barTop));
    expect(expectDemoNoticePinned(tester, wholeApp: true), homeNotice);
    await scrollListToTop(tester);

    // (2) The page Live cameras (the old map tab), pushed from Home's link.
    // It colours the markers with the measured levels of GET
    // /traffic/current, so on SYNTHETIC data it shows its own pinned notice.
    // Home stays in the tree under it with its own notice: more than one in
    // the tree, one pinned on stage.
    final openMap = find.byKey(const Key('home.openMap'));
    await tester.ensureVisible(openMap);
    await tester.pump();
    await tester.tap(openMap);
    await _frames(tester);
    expect(find.byKey(const Key('map.view')), findsOneWidget);
    expectDemoNoticePinned(tester, wholeApp: true);
    expect(
      find.byKey(kDemoNoticeKey, skipOffstage: false),
      findsAtLeastNWidgets(2),
    );
    await tester.pageBack();
    await _frames(tester);
    expect(find.byKey(const Key('map.view')), findsNothing);
    expect(find.byKey(const Key('home.refresh')), findsOneWidget);
    expect(expectDemoNoticePinned(tester, wholeApp: true), homeNotice);
    await scrollListToTop(tester);

    // (3) Home scrolled down a little (the WOODLANDS card still in view),
    // then the card is tapped: the checkpoint screen shows exactly one
    // notice on stage, pinned.
    listPosition(tester).jumpTo(120);
    await tester.pump();
    expect(isInListView(tester, card, homeNotice), isTrue);
    // The tap goes to the part of the card that is below the notice.
    final cardBox = tester.getRect(card);
    final visibleTop = cardBox.top > homeNotice.bottom
        ? cardBox.top
        : homeNotice.bottom;
    expect(cardBox.bottom, greaterThan(visibleTop + 40));
    await tester.tapAt(Offset(cardBox.center.dx, visibleTop + 24));
    await _frames(tester);
    expect(
      find.descendant(
        of: find.byType(AppBar),
        matching: find.text('Woodlands Checkpoint'),
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('detail.refresh')), findsOneWidget);
    final detailNotice = expectDemoNoticePinned(tester, wholeApp: true);
    expect(detailNotice, homeNotice);
    // Home is still in the tree under the checkpoint screen.
    expect(
      find.byKey(kDemoNoticeKey, skipOffstage: false),
      findsAtLeastNWidgets(2),
    );
    await scrollListToEnd(tester);
    expect(expectDemoNoticePinned(tester, wholeApp: true), detailNotice);

    // Back: Home's notice is still pinned and its list is still scrolled.
    await tester.pageBack();
    await _frames(tester);
    expect(find.byKey(const Key('home.refresh')), findsOneWidget);
    expect(find.byKey(const Key('detail.refresh')), findsNothing);
    expect(expectDemoNoticePinned(tester, wholeApp: true), homeNotice);
    expect(listPosition(tester).pixels, 120);
  });

  testWidgets('PIN-S2 the whole app on SYNTHETIC data, the new tabs and the '
      'page All checkpoints: the notice is pinned on Analytics, on the '
      'Planner once it shows an answer, and on All checkpoints; each list '
      'ends above the bottom bar; Profile shows no data and no notice', (
    tester,
  ) async {
    // 360 x 640 (docs/ui_simplify_proposal.md, 6.3): on a larger view the
    // new screens scroll too little for a scroll test.
    tester.view.physicalSize = const Size(360, 640);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    final apis = TestApis();
    _stubSynthetic(apis);
    await pumpApp(tester, apis: apis, clock: FakeClock(kTestNow));
    await _frames(tester);
    final bottomBar = find.byType(NavigationBar);
    expect(bottomBar, findsOneWidget);
    final homeNotice = expectDemoNoticePinned(tester, wholeApp: true);

    /// The scroll test of the tab on stage; the end of its list (the
    /// credits) lies above the floating bottom bar.
    Future<Rect> expectTabPinned(String what) async {
      final footer = find.byKey(const Key('footer.attribution'));
      final notice = await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: footer,
        wholeApp: true,
      );
      await scrollListToEnd(tester);
      final barTop = tester.getRect(bottomBar).top;
      expect(notice.bottom, lessThan(barTop), reason: what);
      expect(
        tester.getRect(footer).bottom,
        lessThanOrEqualTo(barTop),
        reason: '$what: the end of the list is under the bottom bar',
      );
      await scrollListToTop(tester);
      return notice;
    }

    // (1) Analytics: generated waiting times of the demonstration API.
    await tester.tap(find.byKey(const Key('nav.analytics')));
    await _frames(tester);
    expect(find.byType(WaitingAnalyticsScreen), findsOneWidget);
    expect(find.byKey(const Key('waits.basis')), findsOneWidget);
    expect(await expectTabPinned('Analytics'), homeNotice);

    // (2) Planner: no answer yet, so no demonstration figure and no
    // notice; with an answer the notice is pinned.
    await tester.tap(find.byKey(const Key('nav.planner')));
    await _frames(tester);
    expect(find.byType(JourneyPlannerScreen), findsOneWidget);
    expect(find.byKey(const Key('trip.empty')), findsOneWidget);
    expectNoDemoNotice(tester, wholeApp: true);
    await tester.tap(find.byKey(const Key('trip.submit')));
    await _frames(tester);
    expect(find.byKey(const Key('trip.later')), findsOneWidget);
    expect(await expectTabPinned('Planner'), homeNotice);

    // (3) Profile shows no traffic data: no notice on stage.
    await tester.tap(find.byKey(const Key('nav.profile')));
    await _frames(tester);
    expect(find.byType(SettingsScreen), findsOneWidget);
    expectNoDemoNotice(tester, wholeApp: true);

    // (4) All checkpoints (the old dashboard), pushed from Home's link: its
    // own notice is pinned; Home stays below it with its own.
    await tester.tap(find.byKey(const Key('nav.home')));
    await _frames(tester);
    final openOverview = find.byKey(const Key('home.openOverview'));
    await tester.ensureVisible(openOverview);
    await tester.pump();
    await tester.tap(openOverview);
    await _frames(tester);
    expect(find.byType(OverviewScreen), findsOneWidget);
    expect(find.byKey(const Key('home.card.WOODLANDS')), findsOneWidget);
    expect(bottomBar, findsNothing);
    final overviewNotice = await expectDemoNoticeStaysWhenScrolled(
      tester,
      endOfList: find.byKey(const Key('footer.attribution')),
      wholeApp: true,
    );
    expect(overviewNotice, homeNotice);
    expect(
      find.byKey(kDemoNoticeKey, skipOffstage: false),
      findsAtLeastNWidgets(2),
    );
    await tester.pageBack();
    await _frames(tester);
    expect(find.byType(OverviewScreen), findsNothing);
    expect(find.byKey(const Key('home.refresh')), findsOneWidget);
    expect(expectDemoNoticePinned(tester, wholeApp: true), homeNotice);
    expect(tester.takeException(), isNull);
  });
}
