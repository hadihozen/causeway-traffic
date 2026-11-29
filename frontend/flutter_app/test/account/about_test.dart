// Account tests: About and data sources, the attributions and the stated
// limits of local alerts and guest accounts (contract 6.7, ST9-9, NT9-6,
// O9-5; T9A-21).

import 'package:causeway_traffic/features/settings/about_screen.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/mocks.dart';
import '../helpers/pump.dart';

/// Every text of ST9-9, in order, typed from the contract (TST9-5).
const List<String> _expectedTexts = [
  'Every figure in this app is an estimate. Camera counts can be too low at '
      'night, in rain or when vehicles hide each other. A waiting time is the '
      'car waiting time at one checkpoint; the app never estimates total '
      'journey time.',
  'All times are Singapore time (SGT, UTC+8), which is also the time in '
      'Johor.',
  'Data sources',
  'Contains information from the Traffic Images dataset accessed in 2026 '
      'from LTA DataMall and data.gov.sg, which is made available under the '
      'terms of the Singapore Open Data Licence version 1.0.',
  'Singapore Open Data Licence version 1.0',
  'https://datamall.lta.gov.sg/content/datamall/en/SingaporeOpenDataLicence.html',
  'This app is not affiliated with or endorsed by the Land Transport '
      'Authority or any other authority.',
  'Weather data by Open-Meteo.com (CC BY 4.0)',
  'https://open-meteo.com/',
  'Map data: OpenStreetMap contributors (ODbL)',
  'Public holidays: Nager.Date and the holidays library (MIT licence)',
  'Checkpoint positions come from OpenStreetMap contributors. The Malaysian '
      'positions are map-pin values (about 11 m), not survey values.',
  'Guest accounts',
  'A guest account lives only on this phone. It is lost for good if you log '
      "out, clear the app's data, uninstall the app or do not open the app "
      'for 60 days. Create an account to keep it.',
  'Alerts',
  'How alerts work: the app checks for alerts only while it is open on the '
      'Home screen, each time Home refreshes its data (about once a minute). '
      'It cannot alert you while it is closed or while another screen is '
      'open, and the server sends no push messages. Android may delay or '
      'group notifications. Alerts follow your travel preferences: your '
      'preferred checkpoint and usual direction, or every checkpoint and both '
      'directions if you have not chosen them.',
  'Server: http://10.0.2.2:8011',
];

Future<void> _pumpAbout(WidgetTester tester) async {
  await pumpScreen(
    tester,
    screen: const AboutScreen(),
    location: AppRoutes.settingsAbout,
    apis: TestApis(),
  );
  await tester.pump(const Duration(milliseconds: 100));
}

void main() {
  setUpAll(registerFallbacks);

  testWidgets('T9A-21 ST9-9: every text, exactly and in the contract order', (
    tester,
  ) async {
    // A tall view so the whole list is built at once (the order is read
    // from the widget tree).
    tester.view.physicalSize = const Size(411, 6000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);

    // Rule (contract ST9-9): the About texts, each its own Text, in order.
    await _pumpAbout(tester);

    expect(
      find.descendant(
        of: find.byType(AppBar),
        matching: find.text('About and data sources'),
      ),
      findsOneWidget,
    );
    final bodyTexts = tester
        .widgetList<Text>(
          find.descendant(
            of: find.byType(ListView),
            matching: find.byType(Text),
          ),
        )
        .map((t) => t.data)
        .toList();
    expect(bodyTexts, _expectedTexts);
  });

  testWidgets('T9A-21 ST9-9: the named attributions are found on a phone-sized '
      'screen', (tester) async {
    setPhoneSize(tester);
    // Rule (contract ST9-9): Open-Meteo, its URL, OpenStreetMap and the time zone note.
    await _pumpAbout(tester);

    for (final text in [
      'All times are Singapore time (SGT, UTC+8), which is also the time in '
          'Johor.',
      'Weather data by Open-Meteo.com (CC BY 4.0)',
      'https://open-meteo.com/',
      'Map data: OpenStreetMap contributors (ODbL)',
      _expectedTexts[15],
      'Server: http://10.0.2.2:8011',
    ]) {
      await tester.scrollUntilVisible(
        find.text(text),
        300,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.text(text), findsOneWidget);
    }
  });

  testWidgets('ST9-9, O9-5: no link opens anything: the URLs are plain Text '
      'with no tap handler', (tester) async {
    tester.view.physicalSize = const Size(411, 6000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    // Rule (contract ST9-9): the licence URL and the Open-Meteo URL are not tappable.
    await _pumpAbout(tester);

    for (final url in [
      'https://datamall.lta.gov.sg/content/datamall/en/SingaporeOpenDataLicence.html',
      'https://open-meteo.com/',
    ]) {
      final text = find.text(url);
      expect(text, findsOneWidget);
      expect(
        find.ancestor(of: text, matching: find.byType(InkWell)),
        findsNothing,
      );
      expect(tester.widget<Text>(text).textSpan, isNull);
    }
    // No RichText link recogniser anywhere on the page (UI9-0).
    for (final rich in tester.widgetList<RichText>(find.byType(RichText))) {
      rich.text.visitChildren((span) {
        if (span is TextSpan) {
          expect(span.recognizer, isNull);
        }
        return true;
      });
    }
  });
}
