// UI redesign of 4 December 2026 (docs/ui_redesign_proposal.md): the glass
// theme, the new Predictions screen, the dashboard at three widths, the
// detection viewer and the light/dark toggle.
//
// Inputs: SYNTHETIC_DEMO = answers of the demonstration API (synthetic
// data, labelled); MADE-UP = hand-written values. None is a project result.
import 'dart:math' as math;

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/predictions/predictions_screen.dart';
import 'package:causeway_traffic/features/traffic/frame_viewer_screen.dart';
import 'package:causeway_traffic/models/detection_models.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/theme_mode_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

double _luminance(Color c) {
  double ch(double v) =>
      v <= 0.03928 ? v / 12.92 : math.pow((v + 0.055) / 1.055, 2.4).toDouble();
  return 0.2126 * ch(c.r) + 0.7152 * ch(c.g) + 0.0722 * ch(c.b);
}

double _contrast(Color a, Color b) {
  final la = _luminance(a);
  final lb = _luminance(b);
  return (math.max(la, lb) + 0.05) / (math.min(la, lb) + 0.05);
}

void _answerSynthetic(TestApis apis) {
  when(() => apis.traffic.current()).thenAnswer(
    (_) async => live(
      TrafficCurrent.fromJson(sampleBody('SYNTHETIC_DEMO__traffic_current')),
    ),
  );
  when(() => apis.predictions.current()).thenAnswer(
    (_) async => live(
      PredictionsCurrent.fromJson(
        sampleBody('SYNTHETIC_DEMO__predictions_current'),
      ),
    ),
  );
  when(() => apis.traffic.checkpoints()).thenAnswer(
    (_) async => live(
      CheckpointList.fromJson(
        sampleBody('SYNTHETIC_DEMO__traffic_checkpoints'),
      ),
    ),
  );
  when(() => apis.traffic.history(any(), hours: any(named: 'hours')))
      .thenAnswer(
        (_) async => live(
          TrafficHistory.fromJson(
            sampleBody('SYNTHETIC_DEMO__traffic_WOODLANDS_history_1h'),
          ),
        ),
      );
}

