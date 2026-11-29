// Account tests: ensureNotificationPermission (contract NT9-3). Unit tests
// with the FakeLocalNotifier and a mocktail LocalNotifier whose plugin
// calls fail (MADE-UP failures).

import 'package:causeway_traffic/features/notifications/permission_flow.dart';
import 'package:causeway_traffic/services/local_notifier.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import '../helpers/fakes.dart';

class _MockNotifier extends Mock implements LocalNotifier {}

void main() {
  test('NT9-3: already allowed -> true without asking Android', () async {
    final notifier = FakeLocalNotifier(permitted: true, grantOnRequest: false);
    // Rule (contract NT9-3): isPermitted() true -> true.
    final allowed = await ensureNotificationPermission(notifier);
    expect(allowed, isTrue);
    expect(notifier.requestCount, 0);
  });

  test('NT9-3: not allowed yet and the user allows -> the dialog is asked '
      'once and the answer is true', () async {
    final notifier = FakeLocalNotifier(permitted: false, grantOnRequest: true);
    // Rule (contract NT9-3): else await requestPermission() (the Android dialog).
    final allowed = await ensureNotificationPermission(notifier);
    expect(allowed, isTrue);
    expect(notifier.requestCount, 1);
    expect(notifier.permitted, isTrue);
  });

  test(
    'NT9-3: not allowed and the user refuses -> false, asked once',
    () async {
      final notifier = FakeLocalNotifier(
        permitted: false,
        grantOnRequest: false,
      );
      // Rule (contract NT9-3): denied -> false; notifications stay off until allowed.
      final allowed = await ensureNotificationPermission(notifier);
      expect(allowed, isFalse);
      expect(notifier.requestCount, 1);
      expect(notifier.permitted, isFalse);
    },
  );

  test(
    'NT9-3: a failing isPermitted still asks; a granted answer is true',
    () async {
      final notifier = _MockNotifier();
      when(notifier.isPermitted).thenAnswer(
        (_) async => throw PlatformException(code: 'madeup_failure'),
      );
      when(notifier.requestPermission).thenAnswer((_) async => true);
      // Rule (contract NT9-3): the permission is asked when it is not known to be allowed.
      final allowed = await ensureNotificationPermission(notifier);
      expect(allowed, isTrue);
      verify(notifier.requestPermission).called(1);
    },
  );

  test('NT9-3: a failing requestPermission counts as not allowed', () async {
    final notifier = _MockNotifier();
    when(notifier.isPermitted).thenAnswer((_) async => false);
    when(
      notifier.requestPermission,
    ).thenAnswer((_) async => throw PlatformException(code: 'madeup_failure'));
    // Rule (contract NT9-3): notifications stay off until allowed.
    final allowed = await ensureNotificationPermission(notifier);
    expect(allowed, isFalse);
    verify(notifier.isPermitted).called(1);
    verify(notifier.requestPermission).called(1);
  });
}
