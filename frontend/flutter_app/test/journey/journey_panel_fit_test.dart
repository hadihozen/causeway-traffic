// The journey selection panel with the app's real font (test FA-10: "at
// 360 dp no dropdown value is ellipsised", docs/ui_simplify_proposal.md,
// section 2.1).
//
// A widget test normally measures text with the test font, whose letters are
// all one em wide: with it every longer value would look cut. So this file,
// and only this file, loads the bundled Inter font from assets/fonts/inter
// and measures the texts as a phone draws them.

import 'dart:io';

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/journey/journey_selection_panel.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

const List<String> _dropdownKeys = [
  'journey.mode',
  'journey.direction',
  'journey.sg',
  'journey.my',
];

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

Future<void> _show(
  WidgetTester tester,
  Widget child, {
  required double width,
  double textScale = 1.0,
}) async {
  tester.view.physicalSize = Size(width, 740);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildAppTheme(),
      debugShowCheckedModeBanner: false,
      // The font size setting of the phone.
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(textScale)),
        child: child!,
      ),
      home: Scaffold(
        body: SingleChildScrollView(
          // The page padding of the screens, and the card of the panel.
          padding: const EdgeInsets.all(16),
          child: GlassCard(margin: EdgeInsets.zero, child: child),
        ),
      ),
    ),
  );
  await tester.pump();
}

/// Every paragraph inside the widget with `key` that was cut short.
List<String> _cutTexts(WidgetTester tester, String key) => [
  for (final paragraph in tester.renderObjectList<RenderParagraph>(
    find.descendant(of: find.byKey(Key(key)), matching: find.byType(RichText)),
  ))
    if (paragraph.didExceedMaxLines) paragraph.text.toPlainText(),
];

/// An icon is drawn as a text of one letter of the icon font (the arrow of
/// a dropdown): it is not a text to read.
bool _isIcon(String text) =>
    text.isEmpty || text.runes.every((rune) => rune >= 0xE000);

/// What is wrong with the texts inside the dropdown with `key`: a text that
/// was cut short, that takes more than one line, or that is drawn outside
/// the box of the dropdown. Empty when every text is whole.
List<String> _brokenTexts(WidgetTester tester, String key) {
  final box = tester.getRect(find.byKey(Key(key)));
  final found = <String>[];
  final texts = find.descendant(
    of: find.byKey(Key(key)),
    matching: find.byType(RichText),
  );
  for (final element in texts.evaluate()) {
    final paragraph = element.renderObject! as RenderParagraph;
    final text = paragraph.text.toPlainText();
    if (_isIcon(text)) {
      continue;
    }
    if (paragraph.didExceedMaxLines) {
      found.add('"$text" is cut');
    }
    if (paragraph.maxLines != 1 || paragraph.softWrap) {
      found.add('"$text" may break into lines');
    }
    final rect = tester.getRect(find.byWidget(element.widget));
    if (rect.left < box.left - 0.5 || rect.right > box.right + 0.5) {
      found.add('"$text" leaves the box: $rect outside $box');
    }
  }
  return found;
}

/// The texts inside the dropdown with `key` that are drawn smaller than
/// their font size (scaled down to fit).
List<String> _shrunkTexts(WidgetTester tester, String key) {
  final found = <String>[];
  final texts = find.descendant(
    of: find.byKey(Key(key)),
    matching: find.byType(RichText),
  );
  for (final element in texts.evaluate()) {
    final paragraph = element.renderObject! as RenderParagraph;
    final own = paragraph.size.height;
    final drawn = tester.getRect(find.byWidget(element.widget)).height;
    // The floating label is drawn at 75 % by the decoration itself; a
    // value is drawn at its own size unless it was scaled down to fit.
    final text = paragraph.text.toPlainText();
    if (_isIcon(text)) {
      continue;
    }
    final isLabel = const {
      'Vehicle',
      'Direction',
      'Singapore side',
      'Malaysian side',
    }.contains(text);
    if (!isLabel && drawn < own - 0.5) {
      found.add('"$text" drawn at ${(100 * drawn / own).round()} %');
    }
  }
  return found;
}

