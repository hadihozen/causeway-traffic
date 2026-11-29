// Account tests: confirmLogout, the question asked before a log out, with
// the guest warning (contract ST9-4).

import 'package:causeway_traffic/features/authentication/logout_dialog.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// A page with one button that opens the dialog and records the answer.
class _Host extends StatefulWidget {
  const _Host({required this.isGuest, required this.answers});

  final bool isGuest;
  final List<bool> answers;

  @override
  State<_Host> createState() => _HostState();
}

class _HostState extends State<_Host> {
  @override
  Widget build(BuildContext context) => Scaffold(
    body: Center(
      child: TextButton(
        key: const Key('host.open'),
        onPressed: () async {
          final answer = await confirmLogout(context, isGuest: widget.isGuest);
          widget.answers.add(answer);
        },
        child: const Text('open'),
      ),
    ),
  );
}

Future<void> _frames(WidgetTester tester, [int count = 6]) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<List<bool>> _open(WidgetTester tester, {required bool isGuest}) async {
  final answers = <bool>[];
  await tester.pumpWidget(
    MaterialApp(
      home: _Host(isGuest: isGuest, answers: answers),
    ),
  );
  await tester.tap(find.byKey(const Key('host.open')));
  await _frames(tester);
  return answers;
}

void main() {
  testWidgets('ST9-4: guest dialog texts; confirm returns true', (
    tester,
  ) async {
    // Rule (contract ST9-4): guest -> guestLogoutTitle, guestLogoutBody, guestLogoutConfirm.
    final answers = await _open(tester, isGuest: true);

    expect(find.text('Log out of the guest account?'), findsOneWidget);
    expect(
      find.text(
        'You are using a guest account. If you log out, this guest account '
        'and everything in it (preferences, alert settings and stored plans) '
        'are lost for good. To keep them, create an account first.',
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('logout.confirm')),
        matching: find.text('Log out and lose the guest account'),
      ),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const Key('logout.confirm')));
    await _frames(tester);
    expect(answers, [true]);
    expect(find.byType(AlertDialog), findsNothing);
  });

  testWidgets('ST9-4: Cancel returns false', (tester) async {
    final answers = await _open(tester, isGuest: true);
    // Rule (contract ST9-4): returns true only for logout.confirm.
    await tester.tap(find.byKey(const Key('logout.cancel')));
    await _frames(tester);
    expect(answers, [false]);
  });

  testWidgets('ST9-4: a tap outside the dialog returns false', (tester) async {
    final answers = await _open(tester, isGuest: false);
    // Rule (contract ST9-4): returns true only for logout.confirm.
    await tester.tapAt(const Offset(5, 5));
    await _frames(tester);
    expect(answers, [false]);
  });

  testWidgets('ST9-4: registered dialog texts; confirm returns true', (
    tester,
  ) async {
    // Rule (contract ST9-4): registered -> logoutTitle, logoutBody, logoutConfirm.
    final answers = await _open(tester, isGuest: false);
    expect(find.text('Log out?'), findsOneWidget);
    expect(
      find.text('You can sign in again with your e-mail and password.'),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('logout.cancel')),
        matching: find.text('Cancel'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('logout.confirm')),
        matching: find.text('Log out'),
      ),
      findsOneWidget,
    );
    expect(find.text('Log out of the guest account?'), findsNothing);
    await tester.tap(find.byKey(const Key('logout.confirm')));
    await _frames(tester);
    expect(answers, [true]);
  });
}
