// Steps shared by the two Phase 10 integration tests (p10_e2e_test.dart and
// p10_closed_test.dart; contract IT10-1, IT10-2, rule MK10). This file is
// not a test by itself.
//
// The tests run the REAL app on the emulator against the TEST-MODE API on
// port 8011 only (database causeway_traffic_test). Everything they type is
// MADE-UP test data: the account, the password (made at run time, never
// printed) and the waiting-time report. No person measured or sent anything.
//
// The marker lines (P10-MARK ...) are read by scripts\p10_run.ps1, which
// also takes the screenshots. They are the reason this file uses print.
// ignore_for_file: avoid_print

import 'dart:convert';
import 'dart:math';

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:causeway_traffic/main.dart' as app;
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../test/helpers/report_form.dart';

/// The only server-mode line these tests accept before they type anything.
const String p10ServerModeTest = 'Server mode: test';

/// A marker line may be at most this long (rule MK10: Android cuts long log
/// lines).
const int _maxMarkerLength = 800;

/// IT9-2: the guard comes first, before any request. The tests refuse every
/// address except the test-mode API on port 8011.
void p10Guard() {
  final origin = ApiConfig.fromEnvironment().origin;
  if (origin.port != 8011 ||
      !(origin.host == '10.0.2.2' || origin.host == '127.0.0.1')) {
    fail('Run only against the test-mode API on port 8011');
  }
}

/// A clean app: no tokens, no cached answers, no stored preferences. Then
/// the app is started.
///
/// NOTE for the owner: this removes the sign-in of the app on the emulator,
/// also a guest that was made there against another API (the real one), and
/// 'flutter test' removes the app afterwards. The next start of your own
/// build makes a new guest. The helper says so before a run with -Emulator.
Future<void> p10CleanStart() async {
  const secure = FlutterSecureStorage();
  for (final key in const [
    TokenStorage.accessKey,
    TokenStorage.refreshKey,
    TokenStorage.kindKey,
    TokenStorage.originKey,
  ]) {
    await secure.delete(key: key);
  }
  final prefs = await SharedPreferences.getInstance();
  await prefs.clear();
  await app.main();
}

/// Pumps in 250 ms steps until `finder` matches (at most `seconds`).
Future<void> p10WaitFor(
  WidgetTester tester,
  Finder finder, {
  int seconds = 30,
}) => reportWaitFor(tester, finder, seconds: seconds);

/// Scrolls the first list of the screen from its top until `finder` is
/// built and in view. Home and Settings are lazy lists: a row far down does
/// not exist until the list is scrolled.
Future<void> p10ScrollTo(WidgetTester tester, Finder finder) async {
  final scrollable = find.byType(Scrollable).first;
  tester.state<ScrollableState>(scrollable).position.jumpTo(0);
  await tester.pump(const Duration(milliseconds: 250));
  await tester.scrollUntilVisible(
    finder,
    200,
    scrollable: scrollable,
    maxScrolls: 100,
  );
  await tester.ensureVisible(finder);
  await tester.pump(const Duration(milliseconds: 250));
}

Future<void> p10ScrollAndTap(WidgetTester tester, Finder finder) async {
  await p10ScrollTo(tester, finder);
  await tester.tap(finder);
  await tester.pump(const Duration(milliseconds: 250));
}

/// Waits for the widget with `key` and taps it (for widgets that are on
/// screen without scrolling, such as the bottom bar).
Future<void> p10TapKey(WidgetTester tester, String key) async {
  final finder = find.byKey(Key(key));
  await p10WaitFor(tester, finder);
  await tester.tap(finder);
  await tester.pump(const Duration(milliseconds: 250));
}

/// The text of the Text widget with `key`.
String p10TextOf(WidgetTester tester, String key) =>
    tester.widget<Text>(find.byKey(Key(key))).data ?? '';

/// JSON with every character outside ASCII written as \uXXXX, so a marker
/// line is plain ASCII.
String p10Json(Object? value) {
  final encoded = jsonEncode(value);
  final ascii = StringBuffer();
  for (final unit in encoded.codeUnits) {
    if (unit >= 0x20 && unit < 0x7f) {
      ascii.writeCharCode(unit);
    } else {
      ascii.write('\\u${unit.toRadixString(16).padLeft(4, '0')}');
    }
  }
  return ascii.toString();
}

/// Where a marker line goes: print, so that it reaches the output of
/// 'flutter test'. A widget test of these steps replaces it to read the
/// lines (test/observations/p10_steps_test.dart).
void Function(String line) p10Output = _printLine;

void _printLine(String line) => print(line);

/// Prints one marker line (rule MK10). A line that is too long is a test
/// failure: a marker is never cut.
void p10Mark(String rest) {
  final line = 'P10-MARK $rest';
  if (line.length > _maxMarkerLength) {
    fail('A marker line is longer than $_maxMarkerLength characters');
  }
  p10Output(line);
}

/// Prints a 'P10-MARK shot' line with the name and keeps the screen as it
/// is for 6 s, so the helper on the PC can take the screenshot.
Future<void> p10Shot(WidgetTester tester, String name) async {
  p10Mark('shot $name');
  for (var i = 0; i < 24; i++) {
    await tester.pump(const Duration(milliseconds: 250));
  }
}

