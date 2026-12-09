// The Analytics widgets with the app's real font and with a larger font
// size of the phone (docs/ui_simplify_proposal.md, sections 2.3.1, 2.3.2
// and 2.3.5; closing pass of the review of 9 December 2026).
//
// A widget test normally measures text with the test font, whose letters
// are all one em wide, at the font scale 1.0. With it nobody can tell
// whether a text can be read on a phone. So this file loads the bundled
// Inter font from assets/fonts/inter (as journey_card_fit_test.dart does)
// and checks what the user sees:
//   - a summary card whose value is words ("No Heavy or Severe periods",
//     "Not enough data", "No levels yet") draws them in a readable size, on
//     a few lines, with no word broken and nothing cut. Before, the words
//     stood on one line that was scaled down to 5 to 7 px;
//   - the mark of a value of 0 stays inside its slot of 18 dp at every
//     font size of the phone. Before, it overflowed its slot from the font
//     scale 1.3.
//
// Inputs: MADEUP_SHAPE__journey_waits_* were written by hand in the shape
// of the contract; every value in them is MADE-UP, and a body changed by
// editedSample is MADE-UP as well. None of them is a project result.

import 'dart:io';

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/widgets/journey/analytics_summary_card.dart';
import 'package:causeway_traffic/widgets/journey/peak_hour_bar_chart.dart';
import 'package:causeway_traffic/widgets/journey/weekly_waiting_time_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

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

Map<String, dynamic> _map(Object? value) => value as Map<String, dynamic>;

List<dynamic> _items(Object? value) => value as List<dynamic>;

JourneyAnalytics _observed([void Function(Map<String, dynamic> body)? edit]) =>
    JourneyAnalytics.fromJson(
      editedSample(kJourneyWaitsObserved, edit ?? (_) {}),
    );

JourneyAnalytics _fallback([void Function(Map<String, dynamic> body)? edit]) =>
    JourneyAnalytics.fromJson(
      editedSample(kJourneyWaitsFallback, edit ?? (_) {}),
    );

/// MADE-UP: every day and every band was measured and none has a period at
/// Heavy or Severe (share 0.0). The API then names no busiest band, with
/// the reason `no_high_or_severe_periods`.
void _quiet(Map<String, dynamic> body) {
  final levels = _map(body['level_fallback']);
  for (final key in ['daily', 'day_parts']) {
    for (final group in _items(levels[key])) {
      _map(group)
        ..['high_or_severe_share'] = 0.0
        ..['level_buckets'] = 250;
    }
  }
  levels['busiest_period'] = {
    'band_code': null,
    'high_or_severe_share': null,
    'unavailable_reason': 'no_high_or_severe_periods',
  };
}

/// MADE-UP: an older server names the first band with a share of 0.
void _quietOldServer(Map<String, dynamic> body) {
  _quiet(body);
  _map(body['level_fallback'])['busiest_period'] = {
    'band_code': '00_05',
    'high_or_severe_share': 0.0,
    'unavailable_reason': null,
  };
}

/// MADE-UP: no band has enough measured periods, and today has too few.
void _notEnough(Map<String, dynamic> body) {
  final levels = _map(body['level_fallback']);
  _map(levels['today'])
    ..['high_or_severe_share'] = null
    ..['level_buckets'] = 12;
  levels['busiest_period'] = {
    'band_code': null,
    'high_or_severe_share': null,
    'unavailable_reason': 'not_enough_data',
  };
}

/// MADE-UP: no rule gives a level (no serving forecaster).
void _noLevelRule(Map<String, dynamic> body) {
  final levels = _map(body['level_fallback']);
  levels['level_rule'] = {
    'rule': 'no_serving_forecaster',
    'serving_model_version': null,
    'training_data_source': null,
    'note':
        'No serving forecaster: no congestion level or score is given; '
        'the figures are counts only.',
  };
  levels['latest_bucket_at'] = null;
  for (final key in ['today', 'week']) {
    _map(levels[key])
      ..['high_or_severe_share'] = null
      ..['level_buckets'] = 0;
  }
  for (final key in ['daily', 'day_parts', 'checkpoint_comparison']) {
    for (final group in _items(levels[key])) {
      _map(group)
        ..['high_or_severe_share'] = null
        ..['level_buckets'] = 0;
    }
  }
  levels['busiest_period'] = {
    'band_code': null,
    'high_or_severe_share': null,
    'unavailable_reason': 'no_level_rule',
  };
}

