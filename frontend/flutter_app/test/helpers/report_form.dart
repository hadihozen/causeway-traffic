// The steps that fill the report form (Phase 10 contract 3.3, RP10-5,
// RP10-6), written once over a WidgetTester.
//
// The widget tests (flutter test) and the two integration tests on the
// emulator (integration_test/p10_*.dart) use the SAME steps, so the picker
// steps are tried by 'flutter test' before the first emulator run. This file
// imports only flutter and flutter_test.
//
// Every value a caller types here is MADE-UP test data, never a measured
// waiting time.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// Pumps in 250 ms steps until `finder` matches (at most `seconds`). Never
/// pumpAndSettle: a progress indicator never settles.
Future<void> reportWaitFor(
  WidgetTester tester,
  Finder finder, {
  int seconds = 30,
}) async {
  for (var i = 0; i < seconds * 4; i++) {
    if (finder.evaluate().isNotEmpty) {
      return;
    }
    await tester.pump(const Duration(milliseconds: 250));
  }
  if (finder.evaluate().isNotEmpty) {
    return;
  }
  fail('Not found within $seconds s: $finder');
}

/// Pumps in 250 ms steps until `finder` matches nothing (at most 10 s).
Future<void> reportWaitUntilGone(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 40; i++) {
    if (finder.evaluate().isEmpty) {
      return;
    }
    await tester.pump(const Duration(milliseconds: 250));
  }
  fail('Still on screen after 10 s: $finder');
}

/// Scrolls the widget with `key` into view and taps it. The report screen
/// builds its whole form at once, so the widget exists before it is in view.
Future<void> reportTap(WidgetTester tester, String key) async {
  final finder = find.byKey(Key(key));
  await reportWaitFor(tester, finder);
  await tester.ensureVisible(finder);
  await tester.pump(const Duration(milliseconds: 250));
  await tester.tap(finder);
  await tester.pump(const Duration(milliseconds: 250));
}

/// Taps one chip of each group that is given: the checkpoint code
/// ('WOODLANDS'), the direction ('SG_TO_MY') and the travel mode ('car').
Future<void> reportChoose(
  WidgetTester tester, {
  String? checkpoint,
  String? direction,
  String? mode,
}) async {
  if (checkpoint != null) {
    await reportTap(tester, 'report.checkpoint.$checkpoint');
  }
  if (direction != null) {
    await reportTap(tester, 'report.direction.$direction');
  }
  if (mode != null) {
    await reportTap(tester, 'report.mode.$mode');
  }
}

/// Opens the two pickers and confirms them.
///
/// Date dialog: with `day` null the date it opens on (today in Singapore)
/// is kept; otherwise the day of the month with that number is tapped
/// first. Then 'OK'. Time dialog (it opens in typing mode): the hour and the
/// minute are typed as two digits each, in 24-hour Singapore time, then
/// 'OK'.
Future<void> reportPickJoinTime(
  WidgetTester tester, {
  int? day,
  required int hour,
  required int minute,
}) async {
  await reportTap(tester, 'report.joined.pick');

  final dateDialog = find.byType(DatePickerDialog);
  await reportWaitFor(tester, dateDialog);
  if (day != null) {
    await tester.tap(
      find.descendant(of: dateDialog, matching: find.text('$day')),
    );
    await tester.pump(const Duration(milliseconds: 250));
  }
  await tester.tap(find.descendant(of: dateDialog, matching: find.text('OK')));

  final timeDialog = find.byType(TimePickerDialog);
  await reportWaitFor(tester, timeDialog);
  final fields = find.descendant(
    of: timeDialog,
    matching: find.byType(TextFormField),
  );
  expect(fields, findsNWidgets(2), reason: 'hour and minute fields');
  await tester.enterText(fields.at(0), hour.toString().padLeft(2, '0'));
  await tester.pump(const Duration(milliseconds: 250));
  await tester.enterText(fields.at(1), minute.toString().padLeft(2, '0'));
  await tester.pump(const Duration(milliseconds: 250));
  await tester.tap(find.descendant(of: timeDialog, matching: find.text('OK')));
  await reportWaitUntilGone(tester, timeDialog);
}

/// Types into the minutes field (the field's own rules still apply: digits
/// only, at most three).
Future<void> reportEnterMinutes(WidgetTester tester, String text) async {
  final finder = find.byKey(const Key('report.minutes'));
  await reportWaitFor(tester, finder);
  await tester.ensureVisible(finder);
  await tester.pump(const Duration(milliseconds: 250));
  await tester.enterText(finder, text);
  await tester.pump(const Duration(milliseconds: 250));
}

/// Fills the whole form: three chips, the join time and the minutes.
Future<void> reportFillForm(
  WidgetTester tester, {
  required String checkpoint,
  required String direction,
  required String mode,
  int? day,
  required int hour,
  required int minute,
  required String minutes,
}) async {
  await reportChoose(
    tester,
    checkpoint: checkpoint,
    direction: direction,
    mode: mode,
  );
  await reportPickJoinTime(tester, day: day, hour: hour, minute: minute);
  await reportEnterMinutes(tester, minutes);
}

/// Scrolls 'Send report' into view and taps it once.
Future<void> reportTapSend(WidgetTester tester) =>
    reportTap(tester, 'report.send');
