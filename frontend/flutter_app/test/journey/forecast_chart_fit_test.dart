// The forecast chart of Home with the app's real font and a large system
// font (docs/ui_simplify_proposal.md, section 2.2.3; review finding R13).
//
// With a larger font the level words of the left axis used to break in the
// middle of the word ("Moderat" / "e") and to run into the next row, and the
// minute ticks broke into single digits. The rule tested here: every axis
// label is whole and on one line, no two labels lie on each other, and the
// labels stay inside the plot, at every font size from 1.0 to 2.0.
//
// A widget test normally measures text with the test font, whose letters are
// all one em wide. This file loads the bundled Inter font from
// assets/fonts/inter (as test/journey/journey_panel_fit_test.dart does), so
// the widths are those a phone draws.
//
// Inputs: MADEUP_SHAPE = hand-written journey answers in the shape of the
// contract (every value in them is MADE-UP, not a project result).

import 'dart:io';

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/widgets/journey/waiting_time_forecast_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/samples.dart';

const List<String> _levelWords = ['Low', 'Moderate', 'Heavy', 'Severe'];
const List<String> _timeLabels = ['Now', '+30', '+60', '+120'];
const List<double> _scales = [1.0, 1.15, 1.3, 1.5, 2.0];
const List<double> _widths = [320, 360, 411];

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

/// The chart of the MADE-UP sample [sample] on a page with the page padding
/// of the screens, [width] dp wide, with the font size setting [textScale].
Future<void> _showChart(
  WidgetTester tester, {
  required String sample,
  required double width,
  required double textScale,
  String travelMode = 'car',
}) async {
  tester.view.physicalSize = Size(width, 740);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildAppTheme(),
      debugShowCheckedModeBanner: false,
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(textScale)),
        child: child!,
      ),
      home: Scaffold(
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: WaitingTimeForecastChart(
            legs: journeyEstimateSample(sample).legs,
            travelMode: travelMode,
            now: kJourneyNow,
          ),
        ),
      ),
    ),
  );
  await tester.pump();
}

Finder get _plot => find.byKey(const Key('home.chart.plot'));

/// One axis label as it is drawn.
class _Label {
  _Label(this.text, this.rect, this.paragraph);

  final String text;

  /// Where it is drawn on the screen (after any scaling down).
  final Rect rect;
  final RenderParagraph paragraph;

  /// The height of its text at its own font size.
  double get ownHeight => paragraph.size.height;

  @override
  String toString() => '"$text" $rect';
}

/// Every text of the plot (the labels of both axes and the axis name).
List<_Label> _labels(WidgetTester tester) {
  final texts = find.descendant(of: _plot, matching: find.byType(RichText));
  return [
    for (final element in texts.evaluate())
      _Label(
        (element.renderObject! as RenderParagraph).text.toPlainText(),
        tester.getRect(find.byWidget(element.widget)),
        element.renderObject! as RenderParagraph,
      ),
  ];
}

/// The checks every axis label must pass. [left] are the texts of the left
/// axis in the order of the list, [bottom] those of the time axis.
void _expectAxesWhole(
  WidgetTester tester, {
  required List<String> left,
  required String reason,
}) {
  expect(tester.takeException(), isNull, reason: reason);
  final plot = tester.getRect(_plot);
  final labels = _labels(tester);
  final texts = labels.map((label) => label.text).toList();

  // Every label is there once, as a whole word: no "Moderat" and no "e".
  for (final word in [...left, ..._timeLabels]) {
    expect(
      texts.where((text) => text == word),
      hasLength(1),
      reason: '$reason: "$word" in $texts',
    );
  }

  for (final label in labels) {
    // One line, not cut and not broken.
    expect(
      label.paragraph.didExceedMaxLines,
      isFalse,
      reason: '$reason: $label is cut',
    );
    expect(label.paragraph.maxLines, 1, reason: '$reason: $label');
    expect(label.paragraph.softWrap, isFalse, reason: '$reason: $label');
    // Inside the plot, with half a pixel for rounding. Above the plot is
    // a gap of 8 dp: the top tick of the minutes axis stands on the upper
    // edge of the drawing and may reach into that gap, never further.
    expect(
      label.rect.left >= plot.left - 0.5 &&
          label.rect.right <= plot.right + 0.5 &&
          label.rect.top >= plot.top - 8.5 &&
          label.rect.bottom <= plot.bottom + 0.5,
      isTrue,
      reason: '$reason: $label leaves the plot $plot',
    );
  }

  // No axis label lies on another text of the card (the title, the line
  // under it, the legend, the notes).
  final card = find.byKey(const Key('home.chart'));
  final others = find.descendant(of: card, matching: find.byType(RichText));
  for (final element in others.evaluate()) {
    final paragraph = element.renderObject! as RenderParagraph;
    if (labels.any((label) => identical(label.paragraph, paragraph))) {
      continue;
    }
    final rect = tester.getRect(find.byWidget(element.widget));
    for (final label in labels) {
      expect(
        label.rect.deflate(0.5).overlaps(rect),
        isFalse,
        reason:
            '$reason: $label lies on "${paragraph.text.toPlainText()}" $rect',
      );
    }
  }

  // No label lies on another one (the axis name "min" is turned by a
  // quarter and stands in its own column left of the ticks).
  final placed = labels.where((label) => label.text != 'min').toList();
  for (var i = 0; i < placed.length; i++) {
    for (var j = i + 1; j < placed.length; j++) {
      expect(
        placed[i].rect.deflate(0.5).overlaps(placed[j].rect.deflate(0.5)),
        isFalse,
        reason: '$reason: ${placed[i]} lies on ${placed[j]}',
      );
    }
  }

  // The left axis stands left of the time labels' first point, and its
  // labels end at the same right edge (they are right-aligned).
  final leftLabels = [
    for (final word in left) labels.firstWhere((label) => label.text == word),
  ];
  final rightEdges = leftLabels.map((label) => label.rect.right).toList();
  for (final edge in rightEdges) {
    expect(edge, closeTo(rightEdges.first, 0.5), reason: reason);
  }
}

