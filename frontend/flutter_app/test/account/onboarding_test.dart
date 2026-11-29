// Account tests: onboarding and travel preferences through
// GET/PUT /users/preferences (contract 6.4, ON9-1 to ON9-5, PV9-1;
// T9A-09 to T9A-12). Values marked MADE-UP are invented.

import 'dart:async';

import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/onboarding/onboarding_screen.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _intro =
    'These answers set the defaults of the planner and of your alerts. You '
    'can change them later in Settings.';
const String _closing =
    'Local alerts can be turned on later in Settings > Alerts.';
const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';

const SignedIn _newGuest = SignedIn(isGuest: true, needsOnboarding: true);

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
}) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: OnboardingScreen(editMode: editMode),
    location: editMode ? AppRoutes.settingsPreferences : AppRoutes.onboarding,
    apis: apis,
    session: session,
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
}

void main() {
  setUpAll(registerFallbacks);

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
      'onboarding.checkpoint.JB_CIQ': 'Johor Bahru CIQ (Malaysia)',
      'onboarding.checkpoint.SECOND_LINK': 'Second Link CIQ (Malaysia)',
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
    await _reveal(tester, find.byKey(const Key('onboarding.period.evening')));
    expect(_chip(tester, 'onboarding.checkpoint.SECOND_LINK').selected, isTrue);
    expect(_chip(tester, 'onboarding.period.evening').selected, isTrue);
  });

  testWidgets('T9A-10 ON9-3, ON9-4: MY_TO_SG and JB_CIQ then Save send exactly '
      'the five keys, nulls included, and end onboarding', (tester) async {
    final apis = TestApis();
    _stubPutEcho(apis);
    await _pumpOnboarding(tester, apis);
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
  });

  testWidgets('ON9-3: tapping the selected chip clears the answer (sent as '
      'null)', (tester) async {
    final apis = TestApis();
    _stubPutEcho(apis);
    await _pumpOnboarding(tester, apis);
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
  });

  testWidgets('T9A-11 ON9-5: Skip makes no putPreferences call and ends '
      'onboarding', (tester) async {
    final apis = TestApis();
    await _pumpOnboarding(tester, apis);

    // Rule (contract ON9-5): Skip for now -> markOnboardingDone() with NO request.
    await tester.tap(find.byKey(const Key('onboarding.skip')));
    await _frames(tester, 3);

    verifyNever(() => apis.users.putPreferences(any()));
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
      when(() => apis.users.putPreferences(any()))
          .thenAnswer((_) async => throw kNetworkError);
      await _pumpOnboarding(tester, apis);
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
    },
  );

  testWidgets('ON9-1, ON9-4: edit mode has the Travel preferences title, no '
      'intro and no Skip; Save shows the SnackBar and goes to /settings', (
    tester,
  ) async {
    final apis = TestApis();
    _stubPutEcho(apis);
    await _pumpOnboarding(
      tester,
      apis,
      editMode: true,
      session: const SignedIn(isGuest: false),
    );
    expect(
      find.descendant(
        of: find.byType(AppBar),
        matching: find.text('Travel preferences'),
      ),
      findsOneWidget,
    );
    expect(find.text(_intro), findsNothing);
    expect(find.byKey(const Key('onboarding.skip')), findsNothing);
    await _scrollAndTap(
      tester,
      find.byKey(const Key('onboarding.checkpoint.WOODLANDS')),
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
  });
}
