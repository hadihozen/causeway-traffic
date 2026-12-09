// Model parsing from the saved samples and from MADE-UP edge cases
// (contract 4.2, tests T9F-01 to T9F-10).

import 'dart:io';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/models/analytics_models.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/health_models.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/models/observation_models.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/samples.dart';

typedef _Parser = Object Function(Map<String, dynamic> json);

/// The table of T9F-01: the FIRST row whose patterns all appear in the
/// sample name names the parser.
final List<(List<String>, String, _Parser)> _parserTable = [
  for (final name in const [
    'auth_guest',
    'auth_login_ok',
    'auth_refresh_ok',
    'auth_register_upgrade_guest',
    'auth_refresh_use_newest',
    'auth_refresh_replay_first_while_successor_unused',
  ])
    ([name], 'TokenPair', TokenPair.fromJson),
  (['auth_me'], 'UserProfile', UserProfile.fromJson),
  (['users_profile'], 'UserProfile', UserProfile.fromJson),
  (['users_preferences'], 'Preferences', Preferences.fromJson),
  (
    ['users_notification_settings'],
    'NotificationSettings',
    NotificationSettings.fromJson,
  ),
  (['__health.json'], 'HealthInfo', HealthInfo.fromJson),
  (['traffic_checkpoints'], 'CheckpointList', CheckpointList.fromJson),
  (['traffic_current'], 'TrafficCurrent', TrafficCurrent.fromJson),
  (
    ['traffic_WOODLANDS.json'],
    'CheckpointTrafficAnswer',
    CheckpointTrafficAnswer.fromJson,
  ),
  (
    ['traffic_JB_CIQ.json'],
    'CheckpointTrafficAnswer',
    CheckpointTrafficAnswer.fromJson,
  ),
  (['_history_1h', 'traffic_'], 'TrafficHistory', TrafficHistory.fromJson),
  (['_images'], 'CheckpointImages', CheckpointImages.fromJson),
  (['predictions_current'], 'PredictionsCurrent', PredictionsCurrent.fromJson),
  (
    ['predictions_WOODLANDS.json'],
    'CheckpointPredictionsAnswer',
    CheckpointPredictionsAnswer.fromJson,
  ),
  (
    ['predictions_JB_CIQ.json'],
    'CheckpointPredictionsAnswer',
    CheckpointPredictionsAnswer.fromJson,
  ),
  (['planner_recommend_'], 'PlanAnswer', PlanAnswer.fromJson),
  (['planner_plan_by_id'], 'PlanAnswer', PlanAnswer.fromJson),
  (['planner_history'], 'PlanHistoryPage', PlanHistoryPage.fromJson),
  // The MADEUP_SHAPE samples of the four /journey routes (written by hand
  // in the shape of docs/ui_simplify_proposal.md, section 3; every value is
  // made up). They stand BEFORE the row 'analytics_': the first row wins.
  (['journey_estimate'], 'JourneyEstimate', JourneyEstimate.fromJson),
  (['journey_context'], 'JourneyContext', JourneyContext.fromJson),
  (['journey_plan'], 'JourneyPlan', JourneyPlan.fromJson),
  (['journey_waits'], 'JourneyAnalytics', JourneyAnalytics.fromJson),
  (['analytics_'], 'AnalyticsAnswer', AnalyticsAnswer.fromJson),
  // Phase 10: the MADEUP_TEST_DB__observations_post_* answers (201 and 200).
  (['observations_post'], 'WaitReport', WaitReport.fromJson),
];

(String, _Parser)? _parserFor(String fileName) {
  for (final row in _parserTable) {
    if (row.$1.every(fileName.contains)) {
      return (row.$2, row.$3);
    }
  }
  return null;
}

