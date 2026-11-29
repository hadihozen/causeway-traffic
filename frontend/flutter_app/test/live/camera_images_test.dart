// Live area: camera images through the API (contract TR9-9, CF9-4, F9-2;
// test case T9L-20). No image is loaded from the network: the image
// factory is replaced by one that records the URL and returns an in-memory
// PNG (TST9-1).
//
// Inputs: EMPTY = answers of the test-mode API on the empty test database;
// MADE-UP = hand edits (the image id 7 and its file URL are invented).
import 'dart:typed_data';

import 'package:causeway_traffic/features/traffic/camera_images_view.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _emptyImages = 'EMPTY_TEST_DB__traffic_WOODLANDS_images';

/// A MADE-UP stored frame with the given file URL.
Map<String, Object?> _image(String fileUrl) => {
  'id': 7,
  'captured_at': '2026-11-21T16:20:00Z',
  'fetched_at': '2026-11-21T16:20:30Z',
  'width': 320,
  'height': 240,
  'file_size_bytes': 1234,
  'status': 'stored',
  'file_url': fileUrl,
};

/// Pumps the images view alone (inside a list, as on the detail screen),
/// with an image factory that records the URLs it is asked for, so the
/// test can check the URL the app builds. The API origin is the one of
/// baseOverrides: http://10.0.2.2:8011.
Future<List<String>> _pumpImages(WidgetTester tester, TestApis apis) async {
  setPhoneSize(tester);
  final urls = <String>[];
  await pumpScreen(
    tester,
    screen: Scaffold(
      body: ListView(children: const [CameraImagesView(code: 'WOODLANDS')]),
    ),
    location: AppRoutes.checkpoint('WOODLANDS'),
    apis: apis,
    extra: [
      imageProviderFactoryProvider.overrideWithValue((url) {
        urls.add(url);
        return MemoryImage(Uint8List.fromList(kTransparentPng));
      }),
    ],
  );
  await tester.pump();
  return urls;
}

Future<void> _tapShow(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('images.show')));
  await tester.pump();
  await tester.pump();
}

