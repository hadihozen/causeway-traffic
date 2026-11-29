import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/services/api_client.dart';

/// The /auth routes (contract 4.7). Passwords are passed straight through;
/// they are never stored or logged (AU9-12).
class AuthApi {
  AuthApi(this._client);

  final ApiClient _client;

  /// POST /auth/guest: a NEW guest account on every call.
  Future<TokenPair> createGuest() async {
    final body = await _client.postJson('/auth/guest');
    return parseAnswer(body, TokenPair.fromJson);
  }

  /// POST /auth/login.
  Future<TokenPair> login({
    required String email,
    required String password,
  }) async {
    final body = await _client.postJson(
      '/auth/login',
      body: <String, Object?>{'email': email, 'password': password},
    );
    return parseAnswer(body, TokenPair.fromJson);
  }

  /// POST /auth/register. With a guest's token the guest account is
  /// upgraded in place (same account, data kept).
  Future<TokenPair> register({
    required String email,
    required String password,
    String? displayName,
  }) async {
    final body = await _client.postJson(
      '/auth/register',
      body: <String, Object?>{
        'email': email,
        'password': password,
        'display_name': displayName,
      },
      auth: AuthMode.ifAvailable,
    );
    return parseAnswer(body, TokenPair.fromJson);
  }

  /// GET /auth/me.
  Future<UserProfile> me() async {
    final body = await _client.getJson('/auth/me', auth: AuthMode.required);
    return parseAnswer(body, UserProfile.fromJson);
  }

  /// POST /auth/logout: answers 204 with an empty body (trap T12).
  Future<void> logout(String refreshToken) => _client.postNoContent(
    '/auth/logout',
    body: <String, Object?>{'refresh_token': refreshToken},
    receiveTimeout: ApiTimeouts.logout,
  );
}
