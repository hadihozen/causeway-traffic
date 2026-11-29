// Checks for the demonstration notice "Demonstration data - not real
// traffic" (widget DemoBanner, key banner.demo; rule UI9-6 as changed on
// 25 November 2026, rules PIN-1 to PIN-3 and PIN-L1 to PIN-L8).
//
// "Pinned" means: fixed under the title bar, outside the list, so the notice
// stays on the screen when the list is scrolled.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// The fixed words of the notice (AppTexts.demoNotice).
const String kDemoNoticeText = 'Demonstration data - not real traffic';

/// The key of the notice (DemoBanner).
const Key kDemoNoticeKey = Key('banner.demo');

/// The purple of the notice (DemoBanner).
const Color kDemoNoticeColor = Color(0xFF6A1B9A);

/// The size of the test view in logical pixels.
Size testViewSize(WidgetTester tester) =>
    tester.view.physicalSize / tester.view.devicePixelRatio;

/// The list of the screen: the first Scrollable on stage.
ScrollPosition listPosition(WidgetTester tester) =>
    tester.state<ScrollableState>(find.byType(Scrollable).first).position;

/// Passes only when exactly one notice is on the screen, it shows [text],
/// and it is pinned: no Scrollable above it, from the left edge to the right
/// edge, directly under the title bar, fully inside the view and really on
/// the screen (hit-testable). Returns the box of the notice.
///
/// With [wholeApp] false (one screen pumped with pumpScreen) "exactly one"
/// also counts widgets that are off stage. With [wholeApp] true (the whole
/// app pumped with pumpApp) only the widgets on stage count: the screens
/// under the top screen stay in the tree, each with its own notice. Call it
/// only when no page change is running.
Rect expectDemoNoticePinned(
  WidgetTester tester, {
  String text = kDemoNoticeText,
  bool wholeApp = false,
}) {
  final notice = find.byKey(kDemoNoticeKey);
  expect(
    notice,
    findsOneWidget,
    reason: 'PIN-1: exactly one demonstration notice must be on the screen',
  );
  if (!wholeApp) {
    expect(
      find.byKey(kDemoNoticeKey, skipOffstage: false),
      findsOneWidget,
      reason: 'PIN-L7: one screen never holds two demonstration notices',
    );
  }
  expect(
    find.descendant(of: notice, matching: find.text(text)),
    findsOneWidget,
    reason: 'the notice must show the text "$text"',
  );
  expect(
    find.ancestor(of: notice, matching: find.byType(Scrollable)),
    findsNothing,
    reason:
        'PIN-1 pinned check: the demonstration notice has a Scrollable above '
        'it, so it scrolls away with the list',
  );
  final view = testViewSize(tester);
  final box = tester.getRect(notice);
  expect(
    box.left,
    moreOrLessEquals(0),
    reason: 'PIN-L2 pinned check: the left edge of the notice is not 0',
  );
  expect(
    box.right,
    moreOrLessEquals(view.width),
    reason: 'PIN-L2 pinned check: the notice does not reach the right edge',
  );
  expect(
    box.top >= 0 && box.bottom <= view.height + 0.001,
    isTrue,
    reason: 'PIN-1 pinned check: the notice $box is not fully inside $view',
  );
  final appBar = find.byType(AppBar);
  expect(appBar, findsOneWidget, reason: 'one title bar on stage');
  expect(
    box.top,
    moreOrLessEquals(tester.getRect(appBar).bottom),
    reason: 'PIN-L2 pinned check: the notice is not directly under the title',
  );
  expect(
    notice.hitTestable(),
    findsOneWidget,
    reason: 'PIN-1 pinned check: the notice is in the tree but not on screen',
  );
  // The notice is painted: it is the purple box of DemoBanner and nothing
  // above it makes it invisible. (The hit test above does not see an
  // Opacity of 0; added by the fix step of 25 November 2026.)
  final banner = tester.widget(notice);
  expect(
    banner is Container && banner.color == kDemoNoticeColor,
    isTrue,
    reason: 'PIN-L1 pinned check: the notice is not the purple box',
  );
  final hiders = find.ancestor(
    of: notice,
    matching: find.byWidgetPredicate(
      (widget) =>
          widget is Opacity ||
          widget is FadeTransition ||
          widget is Visibility ||
          widget is Offstage,
    ),
  );
  for (final element in hiders.evaluate()) {
    final widget = element.widget;
    final isSeen = switch (widget) {
      Opacity() => widget.opacity == 1.0,
      FadeTransition() => (widget.opacity.value - 1.0).abs() < 0.001,
      Visibility() => widget.visible,
      Offstage() => !widget.offstage,
      _ => true,
    };
    expect(
      isSeen,
      isTrue,
      reason:
          'PIN-1 pinned check: the notice is made invisible by a '
          '${widget.runtimeType} above it',
    );
  }
  return box;
}

