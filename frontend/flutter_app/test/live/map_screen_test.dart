// Live area: the map screen (contract MP9-1 to MP9-3; test cases T9L-21 and
// T9L-33). No map tile is loaded: osmTilesEnabledProvider is false in the
// pump helpers (TST9-1).
//
// Inputs: EMPTY = answers of the test-mode API on the empty test database;
// MADE-UP = hand edits. None of them is a project result.
import 'package:causeway_traffic/features/map/map_screen.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const List<String> _codes = ['WOODLANDS', 'TUAS', 'JB_CIQ', 'SECOND_LINK'];

Future<void> _pumpMap(WidgetTester tester, TestApis apis) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: const MapScreen(),
    location: AppRoutes.map,
    apis: apis,
  );
  await tester.pump();
  await tester.pump();
}

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  void answerCheckpoints(Map<String, dynamic> body) {
    when(() => apis.traffic.checkpoints())
        .thenAnswer((_) async => live(CheckpointList.fromJson(body)));
  }

  testWidgets('T9L-21 four markers with their codes, the OpenStreetMap '
      'attribution and the positions note (rule MP9-2, MP9-3)', (tester) async {
    answerCheckpoints(sampleBody('EMPTY_TEST_DB__traffic_checkpoints'));
    // Rule (contract MP9-1, MP9-2): one marker per checkpoint of the list.
    await _pumpMap(tester, apis);

    verify(() => apis.traffic.checkpoints()).called(1);
    expect(find.byKey(const Key('map.view')), findsOneWidget);
    for (final code in _codes) {
      final marker = find.byKey(Key('map.marker.$code'));
      expect(marker, findsOneWidget, reason: code);
      expect(
        find.descendant(of: marker, matching: find.text(code)),
        findsOneWidget,
        reason: code,
      );
    }
    // Cameras at WOODLANDS and TUAS, a pin at the Malaysian checkpoints.
    for (final code in ['WOODLANDS', 'TUAS']) {
      expect(
        find.descendant(
          of: find.byKey(Key('map.marker.$code')),
          matching: find.byIcon(Icons.videocam),
        ),
        findsOneWidget,
      );
    }
    for (final code in ['JB_CIQ', 'SECOND_LINK']) {
      expect(
        find.descendant(
          of: find.byKey(Key('map.marker.$code')),
          matching: find.byIcon(Icons.place),
        ),
        findsOneWidget,
      );
    }
    expect(find.byType(SimpleAttributionWidget), findsOneWidget);
    // MP9-3: the attribution sits ON the map, inside map.view.
    expect(
      find.descendant(
        of: find.byKey(const Key('map.view')),
        matching: find.descendant(
          of: find.byType(SimpleAttributionWidget),
          matching: find.text('OpenStreetMap contributors'),
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.textContaining('OpenStreetMap contributors'),
      findsAtLeastNWidgets(1),
    );
    // Since the UI redesign the notes sit under the selected checkpoint's
    // panel and camera images: scroll down to them.
    await tester.scrollUntilVisible(
      find.text('Map data: OpenStreetMap contributors (ODbL)'),
      300,
      scrollable: find.byType(Scrollable).first,
    );
    expect(
      find.text('Map data: OpenStreetMap contributors (ODbL)'),
      findsOneWidget,
    );
    expect(
      find.text(
        'Checkpoint positions come from OpenStreetMap contributors. The '
        'Malaysian positions are map-pin values (about 11 m), not survey '
        'values.',
      ),
      findsOneWidget,
    );
    expect(
      find.text(
        'Tap a checkpoint to see its traffic. JB_CIQ and SECOND_LINK have no '
        'camera.',
      ),
      findsOneWidget,
    );
    // C9-17: the map shows no figure.
    expect(find.textContaining('Congestion:'), findsNothing);
    expect(find.textContaining('Vehicles'), findsNothing);
    // No tile layer in tests (TST9-1).
    expect(find.byType(TileLayer), findsNothing);
  });

  testWidgets('T9L-21 tapping the TUAS marker selects it and Details opens its checkpoint '
      '(rule MP9-2, NV9-6)', (tester) async {
    answerCheckpoints(sampleBody('EMPTY_TEST_DB__traffic_checkpoints'));
    await _pumpMap(tester, apis);
    // The label sits under the icon, away from the overlapping SECOND_LINK
    // marker (integration note 14.1).
    final label = find.descendant(
      of: find.byKey(const Key('map.marker.TUAS')),
      matching: find.text('TUAS'),
    );
    // Rule (contract MP9-2, as changed by the UI redesign): a tap selects
    // the checkpoint (its panel opens); "Details" pushes its screen.
    await tester.tap(label);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.byKey(const Key('live.panel.TUAS')), findsOneWidget);
    await tester.tap(find.byKey(const Key('live.details.TUAS')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('route: /checkpoint/TUAS'), findsOneWidget);
  });

  testWidgets('T9L-21 a failed load shows the error state and the retry '
      'calls the list again (rule MP9-1, SCR9-2)', (tester) async {
    when(() => apis.traffic.checkpoints())
        .thenAnswer((_) => Future.error(kNetworkError));
    // Rule (contract MP9-1): loading / error with retry.
    await _pumpMap(tester, apis);

    expect(find.byKey(const Key('state.error')), findsOneWidget);
    expect(
      find.text(
        'Cannot reach the server. Check the connection and that the server '
        'is running.',
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('map.view')), findsNothing);
    await tester.tap(find.byKey(const Key('state.retry')));
    await tester.pump();
    await tester.pump();
    verify(() => apis.traffic.checkpoints()).called(2);
  });

  testWidgets('T9L-21 the first load shows the loading state '
      '(rule MP9-1, SCR9-1)', (tester) async {
    // The TestApis default leaves checkpoints() pending.
    // Rule (contract MP9-1): loading while the call runs.
    await _pumpMap(tester, apis);
    expect(find.byKey(const Key('state.loading')), findsOneWidget);
    expect(find.byKey(const Key('map.view')), findsNothing);
  });

  testWidgets('T9L-33 an empty checkpoint list shows the empty state '
      '(rule MP9-1)', (tester) async {
    // MADE-UP: the EMPTY list with every checkpoint removed.
    answerCheckpoints(
      editedSample(
        'EMPTY_TEST_DB__traffic_checkpoints',
        (body) => body['checkpoints'] = <Object>[],
      ),
    );
    // Rule (contract MP9-1): EmptyState when the list is empty.
    await _pumpMap(tester, apis);
    expect(find.byKey(const Key('state.empty')), findsOneWidget);
    expect(
      find.text('No checkpoints are set up on the server.'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('map.view')), findsNothing);
  });

  testWidgets('PIN-M1 the map on the demonstration server shows NO '
      'demonstration notice (a decision written down, not a check that can '
      'fail by a mistake in the app)', (tester) async {
    // SYNTHETIC: the checkpoint list of the demonstration API. This answer
    // has one key and no data_source, so the map cannot know that the
    // server is the demonstration server. It shows positions only, no
    // figure. Decision of 25 November 2026 (contract 1.3, owner point Q1):
    // the map is not changed and gets no notice.
    answerCheckpoints(sampleBody('SYNTHETIC_DEMO__traffic_checkpoints'));
    await _pumpMap(tester, apis);

    expect(find.byKey(const Key('map.view')), findsOneWidget);
    expect(
      find.byKey(const Key('banner.demo'), skipOffstage: false),
      findsNothing,
    );
  });
}
