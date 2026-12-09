// Strict-key test of the saved API answers (Phase 10 contract FC10-10,
// test T10F-21).
//
// Every saved 2xx answer is wrapped in a RecordingMap and parsed with the
// app's own fromJson. The test fails for a key of the answer that no model
// read, and for an answer the app refuses. It reads two folders:
//   test/fixtures/api/           the Phase 9 samples and the MADE-UP
//                                observation samples of Phase 10
//   test/contract/samples_p10/   the answers of the Phase 10 test-mode runs
//                                (see the README.txt in that folder)
// The accounts and the waiting-time reports in these files are MADE-UP test
// data. Nothing here is a result about traffic or about a model.
//
// What it cannot see: a key that is null in every sample, a value no sample
// carries, and anything a running server sends that was never saved.

import 'dart:convert';
import 'dart:io';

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
import 'package:flutter_test/flutter_test.dart';

import 'recording_map.dart';

const String kFixtureFolder = 'test/fixtures/api';
const String kP10Folder = 'test/contract/samples_p10';

// ---------------------------------------------------------------------
// PINS (contract FC10-10). The integration step sets the two Phase 10
// numbers when it copies the samples of its runs into samples_p10 (R8):
// 16 files, 2 of them without a parser row.
// ---------------------------------------------------------------------

/// 2xx samples of test/fixtures/api whose schema has no Dart model.
const int kFixtureSamplesWithoutRow = 12;

/// Sample files in test/contract/samples_p10.
const int kP10SampleFiles = 16;

/// 2xx samples of test/contract/samples_p10 whose schema has no Dart model.
const int kP10SamplesWithoutRow = 2;

typedef Parser = Object Function(Map<String, dynamic> json);

/// Sample name -> parser: the FIRST row whose parts all appear in the file
/// name. The rows of T9F-01 (test/foundation/models_test.dart) plus the two
/// Phase 10 rows at the top.
final List<(List<String>, Parser)> _parserTable = [
  (['observations_post'], WaitReport.fromJson),
  (['auth_register_madeup'], TokenPair.fromJson),
  for (final name in const [
    'auth_guest',
    'auth_login_ok',
    'auth_refresh_ok',
    'auth_register_upgrade_guest',
    'auth_refresh_use_newest',
    'auth_refresh_replay_first_while_successor_unused',
  ])
    ([name], TokenPair.fromJson),
  (['auth_me'], UserProfile.fromJson),
  (['users_profile'], UserProfile.fromJson),
  (['users_preferences'], Preferences.fromJson),
  (['users_notification_settings'], NotificationSettings.fromJson),
  (['__health.json'], HealthInfo.fromJson),
  (['traffic_checkpoints'], CheckpointList.fromJson),
  (['traffic_current'], TrafficCurrent.fromJson),
  (['traffic_WOODLANDS.json'], CheckpointTrafficAnswer.fromJson),
  (['traffic_JB_CIQ.json'], CheckpointTrafficAnswer.fromJson),
  (['_history_1h', 'traffic_'], TrafficHistory.fromJson),
  (['_images'], CheckpointImages.fromJson),
  (['predictions_current'], PredictionsCurrent.fromJson),
  (['predictions_WOODLANDS.json'], CheckpointPredictionsAnswer.fromJson),
  (['predictions_JB_CIQ.json'], CheckpointPredictionsAnswer.fromJson),
  (['planner_recommend_'], PlanAnswer.fromJson),
  (['planner_plan_by_id'], PlanAnswer.fromJson),
  (['planner_history'], PlanHistoryPage.fromJson),
  // The MADEUP_SHAPE samples of the four /journey routes (written by hand
  // in the shape of docs/ui_simplify_proposal.md, section 3).
  (['journey_estimate'], JourneyEstimate.fromJson),
  (['journey_context'], JourneyContext.fromJson),
  (['journey_plan'], JourneyPlan.fromJson),
  (['journey_waits'], JourneyAnalytics.fromJson),
  (['analytics_'], AnalyticsAnswer.fromJson),
];

Parser? _parserFor(String fileName) {
  for (final row in _parserTable) {
    if (row.$1.every(fileName.contains)) {
      return row.$2;
    }
  }
  return null;
}

/// The 2xx answers that may be without a parser row: their schema has no
/// Dart model on purpose (the same schemas as NOT_MIRRORED in
/// scripts/p10_fields/pins.json). Every other 2xx sample without a row
/// fails the test.
const Map<String, String> _noModelOnPurpose = {
  'health_database': 'operator page, not shown in the app',
  'health_external_apis': 'operator page, not shown in the app',
  'health_models': 'operator page, not shown in the app',
  '_history_1h_h30': 'forecast history, not shown in the app',
  'predictions_forecast_': 'on-request forecast, not used by the app',
  'observations_my_reports': 'no list of own reports in the app (O10-6)',
};

