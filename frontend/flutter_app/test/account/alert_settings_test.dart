// Account tests: the Alerts screen, its switches and threshold through
// GET/PUT /users/notification-settings, and the permission prompt flow
// (contract 6.6, ST9-5 to ST9-8, NT9-2, NT9-3, NT9-6; T9A-17 to T9A-20).
// Stored settings marked MADE-UP are invented.

import 'dart:async';

import 'package:causeway_traffic/features/notifications/alert_settings_screen.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';
import '../helpers/mocks.dart';
import '../helpers/pump.dart';
import '../helpers/samples.dart';

const String _alertLimits =
    'How alerts work: the app checks for alerts only while it is open on the '
    'Home screen, each time Home refreshes its data (about once a minute). It '
    'cannot alert you while it is closed or while another screen is open, and '
    'the server sends no push messages. Android may delay or group '
    'notifications. Alerts follow your travel preferences: your preferred '
    'checkpoint and usual direction, or every checkpoint and both directions '
    'if you have not chosen them.';
const String _notAvailable =
    'Saved for later. The app cannot raise this alert yet: the server gives '
    'no weather or holiday forecast.';
const String _permissionBlocked =
    'Notifications are blocked for this app, so alerts cannot be shown. You '
    "can allow them in the phone's settings for this app.";
const String _thresholdText = 'Enter a whole number of minutes from 1 to 600.';
const String _networkText =
    'Cannot reach the server. Check the connection and that the server is '
    'running.';