void main() {
  setUpAll(_loadInter);

  group('R13 forecast chart with the real font and a large system font', () {
    testWidgets('the real font is in use (its letters are not one em wide)', (
      tester,
    ) async {
      await _showChart(
        tester,
        sample: kJourneyEstimateReal,
        width: 360,
        textScale: 1.0,
      );
      // With the test font the 8 letters of 11 dp would be 88 dp wide.
      final moderate = _labels(tester)
          .firstWhere((label) => label.text == 'Moderate');
      expect(moderate.rect.width, lessThan(70));
    });

    for (final width in _widths) {
      for (final scale in _scales) {
        testWidgets('level axis at ${width.toInt()} dp with text scale '
            '$scale: the four level words are whole, on one line and apart', (
          tester,
        ) async {
          // Level mode: the real-data sample has no minutes. It is the
          // mode of real data today.
          for (final mode in const ['car', 'motorcycle']) {
            await _showChart(
              tester,
              sample: kJourneyEstimateReal,
              width: width,
              textScale: scale,
              travelMode: mode,
            );
            _expectAxesWhole(
              tester,
              left: _levelWords,
              reason: 'levels, $mode, $width dp x $scale',
            );
            // The rows stand in order: Severe at the top, Low at the
            // bottom.
            final labels = _labels(tester);
            double top(String word) =>
                labels.firstWhere((label) => label.text == word).rect.top;
            expect(top('Severe'), lessThan(top('Heavy')));
            expect(top('Heavy'), lessThan(top('Moderate')));
            expect(top('Moderate'), lessThan(top('Low')));
          }
        });

        testWidgets('minutes axis at ${width.toInt()} dp with text scale '
            '$scale: the ticks are whole numbers on one line', (tester) async {
          // Minutes mode: the demonstration sample (16.6 to 25.1 min).
          await _showChart(
            tester,
            sample: kJourneyEstimateDemo,
            width: width,
            textScale: scale,
          );
          _expectAxesWhole(
            tester,
            left: const ['0', '10', '20', '30'],
            reason: 'minutes, $width dp x $scale',
          );
          expect(
            _labels(tester).where((label) => label.text == 'min'),
            hasLength(1),
          );
          // No single digit of a broken number stands on the axis.
          expect(
            _labels(tester).map((label) => label.text),
            isNot(anyOf(contains('1'), contains('2'), contains('3'))),
          );
        });
      }
    }

    testWidgets('at the normal font size nothing is drawn smaller and the '
        'plot keeps its height of 132 dp', (tester) async {
      for (final sample in const [kJourneyEstimateReal, kJourneyEstimateDemo]) {
        for (final width in _widths) {
          await _showChart(tester, sample: sample, width: width, textScale: 1);
          expect(tester.getSize(_plot).height, 132, reason: '$sample $width');
          for (final label in _labels(tester)) {
            if (label.text == 'min') {
              continue;
            }
            expect(
              label.rect.height,
              closeTo(label.ownHeight, 0.5),
              reason: '$sample $width: $label is scaled',
            );
          }
        }
      }
    });

    testWidgets('the axis words follow the font size up to 1.3 and no '
        'further', (tester) async {
      Future<double> heightOfModerate(double scale) async {
        await _showChart(
          tester,
          sample: kJourneyEstimateReal,
          width: 360,
          textScale: scale,
        );
        return _labels(tester)
            .firstWhere((label) => label.text == 'Moderate')
            .rect
            .height;
      }

      final normal = await heightOfModerate(1.0);
      final large = await heightOfModerate(1.3);
      final largest = await heightOfModerate(2.0);
      // Larger with a larger font: the word is not simply shrunk back.
      expect(large, closeTo(normal * 1.3, 1.0));
      // The cap of the axes.
      expect(WaitingTimeForecastChart.maxAxisTextScale, 1.3);
      expect(largest, closeTo(large, 0.5));

      // The title, the legend and the lines under the chart are not
      // capped: they wrap, so they follow the setting fully.
      await _showChart(
        tester,
        sample: kJourneyEstimateReal,
        width: 360,
        textScale: 1.0,
      );
      final titleNormal = tester
          .getSize(find.byKey(const Key('home.chart.title')))
          .height;
      await _showChart(
        tester,
        sample: kJourneyEstimateReal,
        width: 360,
        textScale: 2.0,
      );
      expect(
        tester.getSize(find.byKey(const Key('home.chart.title'))).height,
        greaterThanOrEqualTo(titleNormal * 1.9),
      );
      expect(tester.takeException(), isNull);
    });
  });
}
