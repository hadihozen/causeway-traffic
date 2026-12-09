// The new Planner tab: JourneyPlannerScreen and its answer view
// (docs/ui_simplify_proposal.md, sections 2.4, 2.4.1 and 6.3: scenario S7,
// S4 on the plan, FD-10, FD-11, and the owner's scenarios O1 to O6 on the
// Planner).
//
// Every answer here is a MADEUP_SHAPE__journey_plan_* fixture or a copy of
// one changed inside the test (editedSample, journeyVariant). They were
// written by hand in the shape of the API. Every level, minute, count and
// plan id in them is MADE-UP: none of them is a project result.

import 'dart:async';
import 'dart:io';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/features/planner/journey_planner_screen.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/glass/glass_dropdown.dart';
import 'package:causeway_traffic/widgets/journey/about_figures_sheet.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/demo_notice.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';

/// The journey note of the fixtures (the API's JOURNEY_PLAN_NOTE).
const String _journeyNote =
    'Waiting times are car waiting times at each checkpoint. The Malaysian '
    'checkpoint has no cameras: its level is copied from the Singapore side. '
    'The drive to and between the checkpoints and the total journey time are '
    'not estimated.';

/// A figure that would be a waiting time: '22.4 min', '0 min'.
final RegExp _minutes = RegExp(r'\d+(\.\d+)? min\b');

