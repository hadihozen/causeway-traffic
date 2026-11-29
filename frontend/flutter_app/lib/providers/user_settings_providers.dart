import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/health_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

// The account's settings that several screens read (contract 4.8, PV9-1).
// They are loaded again when the user signs in or out.

final preferencesProvider =
    AsyncNotifierProvider<PreferencesController, Preferences>(
      PreferencesController.new,
    );

class PreferencesController extends AsyncNotifier<Preferences> {
  @override
  Future<Preferences> build() async {
    final signedIn = ref.watch(sessionProvider.select((s) => s is SignedIn));
    if (!signedIn) {
      throw AppError.signedOut;
    }
    final users = ref.watch(usersApiProvider);
    try {
      return await users.getPreferences();
    } catch (error) {
      throw asAppError(error);
    }
  }

  /// PUT /users/preferences. On success the state is the server's answer;
  /// on failure the AppError is rethrown and the previous state is kept.
  Future<Preferences> save(Preferences value) async {
    final users = ref.read(usersApiProvider);
    final Preferences result;
    try {
      result = await users.putPreferences(value);
    } catch (error) {
      throw asAppError(error);
    }
    if (!ref.mounted) return result;
    state = AsyncData(result);
    return result;
  }
}

final notificationSettingsProvider =
    AsyncNotifierProvider<NotificationSettingsController, NotificationSettings>(
      NotificationSettingsController.new,
    );

class NotificationSettingsController
    extends AsyncNotifier<NotificationSettings> {
  @override
  Future<NotificationSettings> build() async {
    final signedIn = ref.watch(sessionProvider.select((s) => s is SignedIn));
    if (!signedIn) {
      throw AppError.signedOut;
    }
    final users = ref.watch(usersApiProvider);
    try {
      return await users.getNotificationSettings();
    } catch (error) {
      throw asAppError(error);
    }
  }

  /// PUT /users/notification-settings. On failure the AppError is rethrown
  /// and the previous state is kept.
  Future<NotificationSettings> save(NotificationSettings value) async {
    final users = ref.read(usersApiProvider);
    final NotificationSettings result;
    try {
      result = await users.putNotificationSettings(value);
    } catch (error) {
      throw asAppError(error);
    }
    if (!ref.mounted) return result;
    state = AsyncData(result);
    return result;
  }
}

/// GET /health, shown on Settings only (server mode).
final healthProvider = FutureProvider<HealthInfo>(
  (ref) => ref.watch(healthApiProvider).health(),
);
