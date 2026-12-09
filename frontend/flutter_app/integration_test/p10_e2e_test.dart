// Phase 10 integration test on the emulator (contract IT10-1): steps 12 and
// 13 of the 14-step workflow. It runs the real app against the TEST-MODE
// API on port 8011 (database causeway_traffic_test, report entry open in
// that process only), never against the real API:
//   flutter test integration_test/p10_e2e_test.dart -d emulator-5554
//     --dart-define=API_BASE_URL=http://10.0.2.2:8011 --reporter expanded
// It is started by scripts\p10_run.ps1 -Mode e2e -Emulator <serial>, which
// reads the P10-MARK lines and takes the screenshots.
//
// The account and the waiting-time report of this test are MADE-UP test
// data: an example.com e-mail, a password made at run time (never printed,
// logged or written to a file) and a waiting time nobody measured. The
// stored row lives in the test database only. In a test-mode run the levels
// and forecasts on Home and on "All checkpoints" are worked out with a
// forecaster trained on made-up data: pipeline values, not traffic
// conditions.
//
// Since the UI simplification of 9 December 2026 the four checkpoint cards
// (home.card.*, home.dir.*) are on the page "All checkpoints", one tap from
// Home. The 'home' markers and the 'home' screenshot are taken there.
//
// The Alerts screen is never opened (no Android permission dialog).

import 'package:causeway_traffic/core/time_format.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

import 'p10_steps.dart';

const String _storedTitle = 'Report stored.';
const String _acceptedStatus =
    'Status: stored and accepted by the automatic check.';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('IT10-1 Home, server mode, MADE-UP account, MADE-UP report '
      'stored', (tester) async {
    p10Guard();
    await p10CleanStart();

    // Guest -> onboarding (skipped) -> Home -> "All checkpoints".
    await p10TapKey(tester, 'welcome.guest');
    await p10TapKey(tester, 'onboarding.skip');
    final home = find.byKey(const Key(p10HomeKey));
    await p10WaitFor(tester, home);
    await p10OpenOverview(tester);
    final woodlands = find.byKey(const Key('home.card.WOODLANDS'));
    await p10WaitFor(tester, woodlands);
    // Step 12: wait (at most 90 s) until the page shows a forecast.
    await p10WaitFor(
      tester,
      find.descendant(
        of: woodlands,
        matching: find.byWidgetPredicate(
          (widget) =>
              widget is Text &&
              (widget.data ?? '').startsWith('Forecast made: '),
        ),
      ),
      seconds: 90,
    );
    await p10PrintHomeMarkers(tester);
    await p10ScrollTo(
      tester,
      find.byKey(const Key('home.dir.WOODLANDS.SG_TO_MY')),
    );
    await p10Shot(tester, 'home');

    // Step 12, second screen: the checkpoint detail of WOODLANDS (a tap
    // on the card). The picture is taken when the measured reading of the
    // first direction is on screen (the detail screen is a lazy list: the
    // sections further down are built only after scrolling); then Back.
    // Tapped only when a tap reaches the section: a refresh of the page
    // during the 6 s of the picture can move it.
    await p10TapWhenHittable(
      tester,
      find.byKey(const Key('home.dir.WOODLANDS.SG_TO_MY')),
    );
    await p10WaitFor(
      tester,
      find.byKey(const Key('detail.dir.SG_TO_MY')),
      seconds: 60,
    );
    await p10Shot(tester, 'checkpoint_detail');
    await tester.tap(find.byType(BackButton));
    await p10WaitFor(tester, woodlands);

    // The server must say it is the test-mode API before anything is typed.
    // The account button is on Home, not on the pushed page.
    await p10BackToHome(tester);
    await p10ExpectTestServer(tester);
    await p10Shot(tester, 'settings');

    // Upgrade the guest to a MADE-UP account (contract D10-14).
    final email =
        'madeup_p10_${DateTime.now().millisecondsSinceEpoch}@example.com';
    final password = p10MadeUpPassword();
    await p10ScrollAndTap(tester, find.byKey(const Key('settings.upgrade')));
    await p10WaitFor(tester, find.byKey(const Key('register.email')));
    await tester.enterText(find.byKey(const Key('register.email')), email);
    await tester.enterText(
      find.byKey(const Key('register.password')),
      password,
    );
    await tester.pump(const Duration(milliseconds: 250));
    await p10ScrollAndTap(tester, find.byKey(const Key('register.submit')));
    // A former guest goes straight to Home.
    await p10WaitFor(tester, home, seconds: 60);

    // Step 13: the report screen.
    await p10TapKey(tester, 'nav.settings');
    await p10WaitFor(tester, find.byKey(const Key('settings.accountKind')));
    await p10ScrollAndTap(tester, find.byKey(const Key('settings.report')));
    await p10WaitFor(tester, find.byKey(const Key('report.intro')));
    await p10Shot(tester, 'report_form');

    final report = p10MadeUpReport();
    await p10FillMadeUpReport(tester, report);
    await p10Shot(tester, 'madeup_report_filled');

    await tester.tap(find.byKey(const Key('report.send')));
    await p10WaitFor(
      tester,
      find.byKey(const Key('report.result.id')),
      seconds: 60,
    );

    // The card shows the server's answer: a new, accepted report with the
    // values that were typed.
    final title = p10TextOf(tester, 'report.result.title');
    final statusText = p10TextOf(tester, 'report.result.status');
    final idText = p10TextOf(tester, 'report.result.id');
    expect(title, _storedTitle);
    expect(statusText, _acceptedStatus);
    expect(idText, startsWith('Report number: '));
    final id = int.parse(idText.substring('Report number: '.length));
    expect(
      p10TextOf(tester, 'report.result.place'),
      'Woodlands (Singapore), Singapore to Malaysia, Car',
    );
    expect(
      p10TextOf(tester, 'report.result.joined'),
      'Joined the queue: ${formatSg(report.joinedAtUtc)}',
    );
    expect(
      p10TextOf(tester, 'report.result.wait'),
      'Waiting time you reported: ${report.minutes}.0 min',
    );
    // The marker carries what the card showed (checked just above).
    final marker = <String, Object?>{
      'id': id,
      'title': title,
      'status_text': statusText,
      'observed_at_utc': toApiDateTime(report.joinedAtUtc),
      'wait_minutes': report.minutes,
    };
    p10Mark('report ${p10Json(marker)}');
    await p10Shot(tester, 'madeup_report_stored');
  });
}