/// Passes only when no demonstration notice exists. With [wholeApp] false
/// that also counts widgets off stage; with true only widgets on stage.
void expectNoDemoNotice(WidgetTester tester, {bool wholeApp = false}) {
  expect(
    find.byKey(kDemoNoticeKey, skipOffstage: wholeApp),
    findsNothing,
    reason:
        'no demonstration notice may be shown here (no demonstration data '
        'is on the screen)',
  );
}

/// Scrolls the list of the screen to its very end and returns the scroll
/// offset reached. The lists are lazy and their rows differ in height, so
/// the end is an estimate until the last rows are built: the jump is
/// repeated until the offset and the end no longer change.
///
/// The test FAILS when the list cannot scroll at least [atLeast] pixels: a
/// scroll test on a list that does not scroll would prove nothing.
Future<double> scrollListToEnd(
  WidgetTester tester, {
  double atLeast = 200,
}) async {
  final position = listPosition(tester);
  double? lastPixels;
  double? lastEnd;
  for (var round = 0; round < 20; round++) {
    position.jumpTo(position.maxScrollExtent);
    await tester.pump();
    final pixels = position.pixels;
    final end = position.maxScrollExtent;
    if (pixels == end && pixels == lastPixels && end == lastEnd) {
      expect(
        pixels,
        greaterThanOrEqualTo(atLeast),
        reason:
            'the list scrolls only $pixels pixels; a scroll test needs at '
            'least $atLeast',
      );
      return pixels;
    }
    lastPixels = pixels;
    lastEnd = end;
  }
  fail('the list did not come to rest at its end within 20 rounds');
}

/// Scrolls the list of the screen back to its start.
Future<void> scrollListToTop(WidgetTester tester) async {
  listPosition(tester).jumpTo(0);
  await tester.pump();
}

/// True when a widget of [finder] has a part inside the list area: below
/// the box [notice] and above the bottom edge of the view. (A lazy list
/// also builds rows a little outside the view, so "found" is not enough.)
bool isInListView(WidgetTester tester, Finder finder, Rect notice) {
  final viewHeight = testViewSize(tester).height;
  for (final element in finder.evaluate()) {
    final box = tester.getRect(
      find.byElementPredicate((e) => identical(e, element)),
    );
    if (box.height > 0 && box.bottom > notice.bottom && box.top < viewHeight) {
      return true;
    }
  }
  return false;
}

/// A finder of every widget whose key is a text key that starts with
/// [prefix] (for example 'home.dir.').
Finder findKeyStartingWith(String prefix) => find.byWidgetPredicate((widget) {
  final key = widget.key;
  return key is ValueKey<String> && key.value.startsWith(prefix);
});

/// The scroll test (contract of 25 November 2026, section 4.1): the notice
/// is pinned at the top of the list; after scrolling to the very end it is
/// still pinned, in the same box, together with [endOfList] (a widget of
/// the END of the list); and it is the same again back at the top.
Future<Rect> expectDemoNoticeStaysWhenScrolled(
  WidgetTester tester, {
  required Finder endOfList,
  String text = kDemoNoticeText,
  bool wholeApp = false,
  double atLeast = 200,
}) async {
  final atTop = expectDemoNoticePinned(tester, text: text, wholeApp: wholeApp);
  await scrollListToEnd(tester, atLeast: atLeast);
  final atEnd = expectDemoNoticePinned(tester, text: text, wholeApp: wholeApp);
  expect(atEnd, atTop, reason: 'the notice moved when the list was scrolled');
  expect(endOfList, findsWidgets, reason: 'the end of the list is not built');
  final end = tester.getRect(endOfList.first);
  expect(
    end.top >= atEnd.bottom && end.bottom <= testViewSize(tester).height,
    isTrue,
    reason:
        'the end of the list ($end) is not on the screen below the notice '
        '($atEnd)',
  );
  await scrollListToTop(tester);
  final back = expectDemoNoticePinned(tester, text: text, wholeApp: wholeApp);
  expect(back, atTop, reason: 'the notice moved when the list scrolled back');
  return atTop;
}

/// Passes only when every widget of [finder] is inside a scrolling list and
/// starts at or below the bottom edge of [notice] (the amber old-data and
/// updating banners still belong to the list and still scroll).
void expectInsideListBelowNotice(
  WidgetTester tester,
  Finder finder,
  Rect notice,
) {
  expect(finder, findsWidgets);
  for (final element in finder.evaluate()) {
    final one = find.byElementPredicate((e) => identical(e, element));
    expect(
      find.ancestor(of: one, matching: find.byType(Scrollable)),
      findsWidgets,
      reason: '${element.widget.key} must stay inside the scrolling list',
    );
    expect(
      tester.getRect(one).top,
      greaterThanOrEqualTo(notice.bottom),
      reason: '${element.widget.key} must start below the pinned notice',
    );
  }
}