/// Of these, the only two a Phase 10 run sample may be (rule SA10).
const List<String> _p10WithoutRowAllowed = [
  'health_models',
  'observations_my_reports',
];

void _say(String line) {
  // The counts and the samples without a row belong in the test output.
  // ignore: avoid_print
  print(line);
}

List<String> _jsonFiles(String folder) {
  final directory = Directory(folder);
  if (!directory.existsSync()) {
    return <String>[];
  }
  return directory
      .listSync()
      .whereType<File>()
      .map((f) => f.uri.pathSegments.last)
      .where((n) => n.endsWith('.json'))
      .toList()
    ..sort();
}

Map<String, dynamic> _load(String folder, String name) =>
    jsonDecode(File('$folder/$name').readAsStringSync())
        as Map<String, dynamic>;

/// What the strict parse of one folder found.
class _FolderResult {
  int files = 0;
  int parsed = 0;
  int notSuccessJson = 0;
  final List<String> withoutRow = <String>[];
  final List<String> problems = <String>[];
}

_FolderResult _checkFolder(String folder) {
  final result = _FolderResult();
  for (final name in _jsonFiles(folder)) {
    result.files++;
    final sample = _load(folder, name);
    final status = sample['status'];
    final body = sample['body'];
    if (status is! int || status >= 300 || body is! Map<String, dynamic>) {
      // An error answer, an answer without a body (204) or the multi-step
      // flow file: no model parses it. Errors are checked by T9F-01.
      result.notSuccessJson++;
      continue;
    }
    final parser = _parserFor(name);
    if (parser == null) {
      result.withoutRow.add(name);
      if (!_noModelOnPurpose.keys.any(name.contains)) {
        result.problems.add('$name: a 2xx sample without a parser row');
      }
      continue;
    }
    result.parsed++;
    try {
      final unread = unreadKeys(body, parser);
      if (unread.isNotEmpty) {
        result.problems.add('$name: not read: ${unread.join(', ')}');
      }
    } on FormatException catch (error) {
      result.problems.add('$name: refused: ${error.message}');
    }
  }
  return result;
}

void _report(String folder, _FolderResult result) {
  _say(
    '$folder: ${result.files} files, ${result.parsed} parsed strictly, '
    '${result.withoutRow.length} 2xx without a parser row, '
    '${result.notSuccessJson} errors or without a JSON body, '
    '${result.problems.length} problems',
  );
  for (final name in result.withoutRow) {
    _say('  no Dart model: $name');
  }
  for (final problem in result.problems) {
    _say('  PROBLEM $problem');
  }
}