Future<void> _frames(WidgetTester tester, [int count = 10]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _pumpAlerts(
  WidgetTester tester,
  TestApis apis,
  FakeLocalNotifier notifier,
) async {
  setPhoneSize(tester);
  await pumpScreen(
    tester,
    screen: const AlertSettingsScreen(),
    location: AppRoutes.settingsAlerts,
    apis: apis,
    notifier: notifier,
  );
  await _frames(tester, 3);
}

Future<void> _scrollTo(WidgetTester tester, Finder finder) =>
    _reveal(tester, finder);

Future<void> _tap(WidgetTester tester, String key) async {
  final finder = find.byKey(Key(key));
  await _scrollTo(tester, finder);
  await tester.tap(finder);
  await _frames(tester, 3);
}

Future<void> _typeThreshold(WidgetTester tester, String text) async {
  final finder = find.byKey(const Key('alerts.thresholdMinutes'));
  await _scrollTo(tester, finder);
  await tester.enterText(finder, text);
  await _frames(tester, 1);
}

bool _switchValue(WidgetTester tester, String key) =>
    tester.widget<SwitchListTile>(find.byKey(Key(key))).value;

String _permissionText(WidgetTester tester) =>
    tester.widget<Text>(find.byKey(const Key('alerts.permission'))).data!;

void _stubPutEcho(TestApis apis) {
  when(() => apis.users.putNotificationSettings(any())).thenAnswer(
    (invocation) async =>
        invocation.positionalArguments.first as NotificationSettings,
  );
}

NotificationSettings _captured(TestApis apis) =>
    verify(() => apis.users.putNotificationSettings(captureAny()))
            .captured
            .single
        as NotificationSettings;

/// MADE-UP stored settings.
NotificationSettings _stored({
  bool high = false,
  bool wait = false,
  int? minutes,
}) => NotificationSettings.fromJson(
  editedSample('EMPTY_TEST_DB__users_notification_settings', (body) {
    body['high_congestion_enabled'] = high;
    body['wait_threshold_enabled'] = wait;
    body['wait_threshold_minutes'] = minutes;
  }),
);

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

  testWidgets('T9A-17 ST9-5: while the settings load the screen shows '
      'state.loading', (tester) async {
    final apis = TestApis();
    final pending = Completer<NotificationSettings>();
    when(() => apis.users.getNotificationSettings())
        .thenAnswer((_) => pending.future);

    // Rule (contract ST9-5): loading -> LoadingState.
    await _pumpAlerts(tester, apis, FakeLocalNotifier());

    expect(
      find.descendant(of: find.byType(AppBar), matching: find.text('Alerts')),
      findsOneWidget,
    );
    expect(find.byKey(const Key('state.loading')), findsOneWidget);
    expect(find.byKey(const Key('alerts.highCongestion')), findsNothing);
    expect(find.byKey(const Key('alerts.save')), findsNothing);
  });

  testWidgets(
    'T9A-17 ST9-5: an error shows state.error and retry loads again',
    (tester) async {
      final apis = TestApis();
      var calls = 0;
      when(() => apis.users.getNotificationSettings()).thenAnswer((_) async {
        calls++;
        if (calls == 1) {
          throw kNetworkError;
        }
        return _stored();
      });
      // Rule (contract ST9-5): error -> ErrorState with retry = ref.invalidate.
      await _pumpAlerts(tester, apis, FakeLocalNotifier());

      expect(find.byKey(const Key('state.error')), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('state.error')),
          matching: find.text(_networkText),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('alerts.save')), findsNothing);

      await tester.tap(find.byKey(const Key('state.retry')));
      await _frames(tester, 3);

      verify(() => apis.users.getNotificationSettings()).called(2);
      expect(find.byKey(const Key('state.error')), findsNothing);
      expect(find.byKey(const Key('alerts.highCongestion')), findsOneWidget);
    },
  );

  testWidgets('T9A-17 ST9-5, ST9-6, NT9-6: EMPTY settings: every switch off, '
      'the threshold empty, the exact titles, subtitles and limits', (
    tester,
  ) async {
    final apis = TestApis();
    // Rule (contract ST9-6): controls pre-filled from the EMPTY answer.
    await _pumpAlerts(tester, apis, FakeLocalNotifier());

    expect(
      _permissionText(tester),
      'Notifications on this phone: not allowed yet',
    );
    final tiles = {
      'alerts.highCongestion': (
        'High congestion alert',
        'When the 30- or 60-minute forecast for your checkpoint is Heavy or '
            'Severe.',
      ),
      'alerts.waitThreshold': (
        'Waiting time alert',
        'When the 30- or 60-minute forecast of the car waiting time at your '
            'checkpoint reaches your number. No measured waiting times exist '
            'yet, so this alert cannot fire on real data today.',
      ),
      'alerts.weather': ('Weather alert', _notAvailable),
      'alerts.holiday': ('Holiday surge alert', _notAvailable),
    };
    for (final entry in tiles.entries) {
      final tile = find.byKey(Key(entry.key));
      await _scrollTo(tester, tile);
      expect(_switchValue(tester, entry.key), isFalse, reason: entry.key);
      expect(
        find.descendant(of: tile, matching: find.text(entry.value.$1)),
        findsOneWidget,
      );
      expect(
        find.descendant(of: tile, matching: find.text(entry.value.$2)),
        findsOneWidget,
      );
    }
    final threshold = find.byKey(const Key('alerts.thresholdMinutes'));
    await _scrollTo(tester, threshold);
    expect(tester.widget<TextField>(threshold).controller!.text, '');
    expect(
      find.descendant(
        of: threshold,
        matching: find.text(
          'Alert at this waiting time or more (minutes, 1 to 600)',
        ),
      ),
      findsOneWidget,
    );
    await _scrollTo(tester, find.byKey(const Key('alerts.limits')));
    expect(
      tester.widget<Text>(find.byKey(const Key('alerts.limits'))).data,
      _alertLimits,
    );
    await _scrollTo(tester, find.byKey(const Key('alerts.save')));
    expect(
      find.descendant(
        of: find.byKey(const Key('alerts.save')),
        matching: find.text('Save'),
      ),
      findsOneWidget,
    );
  });

  testWidgets('ST9-6: stored values are pre-filled (MADE-UP: high on, wait on '
      'at 45 minutes)', (tester) async {
    final apis = TestApis();
    when(() => apis.users.getNotificationSettings())
        .thenAnswer((_) async => _stored(high: true, wait: true, minutes: 45));
    // Rule (contract ST9-6): controls pre-filled from the answer.
    await _pumpAlerts(tester, apis, FakeLocalNotifier(permitted: true));

    expect(_permissionText(tester), 'Notifications on this phone: allowed');
    expect(_switchValue(tester, 'alerts.highCongestion'), isTrue);
    expect(_switchValue(tester, 'alerts.waitThreshold'), isTrue);
    final threshold = find.byKey(const Key('alerts.thresholdMinutes'));
    await _scrollTo(tester, threshold);
    expect(tester.widget<TextField>(threshold).controller!.text, '45');
  });

  testWidgets('T9A-18 ST9-7, NT9-3: permission refused: requestPermission is '
      'called once, the switch stays off and alerts.blocked shows', (
    tester,
  ) async {
    final apis = TestApis();
    final notifier = FakeLocalNotifier(permitted: false, grantOnRequest: false);
    await _pumpAlerts(tester, apis, notifier);
    expect(find.byKey(const Key('alerts.blocked')), findsNothing);
    // NT9-3: nothing is asked when the screen opens.
    expect(notifier.requestCount, 0);

    // Rule (contract ST9-7, NT9-3): switch-on asks first; denied -> stays off + permissionBlocked.
    await _tap(tester, 'alerts.highCongestion');

    expect(notifier.requestCount, 1);
    expect(_switchValue(tester, 'alerts.highCongestion'), isFalse);
    await _scrollTo(tester, find.byKey(const Key('alerts.blocked')));
    expect(
      tester.widget<Text>(find.byKey(const Key('alerts.blocked'))).data,
      _permissionBlocked,
    );
    expect(
      _permissionText(tester),
      'Notifications on this phone: not allowed yet',
    );
    verifyNever(() => apis.users.putNotificationSettings(any()));
  });

  testWidgets('ST9-7, NT9-3: permission granted at the prompt: the switch '
      'turns on, nothing is saved yet', (tester) async {
    final apis = TestApis();
    final notifier = FakeLocalNotifier(permitted: false, grantOnRequest: true);
    await _pumpAlerts(tester, apis, notifier);

    // Rule (contract ST9-7): True -> the switch turns on (saved only by Save).
    await _tap(tester, 'alerts.weather');

    expect(notifier.requestCount, 1);
    expect(_switchValue(tester, 'alerts.weather'), isTrue);
    expect(find.byKey(const Key('alerts.blocked')), findsNothing);
    await _scrollTo(tester, find.byKey(const Key('alerts.permission')));
    expect(_permissionText(tester), 'Notifications on this phone: allowed');
    verifyNever(() => apis.users.putNotificationSettings(any()));
  });

  testWidgets('ST9-7, NT9-3: already allowed: no prompt; turning a switch off '
      'asks nothing', (tester) async {
    final apis = TestApis();
    when(() => apis.users.getNotificationSettings())
        .thenAnswer((_) async => _stored(high: true));
    final notifier = FakeLocalNotifier(permitted: true);
    await _pumpAlerts(tester, apis, notifier);

    // Rule (contract ST9-7): turning a switch off asks nothing.
    await _tap(tester, 'alerts.highCongestion');
    expect(_switchValue(tester, 'alerts.highCongestion'), isFalse);
    expect(notifier.requestCount, 0);

    // Rule (contract NT9-3): isPermitted() true -> no Android dialog.
    await _tap(tester, 'alerts.holiday');
    expect(_switchValue(tester, 'alerts.holiday'), isTrue);
    expect(notifier.requestCount, 0);
  });

  testWidgets('ST9-7: a refused switch-on, then allowed in the phone settings, '
      'removes the blocked text on the next switch-on', (tester) async {
    final apis = TestApis();
    final notifier = FakeLocalNotifier(permitted: false, grantOnRequest: false);
    await _pumpAlerts(tester, apis, notifier);
    await _tap(tester, 'alerts.waitThreshold');
    await _scrollTo(tester, find.byKey(const Key('alerts.blocked')));
    expect(find.byKey(const Key('alerts.blocked')), findsOneWidget);
    expect(_switchValue(tester, 'alerts.waitThreshold'), isFalse);

    // MADE-UP: the user allowed notifications in the phone settings meanwhile.
    notifier.permitted = true;
    // Rule (contract ST9-7, NT9-3): the next switch-on finds the permission and turns on.
    await _tap(tester, 'alerts.waitThreshold');

    expect(_switchValue(tester, 'alerts.waitThreshold'), isTrue);
    expect(find.byKey(const Key('alerts.blocked')), findsNothing);
    expect(notifier.requestCount, 1);
  });

  testWidgets(
    'T9A-19 ST9-7, ST9-8: wait switch on, 25, Save -> the five values '
    'and the SnackBar',
    (tester) async {
      final apis = TestApis();
      _stubPutEcho(apis);
      final notifier = FakeLocalNotifier(permitted: true);
      await _pumpAlerts(tester, apis, notifier);
      await _tap(tester, 'alerts.waitThreshold');
      await _typeThreshold(tester, '25');

      // Rule (contract ST9-8): valid -> notificationSettingsProvider.notifier.save with all five values.
      await _tap(tester, 'alerts.save');

      expect(_captured(apis).toUpdateJson(), {
        'high_congestion_enabled': false,
        'wait_threshold_enabled': true,
        'wait_threshold_minutes': 25,
        'weather_enabled': false,
        'holiday_surge_enabled': false,
      });
      expect(find.text('Alert settings saved.'), findsOneWidget);
      expect(find.byKey(const Key('alerts.thresholdError')), findsNothing);
    },
  );

  testWidgets('ST9-8: a switched-off wait alert keeps its number; spaces are '
      'trimmed (MADE-UP stored 15)', (tester) async {
    final apis = TestApis();
    _stubPutEcho(apis);
    when(() => apis.users.getNotificationSettings())
        .thenAnswer((_) async => _stored(wait: true, minutes: 15));
    await _pumpAlerts(tester, apis, FakeLocalNotifier(permitted: true));
    await _tap(tester, 'alerts.waitThreshold');
    expect(_switchValue(tester, 'alerts.waitThreshold'), isFalse);

    // Rule (contract ST9-8): a switched-off wait alert keeps its number.
    await _tap(tester, 'alerts.save');

    expect(_captured(apis).toUpdateJson(), {
      'high_congestion_enabled': false,
      'wait_threshold_enabled': false,
      'wait_threshold_minutes': 15,
      'weather_enabled': false,
      'holiday_surge_enabled': false,
    });
  });

  testWidgets('ST9-8: wait off and the threshold emptied -> null is sent', (
    tester,
  ) async {
    final apis = TestApis();
    _stubPutEcho(apis);
    when(() => apis.users.getNotificationSettings())
        .thenAnswer((_) async => _stored(high: true, minutes: 30));
    await _pumpAlerts(tester, apis, FakeLocalNotifier(permitted: true));
    await _typeThreshold(tester, '');

    // Rule (contract ST9-8): the threshold text trimmed: empty -> null.
    await _tap(tester, 'alerts.save');

    expect(_captured(apis).toUpdateJson(), {
      'high_congestion_enabled': true,
      'wait_threshold_enabled': false,
      'wait_threshold_minutes': null,
      'weather_enabled': false,
      'holiday_surge_enabled': false,
    });
  });

  testWidgets('T9A-20 ST9-8: wait on with the threshold empty, 0 or 601 shows '
      'the threshold text and sends nothing', (tester) async {
    final apis = TestApis();
    _stubPutEcho(apis);
    await _pumpAlerts(tester, apis, FakeLocalNotifier(permitted: true));
    await _tap(tester, 'alerts.waitThreshold');
    expect(_switchValue(tester, 'alerts.waitThreshold'), isTrue);

    for (final text in ['', '0', '601']) {
      await _typeThreshold(tester, text);
      // Rule (contract ST9-8): a whole number 1 to 600, and not null while the wait switch is on.
      await _tap(tester, 'alerts.save');
      await _scrollTo(tester, find.byKey(const Key('alerts.thresholdError')));
      expect(
        tester
            .widget<Text>(find.byKey(const Key('alerts.thresholdError')))
            .data,
        _thresholdText,
        reason: 'threshold "$text"',
      );
    }
    verifyNever(() => apis.users.putNotificationSettings(any()));
    expect(find.text('Alert settings saved.'), findsNothing);
  });

  testWidgets('ST9-8: a threshold of 0 is refused even with the wait switch '
      'off; 1 and 600 are accepted', (tester) async {
    final apis = TestApis();
    _stubPutEcho(apis);
    await _pumpAlerts(tester, apis, FakeLocalNotifier(permitted: true));
    await _typeThreshold(tester, '0');
    // Rule (contract ST9-8): non-empty text must be 1 to 600 whatever the switch.
    await _tap(tester, 'alerts.save');
    expect(find.byKey(const Key('alerts.thresholdError')), findsOneWidget);
    verifyNever(() => apis.users.putNotificationSettings(any()));

    await _typeThreshold(tester, '600');
    await _tap(tester, 'alerts.save');
    expect(find.byKey(const Key('alerts.thresholdError')), findsNothing);
    expect(_captured(apis).waitThresholdMinutes, 600);
    // The SnackBar would cover the Save button: remove it.
    tester
        .state<ScaffoldMessengerState>(find.byType(ScaffoldMessenger))
        .removeCurrentSnackBar();
    await _frames(tester, 3);

    await _typeThreshold(tester, '1');
    await _tap(tester, 'alerts.save');
    expect(_captured(apis).waitThresholdMinutes, 1);
  });

  testWidgets('ST9-8: a failed save shows its text under alerts.error', (
    tester,
  ) async {
    final apis = TestApis();
    when(() => apis.users.putNotificationSettings(any()))
        .thenAnswer((_) async => throw kNetworkError);
    await _pumpAlerts(tester, apis, FakeLocalNotifier(permitted: true));
    await _tap(tester, 'alerts.highCongestion');

    // Rule (contract ST9-8): error -> Text(error.userMessage) key alerts.error.
    await _tap(tester, 'alerts.save');

    await _scrollTo(tester, find.byKey(const Key('alerts.error')));
    expect(
      tester.widget<Text>(find.byKey(const Key('alerts.error'))).data,
      _networkText,
    );
    expect(find.text('Alert settings saved.'), findsNothing);
    // The user's change stays on screen.
    await _reveal(tester, find.byKey(const Key('alerts.highCongestion')));
    expect(_switchValue(tester, 'alerts.highCongestion'), isTrue);
  });
  testWidgets('ST9-7a: after the user allows notifications in the phone '
      'settings and comes back, the permission line and the blocked text '
      'are updated', (tester) async {
    final apis = TestApis();
    final notifier = FakeLocalNotifier(permitted: false, grantOnRequest: false);
    await _pumpAlerts(tester, apis, notifier);
    await _tap(tester, 'alerts.highCongestion');
    await _scrollTo(tester, find.byKey(const Key('alerts.blocked')));
    expect(find.byKey(const Key('alerts.blocked')), findsOneWidget);

    // MADE-UP: the user leaves the app, allows notifications in the phone's
    // settings and comes back.
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await _frames(tester, 1);
    notifier.permitted = true;
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await _frames(tester, 3);

    expect(find.byKey(const Key('alerts.blocked')), findsNothing);
    await _scrollTo(tester, find.byKey(const Key('alerts.permission')));
    expect(_permissionText(tester), 'Notifications on this phone: allowed');
    // Nothing is asked again and nothing is saved.
    expect(notifier.requestCount, 1);
    verifyNever(() => apis.users.putNotificationSettings(any()));
  });
}
