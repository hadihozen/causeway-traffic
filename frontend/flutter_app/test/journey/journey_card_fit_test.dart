// The checkpoint waiting card and the total card with the app's real font
// (docs/ui_simplify_proposal.md, sections 2.2.1 and 2.2.2), as a phone of
// 360 dp and of 320 dp draws them: two cards side by side.
//
// A widget test normally measures text with the test font, whose letters are
// all one em wide. With it nobody can tell whether a line is cut on a phone.
// So this file loads the bundled Inter font from assets/fonts/inter (as
// journey_panel_fit_test.dart does) and checks what the user can read:
//   - no text of a card is cut short (no "14:..." in place of the time of a
//     measurement, no "Unavail..." in place of "Unavailable", no checkpoint
//     name without its "(KSAB)");
//   - a level word in the large pill stands on one line: "Moderate" is never
//     broken into "Moderat" and "e".
//
// Inputs: MADEUP_SHAPE = hand-written journey answers in the shape of the
// contract (every value in them is MADE-UP); an edit of one is MADE-UP too.
// None of them is a project result.

import 'dart:convert';
import 'dart:io';

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/widgets/journey/checkpoint_waiting_card.dart';
import 'package:causeway_traffic/widgets/journey/total_waiting_time_card.dart';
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

const List<String> _levels = ['LOW', 'MODERATE', 'HIGH', 'SEVERE'];
const Map<String, String> _levelWords = {
  'LOW': 'Low',
  'MODERATE': 'Moderate',
  'HIGH': 'Heavy',
  'SEVERE': 'Severe',
};

Map<String, dynamic> _copy(Map<String, dynamic> body) =>
    jsonDecode(jsonEncode(body)) as Map<String, dynamic>;

/// Two cards side by side with the page padding of the screens (16 dp on
/// each side, 12 dp between the cards), and [below] under them.
Future<void> _show(
  WidgetTester tester, {
  required double width,
  required List<Widget> cards,
  Widget? below,
}) async {
  tester.view.physicalSize = Size(width, 740);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildAppTheme(),
      debugShowCheckedModeBanner: false,
      home: Scaffold(
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: [
              IntrinsicHeight(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (var i = 0; i < cards.length; i++) ...[
                      if (i > 0) const SizedBox(width: 12),
                      Expanded(child: cards[i]),
                    ],
                  ],
                ),
              ),
              if (below != null) ...[const SizedBox(height: 12), below],
            ],
          ),
        ),
      ),
    ),
  );
  await tester.pump();
}

/// Every text on the screen that was cut short (an ellipsis or a line
/// limit).
List<String> _cutTexts(WidgetTester tester) => [
  for (final paragraph in tester.renderObjectList<RenderParagraph>(
    find.byType(RichText),
  ))
    if (paragraph.didExceedMaxLines) paragraph.text.toPlainText(),
];

/// The level word inside the large pill with the key `<prefix>.figure`
/// stands on one line and inside its pill.
void _expectLevelWordOnOneLine(
  WidgetTester tester,
  String prefix,
  String word,
) {
  final figure = find.byKey(Key('$prefix.figure'));
  expect(figure, findsOneWidget, reason: prefix);
  final text = find.descendant(of: figure, matching: find.text(word));
  expect(text, findsOneWidget, reason: '$prefix shows "$word"');
  final paragraph = tester.renderObject<RenderParagraph>(
    find.descendant(of: text, matching: find.byType(RichText)),
  );
  expect(paragraph.didExceedMaxLines, isFalse, reason: '$prefix "$word"');
  // One line of the 18 dp figure is about 22 dp high; two would be 44.
  expect(paragraph.size.height, lessThan(30), reason: '$prefix "$word"');
  // Drawn inside the pill (a word that is too wide is drawn smaller).
  final pill = tester.getRect(figure);
  final drawn = tester.getRect(text);
  expect(drawn.left, greaterThanOrEqualTo(pill.left), reason: prefix);
  expect(drawn.right, lessThanOrEqualTo(pill.right + 0.01), reason: prefix);
}

