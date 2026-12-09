// Planning tests: one planner answer as PlanAnswerView shows it (contract
// 6.12, PL9-5 to PL9-7, WT9-1, WT9-2, UI9-6, UI9-8; T9P-04 to T9P-07).
//
// EMPTY_TEST_DB__* answers come from the test-mode API on an empty test
// database and SYNTHETIC_DEMO__* answers from the demonstration API. Every
// answer changed with editedSample is MADE-UP. None of them is a result.

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/features/planner/plan_answer_view.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _noEstimateSample =
    'EMPTY_TEST_DB__planner_recommend_SG_TO_MY_plus60_no_estimate';
const String _forecastSample =
    'SYNTHETIC_DEMO__planner_recommend_SG_TO_MY_plus60_forecast';
const String _patternSample =
    'SYNTHETIC_DEMO__planner_recommend_SG_TO_MY_plus5h_pattern';
const String _pairedSample =
    'SYNTHETIC_DEMO__planner_recommend_MY_TO_SG_plus30';

const String _journeyNote =
    'Any waiting time here is the car waiting time at the named checkpoint '
    'only; the other end of the crossing, the travel time to the checkpoint '
    'and the total journey time are not estimated.';
const String _timesNote = 'Times in this explanation are Singapore time (SGT).';
const String _demoNotice = 'Demonstration data - not real traffic';
const String _waitScope =
    'Car waiting time at this checkpoint only; total journey time is not '
    'estimated.';
const String _patternNote =
    'A pattern-based estimate from past traffic at this hour and day type: it '
    "does not react to today's traffic, weather or school holidays. It uses "
    'one-hour slots and four day types, and a public-holiday estimate often '
    'rests on few past dates.';

/// A figure written in minutes ('4.4 min', '10 min'): never allowed where
/// the API gave no waiting time (UI9-8).
final RegExp _minutesFigure = RegExp(r'\d(\.\d)? min\b');

PlanAnswer _answer(String name) => PlanAnswer.fromJson(sampleBody(name));

PlanAnswer _edited(String name, void Function(Map<String, dynamic>) edit) =>
    PlanAnswer.fromJson(editedSample(name, edit));

/// PlanAnswerView has no scrolling of its own, so it is put in a scroll
/// view; every part of it is built at once.
Future<void> _pumpAnswer(
  WidgetTester tester,
  PlanAnswer answer, {
  DateTime? receivedAt,
}) async {
  setPhoneSize(tester);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildAppTheme(),
      home: Scaffold(
        body: SingleChildScrollView(
          child: PlanAnswerView(answer: answer, receivedAt: receivedAt),
        ),
      ),
    ),
  );
  await tester.pump();
}

/// The data of every Text under `within` (or on the whole screen), in
/// build order.
List<String> _texts(WidgetTester tester, [Finder? within]) => tester
    .widgetList<Text>(
      within == null
          ? find.byType(Text)
          : find.descendant(of: within, matching: find.byType(Text)),
    )
    .map((text) => text.data ?? '')
    .toList();

Finder _inside(String key, String text) =>
    find.descendant(of: find.byKey(Key(key)), matching: find.text(text));

