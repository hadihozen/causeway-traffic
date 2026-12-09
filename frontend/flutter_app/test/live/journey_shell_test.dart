// The three simple screens TOGETHER in the whole app (the real router and
// the real four-tab shell): Home, Analytics and Planner share one journey
// selection (docs/ui_simplify_proposal.md, sections 2.0, 2.1 and 5.3).
//
// One screen alone cannot show this. The tabs stay alive next to each other,
// so a change made on one tab must be the journey of the other two, and no
// figure of the earlier journey may stay on any of them.
//
// The owner's scenarios, each on all three tabs:
//   O1 Car, Singapore to Malaysia, Woodlands and BSI.
//   O2 Motorcycle, Malaysia to Singapore, Woodlands and BSI.
//   O3 Car, Singapore to Malaysia, Tuas and KSAB.
//   O4 Motorcycle, Malaysia to Singapore, Tuas and KSAB.
//   O5 insufficient data (words, never 0 and never an invented number).
//   O6 the forecast horizons now, +30, +60 and +120.
//   O7 analytics for the past 7 days.
// and the owner's other points in the whole app: small screens (360 x 740
// and 320 x 568), API disconnection, slow network, dropdown changes and
// navigation (four tabs, pushed pages, back).
//
// Inputs: MADEUP_SHAPE = hand-written journey answers in the shape of the
// contract (every value in them is MADE-UP; "real" and "demo" in their names
// say only which data_source they carry); a variant of one is MADE-UP too.
// None of them is a project result.

import 'package:causeway_traffic/core/journey.dart';
import 'package:causeway_traffic/features/analytics/waiting_analytics_screen.dart';
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/map/map_screen.dart';
import 'package:causeway_traffic/features/overview/overview_screen.dart';
import 'package:causeway_traffic/features/planner/journey_planner_screen.dart';
import 'package:causeway_traffic/features/predictions/predictions_screen.dart';
import 'package:causeway_traffic/features/settings/settings_screen.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/glass/glass_dropdown.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/demo_notice.dart';
import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

/// One of the owner's four journeys.
class _Journey {
  const _Journey(this.id, this.mode, this.direction, this.crossing, this.line);

  /// 'O1' to 'O4'.
  final String id;
  final String mode;
  final String direction;
  final String crossing;

  /// The folded selection line of the journey.
  final String line;

  String get stored => '$mode|$direction|$crossing';
  bool get isCar => mode == 'car';

  /// The two checkpoints in travel order.
  List<String> get codes => checkpointsInTravelOrder(crossing, direction);
}

const List<_Journey> _journeys = [
  _Journey(
    'O1',
    'car',
    'SG_TO_MY',
    'CAUSEWAY',
    'Car, Singapore to Malaysia, Woodlands and BSI',
  ),
  _Journey(
    'O2',
    'motorcycle',
    'MY_TO_SG',
    'CAUSEWAY',
    'Motorcycle, Malaysia to Singapore, BSI and Woodlands',
  ),
  _Journey(
    'O3',
    'car',
    'SG_TO_MY',
    'SECOND_LINK',
    'Car, Singapore to Malaysia, Tuas and KSAB',
  ),
  _Journey(
    'O4',
    'motorcycle',
    'MY_TO_SG',
    'SECOND_LINK',
    'Motorcycle, Malaysia to Singapore, KSAB and Tuas',
  ),
];

const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';

/// A figure in minutes, for example '16.6 min'.
final RegExp _minutesFigure = RegExp(r'\d+(\.\d+)?\s*min\b');

/// A percentage, for example '25%'.
final RegExp _percentFigure = RegExp(r'\d+\s*%');

/// A value of nought: '0 min', '0.0 min' or '0%'. A missing value is words.
final RegExp _noughtFigure = RegExp(r'(^|[^\d.])0(\.0)?\s*(min\b|%)');

/// The four level words. None may stand on a screen that has no answer yet.
const List<String> _levelWords = ['Low', 'Moderate', 'Heavy', 'Severe'];

