// Acceptance test FB-16 of the new Home (docs/ui_simplify_proposal.md,
// section 2.2 and 6.3): the first screen at 360 x 740.
//
// "At a 360 x 740 view, with the demo estimate fixture, inside the real
// shell, with the panel folded, the bottom edge of home.total is at or
// above the top edge of the NavigationBar without scrolling, and
// tester.takeException() is null."
//
// A widget test normally measures text with the test font, whose letters are
// all one em wide: with it the selection line takes five lines and the demo
// notice two, which no phone shows. The claim is about what a phone draws.
// So this file, and only this file of the Home tests, loads the bundled
// Inter font from assets/fonts/inter (as test/journey/journey_panel_fit_test
// does). The overflow tests in home_screen_test.dart keep the wider test
// font: they are the stricter check for overflow.
//
// The view has the chrome of the contract's budget: status bar 24 dp and
// system navigation 24 dp.
//
// Inputs: MADEUP_SHAPE = hand-written journey answers in the shape of the
// contract (every value in them is MADE-UP, not a project result).

import 'dart:io';

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/demo_notice.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

Future<void> _loadInter() async {
  final loader = FontLoader(kAppFontFamily);
  for (final file in const [
    'Inter-Regular.ttf',
    'Inter-Medium.ttf',
    'Inter-SemiBold.ttf',
    'Inter-Bold.ttf',
  ]) {
    final bytes = File('assets/fonts/inter/$file').readAsBytesSync();
    loader.addFont(Future.value(ByteData.sublistView(bytes)));
  }
  await loader.load();
}

Finder _key(String key) => find.byKey(Key(key));

String _text(WidgetTester tester, String key) =>
    tester.widget<Text>(_key(key)).data ?? '';

