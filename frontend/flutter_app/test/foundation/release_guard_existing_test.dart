// Phase 12, step A2 (contract 7.3, file 1): the release rules that exist
// already. Characterisation tests: they pass before the A2 change and must
// keep passing after it. They use only the existing API.
//
// https://api.example.invalid is a PLACEHOLDER host (a reserved name that
// never resolves). It is not the production address.

import 'package:causeway_traffic/app.dart';
import 'package:causeway_traffic/config/api_config.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('RG-1 the release default http://10.0.2.2:8000 is refused', () {
    expect(
      () => ApiConfig.parse('http://10.0.2.2:8000', allowLocalHttp: false),
      throwsFormatException,
    );
  });

  test('RG-2 an https placeholder host works in a release build', () {
    final config = ApiConfig.parse(
      'https://api.example.invalid',
      allowLocalHttp: false,
    );
    expect(config.originText, 'https://api.example.invalid');
  });

  test('RG-3 plain http to a private address is refused in release', () {
    expect(
      () => ApiConfig.parse('http://192.168.1.10:8000', allowLocalHttp: false),
      throwsFormatException,
    );
  });

  testWidgets('RG-4 ConfigErrorApp shows the refused address', (tester) async {
    await tester.pumpWidget(
      const ConfigErrorApp(value: 'http://10.0.2.2:8000'),
    );
    expect(
      find.text('The API address is not valid: http://10.0.2.2:8000'),
      findsOneWidget,
    );
  });
}