void main() {
  group('T10F-21 strict keys', () {
    test('every 2xx sample of test/fixtures/api is read completely', () {
      // Rule (contract FC10-10): no key of a saved answer is left unread
      // and no saved answer is refused.
      final result = _checkFolder(kFixtureFolder);
      _report(kFixtureFolder, result);
      expect(result.problems, isEmpty);
      // Rule (contract FC10-10): the samples without a row are counted and
      // the count is pinned.
      expect(result.withoutRow.length, kFixtureSamplesWithoutRow);
      // The 73 bodies of Phase 9 and the 4 MADE-UP stored reports.
      expect(result.parsed, greaterThanOrEqualTo(77));
    });

    test(
      'every 2xx sample of test/contract/samples_p10 is read completely',
      () {
        // Rule (contract FC10-10, 4.5): the answers of the Phase 10 runs.
        final result = _checkFolder(kP10Folder);
        _report(kP10Folder, result);
        if (result.files == 0) {
          _say(
            '  NO Phase 10 sample is in this folder yet: the answers of a '
            'Phase 10 run are NOT checked by this test until the integration '
            'step copies them in and sets the pins.',
          );
        }
        expect(result.problems, isEmpty);
        expect(result.files, kP10SampleFiles);
        expect(result.withoutRow.length, kP10SamplesWithoutRow);
        // Rule (contract FC10-10): a Phase 10 sample of a mirrored schema
        // without a parser row is a failure; only these two may lack one.
        for (final name in result.withoutRow) {
          expect(
            _p10WithoutRowAllowed.any(name.contains),
            isTrue,
            reason: name,
          );
        }
        // Rule (SA10): every file of this folder says what it is.
        for (final name in _jsonFiles(kP10Folder)) {
          expect(name, startsWith('P10_TEST_MADEUP__'));
          expect(_load(kP10Folder, name)['note'], isA<String>(), reason: name);
        }
      },
    );

    test('the parser table knows the names of the Phase 10 samples', () {
      // Rule (contract FC10-10, SA10): the fixed name list of a run.
      const withParser = [
        'health',
        'traffic_checkpoints',
        'traffic_current',
        'traffic_WOODLANDS',
        'traffic_JB_CIQ',
        'traffic_WOODLANDS_history_1h',
        'traffic_TUAS_history_1h',
        'traffic_WOODLANDS_images',
        'predictions_current',
        'predictions_WOODLANDS',
        'predictions_JB_CIQ',
        'auth_register_madeup',
        'observations_post_201',
        'observations_post_again_200',
      ];
      for (final name in withParser) {
        expect(
          _parserFor('P10_TEST_MADEUP__$name.json'),
          isNotNull,
          reason: name,
        );
      }
      for (final name in _p10WithoutRowAllowed) {
        expect(_parserFor('P10_TEST_MADEUP__$name.json'), isNull, reason: name);
      }
      expect(
        _parserFor('P10_TEST_MADEUP__observations_post_201.json'),
        WaitReport.fromJson,
      );
      expect(
        _parserFor('P10_TEST_MADEUP__auth_register_madeup.json'),
        TokenPair.fromJson,
      );
      expect(
        _parserFor('P10_TEST_MADEUP__traffic_TUAS_history_1h.json'),
        TrafficHistory.fromJson,
      );
    });
  });

  group('T10F-21 fault injection (MADE-UP changes; each must be caught)', () {
    Map<String, dynamic> current() =>
        _load(
              kFixtureFolder,
              'SYNTHETIC_DEMO__predictions_current.json',
            )['body']
            as Map<String, dynamic>;
    Map<String, dynamic> firstHorizon(Map<String, dynamic> body) {
      final checkpoint = (body['checkpoints'] as List).first as Map;
      final direction = (checkpoint['directions'] as List).first as Map;
      return (direction['horizons'] as List).first as Map<String, dynamic>;
    }

    const horizons = 'body.checkpoints[].directions[].horizons[]';

    test('the unchanged sample has no unread key', () {
      expect(unreadKeys(current(), PredictionsCurrent.fromJson), isEmpty);
    });

    test('a key the API adds is reported as not read', () {
      final body = current();
      firstHorizon(body)['brand_new_field'] = 1;
      // Rule (contract FC10-10): fails for a key no model read.
      expect(
        unreadKeys(body, PredictionsCurrent.fromJson),
        contains('$horizons.brand_new_field'),
      );
    });

    test('a renamed REQUIRED key is refused', () {
      final body = current();
      final horizon = firstHorizon(body);
      horizon['confidence'] = horizon.remove('confidence_level');
      // Rule (contract FC10-10): fails for a refused body.
      expect(
        () => unreadKeys(body, PredictionsCurrent.fromJson),
        throwsFormatException,
      );
    });

    test(
      'a renamed NULLABLE key: plain parsing is silent, strict keys see it',
      () {
        final body = current();
        final horizon = firstHorizon(body);
        horizon['predicted_wait_mins'] = horizon.remove(
          'predicted_wait_minutes',
        );
        // The plain parser accepts the answer: the app would show "not enough
        // measured data yet" for ever. This is the case only strict keys see.
        final plain = PredictionsCurrent.fromJson(body);
        expect(
          plain
              .checkpoints
              .first
              .directions
              .first
              .horizons
              .first
              .predictedWaitMinutes,
          isNull,
        );
        expect(
          unreadKeys(body, PredictionsCurrent.fromJson),
          contains('$horizons.predicted_wait_mins'),
        );
      },
    );

    test('a number sent as text is refused', () {
      final body = current();
      body['max_age_seconds'] = '900';
      expect(
        () => unreadKeys(body, PredictionsCurrent.fromJson),
        throwsFormatException,
      );
    });

    test('a stored report with an added key or a text wait is caught', () {
      // MADE-UP changes to a MADE-UP stored report (test database only).
      Map<String, dynamic> stored() =>
          _load(
                kFixtureFolder,
                'MADEUP_TEST_DB__observations_post_registered_201.json',
              )['body']
              as Map<String, dynamic>;
      expect(unreadKeys(stored(), WaitReport.fromJson), isEmpty);
      final added = stored()..['quality_notes'] = 'made-up';
      expect(
        unreadKeys(added, WaitReport.fromJson),
        contains('body.quality_notes'),
      );
      final asText = stored()..['wait_minutes'] = '12.5';
      expect(
        () => unreadKeys(asText, WaitReport.fromJson),
        throwsFormatException,
      );
    });
  });
}
