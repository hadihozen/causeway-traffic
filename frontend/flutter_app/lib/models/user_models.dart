import 'package:causeway_traffic/core/json_read.dart';

/// PreferencesResponse: the travel preferences of the account.
class Preferences {
  const Preferences({
    required this.commuterType,
    required this.usualDirection,
    required this.preferredCheckpointCode,
    required this.usualTravelPeriod,
    required this.onboardingCompleted,
    required this.updatedAt,
  });

  factory Preferences.fromJson(Map<String, dynamic> json) => Preferences(
    commuterType: readStringOrNull(json, 'commuter_type'),
    usualDirection: readStringOrNull(json, 'usual_direction'),
    preferredCheckpointCode: readStringOrNull(
      json,
      'preferred_checkpoint_code',
    ),
    usualTravelPeriod: readStringOrNull(json, 'usual_travel_period'),
    onboardingCompleted: readBool(json, 'onboarding_completed'),
    updatedAt: readUtcOrNull(json, 'updated_at'),
  );

  final String? commuterType;
  final String? usualDirection;
  final String? preferredCheckpointCode;
  final String? usualTravelPeriod;
  final bool onboardingCompleted;

  /// Null when nothing is stored yet. Ignored by toUpdateJson().
  final DateTime? updatedAt;

  /// The PUT body: exactly the five keys, nulls sent explicitly (MD9-9).
  Map<String, Object?> toUpdateJson() => {
    'commuter_type': commuterType,
    'usual_direction': usualDirection,
    'preferred_checkpoint_code': preferredCheckpointCode,
    'usual_travel_period': usualTravelPeriod,
    'onboarding_completed': onboardingCompleted,
  };
}

/// NotificationSettingsResponse: the alert switches of the account.
class NotificationSettings {
  const NotificationSettings({
    required this.highCongestionEnabled,
    required this.waitThresholdEnabled,
    required this.waitThresholdMinutes,
    required this.weatherEnabled,
    required this.holidaySurgeEnabled,
    required this.updatedAt,
  });

  factory NotificationSettings.fromJson(Map<String, dynamic> json) =>
      NotificationSettings(
        highCongestionEnabled: readBool(json, 'high_congestion_enabled'),
        waitThresholdEnabled: readBool(json, 'wait_threshold_enabled'),
        waitThresholdMinutes: readIntOrNull(json, 'wait_threshold_minutes'),
        weatherEnabled: readBool(json, 'weather_enabled'),
        holidaySurgeEnabled: readBool(json, 'holiday_surge_enabled'),
        updatedAt: readUtcOrNull(json, 'updated_at'),
      );

  final bool highCongestionEnabled;
  final bool waitThresholdEnabled;
  final int? waitThresholdMinutes;
  final bool weatherEnabled;
  final bool holidaySurgeEnabled;

  /// Null when nothing is stored yet. Ignored by toUpdateJson().
  final DateTime? updatedAt;

  /// The PUT body: exactly the five keys; the threshold is a JSON integer or
  /// null (MD9-9).
  Map<String, Object?> toUpdateJson() => {
    'high_congestion_enabled': highCongestionEnabled,
    'wait_threshold_enabled': waitThresholdEnabled,
    'wait_threshold_minutes': waitThresholdMinutes,
    'weather_enabled': weatherEnabled,
    'holiday_surge_enabled': holidaySurgeEnabled,
  };
}
