// Shared test data (contract 9.2, TST9-4, TST9-6).
//
// The JSON files in test/fixtures/api/ are copies of the saved API answers:
// EMPTY_TEST_DB__* come from the test-mode API on an empty test database and
// SYNTHETIC_DEMO__* from the demonstration API. Their accounts are made up
// and their tokens are placeholders. None of them is a project result.
// MADEUP_TEST_DB__observations_* (Phase 10) come from the test-mode API with
// report entry open: their accounts AND their waiting-time reports are
// MADE-UP test data, never a measured waiting time.
// A sample changed by editedSample is MADE-UP.

import 'dart:convert';
import 'dart:io';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';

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
