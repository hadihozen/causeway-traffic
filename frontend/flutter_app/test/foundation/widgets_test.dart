// Every shared widget and its exact honesty text (contract 4.11, TF9-8;
// tests T9F-33 to T9F-44). Texts are typed literally (TST9-5). Inputs such
// as 'MADEUP' or 'x' are MADE-UP.

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/confidence_badge.dart';
import 'package:causeway_traffic/widgets/counts_confidence_line.dart';
import 'package:causeway_traffic/widgets/estimate_labels.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:causeway_traffic/widgets/score_text.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:causeway_traffic/widgets/wait_text.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/demo_notice.dart';
import '../helpers/samples.dart';

Future<void> _show(WidgetTester tester, Widget child) async {
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(body: SingleChildScrollView(child: child)),
    ),
  );
  await tester.pump();
}

/// The data of every Text on screen.
List<String> _texts(WidgetTester tester) => tester
    .widgetList<Text>(find.byType(Text))
    .map((t) => t.data ?? t.textSpan?.toPlainText() ?? '')
    .toList();

/// UI9-0: an honesty text is one Text, never cut short.
void _expectWholeText(WidgetTester tester, String text) {
  final finder = find.text(text);
  expect(finder, findsOneWidget);
  final widget = tester.widget<Text>(finder);
  expect(widget.maxLines, isNull);
  expect(widget.overflow, isNot(TextOverflow.ellipsis));
}