/// Frames of 100 ms: they end a page change, a menu or a sheet (never
/// pumpAndSettle: a placeholder may move for ever, TST9-8).
Future<void> _frames(WidgetTester tester, [int count = 8]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Finder _key(String key) => find.byKey(Key(key));

/// The text of the Text widget with [key] that is on stage.
String _text(WidgetTester tester, String key) {
  final text = tester.widget<Text>(_key(key));
  return text.data ?? text.textSpan?.toPlainText() ?? '';
}

/// Every text on stage (the tabs that are not shown are off stage).
List<String> _textsOnStage(WidgetTester tester) => [
  for (final text in tester.widgetList<Text>(find.byType(Text)))
    text.data ?? text.textSpan?.toPlainText() ?? '',
];

Future<void> _openTab(WidgetTester tester, String key) async {
  await tester.tap(_key(key));
  await _frames(tester);
}

Future<void> _choose(WidgetTester tester, String key, String text) async {
  await tester.tap(_key(key));
  await _frames(tester, 5);
  await tester.tap(find.text(text).last);
  await _frames(tester, 5);
}

/// The vertical list of the screen on stage.
ScrollPosition _list(WidgetTester tester) => tester
    .stateList<ScrollableState>(find.byType(Scrollable))
    .firstWhere((state) => state.position.axis == Axis.vertical)
    .position;

/// Moves the list on stage to its end and back in steps, so every block is
/// laid out once.
Future<void> _scrollThrough(WidgetTester tester) async {
  final position = _list(tester);
  var guard = 0;
  while (position.pixels < position.maxScrollExtent && guard++ < 40) {
    position.jumpTo(
      (position.pixels + 200).clamp(0, position.maxScrollExtent).toDouble(),
    );
    await tester.pump();
  }
  position.jumpTo(0);
  await tester.pump();
}

Future<void> _submitPlan(WidgetTester tester) async {
  final submit = _key('trip.submit');
  await tester.ensureVisible(submit);
  await tester.pump();
  await tester.tap(submit);
  await _frames(tester);
}

/// MADE-UP answers for every journey call, retargeted to the journey asked
/// for. [demo] chooses the samples with data_source "synthetic".
void _stubJourney(TestApis apis, {required bool demo}) {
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
          demo ? kJourneyEstimateDemo : kJourneyEstimateReal,
          crossing: invocation.namedArguments[#crossing] as String,
          direction: invocation.namedArguments[#direction] as String,
          travelMode: invocation.namedArguments[#travelMode] as String,
        ),
      ),
      at: kJourneyNow,
    ),
  );
  when(() => apis.journey.context()).thenAnswer(
    (_) async => live(
      journeyContextSample(demo ? kJourneyContextDemo : kJourneyContextReal),
      at: kJourneyNow,
    ),
  );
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
          demo ? kJourneyWaitsObserved : kJourneyWaitsFallback,
          crossing: invocation.namedArguments[#crossing] as String,
          direction: invocation.namedArguments[#direction] as String,
          travelMode: invocation.namedArguments[#travelMode] as String,
        ),
      ),
      at: kJourneyNow,
    ),
  );
  when(() => apis.journey.plan(any())).thenAnswer((invocation) async {
    final request = invocation.positionalArguments.first as JourneyPlanRequest;
    return live(
      JourneyPlan.fromJson(
        journeyVariant(
          demo ? kJourneyPlanDemo : kJourneyPlanReal,
          crossing: request.crossing,
          direction: request.direction,
          travelMode: request.travelMode,
        ),
      ),
      at: kJourneyNow,
    );
  });
}

/// Every journey call fails as it does without a connection.
void _stubDisconnected(TestApis apis) {
  when(
    () => apis.journey.estimate(
      crossing: any(named: 'crossing'),
      direction: any(named: 'direction'),
      travelMode: any(named: 'travelMode'),
    ),
  ).thenAnswer((_) async => throw kNetworkError);
  when(() => apis.journey.context())
      .thenAnswer((_) async => throw kNetworkError);
  when(
    () => apis.journey.analytics(
      crossing: any(named: 'crossing'),
      direction: any(named: 'direction'),
      travelMode: any(named: 'travelMode'),
    ),
  ).thenAnswer((_) async => throw kNetworkError);
  when(() => apis.journey.plan(any()))
      .thenAnswer((_) async => throw kNetworkError);
}

int _estimateCalls(TestApis apis, _Journey journey) => verify(
  () => apis.journey.estimate(
    crossing: journey.crossing,
    direction: journey.direction,
    travelMode: journey.mode,
  ),
).callCount;

int _analyticsCalls(TestApis apis, _Journey journey) => verify(
  () => apis.journey.analytics(
    crossing: journey.crossing,
    direction: journey.direction,
    travelMode: journey.mode,
  ),
).callCount;

