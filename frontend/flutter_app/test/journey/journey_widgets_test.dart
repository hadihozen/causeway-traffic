// The shared widgets of the simple screens: the journey selection panel,
// the checkpoint waiting card, the total card and the "About these figures"
// sheet (docs/ui_simplify_proposal.md, sections 2.1, 2.2.1, 2.2.2, 2.7 and
// 5.8; tests FA-10, FA-11, FA-12). Texts are typed literally.
//
// MADEUP_SHAPE__journey_* were written by hand in the shape of the contract:
// every value in them is MADE-UP, never a measured level or waiting time. A
// body changed by editedSample or journeyVariant is MADE-UP as well.

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/glass/glass_dropdown.dart';
import 'package:causeway_traffic/widgets/journey/about_figures_sheet.dart';
import 'package:causeway_traffic/widgets/journey/checkpoint_waiting_card.dart';
import 'package:causeway_traffic/widgets/journey/journey_selection_panel.dart';
import 'package:causeway_traffic/widgets/journey/total_waiting_time_card.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

const Size _phone = Size(360, 740);
const Size _smallPhone = Size(320, 568);

void _setSize(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

/// Shows `child` in a scrolling page with the page padding of the screens
/// (16 dp), at 360 x 740 unless another size is given.
Future<void> _show(
  WidgetTester tester,
  Widget child, {
  Brightness brightness = Brightness.dark,
  Size size = _phone,
  List<Override> overrides = const [],
}) async {
  _setSize(tester, size);
  await tester.pumpWidget(
    ProviderScope(
      overrides: overrides,
      child: MaterialApp(
        theme: buildAppTheme(brightness: brightness),
        debugShowCheckedModeBanner: false,
        home: Scaffold(
          body: SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: child,
          ),
        ),
      ),
    ),
  );
  await tester.pump();
}

/// The text of every Text inside the widget with `key`.
List<String> _textsIn(WidgetTester tester, String key) => tester
    .widgetList<Text>(
      find.descendant(of: find.byKey(Key(key)), matching: find.byType(Text)),
    )
    .map((t) => t.data ?? t.textSpan?.toPlainText() ?? '')
    .toList();

/// The text of the Text with `key`.
String _textOf(WidgetTester tester, String key) =>
    tester.widget<Text>(find.byKey(Key(key))).data!;

Finder _inKey(String key, Finder what) =>
    find.descendant(of: find.byKey(Key(key)), matching: what);

// ---------------------------------------------------------------------
// The selection panel
// ---------------------------------------------------------------------

/// A screen in small: it keeps a draft, and writes the shared selection
/// only when the button is pressed.
class _PanelHost extends ConsumerStatefulWidget {
  const _PanelHost({required this.initial});

  final JourneySelection initial;

  @override
  ConsumerState<_PanelHost> createState() => _PanelHostState();
}

class _PanelHostState extends ConsumerState<_PanelHost> {
  late JourneySelection draft = widget.initial;

  @override
  Widget build(BuildContext context) => GlassCard(
    margin: EdgeInsets.zero,
    child: JourneySelectionPanel(
      value: draft,
      onChanged: (value) => setState(() => draft = value),
      folded: false,
      actionLabel: 'Check Waiting Time',
      onAction: () => ref.read(journeySelectionProvider.notifier).set(draft),
    ),
  );
}

Future<void> _choose(WidgetTester tester, String key, String text) async {
  await tester.tap(find.byKey(Key(key)));
  await tester.pumpAndSettle();
  await tester.tap(find.text(text).last);
  await tester.pumpAndSettle();
}

String _dropdownValue(WidgetTester tester, String key) =>
    tester.widget<GlassDropdown<String>>(find.byKey(Key(key))).value;

/// The text shown in the closed dropdown with `key`.
String _dropdownText(WidgetTester tester, String key) {
  final dropdown = tester.widget<GlassDropdown<String>>(find.byKey(Key(key)));
  return dropdown.items.firstWhere((item) => item.$1 == dropdown.value).$2;
}

// ---------------------------------------------------------------------
// The cards
// ---------------------------------------------------------------------

JourneyLeg _leg(Map<String, dynamic> estimateBody, String code) =>
    JourneyEstimate.fromJson(estimateBody).legs
        .firstWhere((leg) => leg.checkpointCode == code);

Map<String, dynamic> _legJson(Map<String, dynamic> body, String code) =>
    (body['legs'] as List).cast<Map<String, dynamic>>().firstWhere(
      (leg) => leg['checkpoint_code'] == code,
    );

Future<void> _showLeg(
  WidgetTester tester,
  JourneyLeg leg, {
  String travelMode = 'car',
  Brightness brightness = Brightness.dark,
  VoidCallback? onTap,
  DateTime? now,
}) => _show(
  tester,
  CheckpointWaitingCard(
    keyPrefix: 'home.leg.${leg.checkpointCode}',
    data: WaitingCardData.fromLeg(leg, travelMode: travelMode, now: now),
    onTap: onTap,
  ),
  brightness: brightness,
);

Future<void> _showPlanLeg(
  WidgetTester tester,
  JourneyPlanLeg leg, {
  required String estimateBasis,
  String travelMode = 'car',
  bool synthetic = false,
}) => _show(
  tester,
  CheckpointWaitingCard(
    keyPrefix: 'trip.leg.${leg.checkpointCode}',
    data: WaitingCardData.fromPlanLeg(
      leg,
      travelMode: travelMode,
      estimateBasis: estimateBasis,
      synthetic: synthetic,
    ),
  ),
);

/// A missing wait is words: no minutes, no zero and no dash on the card.
void _expectNoMinutes(List<String> texts) {
  for (final text in texts) {
    expect(text, isNot(contains(' min')), reason: text);
    expect(text.trim(), isNot(anyOf('0', '0.0', '-', '–', '—')), reason: text);
    expect(text, isNot(matches(RegExp(r'^\s*0(\.0)?\b'))), reason: text);
  }
}