/// The AppError that the client would make from an error answer.
AppError _errorFromAnswer(int status, Object? body, String path) {
  final options = RequestOptions(path: path);
  return appErrorFromDio(
    DioException.badResponse(
      statusCode: status,
      requestOptions: options,
      response: Response<Object?>(
        requestOptions: options,
        statusCode: status,
        data: body,
      ),
    ),
  );
}

Map<String, dynamic> _direction(
  Map<String, dynamic> body,
  String code,
  String direction,
) {
  final checkpoints = body['checkpoints'] as List<dynamic>;
  final checkpoint = checkpoints.cast<Map<String, dynamic>>().firstWhere(
    (c) => c['checkpoint_code'] == code,
  );
  return (checkpoint['directions'] as List<dynamic>)
      .cast<Map<String, dynamic>>()
      .firstWhere((d) => d['direction'] == direction);
}

void main() {
  group('T9F-01 every saved sample', () {
    final files =
        Directory('test/fixtures/api')
            .listSync()
            .whereType<File>()
            .map((f) => f.uri.pathSegments.last)
            .where((n) => n.endsWith('.json'))
            .toList()
          ..sort();

    test('the fixture folder holds the copied samples', () {
      // Rule (contract TST9-6): every sample of samples_test and
      // samples_demo is copied (77 EMPTY + 51 SYNTHETIC).
      expect(files.where((n) => n.startsWith('EMPTY_TEST_DB__')).length, 77);
      expect(files.where((n) => n.startsWith('SYNTHETIC_DEMO__')).length, 51);
      // Phase 10 (contract 3.3): eight answers about MADE-UP reports.
      expect(
        files
            .where((n) => n.startsWith('MADEUP_TEST_DB__observations_'))
            .length,
        8,
      );
      // UI simplification (its contract 6.2): ten hand-written samples of
      // the /journey routes under their own prefix, so the pins above stay.
      final journey = files
          .where((n) => n.startsWith('MADEUP_SHAPE__journey_'))
          .toList();
      expect(journey, hasLength(10));
      // Every one of them has a parser row of its own model.
      expect(
        {for (final n in journey) _parserFor(n)?.$1},
        {
          'JourneyEstimate',
          'JourneyContext',
          'JourneyPlan',
          'JourneyAnalytics',
        },
      );
    });

    for (final name in files) {
      test(name, () {
        final sample = sampleFile(name);
        final status = sample['status'];
        if (status == 204 || !sample.containsKey('body')) {
          // Skipped by the T9F-01 rule (204 or no body key).
          return;
        }
        final body = sample['body'];
        if (status is int && status >= 400) {
          // Rule (contract AE9-2, MD9-11): an error sample is the one error
          // shape; its code is read.
          final error = _errorFromAnswer(status, body, '/$name');
          final inner = (body as Map<String, dynamic>)['error'] as Map;
          expect(error.kind, AppErrorKind.api);
          expect(error.code, inner['code']);
          expect(error.statusCode, status);
          return;
        }
        final parser = _parserFor(name);
        if (parser == null) {
          // Skipped: no row of the table (schema not modelled).
          return;
        }
        // Rule (contract MD9-11): the first matching row's parser succeeds.
        final parsed = parser.$2(body as Map<String, dynamic>);
        expect(parsed.runtimeType.toString(), parser.$1);
      });
    }
  });

  test('T9F-02 SYNTHETIC traffic_current values are kept as sent', () {
    final body = sampleBody('SYNTHETIC_DEMO__traffic_current');
    // Rule (contract MD9-4, MD9-7): numbers unchanged, times in UTC.
    final answer = TrafficCurrent.fromJson(body);
    final woodlands = answer.checkpoints.firstWhere(
      (c) => c.checkpointCode == 'WOODLANDS',
    );
    final sgToMy = woodlands.directions.firstWhere(
      (d) => d.direction == 'SG_TO_MY',
    );
    expect(sgToMy.counts!.total, 5);
    expect(sgToMy.congestionScore, 17.410903516991194);
    expect(sgToMy.congestionLevel, 'LOW');
    expect(sgToMy.observedTo, DateTime.utc(2026, 11, 21, 16, 20));
    expect(sgToMy.observedTo!.isUtc, isTrue);
    final jb = answer.checkpoints.firstWhere(
      (c) => c.checkpointCode == 'JB_CIQ',
    );
    expect(jb.pairedCheckpoint!.code, 'WOODLANDS');
    expect(jb.directions.first.pairedEstimate!.confidence, 'LOW');
    expect(answer.dataSource, 'synthetic');
  });

  test('T9F-03 predictions: paired_checkpoint is a code string', () {
    final body = sampleBody('SYNTHETIC_DEMO__predictions_current');
    // Rule (contract MD9-7, trap T8): a STRING code in /predictions.
    final answer = PredictionsCurrent.fromJson(body);
    final woodlands = answer.checkpoints.firstWhere(
      (c) => c.checkpointCode == 'WOODLANDS',
    );
    expect(woodlands.pairedCheckpoint, 'JB_CIQ');
    final horizons = woodlands.directions
        .firstWhere((d) => d.direction == 'SG_TO_MY')
        .horizons;
    final h0 = horizons.firstWhere((h) => h.horizonMinutes == 0);
    expect(h0.isObservation, isTrue);
    expect(h0.trend, isNull);
    final h30 = horizons.firstWhere((h) => h.horizonMinutes == 30);
    expect(h30.predictedWaitMinutes, 13.6);
    final jb = answer.checkpoints.firstWhere(
      (c) => c.checkpointCode == 'JB_CIQ',
    );
    final jb30 = jb.directions
        .firstWhere((d) => d.direction == 'SG_TO_MY')
        .horizons
        .firstWhere((h) => h.horizonMinutes == 30);
    expect(jb30.predictedWaitMinutes, isNull);
    expect(jb30.waitUnavailableReason, 'paired_estimate');
    expect(answer.retrievedAt, DateTime.utc(2026, 11, 21, 16, 29, 7, 524, 986));
  });

  test('T9F-04 EMPTY no-estimate plan answer keeps its nulls', () {
    final body = sampleBody(
      'EMPTY_TEST_DB__planner_recommend_SG_TO_MY_plus60_no_estimate',
    );
    // Rule (contract MD9-6): null is never turned into 0.
    final answer = PlanAnswer.fromJson(body);
    expect(answer.status, 'no_estimate');
    expect(answer.planId, isNull);
    expect(answer.createdAt, isNull);
    expect(answer.recommendation, isNull);
    expect(answer.alternatives, hasLength(2));
    expect(
      answer.alternatives.map((a) => a.reason),
      everyElement('no_forecast_yet'),
    );
    expect(answer.checkpointWaitSavingMinutes, isNull);
  });

  group('T9F-05 SYNTHETIC pattern plan option', () {
    const name = 'SYNTHETIC_DEMO__planner_recommend_SG_TO_MY_plus5h_pattern';

    test('values of alternative 0', () {
      final body = sampleBody(name);
      // Rule (contract MD9-7): PlanOption reads the pattern fields.
      final option = PlanAnswer.fromJson(body).alternatives[0];
      expect(option.dayType, 'SUNDAY');
      expect(option.hourOfDay, 5);
      expect(option.sampleCount, 60);
      expect(option.generatedAt, isNull);
    });

    final keys = (sampleBody(name)['alternatives'] as List<dynamic>)
        .cast<Map<String, dynamic>>()
        .first
        .keys
        .toList();

    test('the option has 32 keys', () {
      // Rule (contract MD9-7): PlanOption has 32 fields.
      expect(keys, hasLength(32));
    });

    for (final key in keys) {
      test('key $key is read (a MADE-UP wrong type is refused)', () {
        final body = editedSample(name, (b) {
          ((b['alternatives'] as List<dynamic>).first
              as Map<String, dynamic>)[key] = const <Object>[
            'madeup_wrong_type',
          ];
        });
        // Rule (contract MD9-2, MD9-4): every one of the 32 keys is read,
        // so a wrong type in any of them is a FormatException.
        expect(() => PlanAnswer.fromJson(body), throwsFormatException);
      });
    }
  });

  test('T9F-06 SYNTHETIC analytics_daily last figure keeps its nulls', () {
    final body = sampleBody('SYNTHETIC_DEMO__analytics_daily');
    // Rule (contract MD9-6, trap T4): null means null, never 0.
    final answer = AnalyticsAnswer.fromJson(body);
    final figure = answer.pairs[0].figures.last;
    expect(answer.kind, 'daily');
    expect(figure.key, '2026-11-22');
    expect(figure.levelBuckets, 5);
    expect(figure.levelCounts, isNull);
    expect(figure.meanVehicleCount, isNull);
    expect(figure.meanCongestionScore, isNull);
    expect(figure.enoughData, isFalse);
    expect(figure.levelUnavailable, isEmpty);
    expect(figure.levelUnavailable, isA<Map<String, int>>());
  });

  test('T9F-07 MADE-UP unknown enumeration values are kept as text', () {
    final body = editedSample('SYNTHETIC_DEMO__traffic_current', (b) {
      final d = _direction(b, 'WOODLANDS', 'SG_TO_MY');
      d['congestion_level'] = 'EXTREME';
      d['status'] = 'madeup_status';
      d['level_unavailable_reason'] = 'madeup_reason';
    });
    // Rule (contract MD9-3, trap T6): unknown values never fail a parse.
    final answer = TrafficCurrent.fromJson(body);
    final d = answer.checkpoints
        .firstWhere((c) => c.checkpointCode == 'WOODLANDS')
        .directions
        .firstWhere((x) => x.direction == 'SG_TO_MY');
    expect(d.congestionLevel, 'EXTREME');
    expect(d.status, 'madeup_status');
    expect(d.levelUnavailableReason, 'madeup_reason');
    expect(levelLabel(d.congestionLevel), 'EXTREME');
  });

  group('T9F-08 MADE-UP parse edge cases', () {
    test('a datetime without a zone in a required field is refused', () {
      final body = editedSample('SYNTHETIC_DEMO__traffic_current', (b) {
        b['retrieved_at'] = '2026-11-21T16:20:00';
      });
      // Rule (contract MD9-4, trap T1): a time without zone is refused.
      expect(() => TrafficCurrent.fromJson(body), throwsFormatException);
    });

    test('a datetime with a +08:00 offset becomes the same UTC instant', () {
      final body = editedSample('SYNTHETIC_DEMO__traffic_current', (b) {
        _direction(b, 'WOODLANDS', 'SG_TO_MY')['observed_to'] =
            '2026-11-22T00:20:00+08:00';
      });
      // Rule (contract MD9-4): DateTime.parse(v).toUtc().
      final d = TrafficCurrent.fromJson(body).checkpoints
          .firstWhere((c) => c.checkpointCode == 'WOODLANDS')
          .directions
          .firstWhere((x) => x.direction == 'SG_TO_MY');
      expect(d.observedTo, DateTime.utc(2026, 11, 21, 16, 20));
      expect(d.observedTo!.isUtc, isTrue);
    });

    test('a missing non-null key is refused', () {
      final body = editedSample('SYNTHETIC_DEMO__traffic_current', (b) {
        b.remove('retrieved_at');
      });
      // Rule (contract MD9-4): absent non-null key -> FormatException.
      expect(() => TrafficCurrent.fromJson(body), throwsFormatException);
    });

    test('a missing nullable key reads as null', () {
      final body = editedSample('SYNTHETIC_DEMO__predictions_current', (b) {
        b.remove('serving_model');
      });
      // Rule (contract MD9-4): absent nullable key -> null.
      final answer = PredictionsCurrent.fromJson(body);
      expect(answer.servingModel, isNull);
    });

    test('an extra unknown key is ignored', () {
      final body = editedSample('EMPTY_TEST_DB__health', (b) {
        b['madeup_extra_key'] = 'madeup';
      });
      // Rule (contract MD9-4): unknown keys are ignored.
      final health = HealthInfo.fromJson(body);
      expect(health.appEnv, 'test');
      expect(health.databaseMode, 'test');
    });

    test('an integer field given as a decimal is refused', () {
      final body = editedSample('EMPTY_TEST_DB__auth_login_ok', (b) {
        b['expires_in'] = 1800.5;
      });
      // Rule (contract MD9-4): readInt accepts a JSON integer only.
      expect(() => TokenPair.fromJson(body), throwsFormatException);
    });
  });

  group('T9F-09 request bodies', () {
    test('Preferences.toUpdateJson has exactly the five keys', () {
      const value = Preferences(
        commuterType: null,
        usualDirection: 'MY_TO_SG',
        preferredCheckpointCode: null,
        usualTravelPeriod: 'morning',
        onboardingCompleted: true,
        updatedAt: null,
      );
      // Rule (contract MD9-9, trap T15): every key present, nulls sent.
      final json = value.toUpdateJson();
      expect(json, {
        'commuter_type': null,
        'usual_direction': 'MY_TO_SG',
        'preferred_checkpoint_code': null,
        'usual_travel_period': 'morning',
        'onboarding_completed': true,
      });
    });

    test('NotificationSettings.toUpdateJson has exactly five keys', () {
      final value = NotificationSettings(
        highCongestionEnabled: true,
        waitThresholdEnabled: true,
        waitThresholdMinutes: 25,
        weatherEnabled: false,
        holidaySurgeEnabled: false,
        updatedAt: DateTime.utc(2026, 11, 21),
      );
      // Rule (contract MD9-9): the threshold is a JSON integer; updatedAt
      // is not sent.
      final json = value.toUpdateJson();
      expect(json, {
        'high_congestion_enabled': true,
        'wait_threshold_enabled': true,
        'wait_threshold_minutes': 25,
        'weather_enabled': false,
        'holiday_surge_enabled': false,
      });
      expect(json['wait_threshold_minutes'], isA<int>());
    });

    test('PlanRequest.toJson', () {
      final request = PlanRequest(
        direction: 'SG_TO_MY',
        departureTime: DateTime.utc(2026, 11, 21, 17, 29),
        compareLaterHours: 1,
      );
      // Rule (contract MD9-9): exact keys, UTC time with Z.
      final json = request.toJson();
      expect(json, {
        'direction': 'SG_TO_MY',
        'departure_time': '2026-11-21T17:29:00.000Z',
        'checkpoint_codes': null,
        'preferred_checkpoint_code': null,
        'compare_later_hours': 1,
      });
    });
  });

  test('T9F-10 AnalyticsKind paths and labels', () {
    // Rule (contract MD9-8, trap T16): hyphens in paths, exact labels.
    final table = {
      for (final kind in AnalyticsKind.values) kind: (kind.path, kind.label),
    };
    expect(table, {
      AnalyticsKind.daily: ('daily', 'Daily'),
      AnalyticsKind.weekly: ('weekly', 'Weekly'),
      AnalyticsKind.monthly: ('monthly', 'Monthly'),
      AnalyticsKind.peakHours: ('peak-hours', 'Peak hours'),
      AnalyticsKind.checkpointComparison: (
        'checkpoint-comparison',
        'Checkpoint comparison',
      ),
      AnalyticsKind.weatherImpact: ('weather-impact', 'Weather impact'),
      AnalyticsKind.holidayImpact: ('holiday-impact', 'Holiday impact'),
    });
    expect(AnalyticsKind.peakHours.path, 'peak-hours');
    expect(AnalyticsKind.peakHours.label, 'Peak hours');
  });
}
