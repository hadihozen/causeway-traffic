// Shared test data (contract 9.2, TST9-4, TST9-6).
//
// The JSON files in test/fixtures/api/ are copies of the saved API answers:
// EMPTY_TEST_DB__* come from the test-mode API on an empty test database and
// SYNTHETIC_DEMO__* from the demonstration API. Their accounts are made up
// and their tokens are placeholders. None of them is a project result.
// MADEUP_TEST_DB__observations_* (Phase 10) come from the test-mode API with
// report entry open: their accounts AND their waiting-time reports are
// MADE-UP test data, never a measured waiting time.
// MADEUP_SHAPE__journey_* (the simple screens) were NOT recorded from any
// API: they were written by hand in the shape of docs/ui_simplify_proposal.md
// (section 3), before the /journey routes existed. Every value in them is
// MADE-UP: no level, minute, count, share, weather value or holiday in them
// is a project result. Their "now" is kJourneyNow.
// A sample changed by editedSample or journeyVariant is MADE-UP.

import 'dart:convert';
import 'dart:io';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/models/journey_models.dart';

/// The fixed "now" of every test: 22 Nov 2026, 00:30 SGT, just after the
/// samples were recorded (TST9-4).
final DateTime kTestNow = DateTime.utc(2026, 11, 21, 16, 30);

/// The error of a failed connection, used by many tests.
const AppError kNetworkError = AppError(
  kind: AppErrorKind.network,
  code: 'network_unreachable',
);

/// Reads the whole saved sample test/fixtures/api/NAME.json (the
/// '.json' ending may be left out).
Map<String, dynamic> sampleFile(String name) {
  final fileName = name.endsWith('.json') ? name : '$name.json';
  final file = File('test/fixtures/api/$fileName');
  if (!file.existsSync()) {
    throw StateError('No sample named $fileName in test/fixtures/api/');
  }
  return jsonDecode(file.readAsStringSync()) as Map<String, dynamic>;
}

/// The `body` object of a saved sample (a fresh copy on every call).
Map<String, dynamic> sampleBody(String name) {
  final body = sampleFile(name)['body'];
  if (body is! Map<String, dynamic>) {
    throw StateError('Sample $name has no JSON object body');
  }
  return body;
}

/// A MADE-UP variant of a sample: a deep copy of its body changed by `edit`.
Map<String, dynamic> editedSample(
  String name,
  void Function(Map<String, dynamic> body) edit,
) {
  final copy = jsonDecode(jsonEncode(sampleBody(name))) as Map<String, dynamic>;
  edit(copy);
  return copy;
}

/// A live answer received at `at` (default kTestNow).
Fetched<T> live<T>(T data, {DateTime? at}) =>
    Fetched<T>(data: data, receivedAt: at ?? kTestNow);

/// An old answer (from the cache) received at `at` (default kTestNow),
/// shown because the latest request failed with `because`.
Fetched<T> old<T>(T data, {DateTime? at, AppError because = kNetworkError}) =>
    Fetched<T>(data: data, receivedAt: at ?? kTestNow, oldBecause: because);

// ---------------------------------------------------------------------
// The journey samples (MADEUP_SHAPE: every value is made up).
// ---------------------------------------------------------------------

/// The fixed "now" of the journey samples: Wed 9 Dec 2026, 14:05 SGT (their
/// `retrieved_at`).
final DateTime kJourneyNow = DateTime.utc(2026, 12, 9, 6, 5);

/// GET /journey/estimate, real data: levels only, no minutes; Woodlands
/// measured Heavy at 14:02; totals not available.
const String kJourneyEstimateReal = 'MADEUP_SHAPE__journey_estimate_real';

/// GET /journey/estimate, demonstration: Woodlands minutes 16.6, 18.0, 22.4
/// and 25.1 with ranges; no minutes for the Malaysian side.
const String kJourneyEstimateDemo = 'MADEUP_SHAPE__journey_estimate_demo';

/// GET /journey/context, real data: both weather areas ok.
const String kJourneyContextReal = 'MADEUP_SHAPE__journey_context_real';

/// GET /journey/context, demonstration: weather unavailable.
const String kJourneyContextDemo = 'MADEUP_SHAPE__journey_context_demo';

/// POST /journey/plan, real data: four departures ranked by level.
const String kJourneyPlanReal = 'MADEUP_SHAPE__journey_plan_real';

/// POST /journey/plan, demonstration: Woodlands minutes, ranked by wait.
const String kJourneyPlanDemo = 'MADEUP_SHAPE__journey_plan_demo';

/// POST /journey/plan, demonstration, motorcycle from Malaysia: no minutes
/// and no recommended departure.
const String kJourneyPlanMotorcycleDemo =
    'MADEUP_SHAPE__journey_plan_motorcycle_demo';

/// POST /journey/plan, demonstration, a time far ahead: four pattern-based
/// departures with typical past waits.
const String kJourneyPlanPattern = 'MADEUP_SHAPE__journey_plan_pattern';

/// GET /journey/analytics, real data: no waiting times, the camera-level
/// fallback.
const String kJourneyWaitsFallback = 'MADEUP_SHAPE__journey_waits_fallback';

/// GET /journey/analytics, demonstration: generated waiting times.
const String kJourneyWaitsObserved = 'MADEUP_SHAPE__journey_waits_observed';

/// A journey estimate sample as its model.
JourneyEstimate journeyEstimateSample(String name) =>
    JourneyEstimate.fromJson(sampleBody(name));