/// Frames of 100 ms: they end the first page change (never pumpAndSettle).
Future<void> _frames(WidgetTester tester, [int count = 8]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

void main() {
  setUpAll(registerFallbacks);
  setUpAll(_loadInter);

  /// Pumps the whole app (the real router and shell) at 360 x 740 with the
  /// MADE-UP estimate [estimate] and context [context] and a stored
  /// selection, so the panel is folded. [edit] changes the estimate body
  /// (the change is MADE-UP too).
  Future<void> pumpShell(
    WidgetTester tester, {
    required String estimate,
    required String context,
    String stored = 'car|SG_TO_MY|CAUSEWAY',
    void Function(Map<String, dynamic> body)? edit,
  }) async {
    tester.view.physicalSize = const Size(360, 740);
    tester.view.devicePixelRatio = 1.0;
    tester.view.padding = const FakeViewPadding(top: 24, bottom: 24);
    tester.view.viewPadding = const FakeViewPadding(top: 24, bottom: 24);
    addTearDown(tester.view.reset);
    final apis = TestApis();
    when(
      () => apis.journey.estimate(
        crossing: any(named: 'crossing'),
        direction: any(named: 'direction'),
        travelMode: any(named: 'travelMode'),
      ),
    ).thenAnswer((invocation) async {
      final body = journeyVariant(
        estimate,
        crossing: invocation.namedArguments[#crossing] as String,
        direction: invocation.namedArguments[#direction] as String,
        travelMode: invocation.namedArguments[#travelMode] as String,
      );
      edit?.call(body);
      return live(JourneyEstimate.fromJson(body), at: kJourneyNow);
    });
    when(() => apis.journey.context()).thenAnswer(
      (_) async => live(journeyContextSample(context), at: kJourneyNow),
    );
    final store = MemoryKeyValueStore()..values[kJourneySelectionKey] = stored;
    await pumpApp(
      tester,
      apis: apis,
      clock: FakeClock(kJourneyNow),
      keyValues: store,
    );
    await _frames(tester);
  }

  /// The first-screen claim: without scrolling, the heading, the selection
  /// line, both cards and the total lie above the bottom bar.
  void expectFirstScreen(WidgetTester tester, List<String> legs) {
    expect(find.byType(HomeScreen), findsOneWidget);
    final bar = find.byType(NavigationBar);
    expect(bar, findsOneWidget);
    // The normal state: the folded panel.
    expect(_key('journey.summary'), findsOneWidget);
    expect(_key('journey.mode'), findsNothing);
    expect(listPosition(tester).pixels, 0);

    final barTop = tester.getRect(bar).top;
    final total = tester.getRect(_key('home.total'));
    expect(
      total.bottom,
      lessThanOrEqualTo(barTop),
      reason: 'home.total ends at ${total.bottom}, the bar starts at $barTop',
    );
    for (final key in ['home.heading', 'home.selection', ...legs]) {
      expect(
        tester.getRect(_key(key)).bottom,
        lessThanOrEqualTo(total.top),
        reason: key,
      );
    }
    // The chart starts on the screen.
    expect(tester.getRect(_key('home.chart')).top, lessThan(barTop));
  }

  testWidgets('FB-16 acceptance of the first screen: at 360 x 740 with the '
      'demonstration estimate, inside the real shell, with the panel folded, '
      'the bottom edge of home.total is at or above the top edge of the '
      'NavigationBar without scrolling', (tester) async {
    await pumpShell(
      tester,
      estimate: kJourneyEstimateDemo,
      context: kJourneyContextDemo,
    );

    // Demonstration data: the pinned notice takes its part of the body.
    expectDemoNoticePinned(tester, wholeApp: true);
    // MADE-UP value of the sample.
    expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
    expectFirstScreen(tester, ['home.leg.WOODLANDS', 'home.leg.JB_CIQ']);
    expect(tester.takeException(), isNull);
  });

  testWidgets('FB-16 the same first screen on real data (levels only, no '
      'notice): home.total is above the NavigationBar without scrolling', (
    tester,
  ) async {
    await pumpShell(
      tester,
      estimate: kJourneyEstimateReal,
      context: kJourneyContextReal,
    );

    expectNoDemoNotice(tester, wholeApp: true);
    expectFirstScreen(tester, ['home.leg.WOODLANDS', 'home.leg.JB_CIQ']);
    expect(tester.takeException(), isNull);
  });

  testWidgets('FB-16 the first screen on real data with a provisional '
      'measured level (MADE-UP): the provisional label makes the cards '
      'taller, and home.total is still above the NavigationBar without '
      'scrolling', (tester) async {
    await pumpShell(
      tester,
      estimate: kJourneyEstimateReal,
      context: kJourneyContextReal,
      // MADE-UP: the measured level of every leg comes from provisional
      // detector thresholds.
      edit: (body) {
        for (final leg in body['legs'] as List) {
          ((leg as Map<String, dynamic>)['measured']
                  as Map<String, dynamic>)['level_is_provisional'] =
              true;
        }
      },
    );

    expectNoDemoNotice(tester, wholeApp: true);
    expect(_key('home.leg.WOODLANDS.provisional'), findsOneWidget);
    expectFirstScreen(tester, ['home.leg.WOODLANDS', 'home.leg.JB_CIQ']);
    expect(tester.takeException(), isNull);
  });

  testWidgets('FB-16 the first screen of the longest names (Car, Singapore '
      'to Malaysia, Tuas and KSAB; demonstration data): home.total is above '
      'the NavigationBar without scrolling', (tester) async {
    await pumpShell(
      tester,
      estimate: kJourneyEstimateDemo,
      context: kJourneyContextDemo,
      stored: 'car|SG_TO_MY|SECOND_LINK',
    );

    expectDemoNoticePinned(tester, wholeApp: true);
    expect(
      _text(tester, 'home.leg.SECOND_LINK.title'),
      'Sultan Abu Bakar Complex (KSAB)',
    );
    expectFirstScreen(tester, ['home.leg.TUAS', 'home.leg.SECOND_LINK']);
    expect(tester.takeException(), isNull);
  });

  testWidgets('FB-16 with the real font the whole Home list scrolls to its '
      'end without an overflow at 360 x 740 (motorcycle, Malaysia to '
      'Singapore)', (tester) async {
    await pumpShell(
      tester,
      estimate: kJourneyEstimateDemo,
      context: kJourneyContextReal,
      stored: 'motorcycle|MY_TO_SG|CAUSEWAY',
    );

    expectFirstScreen(tester, ['home.leg.JB_CIQ', 'home.leg.WOODLANDS']);
    await scrollListToEnd(tester);
    expect(tester.takeException(), isNull);
    final barTop = tester.getRect(find.byType(NavigationBar)).top;
    expect(
      tester.getRect(_key('footer.attribution')).bottom,
      lessThanOrEqualTo(barTop),
    );
  });

  // R13 (review of 9 December 2026): Home with a large system font. The
  // axis words of the chart used to break in the middle of a word and to
  // run into each other from text scale 1.15, and dropdown values and labels
  // were cut with dots. Home is pumped alone here (the title bar and the
  // bottom bar of the shell are not part of this check).
  for (final scale in const [1.3, 2.0]) {
    for (final (name, estimate, context, stored, axis) in const [
      (
        'real data, levels',
        kJourneyEstimateReal,
        kJourneyContextReal,
        'car|SG_TO_MY|CAUSEWAY',
        ['Low', 'Moderate', 'Heavy', 'Severe'],
      ),
      (
        'demonstration data, minutes',
        kJourneyEstimateDemo,
        kJourneyContextDemo,
        'car|SG_TO_MY|CAUSEWAY',
        ['0', '10', '20', '30'],
      ),
      (
        'demonstration data, motorcycle, the longest names',
        kJourneyEstimateDemo,
        kJourneyContextReal,
        'motorcycle|MY_TO_SG|SECOND_LINK',
        ['Low', 'Moderate', 'Heavy', 'Severe'],
      ),
    ]) {
      testWidgets('R13 Home with the real font and text scale $scale at '
          '360 x 740 ($name): no overflow down to the end of the list, the '
          'axis words of the chart are whole, on one line and apart, and no '
          'dropdown value or label is cut', (tester) async {
        tester.view.physicalSize = const Size(360, 740);
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.reset);
        // The font size setting of the phone.
        tester.platformDispatcher.textScaleFactorTestValue = scale;
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);

        final apis = TestApis();
        when(
          () => apis.journey.estimate(
            crossing: any(named: 'crossing'),
            direction: any(named: 'direction'),
            travelMode: any(named: 'travelMode'),
          ),
        ).thenAnswer((invocation) async {
          final body = journeyVariant(
            estimate,
            crossing: invocation.namedArguments[#crossing] as String,
            direction: invocation.namedArguments[#direction] as String,
            travelMode: invocation.namedArguments[#travelMode] as String,
          );
          return live(JourneyEstimate.fromJson(body), at: kJourneyNow);
        });
        when(() => apis.journey.context()).thenAnswer(
          (_) async => live(journeyContextSample(context), at: kJourneyNow),
        );
        await pumpScreen(
          tester,
          screen: const HomeScreen(),
          location: '/home',
          apis: apis,
          clock: FakeClock(kJourneyNow),
          keyValues: MemoryKeyValueStore()
            ..values[kJourneySelectionKey] = stored,
        );
        await _frames(tester);
        expect(
          MediaQuery.textScalerOf(tester.element(find.byType(HomeScreen)))
              .scale(10),
          10 * scale,
        );
        expect(tester.takeException(), isNull);

        // The chart: every axis label whole, on one line and apart.
        final plot = _key('home.chart.plot');
        await tester.ensureVisible(plot);
        await tester.pump();
        expect(tester.takeException(), isNull);
        final labels = <(String, Rect)>[];
        final texts = find.descendant(
          of: plot,
          matching: find.byType(RichText),
        );
        for (final element in texts.evaluate()) {
          final paragraph = element.renderObject! as RenderParagraph;
          final text = paragraph.text.toPlainText();
          expect(paragraph.didExceedMaxLines, isFalse, reason: text);
          expect(paragraph.maxLines, 1, reason: text);
          expect(paragraph.softWrap, isFalse, reason: text);
          labels.add((text, tester.getRect(find.byWidget(element.widget))));
        }
        final words = labels.map((label) => label.$1).toList();
        for (final word in [...axis, 'Now', '+30', '+60', '+120']) {
          expect(
            words.where((text) => text == word),
            hasLength(1),
            reason: '"$word" in $words',
          );
        }
        final plotRect = tester.getRect(plot);
        for (var i = 0; i < labels.length; i++) {
          final (text, rect) = labels[i];
          expect(
            rect.left >= plotRect.left - 0.5 &&
                rect.right <= plotRect.right + 0.5,
            isTrue,
            reason: '"$text" $rect leaves the plot $plotRect',
          );
          for (var j = i + 1; j < labels.length; j++) {
            if (text == 'min' || labels[j].$1 == 'min') {
              continue;
            }
            expect(
              rect.deflate(0.5).overlaps(labels[j].$2.deflate(0.5)),
              isFalse,
              reason: '"$text" $rect lies on "${labels[j].$1}" ${labels[j].$2}',
            );
          }
        }

        // The whole list down to its end.
        await scrollListToEnd(tester);
        expect(tester.takeException(), isNull);

        // The dropdowns after "Change": no value and no label is cut.
        await tester.ensureVisible(_key('journey.change'));
        await tester.pump();
        await tester.tap(_key('journey.change'));
        await _frames(tester, 3);
        expect(tester.takeException(), isNull);
        for (final key in const [
          'journey.mode',
          'journey.direction',
          'journey.sg',
          'journey.my',
        ]) {
          final box = tester.getRect(_key(key));
          final inside = find.descendant(
            of: _key(key),
            matching: find.byType(RichText),
          );
          for (final element in inside.evaluate()) {
            final paragraph = element.renderObject! as RenderParagraph;
            final text = paragraph.text.toPlainText();
            expect(paragraph.didExceedMaxLines, isFalse, reason: '$key $text');
            final rect = tester.getRect(find.byWidget(element.widget));
            expect(
              rect.left >= box.left - 0.5 && rect.right <= box.right + 0.5,
              isTrue,
              reason: '$key "$text" $rect leaves its box $box',
            );
          }
        }
      });
    }
  }
}