/// Short frames, never pumpAndSettle: the spinner and the skeletons animate
/// for ever and unstubbed calls stay pending.
Future<void> _frames(WidgetTester tester, [int count = 6]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

void _setView(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

/// A store that holds a saved selection (default: the car, Singapore to
/// Malaysia, Woodlands and BSI), so the panel opens folded.
MemoryKeyValueStore _stored([String value = 'car|SG_TO_MY|CAUSEWAY']) =>
    MemoryKeyValueStore()..values[kJourneySelectionKey] = value;

/// A store whose read never ends (a slow phone).
class _NeverReadStore extends MemoryKeyValueStore {
  @override
  Future<String?> getString(String key) => Completer<String?>().future;
}

Future<FakeClock> _pumpPlanner(
  WidgetTester tester,
  TestApis apis, {
  MemoryKeyValueStore? keyValues,
  Size size = const Size(411, 891),
  FakeClock? clock,
}) async {
  _setView(tester, size);
  final used = clock ?? FakeClock(kJourneyNow);
  await pumpScreen(
    tester,
    screen: const JourneyPlannerScreen(),
    location: AppRoutes.planner,
    apis: apis,
    clock: used,
    keyValues: keyValues ?? _stored(),
  );
  await _frames(tester, 2);
  return used;
}

Fetched<JourneyPlan> _plan(String name) =>
    live(journeyPlanSample(name), at: kJourneyNow);

Fetched<JourneyPlan> _planOf(Map<String, dynamic> body) =>
    live(JourneyPlan.fromJson(body), at: kJourneyNow);

/// Stubs plan() with `sample` retargeted to the journey of each request
/// (MADE-UP, see journeyVariant).
void _answerEveryRequest(TestApis apis, {String sample = kJourneyPlanDemo}) {
  when(() => apis.journey.plan(any())).thenAnswer((invocation) async {
    final request = invocation.positionalArguments.single as JourneyPlanRequest;
    return _planOf(
      journeyVariant(
        sample,
        crossing: request.crossing,
        direction: request.direction,
        travelMode: request.travelMode,
      ),
    );
  });
}

/// Scrolls the list until the widget with `key` is on the screen.
Future<void> _reveal(WidgetTester tester, String key) async {
  await tester.ensureVisible(find.byKey(Key(key)));
  await tester.pump();
}

Future<void> _submit(WidgetTester tester) async {
  await _reveal(tester, 'trip.submit');
  await tester.tap(find.byKey(const Key('trip.submit')));
  await _frames(tester, 3);
}

/// Opens (or folds again) the row "About this estimate" under the table:
/// the API's two notes are inside it and it is folded at first.
Future<void> _tapNotes(WidgetTester tester) async {
  await _reveal(tester, 'trip.notes');
  await tester.tap(find.byKey(const Key('trip.notes')));
  await _frames(tester, 2);
}

/// Opens a dropdown of the panel and taps one of its menu items.
Future<void> _choose(WidgetTester tester, String key, String label) async {
  await tester.tap(find.byKey(Key(key)));
  await _frames(tester);
  await tester.tap(find.text(label).last);
  await _frames(tester);
}

String _dropdownValue(WidgetTester tester, String key) =>
    tester.widget<GlassDropdown<String>>(find.byKey(Key(key))).value;

/// The requests sent to journeyApi.plan, oldest first, as JSON.
List<Map<String, Object?>> _sentRequests(TestApis apis) =>
    verify(() => apis.journey.plan(captureAny())).captured
        .map((request) => (request as JourneyPlanRequest).toJson())
        .toList();

FilledButton _submitButton(WidgetTester tester) =>
    tester.widget<FilledButton>(find.byKey(const Key('trip.submit')));

String _textOf(Text text) => text.data ?? text.textSpan?.toPlainText() ?? '';

/// The text of the Text widget with `key`.
String _text(WidgetTester tester, String key) =>
    _textOf(tester.widget<Text>(find.byKey(Key(key))));

/// Every text inside the widget with `key` (a card figure or a badge is a
/// small widget with one text).
List<String> _textsIn(WidgetTester tester, String key) => [
  for (final text in tester.widgetList<Text>(
    find.descendant(of: find.byKey(Key(key)), matching: find.byType(Text)),
  ))
    _textOf(text),
];

/// The one text of a card figure or badge.
String _inner(WidgetTester tester, String key) {
  final widget = tester.widget(find.byKey(Key(key)));
  return widget is Text ? _textOf(widget) : _textsIn(tester, key).single;
}

/// Every text on the screen.
List<String> _allTexts(WidgetTester tester) => [
  for (final text in tester.widgetList<Text>(find.byType(Text))) _textOf(text),
];

List<String> _column(WidgetTester tester, String cell) => [
  for (var n = 0; n < 4; n++) _text(tester, 'trip.dep.$n.$cell'),
];

/// The numbers of the rows that carry the "Best time" mark.
List<int> _bestRows(WidgetTester tester) => [
  for (var n = 0; n < 4; n++)
    if (find.byKey(Key('trip.dep.$n.best')).evaluate().isNotEmpty) n,
];

double _left(WidgetTester tester, String key) =>
    tester.getTopLeft(find.byKey(Key(key))).dx;

ProviderContainer _container(WidgetTester tester) => ProviderScope.containerOf(
  tester.element(find.byType(JourneyPlannerScreen)),
);

/// A MADE-UP answer with plan_status no_estimate: nothing is stored, no
/// departure is marked, and the requested time has no forecast at all. The
/// later departures keep their MADE-UP levels.
Map<String, dynamic> _noEstimateBody() =>
    editedSample(kJourneyPlanReal, (body) {
      body['plan_status'] = 'no_estimate';
      body['plan_id'] = null;
      body['recommended_departure_at'] = null;
      body['ranked_by'] = null;
      body['recommendation_unavailable_reason'] = 'no_estimate';
      final departures = body['departures'] as List<dynamic>;
      for (final departure in departures.cast<Map<String, dynamic>>()) {
        departure['is_recommended'] = false;
      }
      final first = departures.first as Map<String, dynamic>;
      first['total_unavailable_reason'] = 'leg_unavailable';
      for (final leg
          in (first['legs'] as List<dynamic>).cast<Map<String, dynamic>>()) {
        leg['congestion_level'] = null;
        leg['unavailable_reason'] = 'no_forecast_yet';
        leg['forecast_generated_at'] = null;
        if (leg['is_paired_estimate'] != true) {
          leg['wait_unavailable_reason'] = 'no_usable_forecast';
        }
      }
    });

/// A MADE-UP answer of an empty database: as _noEstimateBody, and no
/// departure has a level.
Map<String, dynamic> _emptyDatabaseBody() {
  final body = _noEstimateBody();
  body['pattern_note'] = null;
  for (final departure
      in (body['departures'] as List<dynamic>).cast<Map<String, dynamic>>()) {
    departure['estimate_basis'] = 'forecast';
    departure['total_unavailable_reason'] = 'leg_unavailable';
    for (final leg
        in (departure['legs'] as List<dynamic>).cast<Map<String, dynamic>>()) {
      leg['congestion_level'] = null;
      leg['unavailable_reason'] = 'no_forecast_yet';
      leg['forecast_generated_at'] = null;
      leg['sample_count'] = null;
      leg['distinct_dates'] = null;
      leg['is_fallback'] = null;
      if (leg['is_paired_estimate'] != true) {
        leg['wait_unavailable_reason'] = 'no_usable_forecast';
      }
    }
  }
  return body;
}

/// A MADE-UP answer for a bus whose order rests on the congestion level:
/// the API passes that recommendation through (levels are for all vehicles).
Map<String, dynamic> _busRankedByLevelBody() => editedSample(kJourneyPlanReal, (
  body,
) {
  body['travel_mode'] = 'bus';
  for (final departure
      in (body['departures'] as List<dynamic>).cast<Map<String, dynamic>>()) {
    departure['total_unavailable_reason'] = 'travel_mode_not_modelled';
    for (final leg
        in (departure['legs'] as List<dynamic>).cast<Map<String, dynamic>>()) {
      if (leg['is_paired_estimate'] != true) {
        leg['wait_unavailable_reason'] = 'travel_mode_not_modelled';
      }
    }
  }
});

/// A MADE-UP answer the API never sends: a motorcycle answer that still
/// carries the car minutes, a total and the order by car wait.
Map<String, dynamic> _motorcycleWithCarMinutesBody() => editedSample(
  kJourneyPlanDemo,
  (body) {
    body['travel_mode'] = 'motorcycle';
    for (final departure
        in (body['departures'] as List<dynamic>).cast<Map<String, dynamic>>()) {
      departure['total_wait_minutes'] = 30.5;
      departure['total_unavailable_reason'] = null;
    }
  },
);

/// Checks that no layout problem was reported, at the top of the list, at
/// its end and back at the top.
Future<void> _expectNoOverflow(WidgetTester tester) async {
  expect(tester.takeException(), isNull);
  final position = listPosition(tester);
  position.jumpTo(position.maxScrollExtent);
  await _frames(tester, 2);
  expect(tester.takeException(), isNull);
  position.jumpTo(0);
  await _frames(tester, 2);
  expect(tester.takeException(), isNull);
}

/// Loads the app's real font (the bundled Inter). Only the LAST group of
/// this file calls it: before it every text is measured with the test font,
/// whose letters are all one em wide.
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

/// Every paragraph inside the widget with `key` whose longest word is wider
/// than its line, so the word is broken in the middle.
List<String> _brokenWords(WidgetTester tester, String key) => [
  for (final paragraph in tester.renderObjectList<RenderParagraph>(
    find.descendant(of: find.byKey(Key(key)), matching: find.byType(RichText)),
  ))
    if (paragraph.getMinIntrinsicWidth(double.infinity) >
        paragraph.constraints.maxWidth + 0.01)
      paragraph.text.toPlainText(),
];

/// Every paragraph inside the widget with `key` that was cut short.
List<String> _cutTexts(WidgetTester tester, String key) => [
  for (final paragraph in tester.renderObjectList<RenderParagraph>(
    find.descendant(of: find.byKey(Key(key)), matching: find.byType(RichText)),
  ))
    if (paragraph.didExceedMaxLines) paragraph.text.toPlainText(),
];

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  group('form', () {
    testWidgets('2.4: title, My plans, the header actions, the hint and the '
        'credit; no request before a press', (tester) async {
      await _pumpPlanner(tester, apis);

      expect(
        find.descendant(
          of: find.byType(AppBar),
          matching: find.text('Planner'),
        ),
        findsOneWidget,
      );
      expect(
        tester
            .widget<IconButton>(find.byKey(const Key('trip.history')))
            .tooltip,
        'My plans',
      );
      expect(find.byKey(const Key('nav.alerts')), findsOneWidget);
      expect(find.byKey(const Key('nav.settings')), findsOneWidget);
      expect(_textsIn(tester, 'trip.time.now'), ['Leave now']);
      expect(_textsIn(tester, 'trip.time.pick'), ['Pick a time']);
      expect(find.text('Time you reach the first checkpoint'), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('trip.submit')),
          matching: find.text('Calculate Journey'),
        ),
        findsOneWidget,
      );
      // Rule (2.4): before the first answer the hint stands in its place.
      expect(
        find.descendant(
          of: find.byKey(const Key('trip.empty')),
          matching: find.text('Choose a time and press Calculate Journey.'),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('trip.answer')), findsNothing);
      expect(find.byKey(const Key('footer.attribution')), findsOneWidget);
      expectNoDemoNotice(tester);
      // Rule: the planner never sends a request on its own.
      verifyNever(() => apis.journey.plan(any()));

      await tester.tap(find.byKey(const Key('trip.history')));
      await _frames(tester);
      expect(find.text('route: /planner/history'), findsOneWidget);
    });

    testWidgets('2.1: a stored selection shows the folded line; Change opens '
        'the four dropdowns; the time row and the button stay', (tester) async {
      await _pumpPlanner(
        tester,
        apis,
        keyValues: _stored('motorcycle|MY_TO_SG|SECOND_LINK'),
      );

      expect(
        _text(tester, 'journey.summary'),
        'Motorcycle, Malaysia to Singapore, KSAB and Tuas',
      );
      expect(find.byKey(const Key('journey.mode')), findsNothing);
      // The panel of the Planner has no button of its own.
      expect(find.byKey(const Key('journey.check')), findsNothing);
      expect(find.byKey(const Key('trip.time.now')), findsOneWidget);
      expect(find.byKey(const Key('trip.submit')), findsOneWidget);

      await tester.tap(find.byKey(const Key('journey.change')));
      await _frames(tester, 2);
      expect(find.byKey(const Key('journey.summary')), findsNothing);
      expect(_dropdownValue(tester, 'journey.mode'), 'motorcycle');
      expect(_dropdownValue(tester, 'journey.direction'), 'MY_TO_SG');
      expect(_dropdownValue(tester, 'journey.sg'), 'TUAS');
      expect(_dropdownValue(tester, 'journey.my'), 'SECOND_LINK');
      expect(find.byKey(const Key('journey.check')), findsNothing);
    });

    testWidgets('2.1, Q7: on a first run the panel is expanded with the fixed '
        'default; Calculate Journey stores the selection and folds the panel', (
      tester,
    ) async {
      _answerEveryRequest(apis);
      final store = MemoryKeyValueStore();
      await _pumpPlanner(tester, apis, keyValues: store);

      expect(find.byKey(const Key('journey.summary')), findsNothing);
      expect(_dropdownValue(tester, 'journey.mode'), 'car');
      expect(_dropdownValue(tester, 'journey.direction'), 'SG_TO_MY');
      expect(_dropdownValue(tester, 'journey.sg'), 'WOODLANDS');
      expect(_dropdownValue(tester, 'journey.my'), 'JB_CIQ');
      expect(store.values, isEmpty);

      await _submit(tester);

      expect(store.values[kJourneySelectionKey], 'car|SG_TO_MY|CAUSEWAY');
      expect(
        _text(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Woodlands and BSI',
      );
      expect(find.byKey(const Key('journey.mode')), findsNothing);
    });

    testWidgets('5.3: while the saved selection is not read yet the panel is a '
        'placeholder and no request can be sent', (tester) async {
      await _pumpPlanner(tester, apis, keyValues: _NeverReadStore());

      expect(find.byKey(const Key('trip.selection.loading')), findsOneWidget);
      expect(find.byKey(const Key('trip.selection')), findsNothing);
      expect(_submitButton(tester).onPressed, isNull);
      await tester.tap(
        find.byKey(const Key('trip.submit')),
        warnIfMissed: false,
      );
      await _frames(tester, 2);
      verifyNever(() => apis.journey.plan(any()));
    });
  });

  group('request (FD-10, O1 to O4)', () {
    testWidgets('O1 Car, Singapore to Malaysia, Woodlands and BSI: the body, '
        'and the Woodlands card left of the BSI card', (tester) async {
      _answerEveryRequest(apis);
      await _pumpPlanner(tester, apis, keyValues: MemoryKeyValueStore());

      await _submit(tester);

      // Rule (3.4, FD-10): the body equals the form; "Leave now" is null.
      expect(_sentRequests(apis), [
        {
          'crossing': 'CAUSEWAY',
          'direction': 'SG_TO_MY',
          'travel_mode': 'car',
          'departure_time': null,
        },
      ]);
      expect(
        _text(tester, 'trip.leg.WOODLANDS.title'),
        'Woodlands (Singapore)',
      );
      expect(_text(tester, 'trip.leg.JB_CIQ.title'), 'Johor Bahru CIQ (BSI)');
      expect(
        _left(tester, 'trip.leg.WOODLANDS'),
        lessThan(_left(tester, 'trip.leg.JB_CIQ')),
      );
      expect(_text(tester, 'trip.later.col1'), 'Woodlands');
      expect(_text(tester, 'trip.later.col2'), 'BSI');
      // The car answer of the demonstration fixture carries MADE-UP minutes.
      expect(_inner(tester, 'trip.leg.WOODLANDS.figure'), '22.4 min');
      expect(find.byKey(const Key('trip.details')), findsOneWidget);
    });

    testWidgets('O2 Motorcycle, Malaysia to Singapore, Woodlands and BSI: the '
        'body, the BSI card first, no minutes and no link to the car plan', (
      tester,
    ) async {
      _answerEveryRequest(apis);
      await _pumpPlanner(tester, apis, keyValues: MemoryKeyValueStore());

      await _choose(tester, 'journey.mode', 'Motorcycle');
      await _choose(tester, 'journey.direction', 'Malaysia to Singapore');
      await _submit(tester);

      expect(_sentRequests(apis), [
        {
          'crossing': 'CAUSEWAY',
          'direction': 'MY_TO_SG',
          'travel_mode': 'motorcycle',
          'departure_time': null,
        },
      ]);
      expect(
        _text(tester, 'journey.summary'),
        'Motorcycle, Malaysia to Singapore, BSI and Woodlands',
      );
      // Travel order: the Malaysian checkpoint comes first.
      expect(
        _left(tester, 'trip.leg.JB_CIQ'),
        lessThan(_left(tester, 'trip.leg.WOODLANDS')),
      );
      expect(_text(tester, 'trip.later.col1'), 'BSI');
      expect(_text(tester, 'trip.later.col2'), 'Woodlands');
      // Rule: a car value never appears for a motorcycle.
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      expect(
        _text(tester, 'trip.leg.WOODLANDS.sub'),
        'Wait: estimated for cars only',
      );
      expect(find.byKey(const Key('trip.details')), findsNothing);
      expect(
        _text(tester, 'trip.savedAsCar'),
        'Saved in My plans as a car plan.',
      );
    });

    testWidgets('O3 Car, Singapore to Malaysia, Tuas and KSAB: choosing Tuas '
        'sets KSAB; the body names the other crossing; the Tuas card first', (
      tester,
    ) async {
      _answerEveryRequest(apis);
      await _pumpPlanner(tester, apis, keyValues: MemoryKeyValueStore());

      await _choose(tester, 'journey.sg', 'Tuas');
      // The checkpoint sync: the two dropdowns are one value.
      expect(_dropdownValue(tester, 'journey.my'), 'SECOND_LINK');
      await _submit(tester);

      expect(_sentRequests(apis), [
        {
          'crossing': 'SECOND_LINK',
          'direction': 'SG_TO_MY',
          'travel_mode': 'car',
          'departure_time': null,
        },
      ]);
      expect(_text(tester, 'trip.leg.TUAS.title'), 'Tuas (Singapore)');
      expect(
        _text(tester, 'trip.leg.SECOND_LINK.title'),
        'Sultan Abu Bakar Complex (KSAB)',
      );
      expect(
        _left(tester, 'trip.leg.TUAS'),
        lessThan(_left(tester, 'trip.leg.SECOND_LINK')),
      );
      expect(_text(tester, 'trip.later.col1'), 'Tuas');
      expect(_text(tester, 'trip.later.col2'), 'KSAB');
      expect(find.byKey(const Key('trip.leg.WOODLANDS')), findsNothing);
      expect(find.byKey(const Key('trip.leg.JB_CIQ')), findsNothing);
      expect(
        _text(tester, 'trip.best'),
        'Best time: shortest car wait at Tuas',
      );
    });

    testWidgets('O4 Motorcycle, Malaysia to Singapore, Tuas and KSAB: choosing '
        'KSAB sets Tuas; the body; the KSAB card first; no minutes', (
      tester,
    ) async {
      _answerEveryRequest(apis);
      await _pumpPlanner(tester, apis, keyValues: MemoryKeyValueStore());

      await _choose(tester, 'journey.mode', 'Motorcycle');
      await _choose(tester, 'journey.direction', 'Malaysia to Singapore');
      await _choose(tester, 'journey.my', 'KSAB');
      expect(_dropdownValue(tester, 'journey.sg'), 'TUAS');
      await _submit(tester);

      expect(_sentRequests(apis), [
        {
          'crossing': 'SECOND_LINK',
          'direction': 'MY_TO_SG',
          'travel_mode': 'motorcycle',
          'departure_time': null,
        },
      ]);
      expect(
        _left(tester, 'trip.leg.SECOND_LINK'),
        lessThan(_left(tester, 'trip.leg.TUAS')),
      );
      expect(_text(tester, 'trip.later.col1'), 'KSAB');
      expect(_text(tester, 'trip.later.col2'), 'Tuas');
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      expect(_bestRows(tester), isEmpty);
      expect(
        _text(tester, 'trip.best'),
        'Best time is worked out for cars only.',
      );
      expect(find.byKey(const Key('trip.details')), findsNothing);
      expect(find.byKey(const Key('trip.savedAsCar')), findsOneWidget);
    });

    testWidgets('S7: one press sends exactly one request; a second press '
        'sends one more (the button is never dead)', (tester) async {
      _answerEveryRequest(apis);
      await _pumpPlanner(tester, apis);

      await _submit(tester);
      verify(() => apis.journey.plan(any())).called(1);

      await _submit(tester);
      verify(() => apis.journey.plan(any())).called(1);
      expect(find.byKey(const Key('trip.answer')), findsOneWidget);
    });

    testWidgets('2.4: a picked Singapore date and time is shown and sent as '
        'its UTC instant; Leave now sends null again', (tester) async {
      _answerEveryRequest(apis);
      await _pumpPlanner(tester, apis);

      await tester.tap(find.byKey(const Key('trip.time.pick')));
      await _frames(tester);
      // The date picker opens on the Singapore date (Wed 9 Dec, kJourneyNow
      // is 14:05 SGT); 10 Dec is chosen, then the time picker keeps 14:05.
      await tester.tap(find.text('10'));
      await _frames(tester, 2);
      await tester.tap(find.text('OK'));
      await _frames(tester);
      await tester.tap(find.text('OK'));
      await _frames(tester);

      expect(_text(tester, 'trip.time.value'), 'Thu 10 Dec 14:05');
      await _submit(tester);
      await _reveal(tester, 'trip.time.now');
      await tester.tap(find.byKey(const Key('trip.time.now')));
      await _frames(tester, 2);
      expect(find.byKey(const Key('trip.time.value')), findsNothing);
      await _submit(tester);

      // 10 Dec 14:05 SGT = 10 Dec 06:05 UTC.
      expect(_sentRequests(apis).map((r) => r['departure_time']).toList(), [
        '2026-12-10T06:05:00.000Z',
        null,
      ]);
    });

    testWidgets('PL9-1a (the old form\'s rule): a picked time that is now '
        'more than 5 minutes ago is never sent; the screen says why', (
      tester,
    ) async {
      _answerEveryRequest(apis);
      final clock = await _pumpPlanner(tester, apis);

      await tester.tap(find.byKey(const Key('trip.time.pick')));
      await _frames(tester);
      await tester.tap(find.text('OK'));
      await _frames(tester);
      await tester.tap(find.text('OK'));
      await _frames(tester);
      // The screen stays open: the picked time goes past the API's limit.
      clock.advance(const Duration(minutes: 6));
      await _submit(tester);

      expect(
        _text(tester, 'trip.timeError'),
        'Pick a time no earlier than 5 minutes ago and no more than 31 days '
        'ahead.',
      );
      verifyNever(() => apis.journey.plan(any()));

      // R23: the error was about the picked time. It goes as soon as the
      // time is changed, before anything is sent.
      await tester.tap(find.byKey(const Key('trip.time.now')));
      await _frames(tester, 2);
      expect(find.byKey(const Key('trip.timeError')), findsNothing);
      expect(find.byKey(const Key('trip.empty')), findsOneWidget);
      verifyNever(() => apis.journey.plan(any()));

      // "Leave now" is always sent.
      await _submit(tester);
      verify(() => apis.journey.plan(any())).called(1);
      expect(find.byKey(const Key('trip.timeError')), findsNothing);
    });

    testWidgets('R23: the time error also goes when a time is picked again, '
        'before the next press; the next press checks the time again', (
      tester,
    ) async {
      _answerEveryRequest(apis);
      final clock = await _pumpPlanner(tester, apis);

      await tester.tap(find.byKey(const Key('trip.time.pick')));
      await _frames(tester);
      await tester.tap(find.text('OK'));
      await _frames(tester);
      await tester.tap(find.text('OK'));
      await _frames(tester);
      clock.advance(const Duration(minutes: 6));
      await _submit(tester);
      expect(find.byKey(const Key('trip.timeError')), findsOneWidget);

      // The pickers open again. Leaving the time picker without a time
      // keeps the earlier time, so its error stays.
      await _reveal(tester, 'trip.time.pick');
      await tester.tap(find.byKey(const Key('trip.time.pick')));
      await _frames(tester);
      await tester.tap(find.text('OK'));
      await _frames(tester);
      await tester.tap(find.text('Cancel'));
      await _frames(tester);
      expect(find.byKey(const Key('trip.timeError')), findsOneWidget);

      await tester.tap(find.byKey(const Key('trip.time.pick')));
      await _frames(tester);
      await tester.tap(find.text('OK'));
      await _frames(tester);
      await tester.tap(find.text('OK'));
      await _frames(tester);
      // A time was picked: the error about the earlier pick is gone.
      expect(find.byKey(const Key('trip.timeError')), findsNothing);
      verifyNever(() => apis.journey.plan(any()));

      // The pickers started from the earlier time, so the same time was
      // picked again. The next press checks it again and still sends nothing.
      await _submit(tester);
      expect(find.byKey(const Key('trip.timeError')), findsOneWidget);
      verifyNever(() => apis.journey.plan(any()));
    });

    testWidgets('FD-10: Compare both crossings pushes the old form, before an '
        'answer and with one', (tester) async {
      _answerEveryRequest(apis);
      await _pumpPlanner(tester, apis);

      expect(
        find.descendant(
          of: find.byKey(const Key('trip.compare')),
          matching: find.text('Compare both crossings'),
        ),
        findsOneWidget,
      );
      await _submit(tester);
      await _reveal(tester, 'trip.compare');
      await tester.tap(find.byKey(const Key('trip.compare')));
      await _frames(tester);
      expect(find.text('route: /planner/compare'), findsOneWidget);
    });

    testWidgets('FD-10: before any answer Compare both crossings is there '
        'and pushes the old form', (tester) async {
      await _pumpPlanner(tester, apis);

      await tester.tap(find.byKey(const Key('trip.compare')));
      await _frames(tester);
      expect(find.text('route: /planner/compare'), findsOneWidget);
    });

    testWidgets('S7, FD-10: for a car the plan id opens the stored plan with '
        'Full details', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanDemo));
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(
        find.descendant(
          of: find.byKey(const Key('trip.details')),
          matching: find.text('Full details'),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('trip.savedAsCar')), findsNothing);
      await _reveal(tester, 'trip.details');
      await tester.tap(find.byKey(const Key('trip.details')));
      await _frames(tester);
      // 42 is the MADE-UP plan id of the fixture.
      expect(find.text('route: /planner/plan/42'), findsOneWidget);
    });
  });

  group('answer (S7, FD-10, FD-11, O5, O6)', () {
    testWidgets('S7 real data (MADE-UP levels): the heading, two Forecast '
        'cards with levels, the total with its reason, never "Measured"', (
      tester,
    ) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanReal));
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(_text(tester, 'trip.for'), 'For 14:05 today');
      // The camera checkpoint: a level, no minutes.
      expect(_inner(tester, 'trip.leg.WOODLANDS.figure'), 'Heavy');
      expect(_inner(tester, 'trip.leg.WOODLANDS.badge'), 'Forecast');
      expect(_text(tester, 'trip.leg.WOODLANDS.sub'), 'Wait: no estimate yet');
      expect(_text(tester, 'trip.leg.WOODLANDS.time'), 'Forecast made 14:03');
      // The checkpoint without cameras: the copied level, an estimate.
      expect(_inner(tester, 'trip.leg.JB_CIQ.figure'), 'Heavy');
      expect(_inner(tester, 'trip.leg.JB_CIQ.badge'), 'Forecast, estimate');
      expect(
        _text(tester, 'trip.leg.JB_CIQ.sub'),
        'No estimate yet. Copied from Woodlands',
      );
      // Rule (D1): no total without minutes on both sides; the reason is
      // the API's.
      expect(_text(tester, 'trip.total.value'), 'Not available');
      expect(
        _text(tester, 'trip.total.reason'),
        'No waiting-time estimate for the Malaysian side yet.',
      );
      // Rule (2.0 word rule): a planner leg is never "Measured".
      expect(
        _allTexts(tester).where((t) => t.toLowerCase().contains('measured')),
        isEmpty,
      );
      // Rule: a level is never turned into minutes.
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      // The Planner has no running clock, so its receive time always
      // carries its day: an answer left on screen never reads as today's.
      expect(_text(tester, 'trip.received'), 'Received 9 Dec, 14:05');
      expect(find.byKey(const Key('trip.noEstimate')), findsNothing);
      expect(find.byKey(const Key('trip.empty')), findsNothing);
      expectNoDemoNotice(tester);
    });

    testWidgets('O6 on the Planner, real data (MADE-UP levels): the table of '
        'the requested time and +1, +2 and +3 hours; Best time marks one row; '
        'the caption names its basis; the notes are the API\'s', (
      tester,
    ) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanReal));
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(
        find.descendant(
          of: find.byKey(const Key('trip.later')),
          matching: find.text('Later departures'),
        ),
        findsOneWidget,
      );
      expect(_column(tester, 'time'), ['14:05', '15:05', '16:05', '17:05']);
      expect(_column(tester, 'basis'), [
        'Forecast',
        'Forecast',
        'Forecast',
        'Usual pattern',
      ]);
      // Without minutes the cells hold the level word.
      expect(_column(tester, 'first'), [
        'Heavy',
        'Heavy',
        'Moderate',
        'Moderate',
      ]);
      expect(_column(tester, 'second'), [
        'Heavy',
        'Heavy',
        'Moderate',
        'Moderate',
      ]);
      expect(_column(tester, 'total'), List.filled(4, 'Not available'));
      // is_recommended is true on the third departure of the fixture.
      expect(_bestRows(tester), [2]);
      expect(_inner(tester, 'trip.dep.2.best'), 'Best time');
      expect(
        _text(tester, 'trip.best'),
        'Best time: lowest congestion level at Woodlands',
      );
      // L3: the API's two notes are in the row "About this estimate",
      // folded at first; the caption above stays in view.
      expect(find.byKey(const Key('trip.patternNote')), findsNothing);
      expect(find.byKey(const Key('trip.journeyNote')), findsNothing);
      expect(
        find.descendant(
          of: find.byKey(const Key('trip.notes')),
          matching: find.text('About this estimate'),
        ),
        findsOneWidget,
      );
      await _tapNotes(tester);
      final body = sampleBody(kJourneyPlanReal);
      expect(_text(tester, 'trip.patternNote'), body['pattern_note']);
      expect(_text(tester, 'trip.journeyNote'), body['journey_time_note']);
      expect(_text(tester, 'trip.journeyNote'), _journeyNote);
      // Both notes stand inside the card of the table, under the caption.
      for (final key in const ['trip.patternNote', 'trip.journeyNote']) {
        expect(
          find.descendant(
            of: find.byKey(const Key('trip.later')),
            matching: find.byKey(Key(key)),
          ),
          findsOneWidget,
        );
        expect(
          tester.getTopLeft(find.byKey(Key(key))).dy,
          greaterThan(
            tester.getBottomLeft(find.byKey(const Key('trip.best'))).dy,
          ),
        );
      }
      expect(
        _text(tester, 'trip.best'),
        'Best time: lowest congestion level at Woodlands',
      );
      // A second tap folds the row again.
      await _tapNotes(tester);
      expect(find.byKey(const Key('trip.patternNote')), findsNothing);
      expect(find.byKey(const Key('trip.journeyNote')), findsNothing);
      expect(find.byKey(const Key('trip.best')), findsOneWidget);
    });

    testWidgets('L3: a new answer shows the notes row folded again', (
      tester,
    ) async {
      _answerEveryRequest(apis);
      await _pumpPlanner(tester, apis);
      await _submit(tester);
      await _tapNotes(tester);
      expect(find.byKey(const Key('trip.journeyNote')), findsOneWidget);

      await _submit(tester);

      verify(() => apis.journey.plan(any())).called(2);
      expect(find.byKey(const Key('trip.answer')), findsOneWidget);
      expect(find.byKey(const Key('trip.notes')), findsOneWidget);
      expect(find.byKey(const Key('trip.journeyNote')), findsNothing);
      expect(find.byKey(const Key('trip.patternNote')), findsNothing);
    });

    testWidgets('S7, O6 demonstration (MADE-UP minutes): minutes on the '
        'Woodlands card and in its column, levels for BSI, no total, Best '
        'time by the shortest car wait, the notice pinned', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanDemo));
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(_inner(tester, 'trip.leg.WOODLANDS.figure'), '22.4 min');
      expect(_inner(tester, 'trip.leg.WOODLANDS.badge'), 'Forecast');
      expect(
        _text(tester, 'trip.leg.WOODLANDS.sub'),
        'Model estimate, confidence: Unavailable',
      );
      expect(_text(tester, 'trip.leg.WOODLANDS.time'), 'Forecast made 14:03');
      // D1: the Malaysian side never has minutes.
      expect(_inner(tester, 'trip.leg.JB_CIQ.figure'), 'Moderate');
      expect(_inner(tester, 'trip.leg.JB_CIQ.badge'), 'Forecast, estimate');
      expect(_text(tester, 'trip.total.value'), 'Not available');

      expect(_column(tester, 'first'), [
        '22.4 min',
        '16.6 min',
        '25.1 min',
        '19.5 min',
      ]);
      expect(_column(tester, 'second'), [
        'Moderate',
        'Moderate',
        'Heavy',
        'Moderate',
      ]);
      expect(_column(tester, 'total'), List.filled(4, 'Not available'));
      expect(_column(tester, 'basis').last, 'Usual pattern');
      expect(_bestRows(tester), [1]);
      expect(
        _text(tester, 'trip.best'),
        'Best time: shortest car wait at Woodlands',
      );
      expect(
        _allTexts(tester).where((t) => t.toLowerCase().contains('measured')),
        isEmpty,
      );
      expectDemoNoticePinned(tester);
    });

    testWidgets('2.4.1: a departure on another day shows its day, in the '
        'heading and in the table', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanReal));
      // The phone's clock stands one day before the fixture's times.
      await _pumpPlanner(
        tester,
        apis,
        clock: FakeClock(kJourneyNow.subtract(const Duration(days: 1))),
      );
      await _submit(tester);

      expect(_text(tester, 'trip.for'), 'For Wed 9 Dec, 14:05');
      expect(_text(tester, 'trip.dep.0.time'), 'Wed 9 Dec, 14:05');
    });

    testWidgets('FD-10 the pattern fixture (MADE-UP): "Usual pattern" on both '
        'cards with their counts, on every row, and never "Measured"', (
      tester,
    ) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanPattern));
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      // The fixture's requested time is 18:05 SGT, more than 2 hours ahead.
      expect(_text(tester, 'trip.for'), 'For 18:05 today');
      expect(_inner(tester, 'trip.leg.WOODLANDS.badge'), 'Usual pattern');
      expect(_inner(tester, 'trip.leg.WOODLANDS.figure'), '31.5 min');
      // Demonstration values are generated: they are not called reports.
      expect(
        _text(tester, 'trip.leg.WOODLANDS.sub'),
        'Typical past wait, 12 generated values',
      );
      expect(_text(tester, 'trip.leg.WOODLANDS.time'), 'From 8 past days');
      expect(
        _inner(tester, 'trip.leg.JB_CIQ.badge'),
        'Usual pattern, estimate',
      );
      expect(_inner(tester, 'trip.leg.JB_CIQ.figure'), 'Heavy');
      expect(_text(tester, 'trip.leg.JB_CIQ.time'), 'From 8 past days');
      expect(_column(tester, 'basis'), List.filled(4, 'Usual pattern'));
      expect(_column(tester, 'time'), ['18:05', '19:05', '20:05', '21:05']);
      expect(_bestRows(tester), [3]);
      await _tapNotes(tester);
      expect(
        _text(tester, 'trip.patternNote'),
        sampleBody(kJourneyPlanPattern)['pattern_note'],
      );
      final texts = _allTexts(tester);
      expect(texts.where((t) => t.toLowerCase().contains('measured')), isEmpty);
      expect(texts.where((t) => t.contains('Forecast made')), isEmpty);
    });

    testWidgets('2.4.1: without a pattern note from the API no pattern note '
        'is shown (MADE-UP copy)', (tester) async {
      when(() => apis.journey.plan(any())).thenAnswer(
        (_) async => _planOf(
          editedSample(kJourneyPlanReal, (body) => body['pattern_note'] = null),
        ),
      );
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      await _tapNotes(tester);
      expect(find.byKey(const Key('trip.patternNote')), findsNothing);
      expect(_text(tester, 'trip.journeyNote'), _journeyNote);
    });

    testWidgets('FD-11, S4 the motorcycle fixture (MADE-UP): no Best time '
        'row, no minutes, the cars-only caption, "Saved in My plans as a car '
        'plan." and no Full details', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanMotorcycleDemo));
      await _pumpPlanner(
        tester,
        apis,
        keyValues: _stored('motorcycle|MY_TO_SG|CAUSEWAY'),
      );
      await _submit(tester);

      expect(_bestRows(tester), isEmpty);
      expect(find.text('Best time'), findsNothing);
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      expect(
        _text(tester, 'trip.best'),
        'Best time is worked out for cars only.',
      );
      expect(
        _text(tester, 'trip.savedAsCar'),
        'Saved in My plans as a car plan.',
      );
      expect(find.byKey(const Key('trip.details')), findsNothing);
      // The cards: levels only.
      expect(_inner(tester, 'trip.leg.JB_CIQ.figure'), 'Moderate');
      expect(_inner(tester, 'trip.leg.JB_CIQ.badge'), 'Forecast, estimate');
      expect(_inner(tester, 'trip.leg.WOODLANDS.figure'), 'Moderate');
      expect(
        _text(tester, 'trip.leg.WOODLANDS.sub'),
        'Wait: estimated for cars only',
      );
      expect(_text(tester, 'trip.total.value'), 'Not available');
      expect(
        _text(tester, 'trip.total.reason'),
        'Waiting times are estimated for cars only.',
      );
      expect(_column(tester, 'first'), [
        'Moderate',
        'Moderate',
        'Heavy',
        'Moderate',
      ]);
      expect(_column(tester, 'total'), List.filled(4, 'Not available'));
      expectDemoNoticePinned(tester);
    });

    testWidgets('FD-11 a bus answer ranked by the congestion level (MADE-UP): '
        'the mark is shown with the level caption; still no Full details', (
      tester,
    ) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _planOf(_busRankedByLevelBody()));
      await _pumpPlanner(
        tester,
        apis,
        keyValues: _stored('bus|SG_TO_MY|CAUSEWAY'),
      );
      await _submit(tester);

      // Levels come from camera counts of all vehicles.
      expect(_bestRows(tester), [2]);
      expect(
        _text(tester, 'trip.best'),
        'Best time: lowest congestion level at Woodlands',
      );
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      expect(find.byKey(const Key('trip.details')), findsNothing);
      expect(find.byKey(const Key('trip.savedAsCar')), findsOneWidget);
      expect(
        _text(tester, 'trip.total.reason'),
        'Waiting times are estimated for cars only.',
      );
    });

    testWidgets('S4 guard: a motorcycle answer that wrongly carries car '
        'minutes, a total and the order by car wait (MADE-UP) shows none of '
        'them', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _planOf(_motorcycleWithCarMinutesBody()));
      await _pumpPlanner(
        tester,
        apis,
        keyValues: _stored('motorcycle|SG_TO_MY|CAUSEWAY'),
      );
      await _submit(tester);

      expect(find.byKey(const Key('trip.answer')), findsOneWidget);
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      expect(_bestRows(tester), isEmpty);
      expect(
        _text(tester, 'trip.best'),
        'Best time is worked out for cars only.',
      );
      expect(_text(tester, 'trip.total.value'), 'Not available');
      expect(
        _text(tester, 'trip.total.reason'),
        'Waiting times are estimated for cars only.',
      );
      expect(_column(tester, 'total'), List.filled(4, 'Not available'));
      expect(find.byKey(const Key('trip.details')), findsNothing);
    });

    testWidgets('O5, S7 plan_status no_estimate (MADE-UP): the line that the '
        'plan was not saved, words for every missing value, the levels that '
        'exist, no caption and no link to a plan', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _planOf(_noEstimateBody()));
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(
        _text(tester, 'trip.noEstimate'),
        'No estimate for this time. The plan was not saved.',
      );
      // The requested time has neither minutes nor a level: words.
      expect(_inner(tester, 'trip.leg.WOODLANDS.figure'), 'No estimate');
      expect(
        _text(tester, 'trip.leg.WOODLANDS.sub'),
        'No estimate: no forecast has been stored yet',
      );
      expect(_inner(tester, 'trip.leg.JB_CIQ.figure'), 'No estimate');
      expect(_text(tester, 'trip.total.value'), 'Not available');
      expect(
        _text(tester, 'trip.total.reason'),
        'A checkpoint has no current forecast.',
      );
      // The table: words for the first row, the levels that exist below.
      expect(_column(tester, 'first'), [
        'No estimate',
        'Heavy',
        'Moderate',
        'Moderate',
      ]);
      expect(_column(tester, 'total'), List.filled(4, 'Not available'));
      // FD-11: reason no_estimate gives no caption and no mark.
      expect(find.byKey(const Key('trip.best')), findsNothing);
      expect(_bestRows(tester), isEmpty);
      // Nothing was stored: no link and no "saved" line.
      expect(find.byKey(const Key('trip.details')), findsNothing);
      expect(find.byKey(const Key('trip.savedAsCar')), findsNothing);
      // Rule: a missing value is words, never 0, never a dash and never an
      // invented number.
      final texts = _allTexts(tester);
      expect(texts.where(_minutes.hasMatch), isEmpty);
      expect(
        texts.where((t) => RegExp(r'^[0-9.,]+$').hasMatch(t.trim())),
        isEmpty,
      );
      expect(texts.where((t) => t.trim() == '-' || t.contains('—')), isEmpty);
      expectNoDemoNotice(tester);
    });

    testWidgets('O5 empty database (MADE-UP): every cell reads "No estimate" '
        'or "Not available"; nothing looks like a figure', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _planOf(_emptyDatabaseBody()));
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(find.byKey(const Key('trip.noEstimate')), findsOneWidget);
      expect(_column(tester, 'first'), List.filled(4, 'No estimate'));
      expect(_column(tester, 'second'), List.filled(4, 'No estimate'));
      expect(_column(tester, 'total'), List.filled(4, 'Not available'));
      expect(_inner(tester, 'trip.leg.WOODLANDS.figure'), 'No estimate');
      expect(_inner(tester, 'trip.leg.JB_CIQ.figure'), 'No estimate');
      // The notes are opened, so the checks below read them too.
      await _tapNotes(tester);
      expect(find.byKey(const Key('trip.patternNote')), findsNothing);
      expect(find.byKey(const Key('trip.journeyNote')), findsOneWidget);
      final texts = _textsIn(tester, 'trip.answer');
      expect(texts.where(_minutes.hasMatch), isEmpty);
      for (final level in const ['Low', 'Moderate', 'Heavy', 'Severe']) {
        expect(texts, isNot(contains(level)));
      }
      expect(texts.where((t) => t.trim() == '0' || t.trim() == '-'), isEmpty);
    });
  });

  group('states', () {
    testWidgets('slow network, first request: the button is disabled with a '
        'spinner, placeholders stand for the answer, no text looks like data', (
      tester,
    ) async {
      final pending = Completer<Fetched<JourneyPlan>>();
      when(() => apis.journey.plan(any())).thenAnswer((_) => pending.future);
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(_submitButton(tester).onPressed, isNull);
      expect(find.byKey(const Key('trip.submit.busy')), findsOneWidget);
      expect(find.byKey(const Key('trip.loading')), findsOneWidget);
      expect(find.byKey(const Key('trip.answer')), findsNothing);
      expect(find.byKey(const Key('trip.empty')), findsNothing);
      final texts = _allTexts(tester);
      expect(texts.where(_minutes.hasMatch), isEmpty);
      for (final word in const [
        'Low',
        'Moderate',
        'Heavy',
        'Severe',
        'Not available',
        'No estimate',
      ]) {
        expect(texts, isNot(contains(word)));
      }
      // A second press while the request runs sends nothing.
      await tester.tap(
        find.byKey(const Key('trip.submit')),
        warnIfMissed: false,
      );
      await _frames(tester, 2);
      verify(() => apis.journey.plan(any())).called(1);

      pending.complete(_plan(kJourneyPlanReal));
      await _frames(tester, 3);
      expect(find.byKey(const Key('trip.loading')), findsNothing);
      expect(find.byKey(const Key('trip.submit.busy')), findsNothing);
      expect(_submitButton(tester).onPressed, isNotNull);
      expect(find.byKey(const Key('trip.answer')), findsOneWidget);
    });

    testWidgets('slow network, second request for the SAME journey: the old '
        'answer stays, dimmed, with the notice; then the new answer shows', (
      tester,
    ) async {
      final second = Completer<Fetched<JourneyPlan>>();
      var calls = 0;
      when(() => apis.journey.plan(any())).thenAnswer((_) {
        calls++;
        return calls == 1
            ? Future.value(_plan(kJourneyPlanDemo))
            : second.future;
      });
      await _pumpPlanner(tester, apis);
      await _submit(tester);
      expect(find.byKey(const Key('trip.answerDimmed')), findsNothing);

      await _submit(tester);

      expect(find.byKey(const Key('trip.submit.busy')), findsOneWidget);
      expect(
        tester
            .widget<Opacity>(find.byKey(const Key('trip.answerDimmed')))
            .opacity,
        lessThan(1),
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('trip.answerDimmed')),
          matching: find.byKey(const Key('trip.answer')),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('trip.loading')), findsNothing);
      // Demonstration figures are still on screen, so the notice stays.
      expectDemoNoticePinned(tester);

      second.complete(_plan(kJourneyPlanReal));
      await _frames(tester, 3);
      expect(find.byKey(const Key('trip.answerDimmed')), findsNothing);
      expect(_inner(tester, 'trip.leg.WOODLANDS.figure'), 'Heavy');
      expectNoDemoNotice(tester);
    });

    testWidgets('slow network after a dropdown change: the answer of the '
        'OTHER journey is not kept, not even dimmed', (tester) async {
      final second = Completer<Fetched<JourneyPlan>>();
      var calls = 0;
      when(() => apis.journey.plan(any())).thenAnswer((_) {
        calls++;
        return calls == 1
            ? Future.value(_plan(kJourneyPlanDemo))
            : second.future;
      });
      await _pumpPlanner(tester, apis);
      await _submit(tester);
      expect(find.byKey(const Key('trip.leg.WOODLANDS')), findsOneWidget);

      await _reveal(tester, 'journey.change');
      await tester.tap(find.byKey(const Key('journey.change')));
      await _frames(tester, 2);
      await _choose(tester, 'journey.sg', 'Tuas');
      await _submit(tester);

      expect(find.byKey(const Key('trip.submit.busy')), findsOneWidget);
      expect(find.byKey(const Key('trip.answer')), findsNothing);
      expect(find.byKey(const Key('trip.answerDimmed')), findsNothing);
      expect(find.byKey(const Key('trip.leg.WOODLANDS')), findsNothing);
      expect(find.byKey(const Key('trip.loading')), findsOneWidget);
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      expectNoDemoNotice(tester);

      second.complete(
        _planOf(journeyVariant(kJourneyPlanDemo, crossing: 'SECOND_LINK')),
      );
      await _frames(tester, 3);
      expect(find.byKey(const Key('trip.leg.TUAS')), findsOneWidget);
      expect(find.byKey(const Key('trip.leg.WOODLANDS')), findsNothing);
    });

    testWidgets('dropdown change without a press: the figures of the stored '
        'journey go at once, nothing is sent or stored; back on the old '
        'choice they show again', (tester) async {
      _answerEveryRequest(apis);
      final store = _stored();
      await _pumpPlanner(tester, apis, keyValues: store);
      await _submit(tester);
      expect(_inner(tester, 'trip.leg.WOODLANDS.figure'), '22.4 min');
      clearInteractions(apis.journey);

      await _reveal(tester, 'journey.change');
      await tester.tap(find.byKey(const Key('journey.change')));
      await _frames(tester, 2);
      await _choose(tester, 'journey.mode', 'Motorcycle');

      // Rule: car values never stand under "Motorcycle".
      expect(find.byKey(const Key('trip.answer')), findsNothing);
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      expect(find.byKey(const Key('trip.details')), findsNothing);
      expect(find.byKey(const Key('trip.empty')), findsOneWidget);
      expectNoDemoNotice(tester);
      // The dropdowns change the draft only.
      verifyNever(() => apis.journey.plan(any()));
      expect(store.values[kJourneySelectionKey], 'car|SG_TO_MY|CAUSEWAY');
      expect(
        _container(tester).read(journeySelectionProvider)!.value,
        kDefaultJourneySelection,
      );

      await _choose(tester, 'journey.mode', 'Car');
      expect(_inner(tester, 'trip.leg.WOODLANDS.figure'), '22.4 min');
    });

    testWidgets('selection changed on another tab: the draft follows, the '
        'answer of the other journey goes and nothing is sent', (tester) async {
      _answerEveryRequest(apis);
      await _pumpPlanner(tester, apis);
      await _submit(tester);
      expect(find.byKey(const Key('trip.answer')), findsOneWidget);
      clearInteractions(apis.journey);

      unawaited(
        _container(tester)
            .read(journeySelectionProvider.notifier)
            .set(
              const JourneySelection(
                travelMode: 'bus',
                direction: 'MY_TO_SG',
                crossing: 'SECOND_LINK',
              ),
            ),
      );
      await _frames(tester, 2);

      expect(
        _text(tester, 'journey.summary'),
        'Bus, Malaysia to Singapore, KSAB and Tuas',
      );
      expect(find.byKey(const Key('trip.answer')), findsNothing);
      expect(find.byKey(const Key('trip.empty')), findsOneWidget);
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      expectNoDemoNotice(tester);
      // A plan is stored by the server: it is never requested on its own.
      verifyNever(() => apis.journey.plan(any()));

      await _submit(tester);
      expect(_sentRequests(apis), [
        {
          'crossing': 'SECOND_LINK',
          'direction': 'MY_TO_SG',
          'travel_mode': 'bus',
          'departure_time': null,
        },
      ]);
    });

    testWidgets('selection changed on another tab while a request runs: its '
        'answer is dropped when it arrives', (tester) async {
      final pending = Completer<Fetched<JourneyPlan>>();
      when(() => apis.journey.plan(any())).thenAnswer((_) => pending.future);
      await _pumpPlanner(tester, apis);
      await _submit(tester);
      expect(find.byKey(const Key('trip.submit.busy')), findsOneWidget);

      unawaited(
        _container(tester)
            .read(journeySelectionProvider.notifier)
            .set(
              const JourneySelection(
                travelMode: 'car',
                direction: 'SG_TO_MY',
                crossing: 'SECOND_LINK',
              ),
            ),
      );
      await _frames(tester, 2);
      expect(find.byKey(const Key('trip.submit.busy')), findsNothing);
      expect(_submitButton(tester).onPressed, isNotNull);

      pending.complete(_plan(kJourneyPlanDemo));
      await _frames(tester, 3);
      expect(find.byKey(const Key('trip.answer')), findsNothing);
      expect(find.byKey(const Key('trip.leg.WOODLANDS')), findsNothing);
      expect(find.byKey(const Key('trip.empty')), findsOneWidget);
      expectNoDemoNotice(tester);
    });

    testWidgets('2.0 selection rule: an answer whose echoed journey differs '
        'from the request is not shown', (tester) async {
      // The request is for Woodlands and BSI; the MADE-UP answer names Tuas.
      when(() => apis.journey.plan(any())).thenAnswer(
        (_) async =>
            _planOf(journeyVariant(kJourneyPlanDemo, crossing: 'SECOND_LINK')),
      );
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(find.byKey(const Key('trip.answer')), findsNothing);
      expect(find.byKey(const Key('trip.leg.TUAS')), findsNothing);
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      expect(
        find.descendant(
          of: find.byKey(const Key('trip.error')),
          matching: find.text('The server sent an answer the app cannot read.'),
        ),
        findsOneWidget,
      );
      expectNoDemoNotice(tester);
    });

    testWidgets('API disconnection: the error state with its text; Try again '
        'sends the same request again', (tester) async {
      var calls = 0;
      when(() => apis.journey.plan(any())).thenAnswer((_) {
        calls++;
        return calls == 1
            ? Future<Fetched<JourneyPlan>>.error(kNetworkError)
            : Future.value(_plan(kJourneyPlanReal));
      });
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(
        find.descendant(
          of: find.byKey(const Key('trip.error')),
          matching: find.text(_networkText),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('trip.answer')), findsNothing);
      expect(find.byKey(const Key('trip.empty')), findsNothing);
      // The form stays usable.
      expect(_submitButton(tester).onPressed, isNotNull);
      expect(
        find.descendant(
          of: find.byKey(const Key('state.retry')),
          matching: find.text('Try again'),
        ),
        findsOneWidget,
      );

      await _reveal(tester, 'state.retry');
      await tester.tap(find.byKey(const Key('state.retry')));
      await _frames(tester, 3);

      expect(find.byKey(const Key('trip.error')), findsNothing);
      expect(find.byKey(const Key('trip.answer')), findsOneWidget);
      final sent = _sentRequests(apis);
      expect(sent, hasLength(2));
      expect(sent[1], sent[0]);
    });

    testWidgets('API disconnection after an answer: the error replaces the '
        'answer; no old figures and no notice stay', (tester) async {
      var calls = 0;
      when(() => apis.journey.plan(any())).thenAnswer((_) {
        calls++;
        return calls == 1
            ? Future.value(_plan(kJourneyPlanDemo))
            : Future<Fetched<JourneyPlan>>.error(kNetworkError);
      });
      await _pumpPlanner(tester, apis);
      await _submit(tester);
      expectDemoNoticePinned(tester);

      await _submit(tester);

      expect(find.byKey(const Key('trip.error')), findsOneWidget);
      expect(find.byKey(const Key('trip.answer')), findsNothing);
      expect(_allTexts(tester).where(_minutes.hasMatch), isEmpty);
      expect(find.byKey(const Key('trip.details')), findsNothing);
      expectNoDemoNotice(tester);
    });

    testWidgets('HTTP 429: "Daily limit reached. Try again tomorrow." and no '
        'Try again button', (tester) async {
      when(() => apis.journey.plan(any())).thenAnswer(
        (_) => Future<Fetched<JourneyPlan>>.error(
          const AppError(
            kind: AppErrorKind.api,
            code: 'daily_limit_reached',
            statusCode: 429,
          ),
        ),
      );
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(
        _text(tester, 'trip.limit'),
        'Daily limit reached. Try again tomorrow.',
      );
      // The same request would fail the same way today.
      expect(find.byKey(const Key('state.retry')), findsNothing);
      expect(find.byKey(const Key('trip.error')), findsNothing);
      expect(find.byKey(const Key('trip.answer')), findsNothing);
    });

    testWidgets('HTTP 422 time error: the API\'s sentence about the time '
        'stands under the button', (tester) async {
      // The saved error body of the planner's refusal of a past time.
      final body =
          sampleBody('SYNTHETIC_DEMO__err_planner_past_departure_422')['error']
              as Map<String, dynamic>;
      final error = AppError(
        kind: AppErrorKind.api,
        code: body['code'] as String,
        statusCode: 422,
        message: body['message'] as String,
        details: [
          for (final detail in body['details'] as List<dynamic>)
            ErrorDetail.fromJson(detail as Map<String, dynamic>),
        ],
      );
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) => Future<Fetched<JourneyPlan>>.error(error));
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(
        _text(tester, 'trip.timeError'),
        'Some values are not valid: departure_time must not be more than 5 '
        'minutes in the past',
      );
      // The backend's own message is never shown.
      expect(find.text('The request is not valid.'), findsNothing);
      expect(find.byKey(const Key('trip.error')), findsNothing);
      expect(find.byKey(const Key('state.retry')), findsNothing);
      expect(find.byKey(const Key('trip.answer')), findsNothing);
      expect(_submitButton(tester).onPressed, isNotNull);

      // R23: the API's sentence was about the time that was sent. It goes
      // when the time is set again, without another request.
      await _reveal(tester, 'trip.time.now');
      await tester.tap(find.byKey(const Key('trip.time.now')));
      await _frames(tester, 2);
      expect(find.byKey(const Key('trip.timeError')), findsNothing);
      expect(find.byKey(const Key('trip.empty')), findsOneWidget);
      verify(() => apis.journey.plan(any())).called(1);
    });

    testWidgets('a 422 that names another field (MADE-UP) is an error state '
        'without Try again, not a time error', (tester) async {
      when(() => apis.journey.plan(any())).thenAnswer(
        (_) => Future<Fetched<JourneyPlan>>.error(
          const AppError(
            kind: AppErrorKind.api,
            code: 'validation_error',
            statusCode: 422,
            details: [
              ErrorDetail(
                loc: ['body', 'crossing'],
                msg: 'MADE-UP field problem',
                type: 'enum',
              ),
            ],
          ),
        ),
      );
      await _pumpPlanner(tester, apis);
      await _submit(tester);

      expect(find.byKey(const Key('trip.timeError')), findsNothing);
      expect(find.byKey(const Key('trip.error')), findsOneWidget);
      expect(find.byKey(const Key('state.retry')), findsNothing);
    });

    testWidgets('PL9-3a (the old form\'s rule): an answer kept on screen for '
        'more than 15 minutes is marked as possibly out of date', (
      tester,
    ) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanReal));
      final clock = await _pumpPlanner(tester, apis);
      await _submit(tester);
      expect(find.byKey(const Key('trip.answerOld')), findsNothing);

      clock.advance(const Duration(minutes: 14));
      await tester.pump(const Duration(minutes: 1));
      expect(find.byKey(const Key('trip.answerOld')), findsNothing);

      clock.advance(const Duration(minutes: 2));
      await tester.pump(const Duration(minutes: 1));
      expect(
        find.descendant(
          of: find.byKey(const Key('trip.answerOld')),
          matching: find.text(
            'This answer was received at Wed 9 Dec 14:05 and may no longer '
            'be current. Press Calculate Journey for a new one.',
          ),
        ),
        findsOneWidget,
      );
      // The answer itself is still there.
      expect(find.byKey(const Key('trip.answer')), findsOneWidget);
    });

    testWidgets('2.7: About these figures opens the sheet for the Planner, '
        'with the demonstration statement only while demo data is shown', (
      tester,
    ) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanDemo));
      await _pumpPlanner(tester, apis);

      await _reveal(tester, 'trip.about');
      await tester.tap(find.byKey(const Key('trip.about')));
      await _frames(tester);
      var sheet = tester.widget<AboutFiguresSheet>(
        find.byType(AboutFiguresSheet),
      );
      expect(sheet.topic, AboutTopic.planner);
      expect(sheet.demo, isFalse);
      expect(find.byKey(const Key('about.sheet')), findsOneWidget);
      expect(tester.takeException(), isNull);
      // Close the sheet.
      await tester.tapAt(const Offset(10, 10));
      await _frames(tester);
      expect(find.byType(AboutFiguresSheet), findsNothing);

      await _submit(tester);
      await _reveal(tester, 'trip.about');
      await tester.tap(find.byKey(const Key('trip.about')));
      await _frames(tester);
      sheet = tester.widget<AboutFiguresSheet>(find.byType(AboutFiguresSheet));
      expect(sheet.topic, AboutTopic.planner);
      expect(sheet.demo, isTrue);
      expect(tester.takeException(), isNull);
    });
  });

  group('the pinned demonstration notice', () {
    testWidgets('demo answer at 360 x 640: the notice stays fixed when the '
        'list is scrolled to About these figures and back', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanDemo));
      await _pumpPlanner(tester, apis, size: const Size(360, 640));
      expectNoDemoNotice(tester);
      await _submit(tester);

      await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: find.byKey(const Key('trip.about')),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('a real answer (MADE-UP levels): no notice, at the top and at '
        'the end of the list', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanReal));
      await _pumpPlanner(tester, apis, size: const Size(360, 640));
      await _submit(tester);

      expectNoDemoNotice(tester);
      await scrollListToEnd(tester);
      expectNoDemoNotice(tester);
    });
  });

  group('small screens: no overflow', () {
    for (final size in const [Size(360, 740), Size(320, 568)]) {
      final name = '${size.width.round()} x ${size.height.round()}';

      testWidgets('$name: the expanded form of a first run and the hint', (
        tester,
      ) async {
        await _pumpPlanner(
          tester,
          apis,
          size: size,
          keyValues: MemoryKeyValueStore(),
        );
        expect(find.byKey(const Key('journey.direction')), findsOneWidget);
        await _expectNoOverflow(tester);
      });

      testWidgets('$name: the placeholders of a slow network', (tester) async {
        final pending = Completer<Fetched<JourneyPlan>>();
        when(() => apis.journey.plan(any())).thenAnswer((_) => pending.future);
        await _pumpPlanner(tester, apis, size: size);
        await _submit(tester);
        expect(find.byKey(const Key('trip.loading')), findsOneWidget);
        await _expectNoOverflow(tester);
      });

      testWidgets('$name: the error state and the daily-limit text', (
        tester,
      ) async {
        var calls = 0;
        when(() => apis.journey.plan(any())).thenAnswer((_) {
          calls++;
          return Future<Fetched<JourneyPlan>>.error(
            calls == 1
                ? kNetworkError
                : const AppError(
                    kind: AppErrorKind.api,
                    code: 'daily_limit_reached',
                    statusCode: 429,
                  ),
          );
        });
        await _pumpPlanner(tester, apis, size: size);
        await _submit(tester);
        expect(find.byKey(const Key('trip.error')), findsOneWidget);
        await _expectNoOverflow(tester);
        await _submit(tester);
        expect(find.byKey(const Key('trip.limit')), findsOneWidget);
        await _expectNoOverflow(tester);
      });

      for (final (label, body, selection) in [
        (
          'O1 the real answer (MADE-UP levels)',
          () => sampleBody(kJourneyPlanReal),
          'car|SG_TO_MY|CAUSEWAY',
        ),
        (
          'O1 the demonstration answer (MADE-UP minutes)',
          () => sampleBody(kJourneyPlanDemo),
          'car|SG_TO_MY|CAUSEWAY',
        ),
        (
          'O6 the pattern answer (MADE-UP)',
          () => sampleBody(kJourneyPlanPattern),
          'car|SG_TO_MY|CAUSEWAY',
        ),
        (
          'O2 the motorcycle answer (MADE-UP)',
          () => sampleBody(kJourneyPlanMotorcycleDemo),
          'motorcycle|MY_TO_SG|CAUSEWAY',
        ),
        (
          'O3 Tuas and KSAB (MADE-UP)',
          () => journeyVariant(kJourneyPlanDemo, crossing: 'SECOND_LINK'),
          'car|SG_TO_MY|SECOND_LINK',
        ),
        (
          'O4 motorcycle from KSAB (MADE-UP)',
          () => journeyVariant(
            kJourneyPlanMotorcycleDemo,
            crossing: 'SECOND_LINK',
          ),
          'motorcycle|MY_TO_SG|SECOND_LINK',
        ),
        ('O5 no estimate (MADE-UP)', _noEstimateBody, 'car|SG_TO_MY|CAUSEWAY'),
      ]) {
        testWidgets('$name: $label', (tester) async {
          when(() => apis.journey.plan(any()))
              .thenAnswer((_) async => _planOf(body()));
          await _pumpPlanner(
            tester,
            apis,
            size: size,
            keyValues: _stored(selection),
          );
          await _submit(tester);
          expect(find.byKey(const Key('trip.answer')), findsOneWidget);
          expect(find.byKey(const Key('trip.dep.3')), findsOneWidget);
          await _expectNoOverflow(tester);

          // L3: the row "About this estimate" opened, with the API's notes.
          await _tapNotes(tester);
          expect(find.byKey(const Key('trip.journeyNote')), findsOneWidget);
          await _expectNoOverflow(tester);

          // The expanded panel above an answer.
          await _reveal(tester, 'journey.change');
          await tester.tap(find.byKey(const Key('journey.change')));
          await _frames(tester, 2);
          expect(find.byKey(const Key('journey.mode')), findsOneWidget);
          await _expectNoOverflow(tester);
        });
      }
    }
  });

  // Keep this group LAST: it loads the real font for the rest of the file.
  group('with the app\'s real font', () {
    setUpAll(_loadInter);

    testWidgets('the real font is in use (its letters are not one em wide)', (
      tester,
    ) async {
      await _pumpPlanner(tester, apis, size: const Size(360, 740));
      // With the test font the 17 letters of the button are 238 dp wide.
      expect(
        tester.getSize(find.text('Calculate Journey')).width,
        lessThan(200),
      );
    });

    for (final size in const [Size(360, 740), Size(320, 568)]) {
      final name = '${size.width.round()} x ${size.height.round()}';
      for (final (label, body, selection) in [
        (
          'O1 the real answer (MADE-UP levels)',
          () => sampleBody(kJourneyPlanReal),
          'car|SG_TO_MY|CAUSEWAY',
        ),
        (
          'O1 the demonstration answer (MADE-UP minutes)',
          () => sampleBody(kJourneyPlanDemo),
          'car|SG_TO_MY|CAUSEWAY',
        ),
        (
          'O6 the pattern answer (MADE-UP)',
          () => sampleBody(kJourneyPlanPattern),
          'car|SG_TO_MY|CAUSEWAY',
        ),
        (
          'O4 motorcycle from KSAB (MADE-UP)',
          () => journeyVariant(
            kJourneyPlanMotorcycleDemo,
            crossing: 'SECOND_LINK',
          ),
          'motorcycle|MY_TO_SG|SECOND_LINK',
        ),
        ('O5 no estimate (MADE-UP)', _noEstimateBody, 'car|SG_TO_MY|CAUSEWAY'),
      ]) {
        testWidgets('$name, $label: no overflow, and no word of the table is '
            'broken in the middle', (tester) async {
          when(() => apis.journey.plan(any()))
              .thenAnswer((_) async => _planOf(body()));
          await _pumpPlanner(
            tester,
            apis,
            size: size,
            keyValues: _stored(selection),
          );
          await _submit(tester);

          expect(find.byKey(const Key('trip.dep.3')), findsOneWidget);
          expect(_brokenWords(tester, 'trip.later'), isEmpty);
          expect(_cutTexts(tester, 'trip.later'), isEmpty);
          await _expectNoOverflow(tester);
        });
      }
    }

    // The height budget of contract 2.4, measured with the real font. On
    // the phone: status bar 24, title bar 56, body 556, bottom bar 80 and
    // system navigation 24 (contract 2.0). The test view has no status bar
    // and no bottom bar: the title bar ends at 56 and the body may use
    // 556 dp below it, a pinned notice included.
    const firstScreenEnd = 56.0 + 556.0;

    testWidgets('2.4 height budget at 360 x 740, real answer (MADE-UP '
        'levels), folded panel: the form, the heading, the two cards and the '
        'total are on the first screen', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanReal));
      await _pumpPlanner(tester, apis, size: const Size(360, 740));
      await _submit(tester);

      expect(listPosition(tester).pixels, 0);
      expect(
        tester.getRect(find.byKey(const Key('trip.total'))).bottom,
        lessThanOrEqualTo(firstScreenEnd),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('2.4 height budget at 360 x 740, demonstration answer '
        '(MADE-UP), folded panel: under the pinned notice the form, the '
        'heading and the two cards are on the first screen and the total '
        'starts on it', (tester) async {
      when(() => apis.journey.plan(any()))
          .thenAnswer((_) async => _plan(kJourneyPlanDemo));
      await _pumpPlanner(tester, apis, size: const Size(360, 740));
      await _submit(tester);

      expectDemoNoticePinned(tester);
      expect(listPosition(tester).pixels, 0);
      expect(
        tester.getRect(find.byKey(const Key('trip.leg.WOODLANDS'))).bottom,
        lessThanOrEqualTo(firstScreenEnd),
      );
      expect(
        tester.getRect(find.byKey(const Key('trip.leg.JB_CIQ'))).bottom,
        lessThanOrEqualTo(firstScreenEnd),
      );
      // The 44 dp of the notice push the end of the total card below the
      // first screen (the two cards and the total card are higher than the
      // contract's proposed 170 and 88 dp). Its title is still on it.
      expect(
        tester.getRect(find.byKey(const Key('trip.total'))).top,
        lessThan(firstScreenEnd - 24),
      );
      expect(tester.takeException(), isNull);
    });
  });
}