/// A journey context sample as its model.
JourneyContext journeyContextSample(String name) =>
    JourneyContext.fromJson(sampleBody(name));

/// A journey plan sample as its model.
JourneyPlan journeyPlanSample(String name) =>
    JourneyPlan.fromJson(sampleBody(name));

/// A journey analytics sample as its model.
JourneyAnalytics journeyAnalyticsSample(String name) =>
    JourneyAnalytics.fromJson(sampleBody(name));

/// A MADE-UP variant of a journey sample for another journey: the body of
/// `name` retargeted to `crossing`, `direction` and `travelMode` (each
/// defaults to the sample's own value). It is used for the owner scenarios
/// O1 to O4. Parse it with the matching `fromJson`.
///
/// What changes: the echoed selection; for the other crossing the codes and
/// names of the two journey checkpoints (the lists named
/// `checkpoint_comparison` keep all their checkpoints); for the other
/// direction the order and `position` of every `legs` list; for a vehicle
/// other than the car every waiting minute and range becomes null with
/// `travel_mode_not_modelled`, every total becomes null and a plan has no
/// recommended departure (`ranked_by_car_wait`). Analytics keep their MADE-UP
/// figures: they then stand for reports of that vehicle.
///
/// A sample that is already for another vehicle cannot be turned into a car
/// sample (its minutes would have to be invented).
Map<String, dynamic> journeyVariant(
  String name, {
  String? crossing,
  String? direction,
  String? travelMode,
}) {
  final body = jsonDecode(jsonEncode(sampleBody(name))) as Map<String, dynamic>;
  if (!body.containsKey('crossing')) {
    // The context answer has no selection.
    return body;
  }
  final newCrossing = crossing ?? body['crossing'] as String;
  final newDirection = direction ?? body['direction'] as String;
  final newMode = travelMode ?? body['travel_mode'] as String;
  final oldMode = body['travel_mode'] as String;
  if (oldMode != 'car' && newMode != oldMode) {
    throw ArgumentError('$name is a $oldMode sample: it has no car minutes');
  }
  if (newCrossing != body['crossing']) {
    _swapCrossing(body);
    body['crossing'] = newCrossing;
  }
  if (newDirection != body['direction']) {
    _reverseLegs(body);
    body['direction'] = newDirection;
  }
  if (newMode != oldMode) {
    body['travel_mode'] = newMode;
    if (!body.containsKey('display_basis')) {
      _removeCarMinutes(body);
    }
  }
  return body;
}

const Map<String, String> _otherCrossingText = {
  'WOODLANDS': 'TUAS',
  'TUAS': 'WOODLANDS',
  'JB_CIQ': 'SECOND_LINK',
  'SECOND_LINK': 'JB_CIQ',
  'Woodlands Checkpoint': 'Tuas Checkpoint',
  'Tuas Checkpoint': 'Woodlands Checkpoint',
  'Bangunan Sultan Iskandar (Johor Bahru CIQ)':
      'Kompleks Sultan Abu Bakar (Second Link CIQ)',
  'Kompleks Sultan Abu Bakar (Second Link CIQ)':
      'Bangunan Sultan Iskandar (Johor Bahru CIQ)',
};

const Set<String> _checkpointKeys = {
  'checkpoint_code',
  'checkpoint_name',
  'source_checkpoint',
  'plan_checkpoint_code',
};

void _swapCrossing(Object? node) {
  if (node is Map<String, dynamic>) {
    for (final key in node.keys.toList()) {
      final value = node[key];
      if (key == 'checkpoint_comparison') {
        continue;
      }
      if (_checkpointKeys.contains(key) && value is String) {
        node[key] = _otherCrossingText[value] ?? value;
      } else {
        _swapCrossing(value);
      }
    }
  } else if (node is List) {
    node.forEach(_swapCrossing);
  }
}

void _reverseLegs(Object? node) {
  if (node is Map<String, dynamic>) {
    for (final key in node.keys.toList()) {
      final value = node[key];
      if (key == 'legs' && value is List) {
        final reversed = value.reversed.toList();
        for (var i = 0; i < reversed.length; i++) {
          final leg = reversed[i];
          if (leg is Map<String, dynamic> && leg.containsKey('position')) {
            leg['position'] = i + 1;
          }
        }
        node[key] = reversed;
      }
      _reverseLegs(node[key]);
    }
  } else if (node is List) {
    node.forEach(_reverseLegs);
  }
}

void _removeCarMinutes(Object? node) {
  if (node is Map<String, dynamic>) {
    if (node['predicted_wait_minutes'] != null) {
      node['predicted_wait_minutes'] = null;
      node['wait_unavailable_reason'] = 'travel_mode_not_modelled';
      for (final key in const [
        'wait_lower_minutes',
        'wait_upper_minutes',
        'wait_sample_count',
        'wait_is_fallback',
      ]) {
        if (node.containsKey(key)) {
          node[key] = null;
        }
      }
    }
    if (node.containsKey('total_unavailable_reason')) {
      node['total_wait_minutes'] = null;
      node['total_unavailable_reason'] = 'travel_mode_not_modelled';
    }
    if (node.containsKey('is_recommended')) {
      node['is_recommended'] = false;
    }
    if (node.containsKey('recommended_departure_at')) {
      node['recommended_departure_at'] = null;
      node['ranked_by'] = null;
      node['recommendation_unavailable_reason'] = 'ranked_by_car_wait';
    }
    node.values.toList().forEach(_removeCarMinutes);
  } else if (node is List) {
    node.forEach(_removeCarMinutes);
  }
}