void main() {
  setUpAll(_loadInter);

  /// The two Home cards of [body] (a GET /journey/estimate body).
  List<Widget> homeCards(Map<String, dynamic> body, {String mode = 'car'}) => [
    for (final leg in JourneyEstimate.fromJson(body).legs)
      CheckpointWaitingCard(
        keyPrefix: 'home.leg.${leg.checkpointCode}',
        data: WaitingCardData.fromLeg(leg, travelMode: mode),
      ),
  ];

  /// The two Planner cards of the requested time of [body] (a POST
  /// /journey/plan body).
  List<Widget> planCards(Map<String, dynamic> body) {
    final plan = JourneyPlan.fromJson(body);
    final requested = plan.departures.first;
    return [
      for (final leg in requested.legs)
        CheckpointWaitingCard(
          keyPrefix: 'trip.leg.${leg.checkpointCode}',
          data: WaitingCardData.fromPlanLeg(
            leg,
            travelMode: plan.travelMode,
            estimateBasis: requested.estimateBasis,
            synthetic: plan.dataSource == 'synthetic',
          ),
        ),
    ];
  }

  group('checkpoint cards with the real font', () {
    testWidgets('the real font is in use (its letters are not one em wide)', (
      tester,
    ) async {
      await _show(
        tester,
        width: 360,
        cards: const [],
        below: const Align(
          alignment: Alignment.centerLeft,
          child: Text('Level measured 14:02', style: TextStyle(fontSize: 14)),
        ),
      );
      // With the test font 20 letters of 14 dp are 280 dp wide.
      expect(
        tester.getSize(find.text('Level measured 14:02')).width,
        lessThan(200),
      );
    });

    for (final width in const [360.0, 320.0]) {
      final name = '${width.toInt()} dp';

      testWidgets('small screen $name, Home cards (O1 to O4, demonstration '
          'and real data, MADE-UP): no text is cut: the time of the '
          'measurement, "Unavailable" and the whole checkpoint name are '
          'readable', (tester) async {
        for (final sample in [kJourneyEstimateDemo, kJourneyEstimateReal]) {
          for (final crossing in const ['CAUSEWAY', 'SECOND_LINK']) {
            for (final direction in const ['SG_TO_MY', 'MY_TO_SG']) {
              for (final mode in const ['car', 'motorcycle', 'bus']) {
                final body = journeyVariant(
                  sample,
                  crossing: crossing,
                  direction: direction,
                  travelMode: mode,
                );
                final what = '$sample $mode $direction $crossing at $name';
                await _show(
                  tester,
                  width: width,
                  cards: homeCards(body, mode: mode),
                  below: const TotalWaitingTimeCard(
                    keyPrefix: 'home.total',
                    minutes: null,
                    reason: 'malaysian_side_no_estimate',
                  ),
                );
                expect(tester.takeException(), isNull, reason: what);
                expect(_cutTexts(tester), isEmpty, reason: what);

                final sg = crossing == 'CAUSEWAY' ? 'WOODLANDS' : 'TUAS';
                final my = crossing == 'CAUSEWAY' ? 'JB_CIQ' : 'SECOND_LINK';
                // The whole name of each checkpoint.
                expect(
                  find.text(
                    crossing == 'CAUSEWAY'
                        ? 'Johor Bahru CIQ (BSI)'
                        : 'Sultan Abu Bakar Complex (KSAB)',
                  ),
                  findsOneWidget,
                  reason: what,
                );
                // MADE-UP times of the samples: measured at 14:02.
                expect(
                  tester
                      .widget<Text>(find.byKey(Key('home.leg.$sg.time')))
                      .data,
                  'Level measured 14:02',
                  reason: what,
                );
                expect(
                  tester
                      .widget<Text>(find.byKey(Key('home.leg.$my.time')))
                      .data,
                  crossing == 'CAUSEWAY'
                      ? 'From Woodlands 14:02'
                      : 'From Tuas 14:02',
                  reason: what,
                );
                if (sample == kJourneyEstimateDemo && mode == 'car') {
                  expect(
                    tester
                        .widget<Text>(find.byKey(Key('home.leg.$sg.sub')))
                        .data,
                    'Model estimate, confidence: Unavailable',
                    reason: what,
                  );
                }
              }
            }
          }
        }
      });

      testWidgets('small screen $name, Home cards in level fallback (O5, '
          'MADE-UP levels): each of the four level words stands on one '
          'line inside its pill, also with the provisional label', (
        tester,
      ) async {
        for (final level in _levels) {
          for (final provisional in const [false, true]) {
            final body = _copy(sampleBody(kJourneyEstimateReal));
            for (final leg in body['legs'] as List) {
              final measured =
                  (leg as Map<String, dynamic>)['measured']
                      as Map<String, dynamic>;
              // MADE-UP: the level of this case on both legs.
              measured['congestion_level'] = level;
              measured['level_is_provisional'] = provisional;
            }
            final what = '$level provisional=$provisional at $name';
            await _show(tester, width: width, cards: homeCards(body));
            expect(tester.takeException(), isNull, reason: what);
            expect(_cutTexts(tester), isEmpty, reason: what);
            final word = _levelWords[level]!;
            _expectLevelWordOnOneLine(tester, 'home.leg.WOODLANDS', word);
            _expectLevelWordOnOneLine(tester, 'home.leg.JB_CIQ', word);
            expect(
              find.byKey(const Key('home.leg.WOODLANDS.provisional')),
              provisional ? findsOneWidget : findsNothing,
              reason: what,
            );
            // A level is never turned into minutes.
            expect(find.textContaining(' min'), findsNothing, reason: what);
          }
        }
      });

      testWidgets('small screen $name, Planner cards (forecast, usual '
          'pattern, motorcycle, an option that cannot be used; MADE-UP): no '
          'text is cut and no level word is broken', (tester) async {
        final bodies = <String, Map<String, dynamic>>{
          'real': sampleBody(kJourneyPlanReal),
          'demo': sampleBody(kJourneyPlanDemo),
          'pattern': sampleBody(kJourneyPlanPattern),
          'motorcycle': sampleBody(kJourneyPlanMotorcycleDemo),
          'demo, Tuas and KSAB': journeyVariant(
            kJourneyPlanDemo,
            crossing: 'SECOND_LINK',
          ),
        };
        // MADE-UP: the pattern answer with the fallback cell of "all days
        // at this hour" (the longest sub line of a card).
        final fallbackCell = _copy(sampleBody(kJourneyPlanPattern));
        for (final departure in fallbackCell['departures'] as List) {
          for (final leg
              in (departure as Map<String, dynamic>)['legs'] as List) {
            if ((leg as Map<String, dynamic>)['wait_sample_count'] != null) {
              leg['wait_is_fallback'] = true;
            }
          }
        }
        bodies['pattern, fallback cell'] = fallbackCell;
        // MADE-UP: no option can be used (the longest reason text), with
        // each level word in turn on the cards.
        for (final level in _levels) {
          final unusable = _copy(sampleBody(kJourneyPlanReal));
          for (final departure in unusable['departures'] as List) {
            for (final leg
                in (departure as Map<String, dynamic>)['legs'] as List) {
              (leg as Map<String, dynamic>)['congestion_level'] = level;
              leg['unavailable_reason'] = 'synthetic_version_outside_demo';
            }
          }
          bodies['unusable, $level'] = unusable;
        }

        for (final entry in bodies.entries) {
          final what = '${entry.key} at $name';
          await _show(
            tester,
            width: width,
            cards: planCards(entry.value),
            below: const TotalWaitingTimeCard(
              keyPrefix: 'trip.total',
              minutes: null,
              reason: 'travel_mode_not_modelled',
            ),
          );
          expect(tester.takeException(), isNull, reason: what);
          expect(_cutTexts(tester), isEmpty, reason: what);
          // A planner leg is never a measurement.
          expect(find.textContaining('easured'), findsNothing, reason: what);
          if (entry.key.startsWith('unusable, ')) {
            final word = _levelWords[entry.key.substring(10)]!;
            _expectLevelWordOnOneLine(tester, 'trip.leg.WOODLANDS', word);
            _expectLevelWordOnOneLine(tester, 'trip.leg.JB_CIQ', word);
          }
        }

        // The longest sub line is whole: MADE-UP counts of the sample.
        await _show(tester, width: width, cards: planCards(fallbackCell));
        expect(
          tester
              .widget<Text>(find.byKey(const Key('trip.leg.WOODLANDS.sub')))
              .data,
          'Typical past wait, 12 generated values (all days at this hour)',
        );
        expect(_cutTexts(tester), isEmpty);
      });

      testWidgets('small screen $name, the total card: the reason of a total '
          'that is not available is never cut', (tester) async {
        for (final reason in const [
          'leg_unavailable',
          'travel_mode_not_modelled',
          'malaysian_side_no_estimate',
          'not_enough_measured_data',
          'MADEUP_SHAPE_a_reason_this_app_does_not_know',
        ]) {
          await _show(
            tester,
            width: width,
            cards: const [],
            below: TotalWaitingTimeCard(
              keyPrefix: 'home.total',
              minutes: null,
              reason: reason,
            ),
          );
          expect(tester.takeException(), isNull, reason: reason);
          expect(_cutTexts(tester), isEmpty, reason: reason);
          expect(
            tester.widget<Text>(find.byKey(const Key('home.total.value'))).data,
            'Not available',
          );
        }
      });
    }
  });
}
