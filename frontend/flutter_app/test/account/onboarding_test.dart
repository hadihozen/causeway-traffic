// Account tests: onboarding and travel preferences through
// GET/PUT /users/preferences (contract 6.4, ON9-1 to ON9-5, PV9-1;
// T9A-09 to T9A-12). Values marked MADE-UP are invented.
//
// Since the review of 9 December 2026 (R25, R29) the save of the first
// mode also stores the shared journey selection from the usual direction
// and the preferred checkpoint, when the phone holds none yet, and the two
// texts of the first mode say what the answers really do and name
// "Profile". The save of the edit mode (Profile > Travel preferences)
// stores no journey: that page has no intro that would say so.

import 'dart:async';

import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/onboarding/onboarding_screen.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/services/key_value_store.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

// R25, R29: the texts say what is true and name the tab "Profile".
const String _intro =
    'These answers set your first journey on Home, Analytics and Planner, '
    'when none is saved on this phone yet. They are also the defaults of '
    '"Compare both crossings" and are used for your alerts. You can change '
    'them later in Profile > Travel preferences.';
const String _closing =
    'Local alerts can be turned on later in Profile > Alerts.';
const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';

const SignedIn _newGuest = SignedIn(isGuest: true, needsOnboarding: true);

/// The stored form of the first-run journey (car, Singapore to Malaysia,
/// Woodlands and BSI).
const String _default = 'car|SG_TO_MY|CAUSEWAY';

Future<void> _frames(WidgetTester tester, [int count = 10]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _pumpOnboarding(
  WidgetTester tester,
  TestApis apis, {
  bool editMode = false,
  SessionState session = _newGuest,
  MemoryKeyValueStore? keyValues,
}) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: OnboardingScreen(editMode: editMode),
    location: editMode ? AppRoutes.settingsPreferences : AppRoutes.onboarding,
    apis: apis,
    session: session,
    keyValues: keyValues,
  );
  await _frames(tester, 3);
}

/// Scrolls the list until `finder` is built and visible, then taps it.
Future<void> _scrollAndTap(WidgetTester tester, Finder finder) async {
  await _reveal(tester, finder);
  await tester.tap(finder);
  await _frames(tester, 3);
}

ChoiceChip _chip(WidgetTester tester, String key) =>
    tester.widget<ChoiceChip>(find.byKey(Key(key)));

void _stubPutEcho(TestApis apis) {
  when(() => apis.users.putPreferences(any())).thenAnswer(
    (invocation) async => invocation.positionalArguments.first as Preferences,
  );
}

Preferences _captured(TestApis apis) =>
    verify(() => apis.users.putPreferences(captureAny())).captured.single
        as Preferences;

SessionState _session(WidgetTester tester) =>
    ProviderScope.containerOf(tester.element(find.byType(OnboardingScreen)))
        .read(sessionProvider);

/// Jumps the list back to the top, then scrolls down until `finder` is
/// visible (a finder skips list items outside the viewport).
Future<void> _reveal(WidgetTester tester, Finder finder) async {
  final scrollable = find.byType(Scrollable).first;
  tester.state<ScrollableState>(scrollable).position.jumpTo(0);
  await tester.pump();
  await tester.scrollUntilVisible(finder, 200, scrollable: scrollable);
  // One frame, so the scroll is laid out before a tap reads the position
  // (the intro is longer since R25: a chip can be built below the screen).
  await tester.pump();
}

/// A store whose read fails (MADE-UP failure).
class _UnreadableStore extends MemoryKeyValueStore {
  @override
  Future<String?> getString(String key) async =>
      throw StateError('MADE-UP: the store cannot be read');
}

/// A store whose read of the journey selection never ends (a phone whose
/// store does not answer).
class _NeverReadStore extends MemoryKeyValueStore {
  @override
  Future<String?> getString(String key) => key == kJourneySelectionKey
      ? Completer<String?>().future
      : super.getString(key);
}

ProviderContainer _container(KeyValueStore store) {
  final container = ProviderContainer(
    overrides: [keyValueStoreProvider.overrideWithValue(store)],
  );
  addTearDown(container.dispose);
  return container;
}

