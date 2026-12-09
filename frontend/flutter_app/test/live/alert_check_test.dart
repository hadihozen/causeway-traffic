// Live area: the local alert rule and its repeat suppression (contract
// NT9-4, NT9-5; test cases T9L-22 to T9L-27).
//
// Inputs: EMPTY = answers of the test-mode API on the empty test database;
// SYNTHETIC = answers of the demonstration API; MADE-UP = hand edits of
// those answers or hand-made settings. None of them is a project result.
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/features/home/alert_check.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fakes.dart';
import '../helpers/samples.dart';

const String _synthetic = 'SYNTHETIC_DEMO__predictions_current';
const String _empty = 'EMPTY_TEST_DB__predictions_current';

/// MADE-UP alert settings.
NotificationSettings _settings({
  bool high = false,
  bool wait = false,
  int? threshold,
}) => NotificationSettings(
  highCongestionEnabled: high,
  waitThresholdEnabled: wait,
  waitThresholdMinutes: threshold,
  weatherEnabled: false,
  holidaySurgeEnabled: false,
  updatedAt: null,
);

/// MADE-UP travel preferences.
Preferences _preferences({String? checkpoint, String? direction}) =>
    Preferences(
      commuterType: null,
      usualDirection: direction,
      preferredCheckpointCode: checkpoint,
      usualTravelPeriod: null,
      onboardingCompleted: true,
      updatedAt: null,
    );

/// One horizon of an answer body: checkpoint [cp], direction [d], horizon [h].
Map<String, dynamic> _horizon(Map<String, dynamic> body, int cp, int d, int h) {
  final checkpoint = (body['checkpoints'] as List)[cp] as Map<String, dynamic>;
  final direction =
      (checkpoint['directions'] as List)[d] as Map<String, dynamic>;
  return (direction['horizons'] as List)[h] as Map<String, dynamic>;
}

PredictionsCurrent _parse(Map<String, dynamic> body) =>
    PredictionsCurrent.fromJson(body);

PredictionsCurrent _sample(String name) => _parse(sampleBody(name));

/// MADE-UP: the SYNTHETIC answer with WOODLANDS SG_TO_MY horizon 30 at HIGH.
PredictionsCurrent _woodlandsHigh() => _parse(
  editedSample(_synthetic, (body) {
    _horizon(body, 0, 0, 1)['congestion_level'] = 'HIGH';
  }),
);

