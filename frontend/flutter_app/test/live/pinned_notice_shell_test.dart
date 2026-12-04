// The pinned demonstration notice in the WHOLE app (test PIN-S1 of the
// contract of 25 November 2026; rule UI9-6 as changed that day, PIN-1).
//
// One screen alone cannot show this: in the real app Home sits above the
// bottom bar, the other tabs stay in the tree, and the checkpoint screen is
// pushed above all of them. Each of those screens has its own notice, so
// the checks here count only what is on stage (wholeApp: true).
//
// Inputs: SYNTHETIC = answers of the demonstration API. None of them is a
// project result.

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
      'on Home above the bottom bar, is pinned on Live traffic, and is pinned on the '
      'checkpoint screen opened from a scrolled Home', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    _stubSynthetic(apis);
    await pumpApp(tester, apis: apis, clock: FakeClock(kTestNow));
    await _frames(tester);
    final card = find.byKey(const Key('home.card.WOODLANDS'));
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

    // (2) The Live traffic tab (the old map tab). Since the UI redesign of
    // 4 December 2026 it colours the markers with the measured levels of
    // GET /traffic/current, so on SYNTHETIC data it shows its own pinned
    // notice. Home stays in the tree under it with its own notice: more than
    // one in the tree, one pinned on stage.
    await tester.tap(find.byKey(const Key('nav.map')));
    await _frames(tester);
    expect(find.byKey(const Key('map.view')), findsOneWidget);
    expectDemoNoticePinned(tester, wholeApp: true);
    expect(
      find.byKey(kDemoNoticeKey, skipOffstage: false),
      findsAtLeastNWidgets(2),
    );
    await tester.tap(find.byKey(const Key('nav.home')));
    await _frames(tester);
    expect(expectDemoNoticePinned(tester, wholeApp: true), homeNotice);

    // (3) Home scrolled down a little (the WOODLANDS card still in view),
    // then the card is tapped: the checkpoint screen shows exactly one
    // notice on stage, pinned.
    listPosition(tester).jumpTo(120);
    await tester.pump();
    expect(isInListView(tester, card, homeNotice), isTrue);
    final cardBox = tester.getRect(card);
    await tester.tapAt(Offset(cardBox.center.dx, homeNotice.bottom + 40));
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
}