void main() {
  setUpAll(registerFallbacks);

  /// Pumps the whole app. [stored] is the saved selection (null: a first
  /// run, nothing saved).
  Future<MemoryKeyValueStore> pumpShell(
    WidgetTester tester,
    TestApis apis, {
    String? stored,
    Size size = const Size(360, 740),
  }) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    final store = MemoryKeyValueStore();
    if (stored != null) {
      store.values[kJourneySelectionKey] = stored;
    }
    await pumpApp(
      tester,
      apis: apis,
      clock: FakeClock(kJourneyNow),
      keyValues: store,
    );
    await _frames(tester);
    return store;
  }

  group('the owner\'s journeys on all three tabs (O1 to O4, O6, O7)', () {
    for (final journey in _journeys) {
      testWidgets('${journey.id} ${journey.line}: Home, Analytics and the '
          'Planner name this journey, ask the server for it and show its '
          'two checkpoints in travel order (demonstration data, MADE-UP)', (
        tester,
      ) async {
        final apis = TestApis();
        _stubJourney(apis, demo: true);
        await pumpShell(tester, apis, stored: journey.stored);
        final first = journey.codes[0];
        final second = journey.codes[1];

        // Home: the journey, its two cards in travel order, the total and
        // the chart with the four horizons (O6).
        expect(find.byType(HomeScreen), findsOneWidget);
        expect(_text(tester, 'journey.summary'), journey.line);
        expect(_estimateCalls(apis, journey), 1);
        expect(
          tester.getRect(_key('home.leg.$first')).left,
          lessThan(tester.getRect(_key('home.leg.$second')).left),
        );
        expect(_key('home.total'), findsOneWidget);
        expect(_key('home.chart'), findsOneWidget);
        if (journey.isCar) {
          // MADE-UP minutes of the sample at the camera checkpoint.
          expect(
            _text(
              tester,
              'home.leg.${sgCheckpointOf(journey.crossing)}.figure',
            ),
            '16.6 min',
          );
          expect(_text(tester, 'home.chart.title'), 'Waiting Time Forecast');
        } else {
          // A car value never appears for a motorcycle.
          expect(_textsOnStage(tester).where(_minutesFigure.hasMatch), isEmpty);
          expect(
            _text(tester, 'home.leg.${sgCheckpointOf(journey.crossing)}.sub'),
            'Wait: estimated for cars only',
          );
          expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
          expect(find.text('Waiting Time Forecast'), findsNothing);
        }
        // The Malaysian side never has minutes and never reads "Measured".
        final mySide = myCheckpointOf(journey.crossing);
        expect(
          find.descendant(
            of: _key('home.leg.$mySide'),
            matching: find.text('Measured'),
          ),
          findsNothing,
        );
        expect(_text(tester, 'home.total.value'), 'Not available');

        // Analytics (O7): the same journey, asked once, past 7 days.
        await _openTab(tester, 'nav.analytics');
        expect(find.byType(WaitingAnalyticsScreen), findsOneWidget);
        expect(_text(tester, 'journey.summary'), journey.line);
        expect(_analyticsCalls(apis, journey), 1);
        expect(
          _text(tester, 'waits.basis'),
          'Generated demonstration waiting times, past 7 days',
        );
        expect(
          _text(tester, 'waits.weekly.title'),
          'Average Waiting Time - Past 7 Days',
        );

        // Planner: the same journey; one press sends one request for it.
        await _openTab(tester, 'nav.planner');
        expect(find.byType(JourneyPlannerScreen), findsOneWidget);
        expect(_text(tester, 'journey.summary'), journey.line);
        verifyNever(() => apis.journey.plan(any()));
        await _submitPlan(tester);
        final sent =
            verify(() => apis.journey.plan(captureAny())).captured.single
                as JourneyPlanRequest;
        expect(sent.crossing, journey.crossing);
        expect(sent.direction, journey.direction);
        expect(sent.travelMode, journey.mode);
        expect(sent.departureTime, isNull);
        expect(
          tester.getRect(_key('trip.leg.$first')).left,
          lessThan(tester.getRect(_key('trip.leg.$second')).left),
        );
        expect(_text(tester, 'trip.total.value'), 'Not available');
        if (!journey.isCar) {
          expect(_textsOnStage(tester).where(_minutesFigure.hasMatch), isEmpty);
          expect(find.text('Best time'), findsNothing);
          expect(_key('trip.details'), findsNothing);
        }
        expect(find.text('Measured'), findsNothing);

        // Demonstration data: one pinned notice on stage on each tab.
        expectDemoNoticePinned(tester, wholeApp: true);
        await _openTab(tester, 'nav.analytics');
        expectDemoNoticePinned(tester, wholeApp: true);
        await _openTab(tester, 'nav.home');
        expectDemoNoticePinned(tester, wholeApp: true);
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('dropdown changes across the tabs (FB-17, S3)', () {
    const o1 = 'car|SG_TO_MY|CAUSEWAY';

    testWidgets('a journey changed in the "Change" sheet of Analytics is the '
        'journey of Home and of the Planner when their tabs are shown '
        'again; no figure of the earlier journey stays, and the Planner '
        'sends nothing on its own', (tester) async {
      final apis = TestApis();
      _stubJourney(apis, demo: true);
      final store = await pumpShell(tester, apis, stored: o1);
      expect(_key('home.leg.WOODLANDS'), findsOneWidget);

      // An answer of the first journey on the Planner.
      await _openTab(tester, 'nav.planner');
      await _submitPlan(tester);
      expect(_key('trip.leg.WOODLANDS'), findsOneWidget);
      verify(() => apis.journey.plan(any())).called(1);

      // Analytics: Change, Tuas (KSAB follows), Motorcycle, Apply.
      await _openTab(tester, 'nav.analytics');
      await tester.tap(_key('waits.change'));
      await _frames(tester, 5);
      await _choose(tester, 'journey.sg', 'Tuas');
      await _choose(tester, 'journey.mode', 'Motorcycle');
      // The draft is not the selection yet.
      expect(store.values[kJourneySelectionKey], o1);
      await tester.tap(_key('journey.check'));
      await _frames(tester);
      expect(
        store.values[kJourneySelectionKey],
        'motorcycle|SG_TO_MY|SECOND_LINK',
      );
      const line = 'Motorcycle, Singapore to Malaysia, Tuas and KSAB';
      expect(_text(tester, 'journey.summary'), line);
      verify(
        () => apis.journey.analytics(
          crossing: 'SECOND_LINK',
          direction: 'SG_TO_MY',
          travelMode: 'motorcycle',
        ),
      ).called(1);

      // The Planner: the new journey, the earlier answer is gone, and no
      // request was sent (each plan is stored and counted by the server).
      await _openTab(tester, 'nav.planner');
      expect(_text(tester, 'journey.summary'), line);
      expect(_key('trip.leg.WOODLANDS'), findsNothing);
      expect(_key('trip.leg.JB_CIQ'), findsNothing);
      expect(_key('trip.total'), findsNothing);
      expect(_key('trip.empty'), findsOneWidget);
      expect(_textsOnStage(tester).where(_minutesFigure.hasMatch), isEmpty);
      verifyNever(() => apis.journey.plan(any()));

      // Home: the new journey is asked once and shown; the Woodlands
      // minutes of the car are nowhere.
      await _openTab(tester, 'nav.home');
      expect(_text(tester, 'journey.summary'), line);
      verify(
        () => apis.journey.estimate(
          crossing: 'SECOND_LINK',
          direction: 'SG_TO_MY',
          travelMode: 'motorcycle',
        ),
      ).called(1);
      expect(_key('home.leg.WOODLANDS'), findsNothing);
      expect(_key('home.leg.JB_CIQ'), findsNothing);
      expect(_key('home.leg.TUAS'), findsOneWidget);
      expect(_key('home.leg.SECOND_LINK'), findsOneWidget);
      expect(_textsOnStage(tester).where(_minutesFigure.hasMatch), isEmpty);
      expect(
        _text(tester, 'home.total.reason'),
        'Waiting times are estimated for cars only.',
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('R22 the "Change" sheet of Analytics stays open while Home '
        'changes the journey: the sheet then shows the new journey, and '
        '"Apply" on it does not bring the earlier journey back', (
      tester,
    ) async {
      final apis = TestApis();
      _stubJourney(apis, demo: false);
      final store = await pumpShell(tester, apis, stored: o1);

      // Analytics: the sheet is open with the first journey as its draft.
      await _openTab(tester, 'nav.analytics');
      await tester.tap(_key('waits.change'));
      await _frames(tester, 5);
      expect(_key('waits.sheet'), findsOneWidget);
      expect(
        tester.widget<GlassDropdown<String>>(_key('journey.sg')).value,
        'WOODLANDS',
      );

      // The bottom bar is not covered by the sheet: Home changes the
      // journey to Tuas and KSAB.
      await _openTab(tester, 'nav.home');
      await tester.tap(_key('journey.change'));
      await _frames(tester, 4);
      await _choose(tester, 'journey.my', 'KSAB');
      await tester.tap(_key('journey.check'));
      await _frames(tester);
      expect(store.values[kJourneySelectionKey], 'car|SG_TO_MY|SECOND_LINK');

      // Back on Analytics the sheet is still open. Its draft is the new
      // journey (contract 2.1), not the one it was opened with.
      await _openTab(tester, 'nav.analytics');
      expect(_key('waits.sheet'), findsOneWidget);
      expect(
        tester.widget<GlassDropdown<String>>(_key('journey.sg')).value,
        'TUAS',
      );
      expect(
        tester.widget<GlassDropdown<String>>(_key('journey.my')).value,
        'SECOND_LINK',
      );

      // "Apply" on the untouched sheet: the journey of Home stays.
      await tester.tap(_key('journey.check'));
      await _frames(tester);
      expect(_key('waits.sheet'), findsNothing);
      expect(store.values[kJourneySelectionKey], 'car|SG_TO_MY|SECOND_LINK');
      const line = 'Car, Singapore to Malaysia, Tuas and KSAB';
      expect(_text(tester, 'journey.summary'), line);
      await _openTab(tester, 'nav.home');
      expect(_text(tester, 'journey.summary'), line);
      expect(_key('home.leg.TUAS'), findsOneWidget);
      expect(_key('home.leg.WOODLANDS'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('a journey changed on Home while the server cannot be reached '
        'gives the error panel on Home and on Analytics, never the cards of '
        'the earlier crossing; the Planner names the new journey', (
      tester,
    ) async {
      final apis = TestApis();
      _stubJourney(apis, demo: true);
      await pumpShell(tester, apis, stored: o1);
      // Analytics holds an answer of the first journey.
      await _openTab(tester, 'nav.analytics');
      expect(_key('waits.basis'), findsOneWidget);
      await _openTab(tester, 'nav.home');
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');

      // From now on no call gets through.
      _stubDisconnected(apis);
      await tester.tap(_key('journey.change'));
      await _frames(tester, 4);
      await _choose(tester, 'journey.my', 'KSAB');
      await tester.tap(_key('journey.check'));
      await _frames(tester);

      const line = 'Car, Singapore to Malaysia, Tuas and KSAB';
      expect(_text(tester, 'journey.summary'), line);
      expect(_key('home.estimateError'), findsOneWidget);
      expect(find.text(_networkText), findsOneWidget);
      expect(find.text('Try again'), findsOneWidget);
      // Not the Woodlands figures, also not as "old data".
      expect(_key('home.leg.WOODLANDS'), findsNothing);
      expect(_key('home.leg.JB_CIQ'), findsNothing);
      expect(_key('home.total'), findsNothing);
      expect(find.text('16.6 min'), findsNothing);
      expect(find.textContaining('Old data: the waiting-time'), findsNothing);

      await _openTab(tester, 'nav.analytics');
      expect(_text(tester, 'journey.summary'), line);
      expect(_key('waits.error'), findsOneWidget);
      expect(find.text('Try again'), findsOneWidget);
      expect(_key('waits.basis'), findsNothing);
      expect(_key('waits.weekly'), findsNothing);
      expect(_textsOnStage(tester).where(_minutesFigure.hasMatch), isEmpty);

      await _openTab(tester, 'nav.planner');
      expect(_text(tester, 'journey.summary'), line);
      expect(_key('trip.empty'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('L1 R0 Home in the whole app (demonstration data): the '
        'vehicle is changed in the dropdowns and the button is not pressed: '
        'no car minutes stand under "Motorcycle", also after a visit to '
        'another tab; the press loads the motorcycle journey', (tester) async {
      final apis = TestApis();
      _stubJourney(apis, demo: true);
      final store = await pumpShell(tester, apis, stored: o1);
      expect(_text(tester, 'home.leg.WOODLANDS.figure'), '16.6 min');
      expect(_text(tester, 'home.chart.title'), 'Waiting Time Forecast');

      await tester.tap(_key('journey.change'));
      await _frames(tester, 4);
      await _choose(tester, 'journey.mode', 'Motorcycle');

      void expectNoCarFigures() {
        expect(
          _text(tester, 'home.pendingSelection'),
          'Press Check Waiting Time to see this journey.',
        );
        expect(_key('home.leg.WOODLANDS'), findsNothing);
        expect(_key('home.leg.JB_CIQ'), findsNothing);
        expect(_key('home.total'), findsNothing);
        expect(_key('home.chart'), findsNothing);
        expect(find.text('Waiting Time Forecast'), findsNothing);
        expect(_textsOnStage(tester).where(_minutesFigure.hasMatch), isEmpty);
        for (final word in _levelWords) {
          expect(find.text(word), findsNothing, reason: word);
        }
      }

      // The panel reads "Motorcycle": nothing of the car answer is left.
      expect(
        find.descendant(
          of: _key('journey.mode'),
          matching: find.text('Motorcycle'),
        ),
        findsOneWidget,
      );
      expectNoCarFigures();
      expect(store.values[kJourneySelectionKey], o1);

      // The state lasts as long as the user leaves it: another tab and
      // back changes nothing.
      await _openTab(tester, 'nav.planner');
      await _openTab(tester, 'nav.home');
      expect(
        find.descendant(
          of: _key('journey.mode'),
          matching: find.text('Motorcycle'),
        ),
        findsOneWidget,
      );
      expectNoCarFigures();

      await tester.tap(_key('journey.check'));
      await _frames(tester);
      expect(
        store.values[kJourneySelectionKey],
        'motorcycle|SG_TO_MY|CAUSEWAY',
      );
      expect(
        _text(tester, 'journey.summary'),
        'Motorcycle, Singapore to Malaysia, Woodlands and BSI',
      );
      expect(_key('home.pendingSelection'), findsNothing);
      // The motorcycle answer: levels, no minutes, the cars-only words on
      // the card, the total and the chart.
      expect(_key('home.leg.WOODLANDS'), findsOneWidget);
      expect(_text(tester, 'home.leg.WOODLANDS.sub'), contains('cars only'));
      expect(
        _text(tester, 'home.total.reason'),
        'Waiting times are estimated for cars only.',
      );
      expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
      expect(
        _text(tester, 'home.chart.sub'),
        'Waiting times are estimated for cars only.',
      );
      expect(_textsOnStage(tester).where(_minutesFigure.hasMatch), isEmpty);
      expect(tester.takeException(), isNull);
    });

    testWidgets('the checkpoint dropdowns are one value on every tab: '
        'Woodlands sets BSI and KSAB sets Tuas in the Planner panel, and '
        '"Calculate Journey" makes it the journey of Home and Analytics', (
      tester,
    ) async {
      final apis = TestApis();
      _stubJourney(apis, demo: false);
      final store = await pumpShell(tester, apis, stored: o1);
      await _openTab(tester, 'nav.planner');
      await tester.tap(_key('journey.change'));
      await _frames(tester, 4);
      await _choose(tester, 'journey.my', 'KSAB');
      await _choose(tester, 'journey.direction', 'Malaysia to Singapore');
      // A draft only: nothing is saved before the button.
      expect(store.values[kJourneySelectionKey], o1);
      await _submitPlan(tester);
      expect(store.values[kJourneySelectionKey], 'car|MY_TO_SG|SECOND_LINK');
      const line = 'Car, Malaysia to Singapore, KSAB and Tuas';
      expect(_text(tester, 'journey.summary'), line);
      final sent =
          verify(() => apis.journey.plan(captureAny())).captured.single
              as JourneyPlanRequest;
      expect(sent.crossing, 'SECOND_LINK');
      expect(sent.direction, 'MY_TO_SG');
      expect(sent.travelMode, 'car');

      await _openTab(tester, 'nav.home');
      expect(_text(tester, 'journey.summary'), line);
      expect(_key('home.leg.WOODLANDS'), findsNothing);
      // Travel order from Malaysia: KSAB on the left.
      expect(
        tester.getRect(_key('home.leg.SECOND_LINK')).left,
        lessThan(tester.getRect(_key('home.leg.TUAS')).left),
      );
      await _openTab(tester, 'nav.analytics');
      expect(_text(tester, 'journey.summary'), line);
      verify(
        () => apis.journey.analytics(
          crossing: 'SECOND_LINK',
          direction: 'MY_TO_SG',
          travelMode: 'car',
        ),
      ).called(1);
      expect(tester.takeException(), isNull);
    });
  });

  group('missing data, failures and waiting (O5, S5)', () {
    testWidgets('O5 insufficient data on all three tabs (real data, MADE-UP '
        'levels, no waiting time anywhere): words such as "No estimate '
        'yet" and "Not available", never 0 and never minutes', (tester) async {
      final apis = TestApis();
      _stubJourney(apis, demo: false);
      await pumpShell(tester, apis, stored: 'car|SG_TO_MY|CAUSEWAY');

      // [chartAxis]: the percentage chart of Analytics has an axis that
      // starts at 0; that 0 is a tick of the axis, not a value.
      void expectNoInventedFigure({bool chartAxis = false}) {
        final texts = _textsOnStage(tester);
        expect(texts.where(_minutesFigure.hasMatch), isEmpty);
        expect(texts.where(_noughtFigure.hasMatch), isEmpty);
        if (!chartAxis) {
          expect(texts, isNot(contains('0')));
        }
        expect(texts, isNot(contains('-')));
      }

      // Home: levels in place of minutes.
      expect(_text(tester, 'home.leg.WOODLANDS.sub'), 'Wait: no estimate yet');
      expect(_text(tester, 'home.leg.JB_CIQ.sub'), 'No estimate yet');
      expect(_text(tester, 'home.total.value'), 'Not available');
      expect(
        _text(tester, 'home.total.reason'),
        'No waiting-time estimate for the Malaysian side yet.',
      );
      expect(_text(tester, 'home.chart.title'), 'Congestion Forecast');
      expect(_text(tester, 'home.chart.sub'), 'No waiting-time estimate yet');
      expect(find.textContaining('Waiting Time Forecast'), findsNothing);
      expectNoInventedFigure();
      expectNoDemoNotice(tester, wholeApp: true);

      // Analytics: the level fallback, no title with "Waiting Time".
      await _openTab(tester, 'nav.analytics');
      expect(
        _text(tester, 'waits.basis'),
        'Not enough waiting times recorded yet. Showing congestion levels '
        'from the cameras.',
      );
      expect(
        _text(tester, 'waits.weekly.title'),
        'Heavy or Severe Congestion - Past 7 Days',
      );
      await _scrollThrough(tester);
      expect(find.textContaining('Waiting Time'), findsNothing);
      expectNoInventedFigure(chartAxis: true);

      // Planner: levels and "Not available".
      await _openTab(tester, 'nav.planner');
      await _submitPlan(tester);
      expect(_text(tester, 'trip.total.value'), 'Not available');
      for (var n = 0; n < 4; n++) {
        expect(_text(tester, 'trip.dep.$n.total'), 'Not available');
      }
      expectNoInventedFigure();
      expect(tester.takeException(), isNull);
    });

    testWidgets('API disconnection on all three tabs: each shows its error '
        'with "Try again" and no figure; "Try again" asks the server again '
        'and the figures appear when it answers', (tester) async {
      final apis = TestApis();
      _stubDisconnected(apis);
      await pumpShell(tester, apis, stored: 'car|SG_TO_MY|CAUSEWAY');
      const o1 = _Journey('O1', 'car', 'SG_TO_MY', 'CAUSEWAY', '');

      // Home: the error panel in place of the cards, the total and the
      // chart; the weather line says so; the panel stays usable.
      expect(_key('home.estimateError'), findsOneWidget);
      expect(find.text(_networkText), findsOneWidget);
      expect(find.text('Try again'), findsOneWidget);
      expect(
        _text(tester, 'home.contextError'),
        'Weather and holidays: not available',
      );
      expect(_key('home.leg.WOODLANDS'), findsNothing);
      expect(_key('home.total'), findsNothing);
      expect(_key('home.chart'), findsNothing);
      expect(_key('journey.change'), findsOneWidget);
      expect(_estimateCalls(apis, o1), 1);

      // Analytics.
      await _openTab(tester, 'nav.analytics');
      expect(_key('waits.error'), findsOneWidget);
      expect(find.text(_networkText), findsOneWidget);
      expect(find.text('Try again'), findsOneWidget);
      expect(_key('waits.summary.today'), findsNothing);
      expect(_analyticsCalls(apis, o1), 1);

      // Planner: nothing is sent before the button; then the error.
      await _openTab(tester, 'nav.planner');
      expect(_key('trip.empty'), findsOneWidget);
      await _submitPlan(tester);
      expect(_key('trip.error'), findsOneWidget);
      expect(find.text(_networkText), findsOneWidget);
      expect(find.text('Try again'), findsOneWidget);
      expect(_key('trip.total'), findsNothing);
      for (final texts in [_textsOnStage(tester)]) {
        expect(texts.where(_minutesFigure.hasMatch), isEmpty);
        expect(texts.where(_percentFigure.hasMatch), isEmpty);
      }

      // The connection is back: "Try again" on each tab loads the figures.
      _stubJourney(apis, demo: false);
      await tester.tap(find.text('Try again'));
      await _frames(tester);
      expect(_key('trip.error'), findsNothing);
      expect(_key('trip.total'), findsOneWidget);

      await _openTab(tester, 'nav.analytics');
      await tester.tap(find.text('Try again'));
      await _frames(tester);
      expect(_key('waits.error'), findsNothing);
      expect(_key('waits.summary.today'), findsOneWidget);
      expect(_analyticsCalls(apis, o1), 1);

      // Home refreshed once when its tab was shown again.
      await _openTab(tester, 'nav.home');
      expect(_key('home.estimateError'), findsNothing);
      expect(_key('home.leg.WOODLANDS'), findsOneWidget);
      expect(_key('home.context'), findsOneWidget);
      expect(_estimateCalls(apis, o1), 1);
      expect(tester.takeException(), isNull);
    });

    testWidgets('slow network on all three tabs: placeholders in place of '
        'every block, and no text that looks like data (no minutes, no '
        'percentage, no level word)', (tester) async {
      // The mocks answer nothing: every call stays pending.
      final apis = TestApis();
      await pumpShell(tester, apis, stored: 'car|SG_TO_MY|CAUSEWAY');

      void expectNoDataLikeText() {
        final texts = _textsOnStage(tester);
        expect(texts.where(_minutesFigure.hasMatch), isEmpty);
        expect(texts.where(_percentFigure.hasMatch), isEmpty);
        for (final word in _levelWords) {
          expect(texts, isNot(contains(word)));
        }
        expect(find.text('Not available'), findsNothing);
        expect(find.text('No data'), findsNothing);
      }

      expect(_key('home.loading'), findsOneWidget);
      expect(_key('home.context.loading'), findsOneWidget);
      expect(
        find.descendant(
          of: _key('home.loading'),
          matching: find.byType(SkeletonBox),
        ),
        findsWidgets,
      );
      expect(_key('home.estimateError'), findsNothing);
      // The journey itself is known (it is stored on the phone).
      expect(
        _text(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Woodlands and BSI',
      );
      expectNoDataLikeText();

      await _openTab(tester, 'nav.analytics');
      expect(_key('waits.loading'), findsOneWidget);
      expect(_key('waits.error'), findsNothing);
      expectNoDataLikeText();

      await _openTab(tester, 'nav.planner');
      await _submitPlan(tester);
      expect(_key('trip.loading'), findsOneWidget);
      expect(_key('trip.submit.busy'), findsOneWidget);
      expect(_key('trip.error'), findsNothing);
      expectNoDataLikeText();
      // The button is disabled while the request runs: a second press
      // sends nothing.
      await tester.tap(_key('trip.submit'), warnIfMissed: false);
      await tester.pump();
      verify(() => apis.journey.plan(any())).called(1);
      expect(tester.takeException(), isNull);
    });
  });

  group('small screens in the whole app', () {
    for (final size in const [Size(360, 740), Size(320, 568)]) {
      final name = '${size.width.toInt()} x ${size.height.toInt()}';
      for (final demo in const [false, true]) {
        final data = demo
            ? 'demonstration data (O1, MADE-UP minutes)'
            : 'real data (O5, MADE-UP levels only)';
        testWidgets('small screen $name, $data: Home, Analytics and the '
            'Planner with an answer scroll from the top to the end above '
            'the bottom bar without an overflow', (tester) async {
          final apis = TestApis();
          _stubJourney(apis, demo: demo);
          await pumpShell(
            tester,
            apis,
            stored: 'car|SG_TO_MY|SECOND_LINK',
            size: size,
          );
          expect(find.byType(NavigationBar), findsOneWidget);
          expect(_key('home.leg.TUAS'), findsOneWidget);
          await _scrollThrough(tester);
          expect(tester.takeException(), isNull, reason: 'Home');

          await _openTab(tester, 'nav.analytics');
          expect(_key('waits.basis'), findsOneWidget);
          await _scrollThrough(tester);
          expect(tester.takeException(), isNull, reason: 'Analytics');

          await _openTab(tester, 'nav.planner');
          await _submitPlan(tester);
          expect(_key('trip.later'), findsOneWidget);
          await _scrollThrough(tester);
          expect(tester.takeException(), isNull, reason: 'Planner');

          await _openTab(tester, 'nav.profile');
          expect(find.byType(SettingsScreen), findsOneWidget);
          expect(tester.takeException(), isNull, reason: 'Profile');
        });
      }

      testWidgets('small screen $name, a first run (nothing stored): the '
          'expanded panel of Home and of the Planner and the "Change" sheet '
          'of Analytics show without an overflow', (tester) async {
        final apis = TestApis();
        _stubJourney(apis, demo: true);
        await pumpShell(tester, apis, size: size);
        // First run: the four dropdowns, the fixed default journey.
        expect(_key('journey.mode'), findsOneWidget);
        expect(_key('journey.check'), findsOneWidget);
        await _scrollThrough(tester);
        expect(tester.takeException(), isNull, reason: 'Home');

        await _openTab(tester, 'nav.planner');
        expect(_key('journey.mode'), findsOneWidget);
        await _scrollThrough(tester);
        expect(tester.takeException(), isNull, reason: 'Planner');

        await _openTab(tester, 'nav.analytics');
        await tester.tap(_key('waits.change'));
        await _frames(tester, 5);
        expect(_key('waits.sheet'), findsOneWidget);
        expect(tester.takeException(), isNull, reason: 'Analytics sheet');
      });
    }
  });

  group('navigation in the whole app', () {
    testWidgets('navigation: four tabs; "Live cameras", "Forecast details" '
        'and "All checkpoints" open above the bottom bar with a back arrow '
        'and without the bell and the avatar; back returns to Home, which '
        'still shows its journey', (tester) async {
      final apis = TestApis();
      _stubJourney(apis, demo: true);
      await pumpShell(tester, apis, stored: 'car|SG_TO_MY|CAUSEWAY');

      // Four tabs, no more.
      for (final key in ['nav.home', 'nav.analytics', 'nav.planner']) {
        expect(_key(key), findsOneWidget);
      }
      expect(_key('nav.profile'), findsOneWidget);
      expect(_key('nav.map'), findsNothing);
      expect(_key('nav.predictions'), findsNothing);
      expect(_key('nav.theme'), findsNothing);
      expect(
        tester.widget<NavigationBar>(find.byType(NavigationBar)).destinations,
        hasLength(4),
      );

      final pages = <String, Type>{
        'home.openMap': MapScreen,
        'home.openPredictions': PredictionsScreen,
        'home.openOverview': OverviewScreen,
      };
      for (final entry in pages.entries) {
        final link = _key(entry.key);
        await tester.ensureVisible(link);
        await tester.pump();
        await tester.tap(link);
        await _frames(tester);
        expect(find.byType(entry.value), findsOneWidget, reason: entry.key);
        // The pushed page covers the bottom bar and has only "back".
        expect(find.byType(NavigationBar), findsNothing, reason: entry.key);
        expect(_key('nav.alerts'), findsNothing, reason: entry.key);
        expect(_key('nav.settings'), findsNothing, reason: entry.key);
        expect(find.byTooltip('Back'), findsOneWidget, reason: entry.key);
        await tester.pageBack();
        await _frames(tester);
        expect(find.byType(entry.value), findsNothing, reason: entry.key);
        expect(find.byType(HomeScreen), findsOneWidget);
        expect(find.byType(NavigationBar), findsOneWidget);
        expect(_key('home.leg.WOODLANDS'), findsOneWidget);
      }

      // The four tabs open their screens; Home keeps its place.
      await _openTab(tester, 'nav.analytics');
      expect(find.byType(WaitingAnalyticsScreen), findsOneWidget);
      await _openTab(tester, 'nav.planner');
      expect(find.byType(JourneyPlannerScreen), findsOneWidget);
      await _openTab(tester, 'nav.profile');
      expect(find.byType(SettingsScreen), findsOneWidget);
      expect(
        find.descendant(
          of: find.byType(AppBar),
          matching: find.text('Profile'),
        ),
        findsOneWidget,
      );
      await _openTab(tester, 'nav.home');
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(
        _text(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Woodlands and BSI',
      );
      expect(tester.takeException(), isNull);
    });
  });
}