void main() {
  setUpAll(registerFallbacks);

  group('R25, R29: the first journey from the travel answers', () {
    test('the usual direction and the crossing of the preferred checkpoint; '
        'an answer that was not given keeps the default; the vehicle is '
        'not asked and stays the car', () {
      JourneySelection? from(String? direction, String? checkpoint) =>
          journeySelectionFromAnswers(
            usualDirection: direction,
            preferredCheckpointCode: checkpoint,
          );

      expect(encodeJourneySelection(kDefaultJourneySelection), _default);
      expect(
        {
          for (final code in const [
            'WOODLANDS',
            'JB_CIQ',
            'TUAS',
            'SECOND_LINK',
          ])
            code: encodeJourneySelection(from('MY_TO_SG', code)!),
        },
        {
          'WOODLANDS': 'car|MY_TO_SG|CAUSEWAY',
          'JB_CIQ': 'car|MY_TO_SG|CAUSEWAY',
          'TUAS': 'car|MY_TO_SG|SECOND_LINK',
          'SECOND_LINK': 'car|MY_TO_SG|SECOND_LINK',
        },
      );
      // Only one of the two answers.
      expect(
        encodeJourneySelection(from('MY_TO_SG', null)!),
        'car|MY_TO_SG|CAUSEWAY',
      );
      expect(
        encodeJourneySelection(from(null, 'TUAS')!),
        'car|SG_TO_MY|SECOND_LINK',
      );
      // Neither answer, or codes the selection does not know (MADE-UP):
      // there is nothing to store.
      expect(from(null, null), isNull);
      expect(from('NORTH', 'MADEUP_GATE'), isNull);
      expect(
        encodeJourneySelection(from('NORTH', 'TUAS')!),
        'car|SG_TO_MY|SECOND_LINK',
      );
    });

    test('seedFromAnswers stores the selection when the phone holds none, '
        'and the shared state is that journey, stored', () async {
      final store = MemoryKeyValueStore();
      final container = _container(store);

      final seeded = await container
          .read(journeySelectionProvider.notifier)
          .seedFromAnswers(
            usualDirection: 'MY_TO_SG',
            preferredCheckpointCode: 'TUAS',
          );

      expect(seeded, isTrue);
      expect(store.values[kJourneySelectionKey], 'car|MY_TO_SG|SECOND_LINK');
      final state = container.read(journeySelectionProvider)!;
      expect(encodeJourneySelection(state.value), 'car|MY_TO_SG|SECOND_LINK');
      expect(state.isStored, isTrue);
      // The slow first read of the store does not put the default back.
      await Future<void>.delayed(Duration.zero);
      expect(
        encodeJourneySelection(container.read(journeySelectionProvider)!.value),
        'car|MY_TO_SG|SECOND_LINK',
      );
    });

    test('seedFromAnswers never replaces a journey that is stored, or one '
        'chosen in this run, and stores nothing without an answer', () async {
      // Stored in an earlier run.
      final stored = MemoryKeyValueStore()
        ..values[kJourneySelectionKey] = 'bus|SG_TO_MY|CAUSEWAY';
      final first = _container(stored);
      expect(
        await first
            .read(journeySelectionProvider.notifier)
            .seedFromAnswers(
              usualDirection: 'MY_TO_SG',
              preferredCheckpointCode: 'TUAS',
            ),
        isFalse,
      );
      expect(stored.values[kJourneySelectionKey], 'bus|SG_TO_MY|CAUSEWAY');
      await Future<void>.delayed(Duration.zero);
      expect(
        encodeJourneySelection(first.read(journeySelectionProvider)!.value),
        'bus|SG_TO_MY|CAUSEWAY',
      );

      // Chosen in this run (the save of the choice is not needed for it).
      final chosenStore = MemoryKeyValueStore();
      final second = _container(chosenStore);
      await second
          .read(journeySelectionProvider.notifier)
          .set(
            const JourneySelection(
              travelMode: 'motorcycle',
              direction: 'SG_TO_MY',
              crossing: 'SECOND_LINK',
            ),
          );
      expect(
        await second
            .read(journeySelectionProvider.notifier)
            .seedFromAnswers(
              usualDirection: 'MY_TO_SG',
              preferredCheckpointCode: 'WOODLANDS',
            ),
        isFalse,
      );
      expect(
        chosenStore.values[kJourneySelectionKey],
        'motorcycle|SG_TO_MY|SECOND_LINK',
      );

      // No answer about the journey: nothing is stored, the first run stays
      // a first run (the panel opens expanded).
      final empty = MemoryKeyValueStore();
      final third = _container(empty);
      expect(
        await third
            .read(journeySelectionProvider.notifier)
            .seedFromAnswers(
              usualDirection: null,
              preferredCheckpointCode: null,
            ),
        isFalse,
      );
      expect(empty.values, isEmpty);
      await Future<void>.delayed(Duration.zero);
      expect(third.read(journeySelectionProvider)!.isStored, isFalse);
    });

    test('seedFromAnswers leaves a store alone that cannot be read (a '
        'selection may be stored there)', () async {
      final store = _UnreadableStore();
      final container = _container(store);

      expect(
        await container
            .read(journeySelectionProvider.notifier)
            .seedFromAnswers(
              usualDirection: 'MY_TO_SG',
              preferredCheckpointCode: 'TUAS',
            ),
        isFalse,
      );
      expect(store.values, isEmpty);
    });
  });

  testWidgets('T9A-09 ON9-2: while getPreferences is pending the screen shows '
      'state.loading', (tester) async {
    final apis = TestApis();
    final pending = Completer<Preferences>();
    when(() => apis.users.getPreferences()).thenAnswer((_) => pending.future);

    // Rule (contract ON9-2): loading -> LoadingState.
    await _pumpOnboarding(tester, apis);

    expect(find.byKey(const Key('state.loading')), findsOneWidget);
    expect(find.text('Loading...'), findsOneWidget);
    expect(find.byKey(const Key('onboarding.save')), findsNothing);
    // First mode: Skip is there while loading.
    expect(find.byKey(const Key('onboarding.skip')), findsOneWidget);
  });

  testWidgets('T9A-09 ON9-2: an error shows state.error with the error text '
      'and, in first mode, onboarding.skip', (tester) async {
    final apis = TestApis();
    when(() => apis.users.getPreferences())
        .thenAnswer((_) async => throw kNetworkError);

    // Rule (contract ON9-2): error -> ErrorState with retry; Skip still shown in first mode.
    await _pumpOnboarding(tester, apis);

    expect(find.byKey(const Key('state.error')), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('state.error')),
        matching: find.text(_networkText),
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('state.retry')), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('onboarding.skip')),
        matching: find.text('Skip for now'),
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('onboarding.save')), findsNothing);
  });

  testWidgets('ON9-2: state.retry loads the preferences again and then shows '
      'the questions', (tester) async {
    final apis = TestApis();
    var calls = 0;
    when(() => apis.users.getPreferences()).thenAnswer((_) async {
      calls++;
      if (calls == 1) {
        throw kNetworkError;
      }
      return Preferences.fromJson(
        sampleBody('EMPTY_TEST_DB__users_preferences'),
      );
    });
    await _pumpOnboarding(tester, apis);
    expect(find.byKey(const Key('state.error')), findsOneWidget);

    // Rule (contract ON9-2): retry = ref.invalidate(preferencesProvider).
    await tester.tap(find.byKey(const Key('state.retry')));
    await _frames(tester, 3);

    verify(() => apis.users.getPreferences()).called(2);
    expect(find.byKey(const Key('state.error')), findsNothing);
    expect(find.text('How do you travel across?'), findsOneWidget);
  });

  testWidgets('ON9-2: in edit mode an error shows no Skip button', (
    tester,
  ) async {
    final apis = TestApis();
    when(() => apis.users.getPreferences())
        .thenAnswer((_) async => throw kNetworkError);
    // Rule (contract ON9-2, ON9-5): Skip exists in first mode only.
    await _pumpOnboarding(
      tester,
      apis,
      editMode: true,
      session: const SignedIn(isGuest: true),
    );
    expect(find.byKey(const Key('state.error')), findsOneWidget);
    expect(find.byKey(const Key('onboarding.skip')), findsNothing);
  });

  testWidgets('ON9-1, ON9-3, ON9-5: first mode shows the title, the intro, the '
      'four questions with their chip labels and the closing text', (
    tester,
  ) async {
    final apis = TestApis();
    // Rule (contract ON9-1, ON9-3): first-mode layout with every chip.
    await _pumpOnboarding(tester, apis);

    expect(
      find.descendant(
        of: find.byType(AppBar),
        matching: find.text('A few questions'),
      ),
      findsOneWidget,
    );
    expect(find.text(_intro), findsOneWidget);
    const chips = {
      'onboarding.commuter.daily_commuter': 'Daily commuter',
      'onboarding.commuter.frequent_traveller': 'Frequent traveller',
      'onboarding.commuter.occasional_traveller': 'Occasional traveller',
      'onboarding.commuter.tourist': 'Tourist',
      'onboarding.direction.SG_TO_MY': 'Singapore to Malaysia',
      'onboarding.direction.MY_TO_SG': 'Malaysia to Singapore',
      'onboarding.checkpoint.WOODLANDS': 'Woodlands (Singapore)',
      'onboarding.checkpoint.TUAS': 'Tuas (Singapore)',
      'onboarding.checkpoint.JB_CIQ': 'Johor Bahru CIQ (BSI)',
      'onboarding.checkpoint.SECOND_LINK': 'Sultan Abu Bakar Complex (KSAB)',
      'onboarding.period.night': 'Night (00:00 to 06:00)',
      'onboarding.period.morning': 'Morning (06:00 to 12:00)',
      'onboarding.period.afternoon': 'Afternoon (12:00 to 18:00)',
      'onboarding.period.evening': 'Evening (18:00 to 24:00)',
      'onboarding.period.varies': 'It varies',
    };
    for (final entry in chips.entries) {
      final chip = find.byKey(Key(entry.key));
      await _reveal(tester, chip);
      expect(
        find.descendant(of: chip, matching: find.text(entry.value)),
        findsOneWidget,
        reason: entry.key,
      );
      // EMPTY preferences: nothing is answered yet.
      expect(_chip(tester, entry.key).selected, isFalse, reason: entry.key);
    }
    // Bottom to top, scrolling up.
    for (final question in [
      'When do you usually travel?',
      'Which checkpoint do you prefer?',
      'Which way do you usually go?',
      'How do you travel across?',
    ]) {
      await _reveal(tester, find.text(question));
      expect(find.text(question), findsOneWidget);
    }
    await _reveal(tester, find.text(_closing));
    expect(find.text(_closing), findsOneWidget);
  });

  testWidgets('ON9-2: the chips are pre-filled from the answer (MADE-UP '
      'stored preferences)', (tester) async {
    final apis = TestApis();
    when(() => apis.users.getPreferences()).thenAnswer(
      (_) async => Preferences.fromJson(
        editedSample('EMPTY_TEST_DB__users_preferences', (body) {
          body['commuter_type'] = 'tourist';
          body['usual_direction'] = 'MY_TO_SG';
          body['preferred_checkpoint_code'] = 'SECOND_LINK';
          body['usual_travel_period'] = 'evening';
          body['onboarding_completed'] = true;
        }),
      ),
    );
    // Rule (contract ON9-2): data -> the four questions pre-filled from it.
    await _pumpOnboarding(
      tester,
      apis,
      editMode: true,
      session: const SignedIn(isGuest: true),
    );

    expect(_chip(tester, 'onboarding.commuter.tourist').selected, isTrue);
    expect(
      _chip(tester, 'onboarding.commuter.daily_commuter').selected,
      isFalse,
    );
    expect(_chip(tester, 'onboarding.direction.MY_TO_SG').selected, isTrue);
    expect(_chip(tester, 'onboarding.direction.SG_TO_MY').selected, isFalse);
    // Each chip is scrolled to before it is read (the list is lazy).
    await _reveal(
      tester,
      find.byKey(const Key('onboarding.checkpoint.SECOND_LINK')),
    );
    expect(_chip(tester, 'onboarding.checkpoint.SECOND_LINK').selected, isTrue);
    await _reveal(tester, find.byKey(const Key('onboarding.period.evening')));
    expect(_chip(tester, 'onboarding.period.evening').selected, isTrue);
  });

  testWidgets('T9A-10 ON9-3, ON9-4: MY_TO_SG and JB_CIQ then Save send exactly '
      'the five keys, nulls included, and end onboarding', (tester) async {
    final apis = TestApis();
    final store = MemoryKeyValueStore();
    _stubPutEcho(apis);
    await _pumpOnboarding(tester, apis, keyValues: store);
    expect(_session(tester), isA<SignedIn>());
    expect((_session(tester) as SignedIn).needsOnboarding, isTrue);

    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.direction.MY_TO_SG')),
    );
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.checkpoint.JB_CIQ')),
    );
    await _reveal(
      tester,
      find.byKey(const Key('onboarding.direction.MY_TO_SG')),
    );
    expect(_chip(tester, 'onboarding.direction.MY_TO_SG').selected, isTrue);
    await _reveal(
      tester,
      find.byKey(const Key('onboarding.checkpoint.JB_CIQ')),
    );
    expect(_chip(tester, 'onboarding.checkpoint.JB_CIQ').selected, isTrue);

    // Rule (contract ON9-4): Save -> putPreferences with all five keys; first mode -> markOnboardingDone.
    await _scrollAndTap(tester, find.byKey(const Key('onboarding.save')));

    expect(_captured(apis).toUpdateJson(), {
      'commuter_type': null,
      'usual_direction': 'MY_TO_SG',
      'preferred_checkpoint_code': 'JB_CIQ',
      'usual_travel_period': null,
      'onboarding_completed': true,
    });
    final session = _session(tester);
    expect(session, isA<SignedIn>());
    expect((session as SignedIn).needsOnboarding, isFalse);
    expect(session.isGuest, isTrue);
    // R25, R29: the answers are also the first journey of Home, Analytics
    // and Planner (JB_CIQ is on the Causeway; the vehicle is not asked).
    expect(store.values[kJourneySelectionKey], 'car|MY_TO_SG|CAUSEWAY');
  });

  testWidgets('R25, R29: a journey already saved on the phone is not '
      'replaced by the answers', (tester) async {
    final apis = TestApis();
    final store = MemoryKeyValueStore()
      ..values[kJourneySelectionKey] = 'motorcycle|SG_TO_MY|CAUSEWAY';
    _stubPutEcho(apis);
    await _pumpOnboarding(tester, apis, keyValues: store);
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.direction.MY_TO_SG')),
    );
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.checkpoint.TUAS')),
    );

    await _scrollAndTap(tester, find.byKey(const Key('onboarding.save')));

    expect(_captured(apis).usualDirection, 'MY_TO_SG');
    expect((_session(tester) as SignedIn).needsOnboarding, isFalse);
    expect(store.values[kJourneySelectionKey], 'motorcycle|SG_TO_MY|CAUSEWAY');
  });

  testWidgets('R25, R29: a store that does not answer never keeps the user '
      'on onboarding: after 2 s the save ends it without a journey', (
    tester,
  ) async {
    final apis = TestApis();
    final store = _NeverReadStore();
    _stubPutEcho(apis);
    await _pumpOnboarding(tester, apis, keyValues: store);
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.direction.MY_TO_SG')),
    );

    await _scrollAndTap(tester, find.byKey(const Key('onboarding.save')));
    // The answers are saved; the screen still waits for the store.
    expect(_captured(apis).usualDirection, 'MY_TO_SG');
    expect((_session(tester) as SignedIn).needsOnboarding, isTrue);

    await tester.pump(const Duration(seconds: 2));
    await _frames(tester, 2);
    expect((_session(tester) as SignedIn).needsOnboarding, isFalse);
    expect(store.values, isEmpty);
  });

  testWidgets('R25, R29: in the app, the answers Malaysia to Singapore and '
      'Tuas open Home on that journey; the first estimate is asked for it '
      'and none for the default journey', (tester) async {
    setPhoneSize(tester);
    final apis = TestApis();
    final store = MemoryKeyValueStore();
    _stubPutEcho(apis);
    await pumpApp(
      tester,
      apis: apis,
      session: _newGuest,
      keyValues: store,
      initialLocation: AppRoutes.home,
    );
    await _frames(tester, 5);
    expect(find.byType(OnboardingScreen), findsOneWidget);
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.direction.MY_TO_SG')),
    );
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.checkpoint.TUAS')),
    );

    await _scrollAndTap(tester, find.byKey(const Key('onboarding.save')));
    await _frames(tester, 10);

    expect(find.byType(HomeScreen), findsOneWidget);
    expect(store.values[kJourneySelectionKey], 'car|MY_TO_SG|SECOND_LINK');
    final container = ProviderScope.containerOf(
      tester.element(find.byType(HomeScreen)),
    );
    final state = container.read(journeySelectionProvider)!;
    expect(encodeJourneySelection(state.value), 'car|MY_TO_SG|SECOND_LINK');
    expect(state.isStored, isTrue);
    // Home's start: one estimate, for the journey of the answers.
    verify(
      () => apis.journey.estimate(
        crossing: 'SECOND_LINK',
        direction: 'MY_TO_SG',
        travelMode: 'car',
      ),
    ).called(1);
    verifyNever(
      () => apis.journey.estimate(
        crossing: 'CAUSEWAY',
        direction: any(named: 'direction'),
        travelMode: any(named: 'travelMode'),
      ),
    );
  });

  testWidgets('ON9-3: tapping the selected chip clears the answer (sent as '
      'null)', (tester) async {
    final apis = TestApis();
    final store = MemoryKeyValueStore();
    _stubPutEcho(apis);
    await _pumpOnboarding(tester, apis, keyValues: store);
    final tourist = find.byKey(const Key('onboarding.commuter.tourist'));
    await _scrollAndTap(tester, tourist);
    expect(_chip(tester, 'onboarding.commuter.tourist').selected, isTrue);
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.period.night')),
    );

    // Rule (contract ON9-3): tapping the selected chip clears the answer (null = not answered).
    await _scrollAndTap(tester, tourist);
    expect(_chip(tester, 'onboarding.commuter.tourist').selected, isFalse);

    await _scrollAndTap(tester, find.byKey(const Key('onboarding.save')));
    expect(_captured(apis).toUpdateJson(), {
      'commuter_type': null,
      'usual_direction': null,
      'preferred_checkpoint_code': null,
      'usual_travel_period': 'night',
      'onboarding_completed': true,
    });
    // R25, R29: no answer names a journey, so none is stored.
    expect(store.values.containsKey(kJourneySelectionKey), isFalse);
  });

  testWidgets('T9A-11 ON9-5: Skip makes no putPreferences call and ends '
      'onboarding', (tester) async {
    final apis = TestApis();
    final store = MemoryKeyValueStore();
    await _pumpOnboarding(tester, apis, keyValues: store);

    // Rule (contract ON9-5): Skip for now -> markOnboardingDone() with NO request.
    await tester.tap(find.byKey(const Key('onboarding.skip')));
    await _frames(tester, 3);

    verifyNever(() => apis.users.putPreferences(any()));
    // Skip stores no journey either.
    expect(store.values, isEmpty);
    final session = _session(tester);
    expect(session, isA<SignedIn>());
    expect((session as SignedIn).needsOnboarding, isFalse);
  });

  testWidgets('ON9-5, NV9-4: in the app, Skip lets the redirect open Home', (
    tester,
  ) async {
    setPhoneSize(tester);
    final apis = TestApis();
    await pumpApp(
      tester,
      apis: apis,
      session: _newGuest,
      initialLocation: AppRoutes.home,
    );
    await _frames(tester, 5);
    // The redirect keeps a new account on onboarding first.
    expect(find.byType(OnboardingScreen), findsOneWidget);
    expect(find.byType(HomeScreen), findsNothing);

    // Rule (contract ON9-5, NV9-4): after Skip needsOnboarding is false -> /home.
    await tester.tap(find.byKey(const Key('onboarding.skip')));
    await _frames(tester, 10);

    expect(find.byType(HomeScreen), findsOneWidget);
    expect(find.byType(OnboardingScreen), findsNothing);
    verifyNever(() => apis.users.putPreferences(any()));
  });

  testWidgets(
    'T9A-12 ON9-4: a save error shows its text under onboarding.error '
    'and the answers stay',
    (tester) async {
      final apis = TestApis();
      final store = MemoryKeyValueStore();
      when(() => apis.users.putPreferences(any()))
          .thenAnswer((_) async => throw kNetworkError);
      await _pumpOnboarding(tester, apis, keyValues: store);
      await _scrollAndTap(
        tester,
        find.byKey(const Key('onboarding.direction.SG_TO_MY')),
      );

      // Rule (contract ON9-4): error -> Text(error.userMessage) key onboarding.error, answers stay.
      await _scrollAndTap(tester, find.byKey(const Key('onboarding.save')));

      await _reveal(tester, find.byKey(const Key('onboarding.error')));
      expect(
        tester.widget<Text>(find.byKey(const Key('onboarding.error'))).data,
        _networkText,
      );
      await _reveal(
        tester,
        find.byKey(const Key('onboarding.direction.SG_TO_MY')),
      );
      expect(_chip(tester, 'onboarding.direction.SG_TO_MY').selected, isTrue);
      // The onboarding is not ended by a failed save.
      expect((_session(tester) as SignedIn).needsOnboarding, isTrue);
      // Answers that were not saved do not become the journey.
      expect(store.values, isEmpty);
    },
  );

  testWidgets('ON9-1, ON9-4: edit mode has the Travel preferences title, no '
      'intro and no Skip; Save shows the SnackBar and goes to /settings; it '
      'stores no journey', (tester) async {
    final apis = TestApis();
    final store = MemoryKeyValueStore();
    _stubPutEcho(apis);
    await _pumpOnboarding(
      tester,
      apis,
      editMode: true,
      session: const SignedIn(isGuest: false),
      keyValues: store,
    );
    expect(
      find.descendant(
        of: find.byType(AppBar),
        matching: find.text('Travel preferences'),
      ),
      findsOneWidget,
    );
    expect(find.text(_intro), findsNothing);
    expect(find.byKey(const Key('onboarding.intro')), findsNothing);
    expect(find.byKey(const Key('onboarding.alertsHint')), findsNothing);
    expect(find.byKey(const Key('onboarding.skip')), findsNothing);
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.checkpoint.WOODLANDS')),
    );

    final container = ProviderScope.containerOf(
      tester.element(find.byType(OnboardingScreen)),
    );

    // Rule (contract ON9-4): edit mode -> SnackBar 'Preferences saved.' and go(settings) when it cannot pop.
    await _scrollAndTap(tester, find.byKey(const Key('onboarding.save')));

    expect(find.text('Preferences saved.'), findsOneWidget);
    expect(find.text('route: /settings'), findsOneWidget);
    expect(_captured(apis).toUpdateJson(), {
      'commuter_type': null,
      'usual_direction': null,
      'preferred_checkpoint_code': 'WOODLANDS',
      'usual_travel_period': null,
      'onboarding_completed': true,
    });
    // R25, R29 (closing pass; this pinned 'car|SG_TO_MY|CAUSEWAY' before):
    // Travel preferences shows no intro, so its save does not set the
    // journey of Home, Analytics and Planner, also when none is saved on
    // the phone yet. Nothing is stored and the shared selection stays as
    // it was (not stored).
    expect(store.values.containsKey(kJourneySelectionKey), isFalse);
    expect(
      container.read(journeySelectionProvider)?.isStored ?? false,
      isFalse,
    );
  });

  testWidgets('R25, R29: edit mode with both journey answers (Malaysia to '
      'Singapore, Tuas) and no journey on the phone: the answers are saved, '
      'the journey is not set', (tester) async {
    final apis = TestApis();
    final store = MemoryKeyValueStore();
    _stubPutEcho(apis);
    await _pumpOnboarding(
      tester,
      apis,
      editMode: true,
      session: const SignedIn(isGuest: true),
      keyValues: store,
    );
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.direction.MY_TO_SG')),
    );
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.checkpoint.TUAS')),
    );

    await _scrollAndTap(tester, find.byKey(const Key('onboarding.save')));

    expect(find.text('Preferences saved.'), findsOneWidget);
    expect(_captured(apis).toUpdateJson(), {
      'commuter_type': null,
      'usual_direction': 'MY_TO_SG',
      'preferred_checkpoint_code': 'TUAS',
      'usual_travel_period': null,
      'onboarding_completed': true,
    });
    expect(store.values.containsKey(kJourneySelectionKey), isFalse);
  });

  testWidgets('R25, R29: no user-facing text of onboarding says "Settings"; '
      'both texts name Profile', (tester) async {
    final apis = TestApis();
    await _pumpOnboarding(tester, apis);

    expect(
      tester.widget<Text>(find.byKey(const Key('onboarding.intro'))).data,
      _intro,
    );
    await _reveal(tester, find.byKey(const Key('onboarding.alertsHint')));
    expect(
      tester.widget<Text>(find.byKey(const Key('onboarding.alertsHint'))).data,
      _closing,
    );
    for (final text in [_intro, _closing]) {
      expect(text, isNot(contains('Settings')));
      expect(text, contains('Profile'));
    }
    expect(find.textContaining('Settings'), findsNothing);
  });
}
