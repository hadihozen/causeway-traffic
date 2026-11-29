// Account tests: what the alert switches of the Alerts screen do in the
// alert trigger rule and its repeat suppression (contract NT9-3, NT9-4,
// NT9-5, C9-15, C9-16). The live TEST writer covers the full rule
// (T9L-22 to T9L-27); these tests tie the saved settings to it. Every
// edited answer is MADE-UP; the base answer is SYNTHETIC.

import 'package:causeway_traffic/features/home/alert_check.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

/// SYNTHETIC predictions; MADE-UP: WOODLANDS SG_TO_MY horizon 30 set to
/// HIGH when `high` is true.
PredictionsCurrent _predictions({bool high = false}) =>
    PredictionsCurrent.fromJson(
      editedSample('SYNTHETIC_DEMO__predictions_current', (body) {
        if (!high) return;
        final checkpoints = body['checkpoints'] as List<dynamic>;
        final woodlands = checkpoints.first as Map<String, dynamic>;
        final directions = woodlands['directions'] as List<dynamic>;
        final sgToMy = directions.first as Map<String, dynamic>;
        final horizons = sgToMy['horizons'] as List<dynamic>;
        (horizons[1] as Map<String, dynamic>)['congestion_level'] = 'HIGH';
      }),
    );

NotificationSettings _settings({
  bool high = false,
  bool wait = false,
  int? minutes,
  bool weather = false,
  bool holiday = false,
}) => NotificationSettings(
  highCongestionEnabled: high,
  waitThresholdEnabled: wait,
  waitThresholdMinutes: minutes,
  weatherEnabled: weather,
  holidaySurgeEnabled: holiday,
  updatedAt: null,
);

Preferences _preferences({String? checkpoint, String? direction}) =>
    Preferences(
      commuterType: null,
      usualDirection: direction,
      preferredCheckpointCode: checkpoint,
      usualTravelPeriod: null,
      onboardingCompleted: true,
      updatedAt: null,
    );

