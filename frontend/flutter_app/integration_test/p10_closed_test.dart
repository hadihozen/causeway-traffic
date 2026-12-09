// Phase 10 integration test on the emulator (contract IT10-2): the report
// screen against a server that is CLOSED for reports. It runs the real app
// against the TEST-MODE API on port 8011 started with report entry closed,
// never against the real API:
//   flutter test integration_test/p10_closed_test.dart -d emulator-5554
//     --dart-define=API_BASE_URL=http://10.0.2.2:8011 --reporter expanded
// It is started only by scripts\p10_run.ps1 (check X10-4b and the app
// rehearsal), after the helper has shown that entry is closed.
//
// The waiting-time report typed here is MADE-UP test data from a guest
// account made by this test; nobody measured it. The expected answer is the
// server's refusal: nothing is stored.
//
// The Alerts screen is never opened (no Android permission dialog).

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

import 'p10_steps.dart';

const String _entryClosed =
    'The server is not accepting waiting-time reports at the moment. Nothing '
    'was stored.';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('IT10-2 a MADE-UP report is refused while entry is closed', (
    tester,
  ) async {
    p10Guard();
    await p10CleanStart();

    // Guest -> onboarding (skipped) -> Home. No forecast is waited for:
    // this test does not judge Home.
    await p10TapKey(tester, 'welcome.guest');
    await p10TapKey(tester, 'onboarding.skip');
    await p10WaitFor(tester, find.byKey(const Key(p10HomeKey)));
    // The four home markers try the marker mechanism; they are not judged.
    // They are read on the page "All checkpoints", which the step opens.
    await p10PrintHomeMarkers(tester);

    // The server must say it is the test-mode API before anything is typed.
    // The account button is on Home, not on the pushed page.
    await p10BackToHome(tester);
    await p10ExpectTestServer(tester);

    // The report screen, as a guest.
    await p10ScrollAndTap(tester, find.byKey(const Key('settings.report')));
    await p10WaitFor(tester, find.byKey(const Key('report.intro')));
    final report = p10MadeUpReport();
    await p10FillMadeUpReport(tester, report);

    await tester.tap(find.byKey(const Key('report.send')));
    final refusal = find.byKey(const Key('report.refusal'));
    await p10WaitFor(tester, refusal, seconds: 60);
    await tester.ensureVisible(refusal);
    await tester.pump(const Duration(milliseconds: 250));

    // The refusal is shown honestly and nothing is shown as stored.
    final text = p10TextOf(tester, 'report.refusal');
    expect(text, _entryClosed);
    expect(find.byKey(const Key('report.result')), findsNothing);
    p10Mark('closed ${p10Json({'refusal': text})}');
    await p10Shot(tester, 'madeup_report_refused_entry_closed');
  });
}
