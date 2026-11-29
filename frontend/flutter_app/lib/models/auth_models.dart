import 'package:causeway_traffic/core/json_read.dart';

/// TokenResponse: the answer of guest, register, login and refresh.
///
/// The tokens are secrets: they go only to the secure store, never to a
/// log, the cache or the screen (contract AU9-1).
class TokenPair {
  const TokenPair({
    required this.accessToken,
    required this.tokenType,
    required this.expiresIn,
    required this.refreshToken,
  });

  factory TokenPair.fromJson(Map<String, dynamic> json) => TokenPair(
    accessToken: readString(json, 'access_token'),
    tokenType: readStringOrNull(json, 'token_type') ?? 'bearer',
    expiresIn: readInt(json, 'expires_in'),
    refreshToken: readString(json, 'refresh_token'),
  );

  final String accessToken;
  final String tokenType;
  final int expiresIn;
  final String refreshToken;

  @override
  String toString() => 'TokenPair(<hidden>)';
}

/// UserResponse: the signed-in account (GET /auth/me, /users/profile).
class UserProfile {
  const UserProfile({
    required this.id,
    required this.email,
    required this.displayName,
    required this.isGuest,
    required this.role,
    required this.createdAt,
    required this.lastLoginAt,
  });

  factory UserProfile.fromJson(Map<String, dynamic> json) => UserProfile(
    id: readString(json, 'id'),
    email: readStringOrNull(json, 'email'),
    displayName: readStringOrNull(json, 'display_name'),
    isGuest: readBool(json, 'is_guest'),
    role: readString(json, 'role'),
    createdAt: readUtc(json, 'created_at'),
    lastLoginAt: readUtcOrNull(json, 'last_login_at'),
  );

  /// A UUID string.
  final String id;
  final String? email;
  final String? displayName;
  final bool isGuest;
  final String role;
  final DateTime createdAt;
  final DateTime? lastLoginAt;
}
