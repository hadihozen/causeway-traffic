import 'package:flutter_local_notifications/flutter_local_notifications.dart';

// Local notifications only (architecture decision 14, contract NT9-1). The
// server sends no push message; the app shows a notification itself while
// it is open. No notification is scheduled and nothing runs in the
// background.

const String kAlertChannelId = 'causeway_alerts';
const String kAlertChannelName = 'Causeway alerts';
const String kAlertChannelDescription =
    'Alerts raised by the Causeway Traffic app while it is open.';

abstract interface class LocalNotifier {
  /// Initialises the plugin once; onTap receives the payload of a tapped
  /// notification.
  Future<void> initialize({required void Function(String payload) onTap});

  /// True when Android allows notifications for the app
  /// (areNotificationsEnabled() ?? false).
  Future<bool> isPermitted();

  /// Asks for the Android 13+ permission
  /// (requestNotificationsPermission() ?? false).
  Future<bool> requestPermission();

  Future<void> show({
    required int id,
    required String title,
    required String body,
    required String payload,
  });
}

/// LocalNotifier on flutter_local_notifications 22.3.3.
class FlutterLocalNotifier implements LocalNotifier {
  FlutterLocalNotifier([FlutterLocalNotificationsPlugin? plugin])
    : _plugin = plugin ?? FlutterLocalNotificationsPlugin();

  final FlutterLocalNotificationsPlugin _plugin;

  AndroidFlutterLocalNotificationsPlugin? get _android => _plugin
      .resolvePlatformSpecificImplementation<
        AndroidFlutterLocalNotificationsPlugin
      >();

  @override
  Future<void> initialize({
    required void Function(String payload) onTap,
  }) async {
    await _plugin.initialize(
      settings: const InitializationSettings(
        android: AndroidInitializationSettings('@mipmap/ic_launcher'),
      ),
      onDidReceiveNotificationResponse: (response) {
        final payload = response.payload;
        if (payload != null) {
          onTap(payload);
        }
      },
    );
  }

  @override
  Future<bool> isPermitted() async {
    final android = _android;
    if (android == null) {
      return false;
    }
    return await android.areNotificationsEnabled() ?? false;
  }

  @override
  Future<bool> requestPermission() async {
    final android = _android;
    if (android == null) {
      return false;
    }
    return await android.requestNotificationsPermission() ?? false;
  }

  @override
  Future<void> show({
    required int id,
    required String title,
    required String body,
    required String payload,
  }) async {
    await _plugin.show(
      id: id,
      title: title,
      body: body,
      notificationDetails: NotificationDetails(
        android: AndroidNotificationDetails(
          kAlertChannelId,
          kAlertChannelName,
          channelDescription: kAlertChannelDescription,
          importance: Importance.high,
          priority: Priority.high,
          // The whole text when the notification is expanded, so its end
          // (for example 'Demonstration data - not real traffic.') is
          // never cut off (integration note I9-5).
          styleInformation: BigTextStyleInformation(body),
        ),
      ),
      payload: payload,
    );
  }
}