void main() {
  setUpAll(_loadInter);

  group('FA-10 JourneySelectionPanel with the real font', () {
    testWidgets('the real font is in use (its letters are not one em wide)', (
      tester,
    ) async {
      await _show(
        tester,
        const Text('Singapore to Malaysia', style: TextStyle(fontSize: 16)),
        width: 360,
      );
      // With the test font 21 letters of 16 dp are 336 dp wide.
      expect(
        tester.getSize(find.text('Singapore to Malaysia')).width,
        lessThan(250),
      );
    });

    for (final width in const [360.0, 320.0]) {
      testWidgets('at ${width.toInt()} dp no dropdown value is ellipsised, '
          'for every journey', (tester) async {
        for (final mode in kJourneyTravelModes) {
          for (final direction in Directions.all) {
            for (final crossing in Crossings.all) {
              final selection = JourneySelection(
                travelMode: mode,
                direction: direction,
                crossing: crossing,
              );
              await _show(
                tester,
                JourneySelectionPanel(
                  value: selection,
                  onChanged: (_) {},
                  folded: false,
                  actionLabel: 'Check Waiting Time',
                  onAction: () {},
                ),
                width: width,
              );

              expect(tester.takeException(), isNull);
              for (final key in _dropdownKeys) {
                expect(
                  _cutTexts(tester, key),
                  isEmpty,
                  reason: '$key of $selection at $width dp',
                );
                // At the normal font size a value is also not drawn
                // smaller to make it fit: it has the room it needs.
                expect(
                  _shrunkTexts(tester, key),
                  isEmpty,
                  reason: '$key of $selection at $width dp',
                );
                expect(
                  _brokenTexts(tester, key),
                  isEmpty,
                  reason: '$key of $selection at $width dp',
                );
              }
            }
          }
        }
      });
    }

    // A large system font (Android: 1.15 "large", 1.3 "largest", up to 2.0
    // with the accessibility setting). Before, the values "Singapore to
    // Malaysia" and "Woodlands" and the labels "Singapore side" and
    // "Malaysian side" were cut with dots.
    for (final width in const [320.0, 360.0, 411.0]) {
      for (final scale in const [1.15, 1.3, 1.5, 2.0]) {
        testWidgets('at ${width.toInt()} dp with text scale $scale no '
            'dropdown value and no label is cut, for every journey', (
          tester,
        ) async {
          for (final mode in kJourneyTravelModes) {
            for (final direction in Directions.all) {
              for (final crossing in Crossings.all) {
                final selection = JourneySelection(
                  travelMode: mode,
                  direction: direction,
                  crossing: crossing,
                );
                await _show(
                  tester,
                  JourneySelectionPanel(
                    value: selection,
                    onChanged: (_) {},
                    folded: false,
                    actionLabel: 'Check Waiting Time',
                    onAction: () {},
                  ),
                  width: width,
                  textScale: scale,
                );

                expect(tester.takeException(), isNull);
                for (final key in _dropdownKeys) {
                  final reason = '$key of $selection at $width dp x $scale';
                  expect(_cutTexts(tester, key), isEmpty, reason: reason);
                  expect(_brokenTexts(tester, key), isEmpty, reason: reason);
                  // The box grows with the font and stays a touch target.
                  expect(
                    tester.getSize(find.byKey(Key(key))).height,
                    greaterThanOrEqualTo(44),
                    reason: reason,
                  );
                }
              }
            }
          }
        });
      }
    }

    testWidgets('with text scale 2.0 at 320 dp the opened menu shows every '
        'item whole', (tester) async {
      await _show(
        tester,
        JourneySelectionPanel(
          value: kDefaultJourneySelection,
          onChanged: (_) {},
          folded: false,
          actionLabel: 'Check Waiting Time',
          onAction: () {},
        ),
        width: 320,
        textScale: 2.0,
      );
      await tester.tap(find.byKey(const Key('journey.direction')));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);

      for (final item in const [
        'Singapore to Malaysia',
        'Malaysia to Singapore',
      ]) {
        // The last one found is the item of the opened menu.
        final paragraph = tester.renderObject<RenderParagraph>(
          find.descendant(
            of: find.text(item).last,
            matching: find.byType(RichText),
          ),
        );
        expect(paragraph.didExceedMaxLines, isFalse, reason: item);
        final rect = tester.getRect(find.text(item).last);
        expect(rect.left, greaterThanOrEqualTo(0), reason: item);
        expect(rect.right, lessThanOrEqualTo(320), reason: item);
      }
    });

    testWidgets('the expanded panel with its button is 250 to 290 dp high '
        'at 360 dp', (tester) async {
      await _show(
        tester,
        JourneySelectionPanel(
          value: kDefaultJourneySelection,
          onChanged: (_) {},
          folded: false,
          actionLabel: 'Check Waiting Time',
          onAction: () {},
        ),
        width: 360,
      );

      // Rule (contract 2.1): about 250 to 290 dp with the button, here
      // measured with the card around it.
      final card = tester.getSize(find.byType(GlassCard));
      expect(card.width, 328);
      expect(card.height, inInclusiveRange(250, 290));
    });

    testWidgets('the folded line is one line of 44 dp at 360 dp', (
      tester,
    ) async {
      await _show(
        tester,
        JourneySelectionPanel(
          value: kDefaultJourneySelection,
          onChanged: (_) {},
          folded: true,
          onChange: () {},
        ),
        width: 360,
      );

      final line = tester.renderObject<RenderParagraph>(
        find.descendant(
          of: find.byKey(const Key('journey.summary')),
          matching: find.byType(RichText),
        ),
      );
      expect(
        line.text.toPlainText(),
        'Car, Singapore to Malaysia, Woodlands and BSI',
      );
      expect(tester.getSize(find.byType(JourneySelectionPanel)).height, 44);
    });
  });
}