void main() {
  group('T9F-33 LevelChip', () {
    testWidgets('HIGH shows its text and semantics label', (tester) async {
      final semantics = tester.ensureSemantics();
      // Rule (contract UI9-1): a level is text plus colour, never colour
      // alone.
      await _show(tester, const LevelChip(level: 'HIGH'));
      _expectWholeText(tester, 'Congestion: Heavy');
      expect(find.bySemanticsLabel('Congestion: Heavy'), findsWidgets);
      semantics.dispose();
    });

    testWidgets('null shows no level', (tester) async {
      // Rule (contract TF9-6, UI9-1): null level is named.
      await _show(tester, const LevelChip(level: null));
      _expectWholeText(tester, 'Congestion: no level');
    });

    testWidgets('an unknown level shows its raw text', (tester) async {
      // Rule (contract MD9-3): unknown values fall back to the raw text.
      await _show(tester, const LevelChip(level: 'MADEUP_LEVEL'));
      _expectWholeText(tester, 'Congestion: MADEUP_LEVEL');
    });
  });

  testWidgets('T9F-34 ConfidenceBadge UNAVAILABLE', (tester) async {
    // Rule (contract UI9-1): a confidence is always the badge text.
    await _show(tester, const ConfidenceBadge(level: 'UNAVAILABLE'));
    _expectWholeText(tester, 'Confidence: Unavailable');
  });

  group('T9F-35 WaitText', () {
    testWidgets('null wait is never zero or a dash', (tester) async {
      // Rule (contract WT9-1, UI9-3, hard rule 6).
      await _show(tester, const WaitText(minutes: null));
      _expectWholeText(tester, 'Waiting time: not enough measured data yet');
      final texts = _texts(tester);
      for (final bad in const ['0', '0.0', '-', '0 min', '0.0 min', '']) {
        expect(texts, isNot(contains(bad)));
      }
      expect(
        find.text(
          'Car waiting time at this checkpoint only; total journey time is not estimated.',
        ),
        findsNothing,
      );
    });

    testWidgets('paired_estimate reason', (tester) async {
      // Rule (contract WT9-1): the reason in brackets.
      await _show(
        tester,
        const WaitText(minutes: null, unavailableReason: 'paired_estimate'),
      );
      _expectWholeText(
        tester,
        'Waiting time: not enough measured data yet (none is given for a paired estimate)',
      );
    });

    testWidgets('no_usable_forecast reason', (tester) async {
      await _show(
        tester,
        const WaitText(minutes: null, unavailableReason: 'no_usable_forecast'),
      );
      // Rule (contract WT9-1).
      _expectWholeText(
        tester,
        'Waiting time: not enough measured data yet (no usable forecast)',
      );
    });

    testWidgets('not_enough_measured_data and an unknown reason', (
      tester,
    ) async {
      await _show(
        tester,
        const Column(
          children: [
            WaitText(
              minutes: null,
              unavailableReason: 'not_enough_measured_data',
            ),
            WaitText(minutes: null, unavailableReason: 'madeup_reason'),
          ],
        ),
      );
      // Rule (contract WT9-1).
      _expectWholeText(tester, 'Waiting time: not enough measured data yet');
      _expectWholeText(
        tester,
        'Waiting time: not enough measured data yet (madeup_reason)',
      );
    });

    testWidgets('a wait with its range and the scope text', (tester) async {
      // Rule (contract WT9-1, UI9-8): the API's numbers, formatted only.
      await _show(
        tester,
        const WaitText(minutes: 13.6, lower: 4.5, upper: 22.7),
      );
      _expectWholeText(
        tester,
        'Waiting time: 13.6 min (range 4.5 to 22.7 min)',
      );
      _expectWholeText(
        tester,
        'Car waiting time at this checkpoint only; total journey time is not estimated.',
      );
    });

    testWidgets('a wait without a full range shows no range', (tester) async {
      // Rule (contract WT9-1): the range only when both ends are given.
      await _show(tester, const WaitText(minutes: 10.8, lower: 4.5));
      _expectWholeText(tester, 'Waiting time: 10.8 min');
    });
  });

  group('T9F-36 SavingText', () {
    testWidgets('a saving of 4.4 minutes', (tester) async {
      // Rule (contract WT9-2).
      await _show(tester, const SavingText(minutes: 4.4));
      _expectWholeText(
        tester,
        'Saves about 4.4 min of checkpoint waiting time',
      );
    });

    final reasons = {
      'paired_estimate': 'Time saving: not given, because a paired estimate has no waiting time.',
      'no_other_option': 'Time saving: not given, because there was no other option to compare.',
      'not_enough_measured_data': 'Time saving: not given, because there is not enough measured data yet.',
      'madeup_reason': 'Time saving: not given (madeup_reason).',
    };
    for (final entry in reasons.entries) {
      testWidgets('null saving with ${entry.key}', (tester) async {
        // Rule (contract WT9-2, hard rule 6): a null saving says why.
        await _show(
          tester,
          SavingText(minutes: null, unavailableReason: entry.key),
        );
        _expectWholeText(tester, entry.value);
      });
    }

    testWidgets('both null shows nothing', (tester) async {
      // Rule (contract WT9-2): the no_estimate status says why instead.
      await _show(tester, const SavingText(minutes: null));
      expect(find.byType(Text), findsNothing);
    });
  });

  testWidgets('T9F-37 OldDataBanner', (tester) async {
    // Rule (contract UI9-7): old data is named old, with its time.
    await _show(
      tester,
      OldDataBanner(subject: 'measured traffic', receivedAt: kTestNow),
    );
    expect(find.byKey(const Key('banner.old')), findsOneWidget);
    _expectWholeText(
      tester,
      'Old data: measured traffic. The latest request failed, so this is the last answer received, at 22 Nov 2026, 00:30 SGT. It is not current.',
    );
  });

  group('T9F-38 DemoBanner', () {
    testWidgets('default text', (tester) async {
      // Rule (contract UI9-6, F9-5).
      await _show(tester, const DemoBanner());
      expect(find.byKey(const Key('banner.demo')), findsOneWidget);
      _expectWholeText(tester, 'Demonstration data - not real traffic');
    });

    testWidgets('the API notice when given', (tester) async {
      // Rule (contract UI9-6): the banner text is the answer's notice.
      await _show(tester, const DemoBanner(notice: 'madeup notice text'));
      _expectWholeText(tester, 'madeup notice text');
    });
  });

  group('T9F-39 estimate labels', () {
    testWidgets('PairedEstimateLabel with a source', (tester) async {
      // Rule (contract 4.11, hard rule 6): paired estimates are labelled.
      await _show(
        tester,
        const PairedEstimateLabel(sourceCheckpoint: 'WOODLANDS'),
      );
      _expectWholeText(
        tester,
        'Paired estimate copied from WOODLANDS (Singapore side); no camera at this checkpoint',
      );
    });

    for (final source in const [null, '']) {
      testWidgets('PairedEstimateLabel with source "$source"', (tester) async {
        // Rule (contract 4.11, H7): never a broken label.
        await _show(tester, PairedEstimateLabel(sourceCheckpoint: source));
        // Still says the value is copied from the Singapore side (hard
        // rule 6), with no broken source name.
        _expectWholeText(
          tester,
          'Paired estimate copied from the Singapore side; no camera at this '
          'checkpoint',
        );
        expect(find.textContaining('copied from  '), findsNothing);
        expect(find.textContaining('(Singapore side)'), findsNothing);
      });
    }

    testWidgets('ProvisionalLabel', (tester) async {
      // Rule (contract 4.11, hard rule 6): provisional is labelled.
      await _show(tester, const ProvisionalLabel());
      _expectWholeText(
        tester,
        'Provisional level (from provisional detector thresholds)',
      );
    });

    testWidgets('PatternLabel with a note', (tester) async {
      // Rule (contract 4.11, hard rule 6): pattern-based is labelled.
      await _show(tester, const PatternLabel(patternNote: 'x'));
      _expectWholeText(
        tester,
        "Pattern-based estimate: it does not react to today's traffic",
      );
      _expectWholeText(tester, 'x');
    });

    testWidgets('PatternLabel without a note', (tester) async {
      await _show(tester, const PatternLabel());
      // Rule (contract 4.11): only the label when the note is null.
      expect(_texts(tester), [
        "Pattern-based estimate: it does not react to today's traffic",
      ]);
    });
  });

  group('T9F-40 TimestampLine', () {
    testWidgets('old data in SGT', (tester) async {
      // Rule (contract UI9-2, UI9-7, TF9-4).
      await _show(
        tester,
        TimestampLine(
          label: 'Observed',
          time: DateTime.utc(2026, 11, 21, 16, 20),
          isOld: true,
        ),
      );
      _expectWholeText(tester, 'Observed: 22 Nov 2026, 00:20 SGT (old data)');
    });

    testWidgets('live data has no old mark', (tester) async {
      await _show(
        tester,
        TimestampLine(
          label: 'Observed',
          time: DateTime.utc(2026, 11, 21, 16, 20),
        ),
      );
      // Rule (contract UI9-2).
      _expectWholeText(tester, 'Observed: 22 Nov 2026, 00:20 SGT');
    });
  });

  testWidgets('T9F-41 ScoreText is never a waiting time', (tester) async {
    // Rule (contract UI9-8): the score is a proxy, never minutes.
    await _show(tester, const ScoreText(score: 17.410903516991194));
    _expectWholeText(
      tester,
      'Congestion score: 17.4 of 100 (a proxy from camera counts, never a waiting time)',
    );
    expect(find.textContaining('min'), findsNothing);
  });

  group('T9F-42 state views', () {
    testWidgets('ErrorState shows the user message and retries', (
      tester,
    ) async {
      var retries = 0;
      await _show(
        tester,
        ErrorState(error: kNetworkError, onRetry: () => retries++),
      );
      expect(find.byKey(const Key('state.error')), findsOneWidget);
      _expectWholeText(
        tester,
        'Cannot reach the server. Check the connection and that the server is running.',
      );
      expect(find.text('Try again'), findsOneWidget);
      // Rule (contract 4.11, SCR9-2): state.retry calls onRetry.
      await tester.tap(find.byKey(const Key('state.retry')));
      await tester.pump();
      expect(retries, 1);
    });

    testWidgets('ErrorState never shows the backend message', (tester) async {
      const error = AppError(
        kind: AppErrorKind.api,
        code: 'internal_error',
        statusCode: 500,
        message: 'madeup backend message',
      );
      // Rule (contract AE9-5): no backend message, no retry without one.
      await _show(tester, const ErrorState(error: error));
      _expectWholeText(tester, 'The server had a problem. Try again later.');
      expect(find.textContaining('madeup backend message'), findsNothing);
      expect(find.byKey(const Key('state.retry')), findsNothing);
    });

    testWidgets('EmptyState key and message', (tester) async {
      // Rule (contract 4.11): an empty answer is shown as normal.
      await _show(tester, const EmptyState(message: 'madeup empty message'));
      expect(find.byKey(const Key('state.empty')), findsOneWidget);
      expect(find.text('madeup empty message'), findsOneWidget);
    });

    testWidgets('LoadingState key and text', (tester) async {
      // Rule (contract 4.11, TST9-8): pump, never pumpAndSettle.
      await tester.pumpWidget(
        const MaterialApp(home: Scaffold(body: LoadingState())),
      );
      await tester.pump();
      expect(find.byKey(const Key('state.loading')), findsOneWidget);
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      expect(find.text('Loading...'), findsOneWidget);
    });
  });

  testWidgets('T9F-43 AttributionFooter shows the four sources in order', (
    tester,
  ) async {
    // Rule (contract 4.11, hard rule 6): data attributions are shown.
    await _show(
      tester,
      const AttributionFooter(
        sources: [
          Attribution.lta,
          Attribution.openMeteo,
          Attribution.openStreetMap,
          Attribution.holidays,
        ],
      ),
    );
    expect(find.byKey(const Key('footer.attribution')), findsOneWidget);
    expect(_texts(tester), [
      'Traffic images: LTA DataMall / data.gov.sg (Singapore Open Data Licence version 1.0)',
      'Weather data by Open-Meteo.com (CC BY 4.0)',
      'Map data: OpenStreetMap contributors (ODbL)',
      'Public holidays: Nager.Date and the holidays library (MIT licence)',
    ]);
  });

  group('T9F-44 CountsConfidenceLine', () {
    testWidgets('no detector named', (tester) async {
      // Rule (contract UI9-4, F9-4): no invented confidence.
      await _show(tester, const CountsConfidenceLine());
      _expectWholeText(tester, 'Confidence: not rated for camera counts.');
      _expectWholeText(tester, 'Detector: not named in this answer.');
    });

    testWidgets('a provisional detector', (tester) async {
      await _show(
        tester,
        const CountsConfidenceLine(
          detectorStatus: 'provisional',
          detectorAccuracy: 'not measured: MADEUP',
        ),
      );
      // Rule (contract UI9-4, TF9-8 detectorLine).
      _expectWholeText(tester, 'Confidence: not rated for camera counts.');
      _expectWholeText(
        tester,
        'Detector: provisional; accuracy: not measured: MADEUP.',
      );
    });

    testWidgets('a status without accuracy', (tester) async {
      await _show(
        tester,
        const CountsConfidenceLine(detectorStatus: 'provisional'),
      );
      // Rule (contract TF9-8 detectorLine): accuracy 'not given'.
      _expectWholeText(tester, 'Detector: provisional; accuracy: not given.');
    });
  });

  // The widget that keeps the demonstration notice fixed above the list of
  // a screen (UI9-6 as changed on 25 November 2026; rules PIN-1 and PIN-L1
  // to PIN-L8 of that contract). Every screen, list row and long notice
  // text here is MADE-UP.
  group('PinnedDemoNotice', () {
    const listKey = Key('madeup.list');
    final list = find.byKey(listKey);

    /// A MADE-UP screen: a title bar, the pinned notice and a list of rows
    /// that are 40 high each. With [bottomBar] it also has a bottom bar of
    /// five items, like the shell of the app.
    Widget screen({
      required bool show,
      String? notice,
      int rows = 60,
      double textScale = 1.0,
      bool bottomBar = false,
    }) {
      return MaterialApp(
        theme: buildAppTheme(),
        debugShowCheckedModeBanner: false,
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context)
              .copyWith(textScaler: TextScaler.linear(textScale)),
          child: child ?? const SizedBox.shrink(),
        ),
        home: Scaffold(
          appBar: AppBar(title: const Text('MADE-UP screen')),
          body: PinnedDemoNotice(
            show: show,
            notice: notice,
            child: ListView(
              key: listKey,
              padding: const EdgeInsets.all(16),
              children: [
                for (var i = 0; i < rows; i++)
                  SizedBox(height: 40, child: Text('MADE-UP row $i')),
              ],
            ),
          ),
          bottomNavigationBar: bottomBar
              ? NavigationBar(
                  destinations: [
                    for (final label in const [
                      'One',
                      'Two',
                      'Three',
                      'Four',
                      'Five',
                    ])
                      NavigationDestination(
                        icon: const Icon(Icons.circle_outlined),
                        label: label,
                      ),
                  ],
                )
              : null,
        ),
      );
    }

    void setView(WidgetTester tester, Size size) {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
    }

    Future<void> pumpScreen(WidgetTester tester, Widget widget) async {
      await tester.pumpWidget(widget);
      await tester.pump();
    }

    testWidgets('PIN-W1 show true above a long list: the notice is pinned, '
        'the list starts where it ends, and it does not move while the list '
        'is scrolled to its last row', (tester) async {
      setView(tester, const Size(411, 891));
      await pumpScreen(tester, screen(show: true));

      // Rule PIN-1, PIN-L2, PIN-L3.
      final notice = await expectDemoNoticeStaysWhenScrolled(
        tester,
        endOfList: find.text('MADE-UP row 59'),
      );
      final listBox = tester.getRect(list);
      expect(listBox.top, notice.bottom);
      expect(listBox.bottom, 891);
      expect(listBox.left, 0);
      expect(listBox.right, 411);
    });

    testWidgets('PIN-W2 show false: no notice; the list starts at the bottom '
        'edge of the title bar and fills the body', (tester) async {
      setView(tester, const Size(411, 891));
      await pumpScreen(tester, screen(show: false));

      expectNoDemoNotice(tester);
      final listBox = tester.getRect(list);
      expect(listBox.top, tester.getRect(find.byType(AppBar)).bottom);
      expect(listBox.bottom, 891);
      expect(listBox.left, 0);
      expect(listBox.right, 411);
    });

    testWidgets('PIN-W3 notice null shows the fixed words; a MADE-UP text of '
        'the API is shown instead; a MADE-UP text of about 300 characters '
        'gives no error', (tester) async {
      setView(tester, const Size(411, 891));
      await pumpScreen(tester, screen(show: true));
      // Rule PIN-L1: the unchanged DemoBanner with the fixed words.
      expectDemoNoticePinned(
        tester,
        text: 'Demonstration data - not real traffic',
      );

      await pumpScreen(tester, screen(show: true, notice: 'madeup_notice'));
      expectDemoNoticePinned(tester, text: 'madeup_notice');
      expect(find.text('Demonstration data - not real traffic'), findsNothing);

      final long = List.filled(30, 'MADE-UP 10').join(' ');
      expect(long.length, 329);
      await pumpScreen(tester, screen(show: true, notice: long));
      expect(tester.takeException(), isNull);
      final notice = expectDemoNoticePinned(tester, text: long);
      final listBox = tester.getRect(list);
      expect(listBox.top, notice.bottom);
      debugPrint(
        'PIN-W3 measured (411 x 891, a MADE-UP notice of 329 characters): '
        'notice ${notice.height} dp high, list ${listBox.height} dp high',
      );
      // Rule PIN-L6: the notice takes its natural height (several lines)
      // and the list gets the rest of the body. (The test font draws every
      // letter as a square, so a text is wider here than on a phone.)
      expect(notice.height, greaterThan(60));
      expect(listBox.height, 891 - 56 - notice.height);
      expect(listBox.height, greaterThan(100));
    });

    testWidgets('PIN-W4 the list keeps its scroll position (500) and its '
        'state when show goes false, true, false', (tester) async {
      setView(tester, const Size(411, 891));
      await pumpScreen(tester, screen(show: true));
      final state = tester.state<ScrollableState>(find.byType(Scrollable));
      state.position.jumpTo(500);
      await tester.pump();
      expect(state.position.pixels, 500);

      // Rule PIN-L5: the tree keeps its shape, so the list keeps its state.
      for (final show in [false, true, false]) {
        await pumpScreen(tester, screen(show: show));
        final now = tester.state<ScrollableState>(find.byType(Scrollable));
        expect(identical(now, state), isTrue, reason: 'show: $show');
        expect(now.position.pixels, 500, reason: 'show: $show');
        expect(
          find.byKey(kDemoNoticeKey),
          show ? findsOneWidget : findsNothing,
        );
      }
    });

    // PIN-W5: a large font and a phone held sideways (rule PIN-L6). The
    // notice then takes more lines and cannot be scrolled away, so the list
    // gets small. No status bar is in the test: a real phone has about
    // 24 dp less. The list must keep at least 100 dp.
    for (final (name, size, textScale) in const [
      ('a: 320 x 480 upright, text scale 2.0', Size(320, 480), 2.0),
      ('b: 640 x 360 sideways, text scale 1.0', Size(640, 360), 1.0),
      ('c: 640 x 360 sideways, text scale 2.0', Size(640, 360), 2.0),
    ]) {
      testWidgets('PIN-W5 case $name: no error, the whole sentence is laid '
          'out, the list is at least 100 dp high', (tester) async {
        setView(tester, size);
        await pumpScreen(
          tester,
          screen(show: true, textScale: textScale, bottomBar: true),
        );

        expect(tester.takeException(), isNull);
        final notice = expectDemoNoticePinned(tester);
        // The whole sentence is laid out: its box lies inside the notice
        // and it is as high as the sentence needs at this width.
        final sentence = find.text('Demonstration data - not real traffic');
        final sentenceBox = tester.getRect(sentence);
        expect(notice.contains(sentenceBox.topLeft), isTrue);
        expect(sentenceBox.bottom, lessThanOrEqualTo(notice.bottom));
        expect(sentenceBox.right, lessThanOrEqualTo(notice.right));
        final paragraph = tester.renderObject<RenderParagraph>(
          find.descendant(of: sentence, matching: find.byType(RichText)),
        );
        expect(paragraph.didExceedMaxLines, isFalse);
        final needed = TextPainter(
          text: paragraph.text,
          textDirection: TextDirection.ltr,
          textScaler: paragraph.textScaler,
        )..layout(maxWidth: paragraph.size.width);
        addTearDown(needed.dispose);
        expect(paragraph.size.height, greaterThanOrEqualTo(needed.height));
        // The notice ends where the list starts.
        final listBox = tester.getRect(list);
        expect(listBox.top, notice.bottom);
        debugPrint(
          'PIN-W5 measured, case $name: notice ${notice.height} dp high, '
          'list ${listBox.height} dp high',
        );
        expect(listBox.height, greaterThanOrEqualTo(100));
      });
    }

    testWidgets('PIN-W6 a body shorter than the notice (40 high, text scale '
        '2.0): no error; the notice fills the body; the list has height 0', (
      tester,
    ) async {
      // The title bar is 56 high, so the body is 96 - 56 = 40 high.
      setView(tester, const Size(411, 96));
      await pumpScreen(tester, screen(show: true, textScale: 2));

      expect(tester.takeException(), isNull);
      final notice = tester.getRect(find.byKey(kDemoNoticeKey));
      expect(notice.top, 56);
      expect(notice.height, 40);
      expect(tester.getRect(list).height, 0);
    });

    testWidgets('PIN-W7 the first Scrollable of the screen is the list, and '
        'the notice has no Scrollable above it', (tester) async {
      setView(tester, const Size(411, 891));
      await pumpScreen(tester, screen(show: true));

      // Rule PIN-L3: test helpers take the first Scrollable as "the list".
      final first = find.byType(Scrollable).first.evaluate().single;
      final ofList = find
          .descendant(of: list, matching: find.byType(Scrollable))
          .evaluate()
          .single;
      expect(identical(first, ofList), isTrue);
      expect(
        find.ancestor(
          of: find.byKey(kDemoNoticeKey),
          matching: find.byType(Scrollable),
        ),
        findsNothing,
      );
    });

    testWidgets('PIN-W8 the test helper checks itself: it refuses a notice '
        'inside the list, a notice where none may be, two notices, and a '
        'list that does not scroll', (tester) async {
      setView(tester, const Size(411, 891));
      final rows = [
        for (var i = 0; i < 60; i++)
          SizedBox(height: 40, child: Text('MADE-UP row $i')),
      ];

      // (a) MADE-UP: the layout before 25 November 2026, the notice as the
      // first child of the list. The pinned check must fail.
      await pumpScreen(
        tester,
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            appBar: AppBar(title: const Text('MADE-UP screen')),
            body: ListView(
              padding: const EdgeInsets.all(16),
              children: [const DemoBanner(), ...rows],
            ),
          ),
        ),
      );
      expect(
        () => expectDemoNoticePinned(tester),
        throwsA(
          isA<TestFailure>().having(
            (failure) => failure.message,
            'message',
            contains('has a Scrollable above it'),
          ),
        ),
      );

      // (b) A pinned notice: "no notice" must fail, "pinned" must pass.
      await pumpScreen(tester, screen(show: true));
      expectDemoNoticePinned(tester);
      expect(() => expectNoDemoNotice(tester), throwsA(isA<TestFailure>()));

      // (c) MADE-UP: two notices on one screen (one pinned, one in the
      // list). The pinned check must fail.
      await pumpScreen(
        tester,
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            appBar: AppBar(title: const Text('MADE-UP screen')),
            body: PinnedDemoNotice(
              show: true,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [const DemoBanner(), ...rows],
              ),
            ),
          ),
        ),
      );
      expect(
        () => expectDemoNoticePinned(tester),
        throwsA(
          isA<TestFailure>().having(
            (failure) => failure.message,
            'message',
            contains('exactly one demonstration notice'),
          ),
        ),
      );

      // (d) A list of three rows cannot scroll 200 pixels: the scroll
      // helper must fail, because such a scroll test would prove nothing.
      await pumpScreen(tester, screen(show: true, rows: 3));
      TestFailure? refused;
      try {
        await scrollListToEnd(tester);
      } on TestFailure catch (failure) {
        refused = failure;
      }
      expect(refused, isNotNull);
      expect(refused!.message, contains('a scroll test needs at least'));
    });

    // Added by the fix step of 25 November 2026 (review, lens "tests"). In
    // every red run the pinned check stopped at its FIRST part (a
    // Scrollable above the notice). Here each later part is seen to fail
    // alone, on a MADE-UP layout that has no Scrollable above the notice.
    testWidgets('PIN-W9 the test helper checks itself, part 2: a covered '
        'notice, one moved out of the view, a gap above, an inset, a cut '
        'notice, an invisible one and a wrong colour are each refused', (
      tester,
    ) async {
      setView(tester, const Size(411, 891));
      Widget madeUp(Widget body) => MaterialApp(
        theme: buildAppTheme(),
        home: Scaffold(
          appBar: AppBar(title: const Text('MADE-UP screen')),
          body: body,
        ),
      );
      Widget column(Widget notice) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          notice,
          Expanded(
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                for (var i = 0; i < 60; i++)
                  SizedBox(height: 40, child: Text('MADE-UP row $i')),
              ],
            ),
          ),
        ],
      );

      /// The message of the failed pinned check; null when it passes.
      String? refusal() {
        try {
          expectDemoNoticePinned(tester);
        } on TestFailure catch (failure) {
          return failure.message;
        }
        return null;
      }

      // The plain column passes. So each refusal below comes from the one
      // thing that was changed.
      await pumpScreen(tester, madeUp(column(const DemoBanner())));
      expect(refusal(), isNull);

      // (a) Another widget lies over the notice.
      await pumpScreen(
        tester,
        madeUp(
          Stack(
            children: [
              column(const DemoBanner()),
              const Positioned.fill(child: ColoredBox(color: Colors.white)),
            ],
          ),
        ),
      );
      expect(refusal(), contains('in the tree but not on screen'));

      // (b) The notice is moved out of the view.
      await pumpScreen(
        tester,
        madeUp(
          column(
            Transform.translate(
              offset: const Offset(0, -200),
              child: const DemoBanner(),
            ),
          ),
        ),
      );
      expect(refusal(), contains('not fully inside'));

      // (c) A gap of 16 between the title bar and the notice.
      await pumpScreen(
        tester,
        madeUp(
          column(
            const Padding(
              padding: EdgeInsets.only(top: 16),
              child: DemoBanner(),
            ),
          ),
        ),
      );
      expect(refusal(), contains('not directly under the title'));

      // (d) The notice is inset 16 at both sides (the look before
      // 25 November 2026).
      await pumpScreen(
        tester,
        madeUp(
          column(
            const Padding(
              padding: EdgeInsets.symmetric(horizontal: 16),
              child: DemoBanner(),
            ),
          ),
        ),
      );
      expect(refusal(), contains('the left edge of the notice is not 0'));

      // (e) The notice is cut to a height of 2.
      await pumpScreen(
        tester,
        madeUp(
          column(
            const ClipRect(
              child: SizedBox(
                height: 2,
                child: OverflowBox(
                  alignment: Alignment.topCenter,
                  maxHeight: 44,
                  child: DemoBanner(),
                ),
              ),
            ),
          ),
        ),
      );
      debugPrint('PIN-W9 (e) a cut notice is refused with: ${refusal()}');
      expect(refusal(), isNotNull);

      // (f) The notice is laid out but cannot be seen (opacity 0).
      await pumpScreen(
        tester,
        madeUp(column(const Opacity(opacity: 0, child: DemoBanner()))),
      );
      expect(refusal(), contains('made invisible by a Opacity'));

      // (g) A box with the key and the words of the notice, but not purple.
      await pumpScreen(
        tester,
        madeUp(
          column(
            Container(
              key: kDemoNoticeKey,
              color: Colors.white,
              padding: const EdgeInsets.all(12),
              child: const Text(kDemoNoticeText),
            ),
          ),
        ),
      );
      expect(refusal(), contains('not the purple box'));
    });

    testWidgets('PIN-W10 the notice cannot be closed, tapped away or dragged '
        'away (rule PIN-L8)', (tester) async {
      setView(tester, const Size(411, 891));
      await pumpScreen(tester, screen(show: true));
      final before = expectDemoNoticePinned(tester);

      // Nothing inside the notice takes a tap.
      expect(
        find.descendant(
          of: find.byKey(kDemoNoticeKey),
          matching: find.byWidgetPredicate(
            (widget) =>
                widget is GestureDetector ||
                widget is InkResponse ||
                widget is ButtonStyleButton ||
                widget is IconButton ||
                widget is Dismissible,
          ),
        ),
        findsNothing,
      );
      await tester.tapAt(before.center);
      await tester.pump();
      await tester.longPressAt(before.center);
      await tester.pump();
      await tester.dragFrom(before.center, const Offset(300, 0));
      await tester.pump();
      await tester.dragFrom(before.center, const Offset(0, -40));
      await tester.pump();
      // A drag that starts on the notice and goes down over the list does
      // not move the list (owner point Q12).
      await tester.dragFrom(before.center, const Offset(0, 300));
      await tester.pump();

      expect(expectDemoNoticePinned(tester), before);
      expect(listPosition(tester).pixels, 0);
    });

    // PIN-W11 (fix step, review lens "layout"): PIN-W5 has no system bars.
    // Here the same MADE-UP screen is measured WITH system bars. The bars
    // are MADE-UP values copied from the project's emulator held upright
    // (screen dumps of 25 November 2026: about 49 dp at the top, 24 dp at
    // the bottom). Sideways bars were not measured, so no sideways case is
    // here. These tests only measure and print (for owner point Q11); they
    // set no floor. The test font draws every letter as a square, so the
    // notice is taller here than on a phone.
    for (final (name, size, textScale) in const [
      ('d: 411 x 914 upright, text scale 1.0', Size(411, 914), 1.0),
      ('e: 411 x 914 upright, text scale 2.0', Size(411, 914), 2.0),
      ('f: 320 x 480 upright, text scale 2.0', Size(320, 480), 2.0),
    ]) {
      testWidgets('PIN-W11 case $name, with system bars of 49 dp (top) and '
          '24 dp (bottom): no error; the notice is pinned under the title '
          'bar; the heights are printed', (tester) async {
        setView(tester, size);
        tester.view.padding = const FakeViewPadding(top: 49, bottom: 24);
        tester.view.viewPadding = const FakeViewPadding(top: 49, bottom: 24);
        await pumpScreen(
          tester,
          screen(show: true, textScale: textScale, bottomBar: true),
        );

        expect(tester.takeException(), isNull);
        // The title bar starts below the top system bar.
        expect(tester.getRect(find.byType(AppBar)).bottom, 49 + 56);
        final notice = expectDemoNoticePinned(tester);
        final listBox = tester.getRect(list);
        expect(listBox.top, notice.bottom);
        expect(listBox.height, greaterThanOrEqualTo(0));
        // The bottom bar ends above the bottom system bar.
        expect(listBox.bottom, lessThanOrEqualTo(size.height - 24));
        debugPrint(
          'PIN-W11 measured, case $name, bars 49 + 24 dp: notice '
          '${notice.height} dp high, list ${listBox.height} dp high',
        );
      });
    }
  });
}