/// MADE-UP: the minutes chart of the day parts with averages of 0.0 min
/// (band 1: Woodlands; band 2: both checkpoints).
void _zeroMinutes(Map<String, dynamic> body) {
  void zero(int band, int leg) {
    _map(_items(_map(_items(body['day_parts'])[band])['legs'])[leg])
      ..['mean_wait_minutes'] = 0.0
      ..['min_wait_minutes'] = 0.0
      ..['max_wait_minutes'] = 0.0;
  }

  zero(0, 0);
  zero(1, 0);
  zero(1, 1);
}

/// Shows `child` in a scrolling page with the page padding of the screens
/// (16 dp), `width` dp wide, with the font scale `textScale` of the phone.
Future<void> _show(
  WidgetTester tester,
  Widget child, {
  required double width,
  double textScale = 1.0,
  Brightness brightness = Brightness.light,
}) async {
  tester.view.physicalSize = Size(width, 1600);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildAppTheme(brightness: brightness),
      debugShowCheckedModeBanner: false,
      builder: (context, page) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(textScale)),
        child: page!,
      ),
      home: Scaffold(
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: child,
        ),
      ),
    ),
  );
  await tester.pump(const Duration(milliseconds: 400));
}

/// Every exception of the last frames (an overflow is one per widget).
List<Object> _exceptions(WidgetTester tester) {
  final found = <Object>[];
  for (;;) {
    final Object? error = tester.takeException() as Object?;
    if (error == null) {
      return found;
    }
    found.add(error);
  }
}

/// What the value of the summary card `card` ('today', 'week', 'busiest')
/// looks like on screen.
({
  String text,
  double fontPx,
  int lines,
  bool wordBroken,
  bool cut,
  bool scaledDown,
})
_value(WidgetTester tester, String card) {
  final finder = find.byKey(Key('waits.summary.$card.value'));
  final paragraph = tester.renderObject<RenderParagraph>(finder);
  final style = paragraph.text.style!;
  final laidOut = paragraph.textScaler.scale(style.fontSize!);
  // A value inside a FittedBox is drawn smaller when it is wider than its
  // box: the size on screen is the laid-out size times that factor.
  final boxes = find.ancestor(
    of: finder,
    matching: find.descendant(
      of: find.byKey(Key('waits.summary.$card')),
      matching: find.byType(FittedBox),
    ),
  );
  var factor = 1.0;
  if (boxes.evaluate().isNotEmpty) {
    final box = tester.getSize(boxes.first);
    factor = (box.width / paragraph.size.width).clamp(0.0, 1.0);
  }
  final lineHeight = laidOut * (style.height ?? 1.0);
  return (
    text: tester.widget<Text>(finder).data!,
    fontPx: laidOut * factor,
    lines: (paragraph.size.height / lineHeight).round(),
    // The widest word needs more room than the line has: Flutter then
    // breaks inside the word.
    wordBroken:
        paragraph.getMinIntrinsicWidth(double.infinity) >
        paragraph.constraints.maxWidth + 0.01,
    cut: paragraph.didExceedMaxLines,
    scaledDown: factor < 1.0,
  );
}

/// The smallest size, in px on screen, at which a value of a summary card
/// must be drawn.
const double _readablePx = 10;

