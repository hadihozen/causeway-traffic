import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/services/api_client.dart';

/// The /users routes (contract 4.7). Personal answers: never cached.
class UsersApi {
  UsersApi(this._client);

  final ApiClient _client;

  Future<UserProfile> getProfile() async {
    final body = await _client.getJson(
      '/users/profile',
      auth: AuthMode.required,
    );
    return parseAnswer(body, UserProfile.fromJson);
  }

  /// PUT /users/profile; null clears the name.
  Future<UserProfile> updateDisplayName(String? displayName) async {
    final body = await _client.putJson(
      '/users/profile',
      body: <String, Object?>{'display_name': displayName},
    );
    return parseAnswer(body, UserProfile.fromJson);
  }

  Future<Preferences> getPreferences() async {
    final body = await _client.getJson(
      '/users/preferences',
      auth: AuthMode.required,
    );
    return parseAnswer(body, Preferences.fromJson);
  }

  Future<Preferences> putPreferences(Preferences value) async {
    final body = await _client.putJson(
      '/users/preferences',
      body: value.toUpdateJson(),
    );
    return parseAnswer(body, Preferences.fromJson);
  }

  Future<NotificationSettings> getNotificationSettings() async {
    final body = await _client.getJson(
      '/users/notification-settings',
      auth: AuthMode.required,
    );
    return parseAnswer(body, NotificationSettings.fromJson);
  }

  Future<NotificationSettings> putNotificationSettings(
    NotificationSettings value,
  ) async {
    final body = await _client.putJson(
      '/users/notification-settings',
      body: value.toUpdateJson(),
    );
    return parseAnswer(body, NotificationSettings.fromJson);
  }
}