void main() {
  group('FA-10 JourneySelectionPanel', () {
    testWidgets('expanded: four dropdowns in three rows and the button', (
      tester,
    ) async {
      await _show(
        tester,
        const _PanelHost(initial: kDefaultJourneySelection),
        overrides: [
          keyValueStoreProvider.overrideWithValue(MemoryKeyValueStore()),
        ],
      );

      // Rule (contract 2.1): labels, items and keys.
      expect(find.text('Vehicle'), findsOneWidget);
      expect(find.text('Direction'), findsOneWidget);
      expect(find.text('Singapore side'), findsOneWidget);
      expect(find.text('Malaysian side'), findsOneWidget);
      expect(_dropdownText(tester, 'journey.mode'), 'Car');
      expect(
        _dropdownText(tester, 'journey.direction'),
        'Singapore to Malaysia',
      );
      expect(_dropdownText(tester, 'journey.sg'), 'Woodlands');
      expect(_dropdownText(tester, 'journey.my'), 'BSI');
      expect(
        tester
            .widget<GlassDropdown<String>>(
              find.byKey(const Key('journey.mode')),
            )
            .items
            .map((item) => item.$2),
        ['Car', 'Motorcycle', 'Bus'],
      );
      expect(
        tester
            .widget<GlassDropdown<String>>(
              find.byKey(const Key('journey.direction')),
            )
            .items
            .map((item) => item.$2),
        ['Singapore to Malaysia', 'Malaysia to Singapore'],
      );
      expect(
        tester
            .widget<GlassDropdown<String>>(find.byKey(const Key('journey.sg')))
            .items
            .map((item) => item.$2),
        ['Woodlands', 'Tuas'],
      );
      expect(
        tester
            .widget<GlassDropdown<String>>(find.byKey(const Key('journey.my')))
            .items
            .map((item) => item.$2),
        ['BSI', 'KSAB'],
      );
      expect(
        _inKey('journey.check', find.text('Check Waiting Time')),
        findsOneWidget,
      );
      expect(find.byKey(const Key('journey.summary')), findsNothing);

      // Three rows: vehicle above direction above the two checkpoints,
      // which stand side by side, each half as wide as the rows above.
      final mode = tester.getRect(find.byKey(const Key('journey.mode')));
      final direction = tester.getRect(
        find.byKey(const Key('journey.direction')),
      );
      final sg = tester.getRect(find.byKey(const Key('journey.sg')));
      final my = tester.getRect(find.byKey(const Key('journey.my')));
      final button = tester.getRect(find.byKey(const Key('journey.check')));
      expect(mode.bottom, lessThanOrEqualTo(direction.top));
      expect(direction.bottom, lessThanOrEqualTo(sg.top));
      expect(sg.top, my.top);
      expect(sg.right, lessThanOrEqualTo(my.left));
      expect(sg.bottom, lessThanOrEqualTo(button.top));
      // Inside a card at 360 dp the panel is 294 dp wide: 328, minus the
      // card padding of 16 and the card border of 1 on each side.
      expect(mode.width, 294);
      expect(direction.width, 294);
      expect(button.width, 294);
      expect(sg.width, 143);
      expect(my.width, 143);
      // The panel brings no Scrollable of its own.
      expect(_inKey('journey.mode', find.byType(Scrollable)), findsNothing);
      expect(find.byType(Scrollable), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('the two checkpoint dropdowns are one value: Woodlands sets '
        'BSI, BSI sets Woodlands, Tuas sets KSAB, KSAB sets Tuas', (
      tester,
    ) async {
      await _show(
        tester,
        const _PanelHost(initial: kDefaultJourneySelection),
        overrides: [
          keyValueStoreProvider.overrideWithValue(MemoryKeyValueStore()),
        ],
      );

      await _choose(tester, 'journey.sg', 'Tuas');
      expect(_dropdownValue(tester, 'journey.sg'), 'TUAS');
      expect(_dropdownValue(tester, 'journey.my'), 'SECOND_LINK');
      expect(_dropdownText(tester, 'journey.my'), 'KSAB');

      await _choose(tester, 'journey.my', 'BSI');
      expect(_dropdownValue(tester, 'journey.my'), 'JB_CIQ');
      expect(_dropdownValue(tester, 'journey.sg'), 'WOODLANDS');
      expect(_dropdownText(tester, 'journey.sg'), 'Woodlands');

      await _choose(tester, 'journey.my', 'KSAB');
      expect(_dropdownValue(tester, 'journey.my'), 'SECOND_LINK');
      expect(_dropdownValue(tester, 'journey.sg'), 'TUAS');
      expect(_dropdownText(tester, 'journey.sg'), 'Tuas');

      await _choose(tester, 'journey.sg', 'Woodlands');
      expect(_dropdownValue(tester, 'journey.sg'), 'WOODLANDS');
      expect(_dropdownValue(tester, 'journey.my'), 'JB_CIQ');
      expect(_dropdownText(tester, 'journey.my'), 'BSI');
      expect(tester.takeException(), isNull);
    });

    testWidgets('the shared selection changes only on the button', (
      tester,
    ) async {
      final store = MemoryKeyValueStore();
      await _show(
        tester,
        const _PanelHost(initial: kDefaultJourneySelection),
        overrides: [keyValueStoreProvider.overrideWithValue(store)],
      );
      final container = ProviderScope.containerOf(
        tester.element(find.byType(_PanelHost)),
      );
      container.read(journeySelectionProvider);
      await tester.pump();

      await _choose(tester, 'journey.mode', 'Motorcycle');
      await _choose(tester, 'journey.direction', 'Malaysia to Singapore');
      await _choose(tester, 'journey.sg', 'Tuas');

      // Rule (contract 2.1, 5.8): the dropdowns change the draft only.
      expect(_dropdownValue(tester, 'journey.mode'), 'motorcycle');
      expect(_dropdownValue(tester, 'journey.direction'), 'MY_TO_SG');
      expect(
        container.read(journeySelectionProvider)!.value,
        kDefaultJourneySelection,
      );
      expect(container.read(journeySelectionProvider)!.isStored, isFalse);
      expect(store.values, isEmpty);

      await tester.tap(find.byKey(const Key('journey.check')));
      await tester.pump();

      expect(
        container.read(journeySelectionProvider)!.value,
        const JourneySelection(
          travelMode: 'motorcycle',
          direction: 'MY_TO_SG',
          crossing: 'SECOND_LINK',
        ),
      );
      expect(container.read(journeySelectionProvider)!.isStored, isTrue);
      expect(
        store.values[kJourneySelectionKey],
        'motorcycle|MY_TO_SG|SECOND_LINK',
      );
    });

    testWidgets('folded: one line that names the journey, and "Change"', (
      tester,
    ) async {
      var changes = 0;
      await _show(
        tester,
        GlassCard(
          margin: EdgeInsets.zero,
          child: JourneySelectionPanel(
            value: kDefaultJourneySelection,
            onChanged: (_) {},
            folded: true,
            onChange: () => changes++,
            actionLabel: 'Check Waiting Time',
            onAction: () {},
          ),
        ),
      );

      expect(
        _textOf(tester, 'journey.summary'),
        'Car, Singapore to Malaysia, Woodlands and BSI',
      );
      expect(_inKey('journey.change', find.text('Change')), findsOneWidget);
      // No dropdown and no button in the folded form.
      expect(find.byKey(const Key('journey.mode')), findsNothing);
      expect(find.byKey(const Key('journey.direction')), findsNothing);
      expect(find.byKey(const Key('journey.sg')), findsNothing);
      expect(find.byKey(const Key('journey.my')), findsNothing);
      expect(find.byKey(const Key('journey.check')), findsNothing);
      // One line of at least 44 dp.
      expect(
        tester.getSize(find.byType(JourneySelectionPanel)).height,
        greaterThanOrEqualTo(44),
      );

      await tester.tap(find.byKey(const Key('journey.change')));
      expect(changes, 1);
      expect(tester.takeException(), isNull);
    });

    testWidgets('folded line of the other journeys (O2, O3, O4)', (
      tester,
    ) async {
      for (final (selection, line) in const [
        (
          JourneySelection(
            travelMode: 'motorcycle',
            direction: 'MY_TO_SG',
            crossing: 'CAUSEWAY',
          ),
          'Motorcycle, Malaysia to Singapore, BSI and Woodlands',
        ),
        (
          JourneySelection(
            travelMode: 'car',
            direction: 'SG_TO_MY',
            crossing: 'SECOND_LINK',
          ),
          'Car, Singapore to Malaysia, Tuas and KSAB',
        ),
        (
          JourneySelection(
            travelMode: 'motorcycle',
            direction: 'MY_TO_SG',
            crossing: 'SECOND_LINK',
          ),
          'Motorcycle, Malaysia to Singapore, KSAB and Tuas',
        ),
      ]) {
        await _show(
          tester,
          JourneySelectionPanel(
            value: selection,
            onChanged: (_) {},
            folded: true,
          ),
          size: _smallPhone,
        );
        expect(_textOf(tester, 'journey.summary'), line);
        // Without onChange there is no "Change" button.
        expect(find.byKey(const Key('journey.change')), findsNothing);
        expect(tester.takeException(), isNull);
      }
    });

    testWidgets('no button without a label; a busy button is disabled and '
        'shows a spinner', (tester) async {
      var presses = 0;
      await _show(
        tester,
        JourneySelectionPanel(
          value: kDefaultJourneySelection,
          onChanged: (_) {},
          folded: false,
        ),
      );
      expect(find.byKey(const Key('journey.check')), findsNothing);

      await _show(
        tester,
        JourneySelectionPanel(
          value: kDefaultJourneySelection,
          onChanged: (_) {},
          folded: false,
          actionLabel: 'Calculate Journey',
          onAction: () => presses++,
          busy: true,
        ),
      );
      expect(
        _inKey('journey.check', find.text('Calculate Journey')),
        findsOneWidget,
      );
      expect(find.byKey(const Key('journey.check.busy')), findsOneWidget);
      await tester.tap(find.byKey(const Key('journey.check')));
      await tester.pump();
      expect(presses, 0);

      await _show(
        tester,
        JourneySelectionPanel(
          value: kDefaultJourneySelection,
          onChanged: (_) {},
          folded: false,
          actionLabel: 'Calculate Journey',
          onAction: () => presses++,
        ),
      );
      expect(find.byKey(const Key('journey.check.busy')), findsNothing);
      await tester.tap(find.byKey(const Key('journey.check')));
      await tester.pump();
      expect(presses, 1);
    });

    testWidgets('small screens: no overflow at 360 x 740 and 320 x 568, '
        'expanded and with an open menu', (tester) async {
      for (final size in const [_phone, _smallPhone]) {
        await _show(
          tester,
          const _PanelHost(
            initial: JourneySelection(
              travelMode: 'motorcycle',
              direction: 'MY_TO_SG',
              crossing: 'SECOND_LINK',
            ),
          ),
          size: size,
          overrides: [
            keyValueStoreProvider.overrideWithValue(MemoryKeyValueStore()),
          ],
        );
        expect(tester.takeException(), isNull);
        final panel = tester.getRect(find.byType(JourneySelectionPanel));
        expect(panel.right, lessThanOrEqualTo(size.width));
        // The menu opens as an overlay above the page.
        await tester.tap(find.byKey(const Key('journey.direction')));
        await tester.pumpAndSettle();
        expect(find.text('Singapore to Malaysia'), findsWidgets);
        expect(tester.takeException(), isNull);
        await tester.tap(find.text('Singapore to Malaysia').last);
        await tester.pumpAndSettle();
        expect(_dropdownValue(tester, 'journey.direction'), 'SG_TO_MY');
        expect(tester.takeException(), isNull);
      }
    });

    testWidgets('the whole dropdown box opens the menu: near the top edge, '
        'near the bottom edge, on the label and at both sides', (tester) async {
      for (final key in const [
        'journey.mode',
        'journey.direction',
        'journey.sg',
        'journey.my',
      ]) {
        await _show(
          tester,
          const _PanelHost(initial: kDefaultJourneySelection),
          overrides: [
            keyValueStoreProvider.overrideWithValue(MemoryKeyValueStore()),
          ],
        );
        final box = tester.getRect(find.byKey(Key(key)));
        // The box is a touch target of at least 44 dp over its full width.
        expect(box.height, greaterThanOrEqualTo(44), reason: key);
        expect(
          box.width,
          key.endsWith('.sg') || key.endsWith('.my') ? 143 : 294,
        );

        // The points a finger hits when it is a little off the middle. The
        // old box took a tap only in a strip of 24 dp in its middle.
        final points = <String, Offset>{
          '1 dp below the top edge': Offset(box.center.dx, box.top + 1),
          '3 dp below the top edge': Offset(box.center.dx, box.top + 3),
          '9 dp below the top edge': Offset(box.center.dx, box.top + 9),
          'the middle': box.center,
          '3 dp above the bottom edge': Offset(box.center.dx, box.bottom - 3),
          '1 dp above the bottom edge': Offset(box.center.dx, box.bottom - 1),
          '1 dp from the left edge': Offset(box.left + 1, box.center.dy),
          '1 dp from the right edge': Offset(box.right - 1, box.center.dy),
          'the top left corner area': Offset(box.left + 3, box.top + 3),
          'the bottom right corner area': Offset(box.right - 3, box.bottom - 3),
        };
        for (final MapEntry(key: where, value: point) in points.entries) {
          // Closed: only the chosen item of each of the four dropdowns is
          // on stage.
          expect(find.byType(DropdownMenuItem<String>), findsNWidgets(4));
          await tester.tapAt(point);
          await tester.pumpAndSettle();
          // Open: every item of this dropdown stands in the menu as well.
          final items = tester
              .widget<GlassDropdown<String>>(find.byKey(Key(key)))
              .items
              .length;
          expect(
            find.byType(DropdownMenuItem<String>),
            findsNWidgets(4 + items),
            reason: 'a tap at $where of $key opens the menu',
          );
          // Close it again without a choice.
          await tester.tapAt(const Offset(2, 2));
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
        }
      }
    });

    testWidgets('a tap on the box opens the menu once, and a choice from it '
        'is the new value', (tester) async {
      await _show(
        tester,
        const _PanelHost(initial: kDefaultJourneySelection),
        overrides: [
          keyValueStoreProvider.overrideWithValue(MemoryKeyValueStore()),
        ],
      );
      final box = tester.getRect(find.byKey(const Key('journey.mode')));
      // On the label, in the upper part of the box.
      await tester.tapAt(Offset(box.left + 20, box.top + 2));
      await tester.pumpAndSettle();
      // One menu with the three vehicles ("Car" also stands in the box).
      expect(find.text('Motorcycle'), findsOneWidget);
      expect(find.text('Bus'), findsOneWidget);
      expect(find.text('Car'), findsNWidgets(2));
      await tester.tap(find.text('Motorcycle').last);
      await tester.pumpAndSettle();
      expect(_dropdownValue(tester, 'journey.mode'), 'motorcycle');
      // The menu is closed again: the chosen value stands in the box.
      expect(find.text('Motorcycle'), findsOneWidget);
      expect(find.text('Bus'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    for (final brightness in Brightness.values) {
      testWidgets('the opened menu has the colour of a glass card and '
          'rounded corners (${brightness.name} theme)', (tester) async {
        await _show(
          tester,
          const _PanelHost(initial: kDefaultJourneySelection),
          brightness: brightness,
          overrides: [
            keyValueStoreProvider.overrideWithValue(MemoryKeyValueStore()),
          ],
        );
        final palette = brightness == Brightness.dark
            ? AppPalette.dark
            : AppPalette.light;
        // What a glass card looks like on the app background.
        final cardColour = Color.alphaBlend(
          palette.glassFill,
          palette.background,
        );
        expect(cardColour.a, 1.0);
        final context = tester.element(find.byKey(const Key('journey.mode')));
        expect(GlassDropdown.menuColorOf(context), cardColour);
        expect(GlassDropdown.menuRadius, AppRadius.md);

        for (final key in const ['journey.mode', 'journey.sg']) {
          final button = tester.widget<DropdownButton<String>>(
            find.descendant(
              of: find.byKey(Key(key)),
              matching: find.byType(DropdownButton<String>),
            ),
          );
          expect(button.dropdownColor, cardColour, reason: key);
          expect(
            button.borderRadius,
            BorderRadius.circular(AppRadius.md),
            reason: key,
          );
        }
        // Not the plain sheet colour of the theme (white in the light
        // theme), which the menu had before.
        expect(cardColour, isNot(palette.surface));
        expect(cardColour, isNot(Colors.white));

        // The opened menu is clipped to those corners.
        await tester.tap(find.byKey(const Key('journey.mode')));
        await tester.pumpAndSettle();
        expect(
          tester
              .widgetList<ClipRRect>(find.byType(ClipRRect))
              .where(
                (clip) =>
                    clip.borderRadius == BorderRadius.circular(AppRadius.md),
              ),
          isNotEmpty,
        );
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('FA-11 CheckpointWaitingCard, Home variant', () {
    testWidgets('minutes available (camera checkpoint)', (tester) async {
      var taps = 0;
      final leg = _leg(sampleBody(kJourneyEstimateDemo), 'WOODLANDS');
      await _showLeg(tester, leg, onTap: () => taps++);

      const card = 'home.leg.WOODLANDS';
      expect(find.byKey(const Key(card)), findsOneWidget);
      expect(_textOf(tester, '$card.title'), 'Woodlands (Singapore)');
      expect(_textOf(tester, '$card.figure'), '16.6 min');
      // The badge is the measured level as a LevelChip.
      expect(
        tester.widget(find.byKey(const Key('$card.badge'))),
        isA<LevelChip>(),
      );
      expect(
        _inKey('$card.badge', find.text('Congestion: Heavy')),
        findsOneWidget,
      );
      expect(
        _textOf(tester, '$card.sub'),
        'Model estimate, confidence: Unavailable',
      );
      // The time stands with the level, not with the minutes.
      expect(_textOf(tester, '$card.time'), 'Level measured 14:02');
      // The range is not on the card.
      expect(_textsIn(tester, card).join(' '), isNot(contains('8.7')));

      await tester.tap(find.byKey(const Key(card)));
      expect(taps, 1);
      expect(tester.takeException(), isNull);
    });

    testWidgets('O5 level fallback at a camera checkpoint: the level, never '
        'a number', (tester) async {
      final leg = _leg(sampleBody(kJourneyEstimateReal), 'WOODLANDS');
      await _showLeg(tester, leg);

      const card = 'home.leg.WOODLANDS';
      expect(_textOf(tester, '$card.title'), 'Woodlands (Singapore)');
      expect(
        tester.widget(find.byKey(const Key('$card.figure'))),
        isA<LevelFigure>(),
      );
      expect(_inKey('$card.figure', find.text('Heavy')), findsOneWidget);
      expect(_inKey('$card.badge', find.text('Measured')), findsOneWidget);
      expect(_textOf(tester, '$card.sub'), 'Wait: no estimate yet');
      expect(_textOf(tester, '$card.time'), 'Level measured 14:02');
      // Rule (hard rule): a missing wait is never 0 and never a dash, and
      // a level is never turned into minutes.
      _expectNoMinutes(_textsIn(tester, card));
    });

    testWidgets('the Malaysian checkpoint: "Estimate", never "Measured"', (
      tester,
    ) async {
      for (final sample in const [kJourneyEstimateReal, kJourneyEstimateDemo]) {
        final leg = _leg(sampleBody(sample), 'JB_CIQ');
        await _showLeg(tester, leg);

        const card = 'home.leg.JB_CIQ';
        expect(_textOf(tester, '$card.title'), 'Johor Bahru CIQ (BSI)');
        expect(
          tester.widget(find.byKey(const Key('$card.figure'))),
          isA<LevelFigure>(),
        );
        expect(_inKey('$card.figure', find.text('Heavy')), findsOneWidget);
        expect(_inKey('$card.badge', find.text('Estimate')), findsOneWidget);
        expect(_textOf(tester, '$card.sub'), 'No estimate yet');
        // The time of the measurement at the source, without "Measured".
        expect(_textOf(tester, '$card.time'), 'From Woodlands 14:02');
        final texts = _textsIn(tester, card);
        // Rule (contract 2.0, word rule): "Measured" only for a level the
        // cameras gave at a checkpoint with cameras.
        expect(texts.join(' ').toLowerCase(), isNot(contains('measured')));
        _expectNoMinutes(texts);
      }
    });

    testWidgets('O3 the other crossing: Tuas and KSAB', (tester) async {
      final body = journeyVariant(
        kJourneyEstimateDemo,
        crossing: 'SECOND_LINK',
      );
      await _showLeg(tester, _leg(body, 'TUAS'));
      expect(_textOf(tester, 'home.leg.TUAS.title'), 'Tuas (Singapore)');
      expect(_textOf(tester, 'home.leg.TUAS.figure'), '16.6 min');

      await _showLeg(tester, _leg(body, 'SECOND_LINK'));
      expect(
        _textOf(tester, 'home.leg.SECOND_LINK.title'),
        'Sultan Abu Bakar Complex (KSAB)',
      );
      expect(_textOf(tester, 'home.leg.SECOND_LINK.time'), 'From Tuas 14:02');
      expect(
        _textsIn(tester, 'home.leg.SECOND_LINK').join(' ').toLowerCase(),
        isNot(contains('measured')),
      );
    });

    testWidgets('unavailable: "No data" with the reason, no badge', (
      tester,
    ) async {
      // MADE-UP: no level, no camera time and no forecast.
      final body = editedSample(kJourneyEstimateReal, (b) {
        final leg = _legJson(b, 'WOODLANDS');
        (leg['measured'] as Map<String, dynamic>)
          ..['congestion_level'] = null
          ..['level_unavailable_reason'] = 'no_recent_data'
          ..['observed_at'] = null;
        leg['forecast_status'] = 'no_forecast_yet';
        leg['forecast_generated_at'] = null;
        leg['forecast_age_seconds'] = null;
        for (final horizon in (leg['horizons'] as List).cast<Map>()) {
          horizon['congestion_level'] = null;
        }
      });
      await _showLeg(tester, _leg(body, 'WOODLANDS'));

      const card = 'home.leg.WOODLANDS';
      expect(_textOf(tester, '$card.figure'), 'No data');
      expect(find.byKey(const Key('$card.badge')), findsNothing);
      expect(_textOf(tester, '$card.sub'), 'No level: no recent camera data');
      expect(_textOf(tester, '$card.time'), 'No recent camera data');
      _expectNoMinutes(_textsIn(tester, card));
    });

    testWidgets('no forecast at all (no horizons): the measured level '
        'still stands', (tester) async {
      // MADE-UP: no forecast is stored, so the answer has no horizons.
      final body = editedSample(kJourneyEstimateReal, (b) {
        for (final leg in (b['legs'] as List).cast<Map<String, dynamic>>()) {
          leg['forecast_status'] = 'no_forecast_yet';
          leg['forecast_generated_at'] = null;
          leg['forecast_age_seconds'] = null;
          leg['horizons'] = <Object>[];
        }
      });

      await _showLeg(tester, _leg(body, 'WOODLANDS'));
      const card = 'home.leg.WOODLANDS';
      expect(_inKey('$card.figure', find.text('Heavy')), findsOneWidget);
      expect(_inKey('$card.badge', find.text('Measured')), findsOneWidget);
      expect(_textOf(tester, '$card.sub'), 'Wait: no estimate yet');
      expect(_textOf(tester, '$card.time'), 'Level measured 14:02');
      _expectNoMinutes(_textsIn(tester, card));

      await _showLeg(tester, _leg(body, 'JB_CIQ'));
      expect(
        _inKey('home.leg.JB_CIQ.badge', find.text('Estimate')),
        findsOneWidget,
      );
      expect(_textOf(tester, 'home.leg.JB_CIQ.time'), 'From Woodlands 14:02');
      expect(tester.takeException(), isNull);
    });

    testWidgets('no measured level but a model level: "Forecast" and the '
        'forecast time', (tester) async {
      // MADE-UP: the cameras gave nothing; the model has a level.
      final body = editedSample(kJourneyEstimateReal, (b) {
        (_legJson(b, 'WOODLANDS')['measured'] as Map<String, dynamic>)
          ..['congestion_level'] = null
          ..['level_unavailable_reason'] = 'no_recent_data'
          ..['observed_at'] = null;
      });
      await _showLeg(tester, _leg(body, 'WOODLANDS'));

      const card = 'home.leg.WOODLANDS';
      expect(_inKey('$card.figure', find.text('Heavy')), findsOneWidget);
      expect(_inKey('$card.badge', find.text('Forecast')), findsOneWidget);
      expect(_textOf(tester, '$card.sub'), 'Wait: no estimate yet');
      expect(_textOf(tester, '$card.time'), 'Forecast made 14:03');
      expect(
        _textsIn(tester, card).join(' ').toLowerCase(),
        isNot(contains('measured')),
      );
    });

    testWidgets('minutes without a measured level: no level chip, the '
        'forecast time', (tester) async {
      // MADE-UP: demonstration minutes, the cameras gave nothing.
      final body = editedSample(kJourneyEstimateDemo, (b) {
        (_legJson(b, 'WOODLANDS')['measured'] as Map<String, dynamic>)
          ..['congestion_level'] = null
          ..['level_unavailable_reason'] = 'no_recent_data'
          ..['observed_at'] = null;
      });
      await _showLeg(tester, _leg(body, 'WOODLANDS'));

      const card = 'home.leg.WOODLANDS';
      expect(_textOf(tester, '$card.figure'), '16.6 min');
      expect(find.byKey(const Key('$card.badge')), findsNothing);
      expect(_textOf(tester, '$card.time'), 'Forecast made 14:03');
    });

    testWidgets('O2 Motorcycle or Bus: the level, and "estimated for cars '
        'only"', (tester) async {
      for (final mode in const ['motorcycle', 'bus']) {
        final body = journeyVariant(
          kJourneyEstimateDemo,
          direction: 'MY_TO_SG',
          travelMode: mode,
        );
        await _showLeg(tester, _leg(body, 'WOODLANDS'), travelMode: mode);

        const card = 'home.leg.WOODLANDS';
        expect(_inKey('$card.figure', find.text('Heavy')), findsOneWidget);
        expect(_inKey('$card.badge', find.text('Measured')), findsOneWidget);
        expect(_textOf(tester, '$card.sub'), 'Wait: estimated for cars only');
        expect(_textOf(tester, '$card.time'), 'Level measured 14:02');
        _expectNoMinutes(_textsIn(tester, card));

        await _showLeg(tester, _leg(body, 'JB_CIQ'), travelMode: mode);
        expect(_textOf(tester, 'home.leg.JB_CIQ.sub'), 'No estimate yet');
        _expectNoMinutes(_textsIn(tester, 'home.leg.JB_CIQ'));
      }
    });

    testWidgets('a car value never appears for another vehicle, whatever '
        'the answer holds', (tester) async {
      // The demonstration answer for the CAR, shown for a motorcycle.
      final leg = _leg(sampleBody(kJourneyEstimateDemo), 'WOODLANDS');
      await _showLeg(tester, leg, travelMode: 'motorcycle');

      const card = 'home.leg.WOODLANDS';
      expect(_textOf(tester, '$card.sub'), 'Wait: estimated for cars only');
      expect(_textsIn(tester, card).join(' '), isNot(contains('16.6')));
      _expectNoMinutes(_textsIn(tester, card));
    });

    testWidgets('a provisional level carries the provisional label', (
      tester,
    ) async {
      // MADE-UP: the measured level comes from provisional thresholds.
      final body = editedSample(kJourneyEstimateReal, (b) {
        (_legJson(b, 'WOODLANDS')['measured']
                as Map<String, dynamic>)['level_is_provisional'] =
            true;
      });
      await _showLeg(tester, _leg(body, 'WOODLANDS'));

      const card = 'home.leg.WOODLANDS';
      expect(
        _inKey(
          card,
          find.text('Provisional level (from provisional detector thresholds)'),
        ),
        findsOneWidget,
      );
      expect(_textOf(tester, '$card.time'), 'Level measured 14:02');
      expect(tester.takeException(), isNull);
    });

    testWidgets('the time line of every state, word for word: a measured '
        'level carries the camera time, a model level the forecast time', (
      tester,
    ) async {
      // Both samples as they are, for every vehicle: the cameras measured
      // a level at 14:02.
      for (final sample in const [kJourneyEstimateReal, kJourneyEstimateDemo]) {
        for (final mode in const ['car', 'motorcycle', 'bus']) {
          for (final leg in journeyEstimateSample(sample).legs) {
            expect(leg.measured.observedAt, isNotNull);
            expect(leg.measured.congestionLevel, isNotNull);
            await _showLeg(tester, leg, travelMode: mode);
            final card = 'home.leg.${leg.checkpointCode}';
            expect(
              _textOf(tester, '$card.time'),
              leg.checkpointCode == 'WOODLANDS'
                  ? 'Level measured 14:02'
                  : 'From Woodlands 14:02',
              reason: '$sample $mode $card',
            );
          }
        }
      }

      // MADE-UP: the camera rows of 14:02 give no level ("incomplete"), the
      // forecast of 14:03 still has one. The card then shows the level of
      // the model.
      for (final sample in const [kJourneyEstimateReal, kJourneyEstimateDemo]) {
        final body = editedSample(sample, (b) {
          for (final leg in (b['legs'] as List).cast<Map>()) {
            (leg['measured'] as Map)
              ..['congestion_level'] = null
              ..['level_unavailable_reason'] = 'incomplete';
          }
        });
        for (final mode in const ['car', 'motorcycle', 'bus']) {
          for (final leg in JourneyEstimate.fromJson(body).legs) {
            expect(leg.measured.observedAt, isNotNull);
            await _showLeg(tester, leg, travelMode: mode);
            final card = 'home.leg.${leg.checkpointCode}';
            final reason = '$sample $mode $card';
            final texts = _textsIn(tester, card);
            if (leg.checkpointCode == 'WOODLANDS') {
              // The camera checkpoint keeps the time of its camera rows,
              // in words that claim no level for it.
              expect(
                _textOf(tester, '$card.time'),
                'Camera data from 14:02',
                reason: reason,
              );
            } else {
              // The checkpoint without cameras: a model level is never
              // shown as a level copied from the cameras at 14:02.
              expect(
                _textOf(tester, '$card.time'),
                'Forecast made 14:03',
                reason: reason,
              );
              expect(
                _inKey('$card.badge', find.text('Forecast, estimate')),
                findsOneWidget,
                reason: reason,
              );
              expect(texts.join(' '), isNot(contains('From ')), reason: reason);
              expect(texts.join(' '), isNot(contains('14:02')), reason: reason);
            }
            expect(
              texts.join(' ').toLowerCase(),
              isNot(contains('measured')),
              reason: reason,
            );
          }
        }
      }
    });

    testWidgets('the Malaysian checkpoint with a model level (no measured '
        'level): "Forecast, estimate" and "Forecast made", never "From '
        'Woodlands hh:mm"', (tester) async {
      // MADE-UP: Woodlands has camera rows at 14:02 but no level from them
      // (the block is incomplete). The forecast made at 14:03 has the level
      // HIGH at horizon 0, which the answer copies to BSI.
      final body = editedSample(kJourneyEstimateReal, (b) {
        (_legJson(b, 'JB_CIQ')['measured'] as Map<String, dynamic>)
          ..['congestion_level'] = null
          ..['level_unavailable_reason'] = 'incomplete';
      });
      final leg = _leg(body, 'JB_CIQ');
      expect(leg.measured.congestionLevel, isNull);
      expect(leg.measured.observedAt, isNotNull);
      expect(leg.horizons.first.congestionLevel, 'HIGH');
      await _showLeg(tester, leg);

      const card = 'home.leg.JB_CIQ';
      // The level of the model is the figure.
      expect(
        tester.widget(find.byKey(const Key('$card.figure'))),
        isA<LevelFigure>(),
      );
      expect(_inKey('$card.figure', find.text('Heavy')), findsOneWidget);
      // The words say forecast, in the badge and in the time line.
      expect(
        _inKey('$card.badge', find.text('Forecast, estimate')),
        findsOneWidget,
      );
      expect(_inKey('$card.badge', find.text('Estimate')), findsNothing);
      expect(_textOf(tester, '$card.sub'), 'No estimate yet');
      expect(_textOf(tester, '$card.time'), 'Forecast made 14:03');
      final all = _textsIn(tester, card).join(' | ');
      expect(all, isNot(contains('From Woodlands')));
      expect(all, isNot(contains('From the Singapore side')));
      expect(all, isNot(contains('14:02')));
      expect(all.toLowerCase(), isNot(contains('measured')));
      _expectNoMinutes(_textsIn(tester, card));

      // The same leg with its measured level: the copy of a camera level
      // reads "Estimate" and "From Woodlands 14:02", as before.
      await _showLeg(tester, _leg(sampleBody(kJourneyEstimateReal), 'JB_CIQ'));
      expect(_inKey('$card.badge', find.text('Estimate')), findsOneWidget);
      expect(_textOf(tester, '$card.time'), 'From Woodlands 14:02');
    });

    testWidgets('the Malaysian checkpoint with no level at all: "No data", '
        'and the camera rows of the source in words that claim no level', (
      tester,
    ) async {
      // MADE-UP: camera rows at 14:02 without a level, and no forecast.
      Map<String, dynamic> noLevel({required bool namesSource}) =>
          editedSample(kJourneyEstimateReal, (b) {
            final leg = _legJson(b, 'JB_CIQ');
            (leg['measured'] as Map<String, dynamic>)
              ..['congestion_level'] = null
              ..['level_unavailable_reason'] = 'incomplete';
            leg['forecast_status'] = 'no_forecast_yet';
            leg['forecast_generated_at'] = null;
            leg['forecast_age_seconds'] = null;
            leg['horizons'] = <Object>[];
            if (!namesSource) {
              leg['source_checkpoint'] = null;
            }
          });

      const card = 'home.leg.JB_CIQ';
      await _showLeg(tester, _leg(noLevel(namesSource: true), 'JB_CIQ'));
      expect(_textOf(tester, '$card.figure'), 'No data');
      expect(find.byKey(const Key('$card.badge')), findsNothing);
      expect(_textOf(tester, '$card.time'), 'Woodlands camera data from 14:02');
      expect(_textsIn(tester, card).join(' '), isNot(contains('From ')));

      await _showLeg(tester, _leg(noLevel(namesSource: false), 'JB_CIQ'));
      expect(
        _textOf(tester, '$card.time'),
        'Singapore-side camera data from 14:02',
      );
    });

    testWidgets('a time that is not on today\'s Singapore date carries its '
        'day, on every time line of the card', (tester) async {
      // The samples were measured on Wed 9 Dec 2026 at 14:02 SGT.
      final today = kJourneyNow;
      // MADE-UP "now": the next morning, and the last minute of the same
      // Singapore day (15:59 UTC is 23:59 SGT).
      final nextDay = DateTime.utc(2026, 12, 10, 1, 30);
      final lateSameDay = DateTime.utc(2026, 12, 9, 15, 59);
      // One second later it is 10 Dec in Singapore.
      final midnight = DateTime.utc(2026, 12, 9, 16);

      final real = sampleBody(kJourneyEstimateReal);
      final noMeasured = editedSample(kJourneyEstimateReal, (b) {
        for (final leg in (b['legs'] as List).cast<Map>()) {
          (leg['measured'] as Map)
            ..['congestion_level'] = null
            ..['level_unavailable_reason'] = 'incomplete';
        }
      });
      final noSource = editedSample(kJourneyEstimateReal, (b) {
        _legJson(b, 'JB_CIQ')['source_checkpoint'] = null;
      });

      Future<String> timeOf(
        Map<String, dynamic> body,
        String code,
        DateTime? now,
      ) async {
        await _showLeg(tester, _leg(body, code), now: now);
        return _textOf(tester, 'home.leg.$code.time');
      }

      // Today (and without a clock): the time alone.
      for (final now in [today, lateSameDay, null]) {
        expect(await timeOf(real, 'WOODLANDS', now), 'Level measured 14:02');
        expect(await timeOf(real, 'JB_CIQ', now), 'From Woodlands 14:02');
        expect(
          await timeOf(noMeasured, 'WOODLANDS', now),
          'Camera data from 14:02',
        );
        expect(await timeOf(noMeasured, 'JB_CIQ', now), 'Forecast made 14:03');
      }
      // Another Singapore day: the day stands with the time.
      for (final now in [nextDay, midnight]) {
        expect(
          await timeOf(real, 'WOODLANDS', now),
          'Level measured 9 Dec, 14:02',
        );
        expect(
          await timeOf(real, 'JB_CIQ', now),
          'From Woodlands 9 Dec, 14:02',
        );
        expect(
          await timeOf(noSource, 'JB_CIQ', now),
          'From the Singapore side 9 Dec, 14:02',
        );
        expect(
          await timeOf(noMeasured, 'WOODLANDS', now),
          'Camera data from 9 Dec, 14:02',
        );
        expect(
          await timeOf(noMeasured, 'JB_CIQ', now),
          'Forecast made 9 Dec, 14:03',
        );
      }
    });

    for (final brightness in Brightness.values) {
      testWidgets('the level figure is a pill: fill levelColor, text '
          'onLevelColor (${brightness.name} theme)', (tester) async {
        for (final level in const ['LOW', 'MODERATE', 'HIGH', 'SEVERE']) {
          // MADE-UP: the measured level set to each of the four levels.
          final body = editedSample(kJourneyEstimateReal, (b) {
            (_legJson(b, 'WOODLANDS')['measured']
                    as Map<String, dynamic>)['congestion_level'] =
                level;
          });
          await _showLeg(
            tester,
            _leg(body, 'WOODLANDS'),
            brightness: brightness,
          );

          const figure = 'home.leg.WOODLANDS.figure';
          final pill = tester.widget<Container>(
            _inKey(figure, find.byType(Container)).first,
          );
          // Rule (contract 2.0, level figure rule).
          expect((pill.decoration! as BoxDecoration).color, levelColor(level));
          final word = tester.widget<Text>(_inKey(figure, find.byType(Text)));
          expect(word.style!.color, onLevelColor(level));
          final icon = tester.widget<Icon>(_inKey(figure, find.byType(Icon)));
          expect(icon.icon, levelIcon(level));
          expect(icon.color, onLevelColor(level));
          // Never level-coloured text on the card.
          for (final text in tester.widgetList<Text>(
            _inKey('home.leg.WOODLANDS', find.byType(Text)),
          )) {
            expect(text.style?.color, isNot(levelColor(level)));
          }
        }
      });
    }

    testWidgets('small screens: two cards side by side at 360 and 320 dp '
        'without overflow', (tester) async {
      for (final size in const [_phone, _smallPhone]) {
        for (final sample in const [
          kJourneyEstimateReal,
          kJourneyEstimateDemo,
        ]) {
          final estimate = journeyEstimateSample(sample);
          await _show(
            tester,
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (final leg in estimate.legs) ...[
                  if (leg.position > 1) const SizedBox(width: 8),
                  Expanded(
                    child: CheckpointWaitingCard(
                      keyPrefix: 'home.leg.${leg.checkpointCode}',
                      data: WaitingCardData.fromLeg(leg, travelMode: 'car'),
                    ),
                  ),
                ],
              ],
            ),
            size: size,
          );
          expect(tester.takeException(), isNull);
          expect(
            tester.getRect(find.byKey(const Key('home.leg.JB_CIQ'))).right,
            lessThanOrEqualTo(size.width - 16),
          );
        }
      }
    });
  });

  group('FA-11 CheckpointWaitingCard, Planner variant', () {
    test('a forecast made on another day than the screen carries its day', () {
      final departure = journeyPlanSample(kJourneyPlanDemo).departures.first;
      final leg = departure.legs[0];
      final made = leg.forecastGeneratedAt!;

      String? timeOf(DateTime? now) => WaitingCardData.fromPlanLeg(
        leg,
        travelMode: 'car',
        estimateBasis: departure.estimateBasis,
        synthetic: true,
        now: now,
      ).timeLine;

      // Same Singapore day: the clock time is enough.
      expect(
        timeOf(made.add(const Duration(minutes: 2))),
        'Forecast made 14:03',
      );
      // The answer is looked at on the next day: the day is shown, so an
      // old time never reads as one of today.
      expect(
        timeOf(made.add(const Duration(hours: 12))),
        'Forecast made 9 Dec, 14:03',
      );
    });

    testWidgets('a forecast-based leg with minutes, and its paired leg', (
      tester,
    ) async {
      final departure = journeyPlanSample(kJourneyPlanDemo).departures.first;
      expect(departure.estimateBasis, 'forecast');

      await _showPlanLeg(
        tester,
        departure.legs[0],
        estimateBasis: departure.estimateBasis,
        synthetic: true,
      );
      const woodlands = 'trip.leg.WOODLANDS';
      expect(_textOf(tester, '$woodlands.title'), 'Woodlands (Singapore)');
      expect(_textOf(tester, '$woodlands.figure'), '22.4 min');
      expect(_inKey('$woodlands.badge', find.text('Forecast')), findsOneWidget);
      expect(
        _textOf(tester, '$woodlands.sub'),
        'Model estimate, confidence: Unavailable',
      );
      expect(_textOf(tester, '$woodlands.time'), 'Forecast made 14:03');

      await _showPlanLeg(
        tester,
        departure.legs[1],
        estimateBasis: departure.estimateBasis,
        synthetic: true,
      );
      const jb = 'trip.leg.JB_CIQ';
      expect(_textOf(tester, '$jb.title'), 'Johor Bahru CIQ (BSI)');
      expect(_inKey('$jb.figure', find.text('Moderate')), findsOneWidget);
      expect(
        _inKey('$jb.badge', find.text('Forecast, estimate')),
        findsOneWidget,
      );
      expect(
        _textOf(tester, '$jb.sub'),
        'No estimate yet. Copied from Woodlands',
      );
      expect(_textOf(tester, '$jb.time'), 'Forecast made 14:03');
      _expectNoMinutes(_textsIn(tester, jb));
    });

    testWidgets('a pattern-based leg: "Usual pattern" and its counts', (
      tester,
    ) async {
      final plan = journeyPlanSample(kJourneyPlanPattern);
      final first = plan.departures.first;
      expect(first.estimateBasis, 'historical_pattern');

      // With demonstration data the count is of generated values.
      await _showPlanLeg(
        tester,
        first.legs[0],
        estimateBasis: first.estimateBasis,
        synthetic: true,
      );
      const woodlands = 'trip.leg.WOODLANDS';
      expect(_textOf(tester, '$woodlands.figure'), '31.5 min');
      expect(
        _inKey('$woodlands.badge', find.text('Usual pattern')),
        findsOneWidget,
      );
      expect(
        _textOf(tester, '$woodlands.sub'),
        'Typical past wait, 12 generated values',
      );
      expect(_textOf(tester, '$woodlands.time'), 'From 8 past days');

      // The same leg as an answer of reports.
      await _showPlanLeg(
        tester,
        first.legs[0],
        estimateBasis: first.estimateBasis,
      );
      expect(
        _textOf(tester, '$woodlands.sub'),
        'Typical past wait, 12 reports',
      );

      // The paired leg of a pattern-based departure.
      await _showPlanLeg(
        tester,
        first.legs[1],
        estimateBasis: first.estimateBasis,
      );
      expect(
        _inKey('trip.leg.JB_CIQ.badge', find.text('Usual pattern, estimate')),
        findsOneWidget,
      );
      expect(_textOf(tester, 'trip.leg.JB_CIQ.time'), 'From 8 past days');

      // A fallback cell says so.
      final last = plan.departures.last;
      await _showPlanLeg(
        tester,
        last.legs[0],
        estimateBasis: last.estimateBasis,
      );
      expect(_textOf(tester, '$woodlands.figure'), '9.0 min');
      expect(
        _textOf(tester, '$woodlands.sub'),
        'Typical past wait, 38 reports (all days at this hour)',
      );
      expect(_textOf(tester, '$woodlands.time'), 'From 24 past days');
      expect(tester.takeException(), isNull);
    });

    testWidgets('O5 no minutes: the level with "Wait: no estimate yet"', (
      tester,
    ) async {
      final departure = journeyPlanSample(kJourneyPlanReal).departures.first;
      await _showPlanLeg(
        tester,
        departure.legs[0],
        estimateBasis: departure.estimateBasis,
      );

      const card = 'trip.leg.WOODLANDS';
      expect(_inKey('$card.figure', find.text('Heavy')), findsOneWidget);
      expect(_inKey('$card.badge', find.text('Forecast')), findsOneWidget);
      expect(_textOf(tester, '$card.sub'), 'Wait: no estimate yet');
      _expectNoMinutes(_textsIn(tester, card));
    });

    testWidgets('O2 Motorcycle: "estimated for cars only", also when the '
        'answer holds car minutes', (tester) async {
      final own = journeyPlanSample(kJourneyPlanMotorcycleDemo)
          .departures
          .first;
      final woodlandsLeg = own.legs.firstWhere(
        (leg) => leg.checkpointCode == 'WOODLANDS',
      );
      await _showPlanLeg(
        tester,
        woodlandsLeg,
        estimateBasis: own.estimateBasis,
        travelMode: 'motorcycle',
        synthetic: true,
      );
      const card = 'trip.leg.WOODLANDS';
      expect(_textOf(tester, '$card.sub'), 'Wait: estimated for cars only');
      _expectNoMinutes(_textsIn(tester, card));

      // The CAR plan shown for a motorcycle: its minutes stay away.
      final car = journeyPlanSample(kJourneyPlanDemo).departures.first;
      await _showPlanLeg(
        tester,
        car.legs[0],
        estimateBasis: car.estimateBasis,
        travelMode: 'motorcycle',
        synthetic: true,
      );
      expect(_textOf(tester, '$card.sub'), 'Wait: estimated for cars only');
      expect(_textsIn(tester, card).join(' '), isNot(contains('22.4')));
      _expectNoMinutes(_textsIn(tester, card));
    });

    testWidgets('an option that cannot be used: "No estimate" and the '
        'reason', (tester) async {
      // MADE-UP: the first option is unusable.
      final plan = JourneyPlan.fromJson(
        editedSample(kJourneyPlanReal, (b) {
          final departure = (b['departures'] as List).first as Map;
          for (final leg in (departure['legs'] as List).cast<Map>()) {
            leg['congestion_level'] = null;
            leg['unavailable_reason'] = 'forecast_stale';
          }
        }),
      );
      final departure = plan.departures.first;
      await _showPlanLeg(
        tester,
        departure.legs[0],
        estimateBasis: departure.estimateBasis,
      );

      const card = 'trip.leg.WOODLANDS';
      expect(_textOf(tester, '$card.figure'), 'No estimate');
      expect(
        _textOf(tester, '$card.sub'),
        'No estimate: the newest forecast is too old',
      );
      _expectNoMinutes(_textsIn(tester, card));
    });

    testWidgets('a plan leg never shows "Measured"', (tester) async {
      for (final sample in const [
        kJourneyPlanReal,
        kJourneyPlanDemo,
        kJourneyPlanMotorcycleDemo,
        kJourneyPlanPattern,
      ]) {
        final plan = journeyPlanSample(sample);
        for (final departure in plan.departures) {
          for (final leg in departure.legs) {
            await _showPlanLeg(
              tester,
              leg,
              estimateBasis: departure.estimateBasis,
              travelMode: plan.travelMode,
              synthetic: plan.dataSource == 'synthetic',
            );
            final texts = _textsIn(tester, 'trip.leg.${leg.checkpointCode}');
            // Rule (contract 2.2.1): a planner leg is never a measurement.
            expect(
              texts.join(' ').toLowerCase(),
              isNot(contains('measured')),
              reason: '$sample ${departure.departureAt} ${leg.checkpointCode}',
            );
            // The badge always names the basis.
            expect(
              _textsIn(tester, 'trip.leg.${leg.checkpointCode}.badge').single,
              anyOf(
                'Forecast',
                'Usual pattern',
                'Forecast, estimate',
                'Usual pattern, estimate',
              ),
            );
            expect(tester.takeException(), isNull);
          }
        }
      }
    });
  });

  group('FA-12 TotalWaitingTimeCard', () {
    Future<void> showTotal(
      WidgetTester tester, {
      required double? minutes,
      required String? reason,
      Size size = _phone,
    }) => _show(
      tester,
      TotalWaitingTimeCard(
        keyPrefix: 'home.total',
        minutes: minutes,
        reason: reason,
      ),
      size: size,
    );

    testWidgets('a total: the minutes of the API', (tester) async {
      // MADE-UP total, as an API answer would give it.
      await showTotal(tester, minutes: 41.7, reason: null);

      expect(find.byKey(const Key('home.total')), findsOneWidget);
      expect(find.text('Total Estimated Waiting Time'), findsOneWidget);
      expect(_textOf(tester, 'home.total.value'), '41.7 min');
      expect(
        _textOf(tester, 'home.total.reason'),
        'Both checkpoints, model estimate',
      );
    });

    for (final (reason, line) in const [
      ('leg_unavailable', 'A checkpoint has no current forecast.'),
      (
        'travel_mode_not_modelled',
        'Waiting times are estimated for cars only.',
      ),
      (
        'malaysian_side_no_estimate',
        'No waiting-time estimate for the Malaysian side yet.',
      ),
      ('not_enough_measured_data', 'Not enough measured waiting times yet.'),
    ]) {
      testWidgets('O5 no total ($reason): "Not available" with the reason', (
        tester,
      ) async {
        await showTotal(tester, minutes: null, reason: reason);

        // Rule (hard rule): a missing total is words, never 0.
        expect(_textOf(tester, 'home.total.value'), 'Not available');
        expect(_textOf(tester, 'home.total.reason'), line);
        _expectNoMinutes(_textsIn(tester, 'home.total'));
      });
    }

    testWidgets('the totals of the samples', (tester) async {
      for (final sample in const [kJourneyEstimateReal, kJourneyEstimateDemo]) {
        final total = journeyEstimateSample(sample).totals.first;
        await showTotal(
          tester,
          minutes: total.totalWaitMinutes,
          reason: total.totalUnavailableReason,
          size: _smallPhone,
        );
        expect(_textOf(tester, 'home.total.value'), 'Not available');
        expect(
          _textOf(tester, 'home.total.reason'),
          'No waiting-time estimate for the Malaysian side yet.',
        );
        expect(tester.takeException(), isNull);
      }
    });

    testWidgets('the card never says "journey time"', (tester) async {
      await showTotal(tester, minutes: 41.7, reason: null);
      expect(
        _textsIn(tester, 'home.total').join(' ').toLowerCase(),
        isNot(contains('journey')),
      );
    });
  });

  group('About these figures', () {
    Future<void> open(
      WidgetTester tester, {
      required AboutTopic topic,
      required bool demo,
      int? minObservations,
      Size size = _phone,
    }) async {
      await _show(
        tester,
        Builder(
          builder: (context) => TextButton(
            key: const Key('MADEUP.open'),
            onPressed: () => showAboutFigures(
              context,
              topic: topic,
              demo: demo,
              minObservations: minObservations,
            ),
            child: const Text('MADEUP open'),
          ),
        ),
        size: size,
      );
      await tester.tap(find.byKey(const Key('MADEUP.open')));
      await tester.pumpAndSettle();
    }

    List<String> statementIds(WidgetTester tester) => tester
        .widget<AboutFiguresSheet>(find.byType(AboutFiguresSheet))
        .statements
        .map((s) => s.$1)
        .toList();

    testWidgets('Home, real data: A1 to A7 and A9', (tester) async {
      await open(tester, topic: AboutTopic.home, demo: false);

      expect(find.byKey(const Key('about.sheet')), findsOneWidget);
      expect(find.text('About these figures'), findsOneWidget);
      expect(statementIds(tester), [
        'A1',
        'A2',
        'A3',
        'A4',
        'A5',
        'A6',
        'A7',
        'A9',
      ]);
      expect(find.byKey(const Key('about.A1')), findsOneWidget);
      expect(
        find.textContaining(
          'Levels (Low, Moderate, Heavy, Severe) come from vehicle counts',
          findRichText: true,
        ),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('demonstration data adds A8; the Planner adds A10 and A11', (
      tester,
    ) async {
      await open(tester, topic: AboutTopic.analytics, demo: true);
      expect(statementIds(tester), [
        'A1',
        'A2',
        'A3',
        'A4',
        'A5',
        'A6',
        'A7',
        'A8',
        'A9',
      ]);
      Navigator.of(tester.element(find.byKey(const Key('about.sheet')))).pop();
      await tester.pumpAndSettle();

      await open(tester, topic: AboutTopic.planner, demo: false);
      expect(statementIds(tester), [
        'A1',
        'A2',
        'A3',
        'A4',
        'A5',
        'A6',
        'A7',
        'A9',
        'A10',
        'A11',
      ]);
    });

    testWidgets('the limit of "few reports" is the API\'s number, or no '
        'number', (tester) async {
      await open(
        tester,
        topic: AboutTopic.analytics,
        demo: false,
        minObservations: 30,
      );
      final withNumber = tester
          .widget<AboutFiguresSheet>(find.byType(AboutFiguresSheet))
          .statements
          .firstWhere((s) => s.$1 == 'A6')
          .$3;
      expect(withNumber, contains("Fewer than 30 is marked as 'few reports'."));
      Navigator.of(tester.element(find.byKey(const Key('about.sheet')))).pop();
      await tester.pumpAndSettle();

      await open(tester, topic: AboutTopic.home, demo: false);
      final withoutNumber = tester
          .widget<AboutFiguresSheet>(find.byType(AboutFiguresSheet))
          .statements
          .firstWhere((s) => s.$1 == 'A6')
          .$3;
      // Rule (hard rule): the app invents no number.
      expect(withoutNumber, isNot(contains(RegExp(r'\d'))));
    });

    testWidgets('small screens: the sheet scrolls to its last statement at '
        '320 x 568 without overflow', (tester) async {
      await open(
        tester,
        topic: AboutTopic.planner,
        demo: true,
        minObservations: 30,
        size: _smallPhone,
      );
      expect(tester.takeException(), isNull);
      // The sheet is a scrolling list, not a column.
      expect(
        tester.widget(find.byKey(const Key('about.sheet'))),
        isA<ListView>(),
      );

      await tester.scrollUntilVisible(
        find.byKey(const Key('about.A11')),
        200,
        scrollable: find.descendant(
          of: find.byKey(const Key('about.sheet')),
          matching: find.byType(Scrollable),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('about.A11')), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });
}