void main() {
  setUpAll(registerFallbacks);

  late TestApis apis;
  setUp(() => apis = TestApis());

  void answerImages(Map<String, dynamic> body) {
    when(() => apis.traffic.images('WOODLANDS', perCamera: 1))
        .thenAnswer((_) async => CheckpointImages.fromJson(body));
  }

  testWidgets('T9L-20 no image request before the tap; then three cameras '
      'without a stored image and the LTA notice (rule TR9-9, C9-18)', (
    tester,
  ) async {
    answerImages(sampleBody(_emptyImages));
    await _pumpImages(tester, apis);

    expect(find.text('Show latest camera images'), findsOneWidget);
    verifyNever(
      () => apis.traffic.images(any(), perCamera: any(named: 'perCamera')),
    );

    // Rule (contract TR9-9): images are loaded only on this tap.
    await _tapShow(tester);

    verify(() => apis.traffic.images('WOODLANDS', perCamera: 1)).called(1);
    expect(find.byKey(const Key('images.show')), findsNothing);
    for (final id in ['2701', '2702', '2704']) {
      expect(find.byKey(Key('images.camera.$id')), findsOneWidget);
    }
    expect(find.text('Woodlands Causeway (Towards Johor)'), findsOneWidget);
    expect(find.text('Woodlands Checkpoint'), findsOneWidget);
    expect(
      find.text('BKE (Woodlands Checkpoint) - Woodlands F/O'),
      findsOneWidget,
    );
    expect(
      find.text('No stored image from this camera yet.'),
      findsNWidgets(3),
    );
    expect(find.byType(Image), findsNothing);
    expect(
      find.text(
        'Traffic images: LTA DataMall / data.gov.sg (Singapore Open Data '
        'Licence version 1.0)',
      ),
      findsOneWidget,
    );
    expect(
      find.text(
        'This app is not affiliated with or endorsed by the Land Transport '
        'Authority or any other authority.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('T9L-20 a stored frame is drawn from the image factory with '
      'the API file URL resolved on the origin, with its capture time '
      '(rule TR9-9, CF9-4)', (tester) async {
    // MADE-UP: camera 2701 gets one stored frame with id 7.
    answerImages(
      editedSample(_emptyImages, (body) {
        ((body['cameras'] as List)[0] as Map<String, dynamic>)['images'] = [
          _image('/api/v1/traffic/images/7/file'),
        ];
      }),
    );
    final urls = await _pumpImages(tester, apis);
    // Rule (contract TR9-9): Image(image: factory(resolveFileUrl(fileUrl))).
    await _tapShow(tester);

    expect(urls, ['http://10.0.2.2:8011/api/v1/traffic/images/7/file']);
    final camera = find.byKey(const Key('images.camera.2701'));
    final image = find.descendant(of: camera, matching: find.byType(Image));
    expect(image, findsOneWidget);
    expect(tester.widget<Image>(image).image, isA<MemoryImage>());
    expect(
      find.descendant(
        of: camera,
        matching: find.text('Captured: 22 Nov 2026, 00:20 SGT'),
      ),
      findsOneWidget,
    );
    expect(
      find.text('No stored image from this camera yet.'),
      findsNWidgets(2),
    );
    expect(find.text('Image not available.'), findsNothing);
  });

  testWidgets('T9L-20 a file URL outside the API shows "Image not '
      'available." and loads nothing (rule TR9-9, CF9-4, hard rule 7)', (
    tester,
  ) async {
    // MADE-UP: camera 2701 gets a frame whose URL points outside the API.
    answerImages(
      editedSample(_emptyImages, (body) {
        ((body['cameras'] as List)[0] as Map<String, dynamic>)['images'] = [
          _image('https://example.org/x.jpg'),
        ];
      }),
    );
    final urls = await _pumpImages(tester, apis);
    // Rule (contract TR9-9): resolveFileUrl null -> 'Image not available.'.
    await _tapShow(tester);

    expect(urls, isEmpty);
    final camera = find.byKey(const Key('images.camera.2701'));
    expect(
      find.descendant(of: camera, matching: find.text('Image not available.')),
      findsOneWidget,
    );
    expect(find.byType(Image), findsNothing);
    expect(
      find.descendant(
        of: camera,
        matching: find.text('Captured: 22 Nov 2026, 00:20 SGT'),
      ),
      findsOneWidget,
    );
  });

  testWidgets('T9L-20 while the image list loads the loading state shows '
      '(rule TR9-9, SCR9-1)', (tester) async {
    // The TestApis default leaves images() pending.
    await _pumpImages(tester, apis);
    // Rule (contract TR9-9): loading LoadingState.
    await _tapShow(tester);
    expect(find.byKey(const Key('state.loading')), findsOneWidget);
    expect(find.byKey(const Key('images.show')), findsNothing);
  });

  testWidgets('T9L-20 an empty camera list says so (rule TR9-9)', (
    tester,
  ) async {
    // MADE-UP: a checkpoint answer with no camera at all.
    answerImages(
      editedSample(_emptyImages, (body) => body['cameras'] = <Object>[]),
    );
    final urls = await _pumpImages(tester, apis);
    // Rule (contract TR9-9): cameras empty -> the fixed text.
    await _tapShow(tester);
    expect(urls, isEmpty);
    expect(find.text('No cameras at this checkpoint.'), findsOneWidget);
    expect(find.byKey(const Key('state.loading')), findsNothing);
  });
  group('review fixes (fix9)', () {
    /// A frame with a stored image, so a tile with a frame is drawn.
    Map<String, dynamic> withFrame() => editedSample(_emptyImages, (b) {
      final cameras = b['cameras'] as List<dynamic>;
      (cameras.first as Map<String, dynamic>)['images'] = [
        _image('/api/v1/images/7/file'),
      ];
    });

    testWidgets('TR9-9a: shown frames stay when the section scrolls out of '
        'the list and back', (tester) async {
      answerImages(withFrame());
      setPhoneSize(tester);
      await pumpScreen(
        tester,
        screen: Scaffold(
          body: ListView(
            children: const [
              CameraImagesView(code: 'WOODLANDS'),
              SizedBox(height: 6000),
            ],
          ),
        ),
        location: AppRoutes.checkpoint('WOODLANDS'),
        apis: apis,
      );
      await tester.pump();
      await _tapShow(tester);
      expect(find.byKey(const Key('images.show')), findsNothing);
      final firstTile = find.byKey(const Key('images.camera.2701'));
      expect(firstTile, findsOneWidget);

      // Far enough to take the view out of the list's cache, then back.
      await tester.drag(find.byType(ListView), const Offset(0, -3000));
      await tester.pump();
      expect(firstTile, findsNothing);
      await tester.drag(find.byType(ListView), const Offset(0, 6000));
      await tester.pump();

      expect(find.byKey(const Key('images.show')), findsNothing);
      expect(firstTile, findsOneWidget);
      verify(() => apis.traffic.images('WOODLANDS', perCamera: 1)).called(1);
    });

    testWidgets('TR9-9a: Reload images asks for the list again', (
      tester,
    ) async {
      answerImages(withFrame());
      await _pumpImages(tester, apis);
      await _tapShow(tester);
      await tester.ensureVisible(find.byKey(const Key('images.reload')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('images.reload')));
      await tester.pump();
      await tester.pump();
      verify(() => apis.traffic.images('WOODLANDS', perCamera: 1)).called(2);
      expect(find.byKey(const Key('images.camera.2701')), findsOneWidget);
    });

    testWidgets('TR9-9a: a frame that is still loading says so', (
      tester,
    ) async {
      answerImages(withFrame());
      await _pumpImages(tester, apis);
      await _tapShow(tester);
      // The in-memory PNG is not decoded inside the fake test clock, so the
      // frame is still loading here.
      expect(find.byKey(const Key('images.frameLoading')), findsOneWidget);
      expect(find.text('Loading image...'), findsOneWidget);
    });
  });
}