void main() {
  setUpAll(registerFallbacks);

  group('RD-1 theme', () {
    test('dark and light themes carry the palette and the bundled font', () {
      for (final b in Brightness.values) {
        final theme = buildAppTheme(brightness: b);
        expect(theme.brightness, b);
        expect(theme.extension<AppPalette>(), isNotNull);
        expect(theme.textTheme.bodyMedium?.fontFamily, kAppFontFamily);
        expect(theme.scaffoldBackgroundColor, Colors.transparent);
      }
    });

    test('the text on every level colour reaches WCAG AA (4.5:1)', () {
      for (final level in ['LOW', 'MODERATE', 'HIGH', 'SEVERE', null]) {
        expect(
          _contrast(levelColor(level), onLevelColor(level)),
          greaterThanOrEqualTo(4.5),
          reason: '$level',
        );
      }
    });

    test('body text reaches WCAG AA on both backgrounds', () {
      for (final p in [AppPalette.dark, AppPalette.light]) {
        expect(_contrast(p.text, p.background), greaterThanOrEqualTo(4.5));
        expect(_contrast(p.textMuted, p.background), greaterThanOrEqualTo(4.5));
      }
    });

    test('every level has its own icon (colour is never alone)', () {
      final icons = {
        for (final l in ['LOW', 'MODERATE', 'HIGH', 'SEVERE', null])
          levelIcon(l),
      };
      expect(icons.length, 5);
    });
  });

  group('RD-2 Predictions screen', () {
    testWidgets('shows the API forecast, the disclaimer, the model, the '
        'chart and the demonstration notice', (tester) async {
      setPhoneSize(tester);
      final apis = TestApis();
      _answerSynthetic(apis);
      await pumpScreen(
        tester,
        screen: const PredictionsScreen(),
        location: AppRoutes.predictions,
        apis: apis,
      );
      await tester.pump();
      await tester.pump();

      expect(find.byKey(const Key('predictions.disclaimer')), findsOneWidget);
      expect(find.byKey(const Key('predictions.result')), findsOneWidget);
      // The three forecast steps of the API (the 0-minute observation is
      // not a forecast step).
      for (final h in [30, 60, 120]) {
        expect(find.byKey(Key('predictions.h.$h')), findsOneWidget);
      }
      expect(find.byKey(const Key('predictions.h.0')), findsNothing);
      expect(find.text('30-minute forecast'), findsOneWidget);
      expect(find.byKey(const Key('banner.demo')), findsOneWidget);

      await tester.tap(find.byKey(const Key('predictions.h.120')));
      await tester.pump();
      expect(find.text('120-minute forecast'), findsOneWidget);

      await tester.scrollUntilVisible(
        find.byKey(const Key('predictions.model')),
        300,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.byKey(const Key('levelTimeline.chart')), findsOneWidget);
      // Waiting time stays unavailable: the API gives none.
      expect(find.textContaining('Waiting time'), findsWidgets);
    });

    testWidgets('a later date or time goes to the planner', (tester) async {
      setPhoneSize(tester);
      final apis = TestApis();
      _answerSynthetic(apis);
      await pumpScreen(
        tester,
        screen: const PredictionsScreen(),
        location: AppRoutes.predictions,
        apis: apis,
      );
      await tester.pump();
      await tester.pump();
      await tester.tap(find.byKey(const Key('predictions.planLater')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.text('route: /planner'), findsOneWidget);
    });
  });

  group('RD-3 dashboard at three widths', () {
    for (final size in const [
      Size(360, 780),
      Size(768, 1024),
      Size(1366, 900),
    ]) {
      testWidgets('no overflow at ${size.width.toInt()} px wide', (
        tester,
      ) async {
        tester.view.physicalSize = size;
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.reset);
        final apis = TestApis();
        _answerSynthetic(apis);
        await pumpScreen(
          tester,
          screen: const HomeScreen(),
          location: AppRoutes.home,
          apis: apis,
        );
        await tester.pump();
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 300));

        expect(tester.takeException(), isNull);
        expect(find.byKey(const Key('home.header')), findsOneWidget);
        expect(find.byKey(const Key('home.card.WOODLANDS')), findsOneWidget);
        await tester.scrollUntilVisible(
          find.byKey(const Key('home.ai')),
          400,
          scrollable: find.byType(Scrollable).first,
        );
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('RD-4 detections', () {
    final body = <String, dynamic>{
      // MADE-UP values in the shape of the backend answer.
      'image_id': 7,
      'captured_at': '2026-12-04T03:00:00Z',
      'width': 1920,
      'height': 1080,
      'detector_version': 'yolov10n-coco-1280-p1',
      'analysed': true,
      'regions': [
        {
          'region_name': '2701_causeway_to_woodlands',
          'direction': 'MY_TO_SG',
          'is_confirmed': true,
          'polygon': [
            [0.1, 0.1],
            [0.9, 0.1],
            [0.9, 0.9],
          ],
          'vehicle_count': 2,
          'boxes': [
            {
              'x1': 0.2,
              'y1': 0.2,
              'x2': 0.3,
              'y2': 0.3,
              'vehicle_type': 'car',
              'confidence': 0.8,
            },
            {
              'x1': 0.5,
              'y1': 0.5,
              'x2': 0.6,
              'y2': 0.6,
              'vehicle_type': 'bus',
              'confidence': 0.6,
            },
          ],
        },
      ],
    };

    test('the answer is read unchanged', () {
      final d = ImageDetections.fromJson(body);
      expect(d.analysed, isTrue);
      expect(d.boxCount, 2);
      expect(d.regions.single.polygon.length, 3);
      expect(d.regions.single.boxes.first.vehicleType, 'car');
    });

    test('a malformed polygon is refused, not guessed', () {
      final bad = Map<String, dynamic>.of(body)
        ..['regions'] = [
          {
            ...((body['regions'] as List).first as Map<String, dynamic>),
            'polygon': [
              [0.1],
            ],
          },
        ];
      expect(() => ImageDetections.fromJson(bad), throwsFormatException);
    });

    testWidgets('the viewer draws the boxes and lists the counts; the '
        'toggle hides them', (tester) async {
      setPhoneSize(tester);
      final apis = TestApis();
      when(() => apis.traffic.detections(7))
          .thenAnswer((_) async => ImageDetections.fromJson(body));
      final image = CameraImage(
        id: 7,
        capturedAt: DateTime.utc(2026, 12, 4, 3),
        fetchedAt: DateTime.utc(2026, 12, 4, 3),
        width: 1920,
        height: 1080,
        fileSizeBytes: 1000,
        status: 'processed',
        fileUrl: '/api/v1/traffic/images/7/file',
      );
      await pumpScreen(
        tester,
        screen: FrameViewerScreen(
          image: image,
          imageUrl: 'http://10.0.2.2:8011/api/v1/traffic/images/7/file',
          cameraName: 'Woodlands Causeway (Towards Johor)',
        ),
        location: AppRoutes.home,
        apis: apis,
      );
      await tester.pump();
      await tester.pump();
      expect(find.byKey(const Key('frame.overlay')), findsOneWidget);
      expect(find.text('2 vehicles in 1 region'), findsOneWidget);
      expect(find.text('Car: 1'), findsOneWidget);
      expect(find.text('Bus: 1'), findsOneWidget);

      await tester.tap(find.byKey(const Key('frame.toggleBoxes')));
      await tester.pump();
      expect(find.byKey(const Key('frame.overlay')), findsNothing);
    });

    testWidgets('a frame not analysed yet says so and draws nothing', (
      tester,
    ) async {
      setPhoneSize(tester);
      final apis = TestApis();
      when(() => apis.traffic.detections(8)).thenAnswer(
        (_) async => ImageDetections.fromJson({
          ...body,
          'image_id': 8,
          'analysed': false,
          'regions': <Object>[],
        }),
      );
      await pumpScreen(
        tester,
        screen: FrameViewerScreen(
          image: CameraImage(
            id: 8,
            capturedAt: DateTime.utc(2026, 12, 4, 3),
            fetchedAt: DateTime.utc(2026, 12, 4, 3),
            width: 1920,
            height: 1080,
            fileSizeBytes: 1000,
            status: 'pending',
            fileUrl: '/api/v1/traffic/images/8/file',
          ),
          imageUrl: 'http://10.0.2.2:8011/api/v1/traffic/images/8/file',
          cameraName: 'Tuas Checkpoint',
        ),
        location: AppRoutes.home,
        apis: apis,
      );
      await tester.pump();
      await tester.pump();
      expect(find.byKey(const Key('frame.notAnalysed')), findsOneWidget);
      expect(find.byKey(const Key('frame.overlay')), findsNothing);
    });
  });

  group('RD-5 light and dark', () {
    testWidgets('the top-bar toggle switches the theme and saves the choice', (
      tester,
    ) async {
      setPhoneSize(tester);
      final apis = TestApis();
      _answerSynthetic(apis);
      final store = MemoryKeyValueStore();
      await pumpApp(tester, apis: apis, keyValues: store);
      await tester.pump();
      await tester.pump();

      expect(
        Theme.of(tester.element(find.byType(HomeScreen))).brightness,
        Brightness.dark,
      );
      await tester.tap(find.byKey(const Key('nav.theme')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(
        Theme.of(tester.element(find.byType(HomeScreen))).brightness,
        Brightness.light,
      );
      expect(store.values[kThemeModeKey], 'light');
    });
  });
}