/// Prints the texts of the four camera-pair sections of Home (WOODLANDS and
/// TUAS, two directions each): one 'hometext' line per text, then one 'home'
/// line with their number. The texts are printed exactly as they are on
/// screen; nothing is judged here.
Future<void> p10PrintHomeMarkers(WidgetTester tester) async {
  for (final code in const ['WOODLANDS', 'TUAS']) {
    for (final direction in const ['SG_TO_MY', 'MY_TO_SG']) {
      final section = find.byKey(Key('home.dir.$code.$direction'));
      await p10ScrollTo(tester, section);
      final texts = <String>[
        for (final element
            in find
                .descendant(of: section, matching: find.byType(Text))
                .evaluate())
          _plainText(element.widget as Text),
      ];
      for (var i = 0; i < texts.length; i++) {
        final number = (i + 1).toString().padLeft(2, '0');
        p10Mark('hometext $code $direction $number ${p10Json(texts[i])}');
      }
      p10Mark('home $code $direction ${texts.length}');
    }
  }
}

String _plainText(Text widget) =>
    widget.data ?? widget.textSpan?.toPlainText() ?? '';

/// Opens Settings and FAILS unless the server says it is the test-mode API.
/// Nothing is typed into any form before this check has passed.
Future<void> p10ExpectTestServer(WidgetTester tester) async {
  await p10TapKey(tester, 'nav.settings');
  await p10WaitFor(tester, find.byKey(const Key('settings.accountKind')));
  await p10ScrollTo(tester, find.byKey(const Key('settings.server')));
  // The mode line appears when GET /health has answered.
  final mode = find.byKey(const Key('settings.serverMode'));
  await p10WaitFor(tester, mode);
  await tester.ensureVisible(mode);
  await tester.pump(const Duration(milliseconds: 250));
  final text = p10TextOf(tester, 'settings.serverMode');
  if (text != p10ServerModeTest) {
    fail('The server is not the test-mode API: "$text". Nothing was typed.');
  }
}

/// A password of 16 letters and digits from a secure random source. It
/// stays in a local variable of the test: never printed, never stored.
String p10MadeUpPassword() {
  const chars =
      'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
  final random = Random.secure();
  return String.fromCharCodes(
    List<int>.generate(16, (_) => chars.codeUnitAt(random.nextInt(62))),
  );
}

/// The MADE-UP report both tests type: joined the queue at the later of
/// (now minus 30 minutes) and (today 00:00 in Singapore), waited the smaller
/// of 12 minutes and the whole minutes since then. "Now" is the phone's
/// clock; a widget test passes its own fixed time as `at`.
({DateTime joinedAtUtc, int minutes}) p10MadeUpReport({DateTime? at}) {
  final now = (at ?? DateTime.now()).toUtc();
  final nowSg = toSgWallClock(now);
  final midnight = sgWallClockToUtc(nowSg.year, nowSg.month, nowSg.day, 0, 0);
  final earlier = now.subtract(const Duration(minutes: 30));
  // Whole minutes only: the time picker has no seconds.
  final halfHourAgo = DateTime.utc(
    earlier.year,
    earlier.month,
    earlier.day,
    earlier.hour,
    earlier.minute,
  );
  final joinedAt = halfHourAgo.isAfter(midnight) ? halfHourAgo : midnight;
  final since = now.difference(joinedAt).inMinutes;
  return (joinedAtUtc: joinedAt, minutes: min(12, since));
}

/// Types the MADE-UP report into the report form (WOODLANDS, Singapore to
/// Malaysia, car) with the steps of test/helpers/report_form.dart, and
/// leaves 'Send report' in view. The date dialog keeps today (Singapore).
Future<void> p10FillMadeUpReport(
  WidgetTester tester,
  ({DateTime joinedAtUtc, int minutes}) report,
) async {
  final joinedSg = toSgWallClock(report.joinedAtUtc);
  await reportFillForm(
    tester,
    checkpoint: 'WOODLANDS',
    direction: 'SG_TO_MY',
    mode: 'car',
    hour: joinedSg.hour,
    minute: joinedSg.minute,
    minutes: '${report.minutes}',
  );
  expect(
    p10TextOf(tester, 'report.joined.value'),
    'Joined the queue: ${formatSg(report.joinedAtUtc)}',
  );
  await p10CloseKeyboard(tester);
  await tester.ensureVisible(find.byKey(const Key('report.send')));
  await tester.pump(const Duration(milliseconds: 250));
}

/// Closes the on-screen keyboard and waits until it is gone.
///
/// On the emulator, typing into the minutes field opens the real keyboard.
/// It covers 'Send report', so a tap on the button would miss (seen in the
/// first try of run A: the report was never sent). A user closes the
/// keyboard with its "done" key; the test takes the focus away, which does
/// the same.
Future<void> p10CloseKeyboard(WidgetTester tester) async {
  FocusManager.instance.primaryFocus?.unfocus();
  // At least three frames, then until the keyboard takes no room any more.
  for (var i = 0; i < 40; i++) {
    await tester.pump(const Duration(milliseconds: 250));
    if (i >= 2 && tester.view.viewInsets.bottom == 0) {
      return;
    }
  }
  fail('The on-screen keyboard did not close within 10 s');
}