void main() {
  test('NT9-4 rule 6, C9-16: the weather and holiday switches alone never '
      'produce a message', () async {
    final notifier = FakeLocalNotifier(permitted: true);
    final check = AlertCheck(notifier: notifier, clock: FakeClock(kTestNow));
    final settings = _settings(weather: true, holiday: true, minutes: 1);

    // Rule (contract NT9-4 rule 6): no endpoint gives weather or holiday data.
    final messages = findAlerts(
      predictions: _predictions(high: true),
      settings: settings,
    );
    final shown = await check.run(
      predictions: live(_predictions(high: true)),
      settings: settings,
    );

    expect(messages, isEmpty);
    expect(shown, 0);
    expect(notifier.shown, isEmpty);
  });

  test('NT9-3, NT9-5: the alert check never asks for the permission; not '
      'allowed -> nothing shown', () async {
    final notifier = FakeLocalNotifier(permitted: false, grantOnRequest: true);
    final check = AlertCheck(notifier: notifier, clock: FakeClock(kTestNow));

    // Rule (contract NT9-3): the permission is asked only from a switch, never by the alert check.
    final shown = await check.run(
      predictions: live(_predictions(high: true)),
      settings: _settings(high: true),
    );

    expect(shown, 0);
    expect(notifier.requestCount, 0);
    expect(notifier.shown, isEmpty);
  });

  test('NT9-4 rule 4: the wait alert fires at the saved threshold from the '
      'first counted horizon (60 min, 15.2 >= 14)', () async {
    final notifier = FakeLocalNotifier(permitted: true);
    final check = AlertCheck(notifier: notifier, clock: FakeClock(kTestNow));

    // Rule (contract NT9-4 rule 4): predictedWaitMinutes >= waitThresholdMinutes, 30/60 only.
    final shown = await check.run(
      predictions: live(_predictions()),
      settings: _settings(wait: true, minutes: 14),
    );

    expect(shown, 1);
    expect(notifier.shown.single.id, 2000);
    expect(notifier.shown.single.title, 'Long wait: Woodlands Checkpoint');
    expect(
      notifier.shown.single.body,
      'Singapore to Malaysia: car waiting time 15.2 min for 22 Nov 2026, '
      '01:20 SGT, at or above your 14 min alert. Confidence: Unavailable. '
      'Forecast made 22 Nov 2026, 00:28 SGT. Demonstration data - not real '
      'traffic.',
    );
    expect(notifier.shown.single.payload, '/checkpoint/WOODLANDS');
  });

  test('NT9-4 rule 4: the wait switch on with no number raises nothing; a '
      'switched-off wait alert with a number raises nothing', () async {
    // Rule (contract NT9-4 rule 4): only when waitThresholdEnabled AND a number is set.
    expect(
      findAlerts(predictions: _predictions(), settings: _settings(wait: true)),
      isEmpty,
    );
    expect(
      findAlerts(
        predictions: _predictions(),
        settings: _settings(wait: false, minutes: 1),
      ),
      isEmpty,
    );
  });

  test(
    'NT9-4 rule 1, C9-15: the alerts follow the saved travel preferences',
    () {
      final settings = _settings(high: true);
      final predictions = _predictions(high: true);

      // Rule (contract NT9-4 rule 1): watched checkpoint and direction from the preferences.
      expect(
        findAlerts(
          predictions: predictions,
          settings: settings,
          preferences: _preferences(checkpoint: 'TUAS'),
        ),
        isEmpty,
      );
      expect(
        findAlerts(
          predictions: predictions,
          settings: settings,
          preferences: _preferences(direction: 'MY_TO_SG'),
        ),
        isEmpty,
      );
      final watched = findAlerts(
        predictions: predictions,
        settings: settings,
        preferences: _preferences(
          checkpoint: 'WOODLANDS',
          direction: 'SG_TO_MY',
        ),
      );
      expect(watched.map((m) => m.key).toList(), ['high|WOODLANDS|SG_TO_MY']);
      // No preferences: every checkpoint and both directions are watched.
      expect(
        findAlerts(
          predictions: predictions,
          settings: settings,
        ).map((m) => m.key).toList(),
        ['high|WOODLANDS|SG_TO_MY'],
      );
    },
  );

  test('NT9-5: repeat suppression, the exact sequence of the contract '
      '(K = high|WOODLANDS|SG_TO_MY)', () async {
    final clock = FakeClock(kTestNow);
    final notifier = FakeLocalNotifier(permitted: true);
    final check = AlertCheck(notifier: notifier, clock: clock);
    final settings = _settings(high: true);
    final withK = live(_predictions(high: true));
    final withoutK = live(_predictions());

    Future<int> runAt(int minute, {required bool k}) {
      clock.now = kTestNow.add(Duration(minutes: minute));
      return check.run(predictions: k ? withK : withoutK, settings: settings);
    }

    // Rule (contract NT9-5): new key only, and not shown in the last 30 minutes.
    expect(await runAt(0, k: true), 1);
    expect(await runAt(1, k: true), 0);
    expect(await runAt(5, k: false), 0);
    expect(await runAt(10, k: true), 0);
    expect(await runAt(15, k: false), 0);
    expect(await runAt(31, k: true), 1);
    expect(await runAt(32, k: true), 0);
    expect(notifier.shown.length, 2);
    expect(notifier.shown.map((s) => s.id).toList(), [1000, 1000]);
  });

  test('NT9-5: switching both alert switches off makes the run not counted, '
      'so the memory is kept', () async {
    final clock = FakeClock(kTestNow);
    final notifier = FakeLocalNotifier(permitted: true);
    final check = AlertCheck(notifier: notifier, clock: clock);
    final withK = live(_predictions(high: true));

    expect(
      await check.run(predictions: withK, settings: _settings(high: true)),
      1,
    );
    clock.now = kTestNow.add(const Duration(minutes: 40));
    // Rule (contract NT9-5): a run with both switches off does nothing and returns 0.
    expect(await check.run(predictions: withK, settings: _settings()), 0);
    clock.now = kTestNow.add(const Duration(minutes: 41));
    // K was found by the previous COUNTED run (t0), so it is not new.
    expect(
      await check.run(predictions: withK, settings: _settings(high: true)),
      0,
    );
    expect(notifier.shown.length, 1);
  });
}
