import 'package:causeway_traffic/core/texts.dart';
import 'package:flutter/material.dart';

// The question asked before a log out (contract ST9-4). A guest is warned
// that the guest account and everything in it is lost for good, because a
// guest has no e-mail and password to sign in again (api T14).

/// Shows the log out question. Returns true only when the user taps the
/// confirm button; Cancel, the back button or a tap outside return false.
Future<bool> confirmLogout(
  BuildContext context, {
  required bool isGuest,
}) async {
  final confirmed = await showDialog<bool>(
    context: context,
    builder: (dialogContext) => AlertDialog(
      title: Text(isGuest ? AppTexts.guestLogoutTitle : AppTexts.logoutTitle),
      content: Text(
        isGuest ? AppTexts.guestLogoutBody : AppTexts.logoutBody,
        softWrap: true,
      ),
      actions: [
        TextButton(
          key: const Key('logout.cancel'),
          onPressed: () => Navigator.of(dialogContext).pop(false),
          child: const Text(AppTexts.cancel),
        ),
        TextButton(
          key: const Key('logout.confirm'),
          onPressed: () => Navigator.of(dialogContext).pop(true),
          child: Text(
            isGuest ? AppTexts.guestLogoutConfirm : AppTexts.logoutConfirm,
          ),
        ),
      ],
    ),
  );
  return confirmed ?? false;
}