void main() {
  group('findAlerts (NT9-4)', () {
    test('T9L-22 EMPTY predictions with both switches on give no alert '
        '(rule NT9-4)', () {
      final predictions = _sample(_empty);
      // Rule (contract NT9-4): no_forecast_yet never alerts.
      final messages = findAlerts(
        predictions: predictions,
        settings: _settings(high: true, wait: true, threshold: 1),
      );
      expect(messages, isEmpty);
    });

    test('T9L-23 a HIGH 30-minute forecast gives one high-congestion alert '
        'with the exact texts (rule NT9-4)', () {
      final predictions = _woodlandsHigh();
      // Rule (contract NT9-4): high congestion, every checkpoint and both
      // directions when no preferences are given.
      final messages = findAlerts(
        predictions: predictions,
        settings: _settings(high: true),
      );
      expect(messages, hasLength(1));
      final m = messages.single;
      expect(m.key, 'high|WOODLANDS|SG_TO_MY');
      expect(m.id, 1000);
      expect(m.title, 'High congestion: Woodlands Checkpoint');
      expect(
        m.body,
        'Singapore to Malaysia: Heavy for 22 Nov 2026, 00:50 SGT. '
        'Confidence: Unavailable. Forecast made 22 Nov 2026, 00:28 SGT. '
        'Demonstration data - not real traffic.',
      );
      expect(m.payload, '/checkpoint/WOODLANDS');
    });

    test('T9L-23 a HIGH level with the high switch off gives no alert '
        '(rule NT9-4)', () {
      final predictions = _woodlandsHigh();
      // Rule (contract NT9-4): rule 3 runs only when highCongestionEnabled.
      final messages = findAlerts(
        predictions: predictions,
        settings: _settings(wait: true, threshold: 600),
      );
      expect(messages, isEmpty);
    });

    test('T9L-24 a 30-minute wait at or above the threshold gives one wait '
        'alert with the exact texts (rule NT9-4)', () {
      final predictions = _sample(_synthetic);
      // Rule (contract NT9-4): watched pair WOODLANDS SG_TO_MY, first counted
      // horizon (30 min, 13.6 min) at or above 10 minutes.
      final messages = findAlerts(
        predictions: predictions,
        settings: _settings(wait: true, threshold: 10),
        preferences: _preferences(
          checkpoint: 'WOODLANDS',
          direction: 'SG_TO_MY',
        ),
      );
      expect(messages, hasLength(1));
      final m = messages.single;
      expect(m.key, 'wait|WOODLANDS|SG_TO_MY');
      expect(m.id, 2000);
      expect(m.title, 'Long wait: Woodlands Checkpoint');
      expect(
        m.body.startsWith(
          'Singapore to Malaysia: car waiting time 13.6 min for '
          '22 Nov 2026, 00:50 SGT, at or above your 10 min alert.',
        ),
        isTrue,
        reason: m.body,
      );
      expect(
        m.body,
        'Singapore to Malaysia: car waiting time 13.6 min for '
        '22 Nov 2026, 00:50 SGT, at or above your 10 min alert. '
        'Confidence: Unavailable. Forecast made 22 Nov 2026, 00:28 SGT. '
        'Demonstration data - not real traffic.',
      );
      expect(m.payload, '/checkpoint/WOODLANDS');
    });

    test('T9L-24 a threshold above every counted wait gives no alert '
        '(rule NT9-4)', () {
      final predictions = _sample(_synthetic);
      // Rule (contract NT9-4): 13.6 and 15.2 are below 60.
      final messages = findAlerts(
        predictions: predictions,
        settings: _settings(wait: true, threshold: 60),
        preferences: _preferences(
          checkpoint: 'WOODLANDS',
          direction: 'SG_TO_MY',
        ),
      );
      expect(messages, isEmpty);
    });

    test('T9L-24 only the 120-minute forecast above the threshold gives no '
        'alert (rule NT9-4)', () {
      final predictions = _sample(_synthetic);
      // Rule (contract NT9-4): only horizons 30 and 60 count; 16.7 at 120
      // minutes is above 16, 13.6 and 15.2 are not.
      final messages = findAlerts(
        predictions: predictions,
        settings: _settings(wait: true, threshold: 16),
        preferences: _preferences(
          checkpoint: 'WOODLANDS',
          direction: 'SG_TO_MY',
        ),
      );
      expect(messages, isEmpty);
    });

    test('T9L-24 only the observation (horizon 0) above the threshold gives '
        'no alert (rule NT9-4, trap T10)', () {
      // MADE-UP: the forecast waits lowered to 5.0; horizon 0 keeps 11.2.
      final predictions = _parse(
        editedSample(_synthetic, (body) {
          for (final h in [1, 2, 3]) {
            _horizon(body, 0, 0, h)['predicted_wait_minutes'] = 5.0;
          }
        }),
      );
      // Rule (contract NT9-4): horizon 0 is an observation, never a forecast.
      final messages = findAlerts(
        predictions: predictions,
        settings: _settings(wait: true, threshold: 11),
        preferences: _preferences(
          checkpoint: 'WOODLANDS',
          direction: 'SG_TO_MY',
        ),
      );
      expect(messages, isEmpty);
    });

    test('T9L-24 without preferences every checkpoint and both directions '
        'are watched (rule NT9-4)', () {
      final predictions = _sample(_synthetic);
      // Rule (contract NT9-4): WOODLANDS SG_TO_MY 13.6 and TUAS SG_TO_MY 9.6
      // reach 1 minute; the other pairs have no wait.
      final messages = findAlerts(
        predictions: predictions,
        settings: _settings(wait: true, threshold: 1),
      );
      expect(messages.map((m) => m.key).toList(), [
        'wait|WOODLANDS|SG_TO_MY',
        'wait|TUAS|SG_TO_MY',
      ]);
      expect(messages.map((m) => m.id).toList(), [2000, 2010]);
    });

    test('T9L-25 a SEVERE paired JB_CIQ forecast names its source '
        '(rule NT9-4)', () {
      // MADE-UP: JB_CIQ SG_TO_MY horizon 30 set to SEVERE.
      final predictions = _parse(
        editedSample(_synthetic, (body) {
          _horizon(body, 2, 0, 1)['congestion_level'] = 'SEVERE';
        }),
      );
      // Rule (contract NT9-4): a paired estimate adds the source sentence.
      final messages = findAlerts(
        predictions: predictions,
        settings: _settings(high: true),
      );
      expect(messages, hasLength(1));
      final m = messages.single;
      expect(m.key, 'high|JB_CIQ|SG_TO_MY');
      expect(m.id, 1020);
      expect(
        m.body.contains(' Paired estimate copied from WOODLANDS.'),
        isTrue,
      );
      expect(
        m.body,
        'Singapore to Malaysia: Severe for 22 Nov 2026, 00:50 SGT. '
        'Confidence: Unavailable. Forecast made 22 Nov 2026, 00:28 SGT. '
        'Paired estimate copied from WOODLANDS. '
        'Demonstration data - not real traffic.',
      );
      expect(m.payload, '/checkpoint/JB_CIQ');
    });

    test('T9L-25 a paired forecast without a source says only "Paired '
        'estimate." (rule NT9-4)', () {
      // MADE-UP: JB_CIQ SG_TO_MY at SEVERE and its source_checkpoint null.
      final predictions = _parse(
        editedSample(_synthetic, (body) {
          _horizon(body, 2, 0, 1)['congestion_level'] = 'SEVERE';
          final checkpoint =
              (body['checkpoints'] as List)[2] as Map<String, dynamic>;
          ((checkpoint['directions'] as List)[0]
                  as Map<String, dynamic>)['source_checkpoint'] =
              null;
        }),
      );
      // Rule (contract NT9-4): ' Paired estimate.' when the source is null.
      final messages = findAlerts(
        predictions: predictions,
        settings: _settings(high: true),
      );
      expect(messages, hasLength(1));
      expect(
        messages.single.body,
        'Singapore to Malaysia: Severe for 22 Nov 2026, 00:50 SGT. '
        'Confidence: Unavailable. Forecast made 22 Nov 2026, 00:28 SGT. '
        'Paired estimate. Demonstration data - not real traffic.',
      );
    });
  });

  group('AlertCheck (NT9-5)', () {
    final t0 = kTestNow;

    test('T9L-26 the exact repeat sequence of NT9-5 for one key K '
        '(rule NT9-5)', () async {
      final clock = FakeClock(t0);
      final notifier = FakeLocalNotifier(permitted: true);
      final check = AlertCheck(notifier: notifier, clock: clock);
      final withK = live(_woodlandsHigh());
      final withoutK = live(_sample(_synthetic));
      final settings = _settings(high: true);

      Future<int> runAt(int minutes, Fetched<PredictionsCurrent> answer) {
        clock.now = t0.add(Duration(minutes: minutes));
        return check.run(predictions: answer, settings: settings);
      }

      // Rule (contract NT9-5): new key only, and not within 30 minutes of
      // its last show.
      expect(await runAt(0, withK), 1);
      expect(await runAt(1, withK), 0);
      expect(await runAt(5, withoutK), 0);
      expect(await runAt(10, withK), 0);
      expect(await runAt(15, withoutK), 0);
      expect(await runAt(31, withK), 1);
      expect(await runAt(32, withK), 0);

      expect(notifier.shown, hasLength(2));
      for (final shown in notifier.shown) {
        expect(shown.id, 1000);
        expect(shown.title, 'High congestion: Woodlands Checkpoint');
        expect(shown.payload, '/checkpoint/WOODLANDS');
      }
    });

    test('T9L-26 a key present in every run is shown only once '
        '(rule NT9-5)', () async {
      final clock = FakeClock(t0);
      final notifier = FakeLocalNotifier(permitted: true);
      final check = AlertCheck(notifier: notifier, clock: clock);
      final withK = live(_woodlandsHigh());
      final settings = _settings(high: true);
      var total = 0;
      // Rule (contract NT9-5): K found by the previous counted run is never
      // shown again, even after 30 minutes.
      for (final minutes in [0, 10, 20, 31]) {
        clock.now = t0.add(Duration(minutes: minutes));
        total += await check.run(predictions: withK, settings: settings);
      }
      expect(total, 1);
      expect(notifier.shown, hasLength(1));
    });

    test('T9L-27 no permission: nothing shown and no permission asked '
        '(rule NT9-5, NT9-3)', () async {
      final notifier = FakeLocalNotifier(permitted: false);
      final check = AlertCheck(notifier: notifier, clock: FakeClock(t0));
      // Rule (contract NT9-5): isPermitted() false -> 0; the alert check
      // never asks for the permission (NT9-3).
      final shown = await check.run(
        predictions: live(_woodlandsHigh()),
        settings: _settings(high: true),
      );
      expect(shown, 0);
      expect(notifier.shown, isEmpty);
      expect(notifier.requestCount, 0);
    });

    test('T9L-27 an old answer shows nothing (rule NT9-5)', () async {
      final notifier = FakeLocalNotifier(permitted: true);
      final check = AlertCheck(notifier: notifier, clock: FakeClock(t0));
      // Rule (contract NT9-5): an old answer is never alerted on.
      final shown = await check.run(
        predictions: old(_woodlandsHigh()),
        settings: _settings(high: true),
      );
      expect(shown, 0);
      expect(notifier.shown, isEmpty);
    });

    test('T9L-27 null settings or both switches off show nothing '
        '(rule NT9-5)', () async {
      final notifier = FakeLocalNotifier(permitted: true);
      final check = AlertCheck(notifier: notifier, clock: FakeClock(t0));
      // Rule (contract NT9-5): the guards before a counted run.
      expect(
        await check.run(predictions: live(_woodlandsHigh()), settings: null),
        0,
      );
      expect(
        await check.run(
          predictions: live(_woodlandsHigh()),
          settings: _settings(),
        ),
        0,
      );
      expect(notifier.shown, isEmpty);
    });

    test('T9L-27 runs stopped by a guard do not change the memory '
        '(rule NT9-5)', () async {
      final notifier = FakeLocalNotifier(permitted: true);
      final clock = FakeClock(t0);
      final check = AlertCheck(notifier: notifier, clock: clock);
      final withK = live(_woodlandsHigh());
      // Rule (contract NT9-5): only counted runs read or change the memory;
      // an old answer in between is not a counted run, so K stays "found
      // by the previous counted run".
      expect(
        await check.run(predictions: withK, settings: _settings(high: true)),
        1,
      );
      clock.now = t0.add(const Duration(minutes: 40));
      expect(
        await check.run(
          predictions: old(_sample(_synthetic)),
          settings: _settings(high: true),
        ),
        0,
      );
      clock.now = t0.add(const Duration(minutes: 41));
      expect(
        await check.run(predictions: withK, settings: _settings(high: true)),
        0,
      );
      expect(notifier.shown, hasLength(1));
    });
  });
}
