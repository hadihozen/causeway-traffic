import 'package:causeway_traffic/services/local_notifier.dart';

// The notification permission (contract NT9-3). Android 13 and later ask
// the user once in a system dialog; Android 12 and older allow
// notifications unless the user blocked them.
//
// This is called only when the user turns an alert switch on (ST9-7), never
// when the app starts and never by the alert check.

/// Returns true when notifications may be shown. Asks Android for the
/// permission when it is not allowed yet. A plugin failure counts as "not
/// allowed", so notifications stay off until they are allowed.
Future<bool> ensureNotificationPermission(LocalNotifier notifier) async {
  try {
    if (await notifier.isPermitted()) {
      return true;
    }
  } catch (_) {
    // Unknown: ask below.
  }
  try {
    return await notifier.requestPermission();
  } catch (_) {
    return false;
  }
}