void main() {
  group('no estimate answer', () {
    testWidgets('T9P-04 EMPTY no_estimate: normal answer with its reasons, '
        'no level, wait or saving', (tester) async {
      final answer = _answer(_noEstimateSample);
      // Rule (contract PL9-5, SC9-5): a no_estimate answer is shown as a
      // normal answer, with the reason of each compared option.
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      expect(
        find.descendant(
          of: find.byKey(const Key('plan.noEstimate')),
          matching: find.text('No estimate available'),
          matchRoot: true,
        ),
        findsOneWidget,
      );
      expect(
        find.text(
          'This is a normal answer: there is no usable forecast or pattern '
          'for this request yet, so nothing was stored.',
        ),
        findsOneWidget,
      );
      expect(find.text('Answer received: 22 Nov 2026, 00:30 SGT'), findsOne);
      expect(
        find.text('Arriving at the checkpoint: 22 Nov 2026, 01:25 SGT'),
        findsOneWidget,
      );
      const explanation =
          'No estimate is available for this request, so nothing was stored. '
          'WOODLANDS at 01:25: no forecast has been stored yet; TUAS at '
          '01:25: no forecast has been stored yet.';
      expect(
        tester.widget<Text>(find.byKey(const Key('plan.explanation'))).data,
        explanation,
      );
      // The zone note comes directly under the API's explanation (trap T2).
      final texts = _texts(tester);
      expect(texts[texts.indexOf(explanation) + 1], _timesNote);
      expect(find.text('Compared options'), findsOneWidget);
      expect(
        find.text('Not usable: no forecast has been stored yet'),
        findsNWidgets(2),
      );
      // The option rows in the API's order, without a rank (rank is null).
      expect(_inside('plan.option.0', 'WOODLANDS'), findsOneWidget);
      expect(_inside('plan.option.1', 'TUAS'), findsOneWidget);
      expect(find.text('Arriving: 22 Nov 2026, 01:25 SGT'), findsNWidgets(2));
      expect(
        tester.widget<Text>(find.byKey(const Key('plan.journeyNote'))).data,
        _journeyNote,
      );
      // Nothing of an estimate is shown.
      expect(find.byKey(const Key('plan.recommendation')), findsNothing);
      expect(find.byKey(const Key('plan.number')), findsNothing);
      expect(find.byKey(const Key('banner.demo')), findsNothing);
      expect(texts.where((t) => t.startsWith('Congestion:')), isEmpty);
      expect(texts.where((t) => t.startsWith('Waiting time')), isEmpty);
      expect(texts.where((t) => t.startsWith('Saves about')), isEmpty);
      expect(texts.where((t) => t.startsWith('Time saving')), isEmpty);
      expect(texts.where(_minutesFigure.hasMatch), isEmpty);
    });

    testWidgets('PL9-5: without a receive time no "Answer received" line is '
        'shown', (tester) async {
      // Rule (contract PL9-5): the receive time is shown only when given.
      await _pumpAnswer(tester, _answer(_noEstimateSample));

      expect(
        _texts(tester).where((t) => t.startsWith('Answer received')),
        isEmpty,
      );
      expect(
        find.text('Arriving at the checkpoint: 22 Nov 2026, 01:25 SGT'),
        findsOneWidget,
      );
    });

    testWidgets('PL9-7, TF9-6: MADE-UP reasons are shown with the backend '
        'texts, an unknown reason as it is', (tester) async {
      final answer = _edited(_noEstimateSample, (body) {
        final options = body['alternatives'] as List<dynamic>;
        (options[0] as Map<String, dynamic>)['reason'] = 'forecast_stale';
        (options[1] as Map<String, dynamic>)['reason'] = 'no_pattern_cell';
        options.add(
          Map<String, dynamic>.of(options[1] as Map<String, dynamic>)
            ..['location_code'] = 'MADEUP_CODE'
            ..['reason'] = 'madeup_reason',
        );
      });
      // Rule (contract PL9-7): an unusable option shows only its reason.
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      expect(
        _inside('plan.option.0', 'Not usable: the newest forecast is too old'),
        findsOneWidget,
      );
      expect(
        _inside(
          'plan.option.1',
          'Not usable: the pattern has no row for that day type and hour',
        ),
        findsOneWidget,
      );
      expect(
        _inside('plan.option.2', 'Not usable: madeup_reason'),
        findsOneWidget,
      );
      expect(_inside('plan.option.2', 'MADEUP_CODE'), findsOneWidget);
      expect(_texts(tester).where((t) => t.startsWith('Congestion:')), isEmpty);
    });
  });

  group('ok answers', () {
    testWidgets('T9P-05 SYNTHETIC forecast answer: recommendation, wait, '
        'saving, basis, journey note, plan number', (tester) async {
      final answer = _answer(_forecastSample);
      // Rule (contract PL9-5, PL9-6, UI9-6): a stored forecast answer.
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      expect(find.text(_demoNotice), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('plan.number')),
          matching: find.text('Plan number 10'),
          matchRoot: true,
        ),
        findsOneWidget,
      );
      expect(find.text('Plan stored: 22 Nov 2026, 00:29 SGT'), findsOne);
      const card = 'plan.recommendation';
      expect(_inside(card, 'Recommended: Tuas Checkpoint (TUAS)'), findsOne);
      expect(
        _inside(card, 'Arriving at the checkpoint: 22 Nov 2026, 01:29 SGT'),
        findsOneWidget,
      );
      expect(_inside(card, 'Congestion: Low'), findsOneWidget);
      expect(_inside(card, 'Confidence: Unavailable'), findsOneWidget);
      expect(_inside(card, 'Waiting time: 10.8 min'), findsOneWidget);
      expect(_inside(card, _waitScope), findsOneWidget);
      expect(_inside(card, 'Based on a stored forecast'), findsOneWidget);
      expect(
        _inside(card, 'Forecast made: 22 Nov 2026, 00:28 SGT'),
        findsOneWidget,
      );
      expect(
        _inside(card, 'Forecast for: 22 Nov 2026, 01:20 SGT'),
        findsOneWidget,
      );
      expect(
        _inside(card, 'Model: random_forest/demo-p7-probe-r20261120t111512'),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('plan.saving')),
          matching: find.text('Saves about 4.4 min of checkpoint waiting time'),
        ),
        findsOneWidget,
      );
      expect(find.text('Options compared by: waiting time'), findsOneWidget);
      expect(
        tester.widget<Text>(find.byKey(const Key('plan.journeyNote'))).data,
        _journeyNote,
      );
      expect(find.text('Why'), findsOneWidget);
      final explanation = sampleBody(_forecastSample)['explanation'] as String;
      expect(
        tester.widget<Text>(find.byKey(const Key('plan.explanation'))).data,
        explanation,
      );
      final texts = _texts(tester);
      expect(texts[texts.indexOf(explanation) + 1], _timesNote);
      // The options in the API's order, with the API's rank.
      expect(_inside('plan.option.0', '#1 TUAS'), findsOneWidget);
      expect(_inside('plan.option.0', 'Waiting time: 10.8 min'), findsOne);
      expect(_inside('plan.option.0', 'Recommended'), findsOneWidget);
      expect(_inside('plan.option.1', '#2 WOODLANDS'), findsOneWidget);
      expect(_inside('plan.option.1', 'Waiting time: 15.2 min'), findsOne);
      expect(_inside('plan.option.1', 'Recommended'), findsNothing);
      expect(
        _inside('plan.option.1', 'Forecast made: 22 Nov 2026, 00:28 SGT'),
        findsOneWidget,
      );
      // A forecast answer is not labelled as a pattern or a paired estimate.
      expect(texts.where((t) => t.startsWith('Pattern')), isEmpty);
      expect(texts.where((t) => t.startsWith('Paired estimate')), isEmpty);
      expect(find.byKey(const Key('plan.noEstimate')), findsNothing);
    });

    testWidgets('UI9-1: every usable option shows its own confidence level '
        '(MADE-UP levels)', (tester) async {
      final answer = _edited(_forecastSample, (b) {
        final options = b['alternatives'] as List<dynamic>;
        (options[0] as Map<String, dynamic>)['confidence_level'] = 'HIGH';
        (options[1] as Map<String, dynamic>)['confidence_level'] = 'MEDIUM';
      });
      // Rule (contract UI9-1, PL9-7): each option row carries the API's
      // confidence level of that option.
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      expect(_inside('plan.option.0', 'Confidence: High'), findsOneWidget);
      expect(_inside('plan.option.0', 'Confidence: Medium'), findsNothing);
      expect(_inside('plan.option.1', 'Confidence: Medium'), findsOneWidget);
      expect(_inside('plan.option.1', 'Confidence: High'), findsNothing);
    });

    testWidgets('T9P-06 SYNTHETIC pattern answer: pattern label, note and '
        'pattern lines', (tester) async {
      // Rule (contract PL9-6, PL9-7, hard rule 6): a pattern-based plan is
      // labelled as one.
      await _pumpAnswer(tester, _answer(_patternSample), receivedAt: kTestNow);

      const card = 'plan.recommendation';
      expect(
        _inside(
          card,
          "Pattern-based estimate: it does not react to today's traffic",
        ),
        findsOneWidget,
      );
      expect(_inside(card, _patternNote), findsOneWidget);
      const line =
          'Pattern: past Sundays, 05:00 to 06:00 SGT, 60 five-minute periods '
          'on 5 days';
      expect(_inside(card, line), findsOneWidget);
      expect(_inside('plan.option.0', line), findsOneWidget);
      expect(_inside('plan.option.1', line), findsOneWidget);
      expect(_inside(card, 'Waiting time: 7.2 min'), findsOneWidget);
      expect(
        find.text('Saves about 7.2 min of checkpoint waiting time'),
        findsOneWidget,
      );
      expect(
        _inside(card, 'Arriving at the checkpoint: 22 Nov 2026, 05:29 SGT'),
        findsOneWidget,
      );
      expect(
        _inside(
          card,
          'Model: historical_average/demo-p7-probe-r20261120t111512',
        ),
        findsOneWidget,
      );
      // A pattern answer has no stored forecast.
      final texts = _texts(tester);
      expect(texts.contains('Based on a stored forecast'), isFalse);
      expect(texts.where((t) => t.startsWith('Forecast made')), isEmpty);
    });

    testWidgets('T9P-07 SYNTHETIC paired answer (a tie): paired labels, no '
        'wait, no saving with its reason', (tester) async {
      final answer = _answer(_pairedSample);
      // Rule (contract PL9-6, WT9-2, hard rule 6): a paired answer has no
      // waiting time and no saving, and says why.
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      const card = 'plan.recommendation';
      const fromWoodlands =
          'Paired estimate copied from WOODLANDS (Singapore side); no camera '
          'at this checkpoint';
      expect(
        _inside(
          card,
          'Recommended: Bangunan Sultan Iskandar (Johor Bahru CIQ) (JB_CIQ)',
        ),
        findsOneWidget,
      );
      expect(_inside(card, fromWoodlands), findsOneWidget);
      expect(_inside('plan.option.0', fromWoodlands), findsOneWidget);
      expect(
        _inside(
          'plan.option.1',
          'Paired estimate copied from TUAS (Singapore side); no camera at '
              'this checkpoint',
        ),
        findsOneWidget,
      );
      expect(
        find.text(
          'Waiting time: not enough measured data yet (none is given for a '
          'paired estimate)',
        ),
        findsNWidgets(3),
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('plan.saving')),
          matching: find.text(
            'Time saving: not given, because a paired estimate has no '
            'waiting time.',
          ),
        ),
        findsOneWidget,
      );
      expect(find.text('Options compared by: congestion level'), findsOne);
      // A tie: the API's order and rank are shown as they are, both options
      // with the same level; the API's tie sentence stays in the explanation.
      expect(_inside('plan.option.0', '#1 JB_CIQ'), findsOneWidget);
      expect(_inside('plan.option.1', '#2 SECOND_LINK'), findsOneWidget);
      expect(_inside('plan.option.0', 'Congestion: Low'), findsOneWidget);
      expect(_inside('plan.option.1', 'Congestion: Low'), findsOneWidget);
      expect(_inside('plan.option.0', 'Recommended'), findsOneWidget);
      expect(_inside('plan.option.1', 'Recommended'), findsNothing);
      final explanation = sampleBody(_pairedSample)['explanation'] as String;
      expect(explanation, contains('Another option was equally good'));
      expect(find.text(explanation), findsOneWidget);
      // No figure in minutes anywhere, and no waiting-time scope line (it
      // belongs to a shown wait only).
      final texts = _texts(tester);
      expect(texts.where(_minutesFigure.hasMatch), isEmpty);
      expect(texts.contains(_waitScope), isFalse);
      expect(texts.where((t) => t.startsWith('Saves about')), isEmpty);
    });

    testWidgets('PL9-7, R66: the options are shown in the API order, never '
        're-ranked (MADE-UP order)', (tester) async {
      final answer = _edited(_forecastSample, (body) {
        final options = body['alternatives'] as List<dynamic>;
        body['alternatives'] = [options[1], options[0]];
      });
      // Rule (contract PL9-7): the app shows the API's order and rank.
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      expect(_inside('plan.option.0', '#2 WOODLANDS'), findsOneWidget);
      expect(_inside('plan.option.1', '#1 TUAS'), findsOneWidget);
      expect(
        tester.getTopLeft(find.byKey(const Key('plan.option.0'))).dy,
        lessThan(tester.getTopLeft(find.byKey(const Key('plan.option.1'))).dy),
      );
    });
  });

  group('saving and journey time', () {
    const savingCases = <String, String>{
      'no_other_option':
          'Time saving: not given, because there was no other option to '
          'compare.',
      'not_enough_measured_data':
          'Time saving: not given, because there is not enough measured data '
          'yet.',
      'madeup_reason': 'Time saving: not given (madeup_reason).',
    };
    for (final entry in savingCases.entries) {
      testWidgets('WT9-2: a null saving with the MADE-UP reason '
          '${entry.key} says why', (tester) async {
        final answer = _edited(_forecastSample, (body) {
          body['checkpoint_wait_saving_minutes'] = null;
          body['wait_saving_unavailable_reason'] = entry.key;
        });
        // Rule (contract WT9-2, hard rule 6): a null saving gives the reason.
        await _pumpAnswer(tester, answer, receivedAt: kTestNow);

        expect(_texts(tester, find.byKey(const Key('plan.saving'))), [
          entry.value,
        ]);
        expect(
          _texts(tester).where((t) => t.startsWith('Saves about')),
          isEmpty,
        );
      });
    }

    testWidgets('WT9-2: a MADE-UP ok answer with neither saving nor reason '
        'shows no saving text', (tester) async {
      final answer = _edited(_forecastSample, (body) {
        body['checkpoint_wait_saving_minutes'] = null;
        body['wait_saving_unavailable_reason'] = null;
      });
      // Rule (contract WT9-2): both null shows nothing (never a zero).
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      expect(find.byKey(const Key('plan.saving')), findsOneWidget);
      expect(_texts(tester, find.byKey(const Key('plan.saving'))), isEmpty);
      final texts = _texts(tester);
      expect(texts.where((t) => t.startsWith('Time saving')), isEmpty);
      expect(texts.where((t) => t.startsWith('Saves about')), isEmpty);
    });

    testWidgets('PL9-5: the journey note is the API text, shown as it is '
        '(MADE-UP note)', (tester) async {
      final answer = _edited(_forecastSample, (body) {
        body['journey_time_note'] = 'madeup_journey_note';
      });
      // Rule (contract PL9-5): Text(journeyTimeNote) with key plan.journeyNote.
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      expect(
        tester.widget<Text>(find.byKey(const Key('plan.journeyNote'))).data,
        'madeup_journey_note',
      );
      expect(find.text(_journeyNote), findsNothing);
    });

    testWidgets('PL9-5, R65: total_journey_time_estimated is never turned '
        'into a figure (MADE-UP true)', (tester) async {
      await _pumpAnswer(tester, _answer(_forecastSample), receivedAt: kTestNow);
      final before = _texts(tester);
      final flagged = _edited(_forecastSample, (body) {
        body['total_journey_time_estimated'] = true;
      });
      // Rule (contract PL9-5, UI9-8): no journey time is shown anywhere.
      await _pumpAnswer(tester, flagged, receivedAt: kTestNow);

      final after = _texts(tester);
      expect(after, before);
      expect(
        after.where((t) => t.toLowerCase().startsWith('journey')),
        isEmpty,
      );
    });
  });

  group('labels and unknown values', () {
    testWidgets('UI9-6: a MADE-UP synthetic answer without a notice shows '
        'the fixed demonstration text', (tester) async {
      final answer = _edited(_forecastSample, (body) {
        body['notice'] = null;
      });
      // Rule (contract UI9-6): data_source synthetic alone shows the banner.
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      expect(
        find.descendant(
          of: find.byKey(const Key('banner.demo')),
          matching: find.text(_demoNotice),
        ),
        findsOneWidget,
      );
    });

    testWidgets('UI9-6: a MADE-UP real answer without a notice shows no '
        'banner', (tester) async {
      final answer = _edited(_forecastSample, (body) {
        body['notice'] = null;
        body['data_source'] = 'real';
      });
      // Rule (contract UI9-6): never a banner for real data.
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      expect(find.byKey(const Key('banner.demo')), findsNothing);
      expect(find.text(_demoNotice), findsNothing);
    });

    testWidgets('PL9-5: a MADE-UP unknown status without a recommendation is '
        'shown like no_estimate, with one like ok', (tester) async {
      final noRecommendation = _edited(_noEstimateSample, (body) {
        body['status'] = 'madeup_status';
      });
      // Rule (contract PL9-5): an unknown status follows the recommendation.
      await _pumpAnswer(tester, noRecommendation, receivedAt: kTestNow);

      expect(find.byKey(const Key('plan.noEstimate')), findsOneWidget);
      expect(find.byKey(const Key('plan.recommendation')), findsNothing);

      final withRecommendation = _edited(_forecastSample, (body) {
        body['status'] = 'madeup_status';
      });
      await _pumpAnswer(tester, withRecommendation, receivedAt: kTestNow);

      expect(find.byKey(const Key('plan.noEstimate')), findsNothing);
      expect(find.byKey(const Key('plan.recommendation')), findsOneWidget);
      expect(find.text('Recommended: Tuas Checkpoint (TUAS)'), findsOneWidget);
    });
  });
  group('review fixes (fix9)', () {
    const patternLabel =
        "Pattern-based estimate: it does not react to today's traffic";

    /// A MADE-UP mixed answer: the forecast recommendation (TUAS) and one
    /// pattern-based alternative (WOODLANDS at +3 h), as the API sends it
    /// for 'Now' with compare_later_hours 3.
    PlanAnswer mixed() => _edited(_forecastSample, (b) {
      final options = b['alternatives'] as List<dynamic>;
      final second = options[1] as Map<String, dynamic>;
      second
        ..['departure_at'] = '2026-11-21T20:29:23Z'
        ..['estimate_basis'] = 'historical_pattern'
        ..['method'] = 'historical_average'
        ..['congestion_level'] = 'HIGH'
        ..['prediction_result_id'] = null
        ..['generated_at'] = null
        ..['target_time'] = null
        ..['horizon_minutes'] = null
        ..['offset_minutes'] = null
        ..['day_type'] = 'SUNDAY'
        ..['hour_of_day'] = 4
        ..['low_count'] = 10
        ..['moderate_count'] = 20
        ..['high_count'] = 30
        ..['severe_count'] = 0
        ..['sample_count'] = 60
        ..['distinct_dates'] = 5
        ..['is_fallback'] = false
        ..['wait_sample_count'] = 5
        ..['wait_is_fallback'] = false;
      b['pattern_note'] = _patternNote;
    });

    testWidgets('PL9-7a: a pattern-based alternative of a forecast plan '
        'carries the pattern label, and the pattern note is shown once', (
      tester,
    ) async {
      // Rule (hard rule 6, PL9-7a): a pattern-based option is labelled as
      // pattern-based even when the recommendation is forecast-based.
      await _pumpAnswer(tester, mixed(), receivedAt: kTestNow);

      expect(_inside('plan.option.1', patternLabel), findsOneWidget);
      expect(_inside('plan.option.1', 'Congestion: Heavy'), findsOneWidget);
      expect(_inside('plan.option.0', patternLabel), findsNothing);
      expect(_inside('plan.recommendation', patternLabel), findsNothing);
      expect(
        tester.widget<Text>(find.byKey(const Key('plan.patternNote'))).data,
        'Some compared options are pattern-based. $_patternNote',
      );
      expect(find.textContaining(_patternNote), findsOneWidget);
    });

    testWidgets('PL9-7a: an all-forecast plan has no pattern note or label', (
      tester,
    ) async {
      await _pumpAnswer(tester, _answer(_forecastSample), receivedAt: kTestNow);
      expect(find.byKey(const Key('plan.patternNote')), findsNothing);
      expect(find.text(patternLabel), findsNothing);
    });

    testWidgets('PL9-7b: a fallback cell says every day type was used, and a '
        'fallback wait says where it comes from (MADE-UP edit)', (
      tester,
    ) async {
      final answer = _edited(_patternSample, (b) {
        final options = b['alternatives'] as List<dynamic>;
        (options[0] as Map<String, dynamic>)
          ..['is_fallback'] = true
          ..['wait_is_fallback'] = true;
      });
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      const line =
          'Pattern: past days of every type, 05:00 to 06:00 SGT, 60 '
          'five-minute periods on 5 days';
      const why =
          'Too few past Sundays were stored for this hour, so every day '
          'type was used.';
      const waitWhy =
          'The waiting time comes from past reports on all days at this '
          'hour.';
      expect(_inside('plan.recommendation', line), findsOneWidget);
      expect(_inside('plan.recommendation', why), findsOneWidget);
      expect(_inside('plan.recommendation', waitWhy), findsOneWidget);
      expect(_inside('plan.option.0', line), findsOneWidget);
      expect(_inside('plan.option.0', why), findsOneWidget);
      // The second option is not a fallback: its own day type.
      expect(
        _inside(
          'plan.option.1',
          'Pattern: past Sundays, 05:00 to 06:00 SGT, 60 five-minute periods '
              'on 5 days',
        ),
        findsOneWidget,
      );
      expect(_inside('plan.option.1', why), findsNothing);
      expect(find.textContaining('past Sundays, 05:00'), findsOneWidget);
    });

    testWidgets('PL9-7c: a plan on the horizon-0 row is never called a '
        'forecast (MADE-UP edit)', (tester) async {
      final answer = _edited(_forecastSample, (b) {
        for (final option in b['alternatives'] as List<dynamic>) {
          (option as Map<String, dynamic>)['horizon_minutes'] = 0;
        }
      });
      await _pumpAnswer(tester, answer, receivedAt: kTestNow);

      const card = 'plan.recommendation';
      expect(
        _inside(
          card,
          'Based on the latest observed 5-minute period (not a forecast)',
        ),
        findsOneWidget,
      );
      expect(
        _inside(card, 'Observed period: 22 Nov 2026, 01:20 SGT'),
        findsOneWidget,
      );
      expect(_inside(card, 'Made: 22 Nov 2026, 00:28 SGT'), findsOneWidget);
      expect(
        _inside('plan.option.1', 'Observed period: 22 Nov 2026, 01:20 SGT'),
        findsOneWidget,
      );
      expect(find.text('Based on a stored forecast'), findsNothing);
      expect(find.textContaining('Forecast for'), findsNothing);
      expect(find.textContaining('Forecast made'), findsNothing);
    });

    testWidgets('PL9-7c: every forecast option row shows the time its figure '
        'is for', (tester) async {
      await _pumpAnswer(tester, _answer(_forecastSample), receivedAt: kTestNow);
      for (final index in [0, 1]) {
        expect(
          _inside('plan.option.$index', 'Forecast for: 22 Nov 2026, 01:20 SGT'),
          findsOneWidget,
        );
      }
    });

    testWidgets('PL9-11: the answer credits the LTA camera data and the '
        'holiday calendar', (tester) async {
      for (final name in [_forecastSample, _noEstimateSample]) {
        await _pumpAnswer(tester, _answer(name), receivedAt: kTestNow);
        final footer = find.byKey(const Key('footer.attribution'));
        expect(footer, findsOneWidget);
        expect(
          find.descendant(
            of: footer,
            matching: find.text(
              'Traffic images: LTA DataMall / data.gov.sg (Singapore Open '
              'Data Licence version 1.0)',
            ),
          ),
          findsOneWidget,
        );
        expect(
          find.descendant(
            of: footer,
            matching: find.text(
              'Public holidays: Nager.Date and the holidays library (MIT '
              'licence)',
            ),
          ),
          findsOneWidget,
        );
      }
    });
  });

  // The demonstration notice of the answer view (contract of 25 November
  // 2026, section 1.1): a screen that pins the notice itself switches the
  // one inside the view off; by default the view still shows it.
  group('the demonstration notice of the view (PIN-V)', () {
    testWidgets('PIN-V1 by default the view shows the notice itself, as its '
        'first child (a screen that forgets to pin it still shows it)', (
      tester,
    ) async {
      await _pumpAnswer(tester, _answer(_forecastSample), receivedAt: kTestNow);

      final notice = find.descendant(
        of: find.byType(PlanAnswerView),
        matching: find.byKey(const Key('banner.demo')),
      );
      expect(notice, findsOneWidget);
      expect(
        find.descendant(of: notice, matching: find.text(_demoNotice)),
        findsOneWidget,
      );
      expect(
        tester.getTopLeft(notice).dy,
        tester.getTopLeft(find.byType(PlanAnswerView)).dy,
      );
      expect(
        tester.getTopLeft(notice).dy,
        lessThan(tester.getTopLeft(find.byKey(const Key('plan.number'))).dy),
      );
    });

    testWidgets('PIN-V2 showDemoBanner false with a SYNTHETIC answer: the '
        'view builds no notice and no empty gap in its place', (tester) async {
      setPhoneSize(tester);
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: SingleChildScrollView(
              child: PlanAnswerView(
                answer: _answer(_forecastSample),
                receivedAt: kTestNow,
                showDemoBanner: false,
              ),
            ),
          ),
        ),
      );
      await tester.pump();

      // The screen that passes false pins the notice itself (rule PIN-L7).
      expect(
        find.byKey(const Key('banner.demo'), skipOffstage: false),
        findsNothing,
      );
      expect(find.text(_demoNotice), findsNothing);
      // The first child is the content: it starts where the view starts.
      expect(
        tester.getTopLeft(find.byKey(const Key('plan.number'))).dy,
        tester.getTopLeft(find.byType(PlanAnswerView)).dy,
      );
    });

    test('PIN-V3 isDemoAnswer: false for (no notice, real); true for (a '
        'notice, real); true for (no notice, synthetic)', () {
      // MADE-UP edits of the SYNTHETIC forecast answer.
      PlanAnswer made(String dataSource, String? notice) =>
          _edited(_forecastSample, (body) {
            body['data_source'] = dataSource;
            body['notice'] = notice;
          });

      // Rule (UI9-6, unchanged): a notice or a synthetic source.
      expect(PlanAnswerView.isDemoAnswer(made('real', null)), isFalse);
      expect(
        PlanAnswerView.isDemoAnswer(made('real', 'madeup_notice')),
        isTrue,
      );
      expect(PlanAnswerView.isDemoAnswer(made('synthetic', null)), isTrue);
      expect(PlanAnswerView.isDemoAnswer(_answer(_forecastSample)), isTrue);
    });
  });
}