void main() {
  setUpAll(_loadInter);

  group('summary cards, a value that is words (real font)', () {
    for (final width in const [340.0, 360.0, 393.0, 411.0]) {
      testWidgets('R19 MADE-UP at ${width.round()} dp: "No Heavy or Severe '
          'periods" is drawn at 12 px on at most three lines, no word is '
          'broken, nothing is cut; the three cards stay equal', (tester) async {
        for (final edit in [_quiet, _quietOldServer]) {
          await _show(
            tester,
            AnalyticsSummaryRow(analytics: _fallback(edit)),
            width: width,
          );
          expect(_exceptions(tester), isEmpty);

          final busiest = _value(tester, 'busiest');
          expect(busiest.text, 'No Heavy or Severe periods');
          expect(busiest.scaledDown, isFalse);
          expect(busiest.fontPx, 12);
          expect(busiest.fontPx, greaterThanOrEqualTo(_readablePx));
          expect(busiest.lines, inInclusiveRange(1, 3));
          expect(busiest.wordBroken, isFalse);
          expect(busiest.cut, isFalse);

          // The three cards stand in one row and are equally high.
          Rect card(String name) =>
              tester.getRect(find.byKey(Key('waits.summary.$name')));
          expect(card('week').top, card('today').top);
          expect(card('busiest').top, card('today').top);
          expect(card('week').height, card('today').height);
          expect(card('busiest').height, card('today').height);
          // The words stay inside their card.
          final words = tester.getRect(
            find.byKey(const Key('waits.summary.busiest.value')),
          );
          expect(words.left, greaterThanOrEqualTo(card('busiest').left));
          expect(words.right, lessThanOrEqualTo(card('busiest').right));
          expect(words.bottom, lessThanOrEqualTo(card('busiest').bottom));

          // A percentage beside it keeps its one line in the large type.
          final today = _value(tester, 'today');
          expect(today.text, '25%');
          expect(today.lines, 1);
          expect(today.fontPx, greaterThanOrEqualTo(_readablePx));
        }
      });

      testWidgets('MADE-UP at ${width.round()} dp: "Not enough data" and "No '
          'levels yet" are readable on every card, and a band keeps its one '
          'line', (tester) async {
        // Too few measured periods today, and no band with enough.
        await _show(
          tester,
          AnalyticsSummaryRow(analytics: _fallback(_notEnough)),
          width: width,
        );
        expect(_exceptions(tester), isEmpty);
        for (final name in ['today', 'busiest']) {
          final value = _value(tester, name);
          expect(value.text, 'Not enough data', reason: name);
          expect(value.fontPx, 12, reason: name);
          expect(value.lines, inInclusiveRange(1, 2), reason: name);
          expect(value.wordBroken, isFalse, reason: name);
          expect(value.cut, isFalse, reason: name);
        }
        // The number of measured periods stays under the words.
        expect(
          tester
              .widget<Text>(find.byKey(const Key('waits.summary.today.small')))
              .data,
          '12 periods',
        );

        // No rule gives a level: the same words on all three cards.
        await _show(
          tester,
          AnalyticsSummaryRow(analytics: _fallback(_noLevelRule)),
          width: width,
        );
        expect(_exceptions(tester), isEmpty);
        for (final name in ['today', 'week', 'busiest']) {
          final value = _value(tester, name);
          expect(value.text, 'No levels yet', reason: name);
          expect(value.fontPx, 12, reason: name);
          expect(value.lines, inInclusiveRange(1, 2), reason: name);
          expect(value.wordBroken, isFalse, reason: name);
        }

        // Figures and a band: one line each, in a readable size.
        for (final analytics in [_observed(), _fallback()]) {
          await _show(
            tester,
            AnalyticsSummaryRow(analytics: analytics),
            width: width,
          );
          expect(_exceptions(tester), isEmpty);
          for (final name in ['today', 'week', 'busiest']) {
            final value = _value(tester, name);
            expect(value.lines, 1, reason: '$name ${value.text}');
            expect(
              value.fontPx,
              greaterThanOrEqualTo(_readablePx),
              reason: '$name ${value.text}',
            );
            expect(value.cut, isFalse, reason: name);
          }
        }
      });
    }

    testWidgets('at 320 dp the Busiest card is as wide as the row: the words '
        'stand on one line', (tester) async {
      await _show(
        tester,
        AnalyticsSummaryRow(analytics: _fallback(_quiet)),
        width: 320,
      );
      expect(_exceptions(tester), isEmpty);
      final busiest = _value(tester, 'busiest');
      expect(busiest.text, 'No Heavy or Severe periods');
      expect(busiest.fontPx, 12);
      expect(busiest.lines, 1);
    });

    for (final textScale in const [1.3, 2.0]) {
      testWidgets('MADE-UP font scale $textScale of the phone at 340 and 360 '
          'dp: the words follow it up to 1.3, no word is broken, nothing '
          'overflows', (tester) async {
        for (final width in const [340.0, 360.0]) {
          for (final edit in [_quiet, _notEnough, _noLevelRule]) {
            await _show(
              tester,
              AnalyticsSummaryRow(analytics: _fallback(edit)),
              width: width,
              textScale: textScale,
            );
            expect(_exceptions(tester), isEmpty);
            final busiest = _value(tester, 'busiest');
            expect(
              busiest.fontPx,
              moreOrLessEquals(12 * AnalyticsSummaryCard.wordsMaxTextScale),
              reason: '$width ${busiest.text}',
            );
            expect(busiest.wordBroken, isFalse, reason: busiest.text);
            expect(busiest.cut, isFalse, reason: busiest.text);
          }
        }
      });
    }
  });

  group('the zero mark with a larger font size of the phone (real font)', () {
    for (final textScale in const [1.0, 1.15, 1.3, 1.5, 2.0]) {
      testWidgets('R6 MADE-UP font scale $textScale at 360 dp: the marks of '
          'both fallback charts, of the minutes day-part chart and of the '
          'legends stay inside their slots', (tester) async {
        await _show(
          tester,
          Column(
            children: [
              WeeklyWaitingTimeChart(analytics: _fallback(_quiet)),
              PeakHourBarChart(analytics: _fallback(_quiet)),
              PeakHourBarChart(analytics: _observed(_zeroMinutes)),
            ],
          ),
          width: 360,
          textScale: textScale,
        );
        // Before: "A RenderFlex overflowed by 1.00 pixels on the bottom"
        // for every mark from the font scale 1.3 (by 9 px at 2.0).
        expect(_exceptions(tester), isEmpty);

        // 7 days and 5 bands at a share of 0, 2 bands at 0.0 min.
        expect(find.byType(WaitsZeroMarker), findsNWidgets(14));
        // The marks on the axes and the three legend entries.
        final signs = find.byType(WaitsZeroSign);
        expect(signs, findsNWidgets(17));
        expect(
          find.descendant(
            of: find.byType(WaitsLegendItem),
            matching: find.byType(WaitsZeroSign),
          ),
          findsNWidgets(3),
        );
        for (var i = 0; i < 17; i++) {
          final sign = signs.at(i);
          final slot = tester.getRect(sign);
          // A mark on an axis is drawn with its label, and a label that is
          // wider than the room of its day or band is drawn smaller as a
          // whole (R28): the slot is 18 dp or, with such a label, less. A
          // mark of a legend keeps its 18 dp at every font scale.
          final inLegend = find
              .ancestor(of: sign, matching: find.byType(WaitsLegendItem))
              .evaluate()
              .isNotEmpty;
          if (inLegend || textScale == 1.0) {
            expect(slot.height, moreOrLessEquals(18, epsilon: 0.01));
          } else {
            expect(slot.height, lessThanOrEqualTo(18.01));
            expect(slot.height, greaterThan(0));
          }
          // The drawing (the "0" and its line) lies inside the slot.
          final drawing = tester.getRect(
            find.descendant(of: sign, matching: find.byType(Column)),
          );
          expect(drawing.top, greaterThanOrEqualTo(slot.top - 0.01));
          expect(drawing.bottom, lessThanOrEqualTo(slot.bottom + 0.01));
          expect(drawing.left, greaterThanOrEqualTo(slot.left - 0.01));
          expect(drawing.right, lessThanOrEqualTo(slot.right + 0.01));
          // A mark of a fixed size: the number is 10 px at every font
          // scale, like the icon of the grey marker.
          final number = tester.renderObject<RenderParagraph>(
            find.descendant(of: sign, matching: find.text('0')),
          );
          expect(number.textScaler.scale(10), 10);
          expect(number.size.height, moreOrLessEquals(12, epsilon: 0.01));
        }
      });
    }
  });
}
