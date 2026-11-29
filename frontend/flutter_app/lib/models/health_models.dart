import 'package:causeway_traffic/core/json_read.dart';

/// HealthResponse: GET /health. Shown only on Settings (server mode).
class HealthInfo {
  const HealthInfo({
    required this.status,
    required this.appEnv,
    required this.demoMode,
    required this.databaseMode,
    required this.serverTime,
  });

  factory HealthInfo.fromJson(Map<String, dynamic> json) => HealthInfo(
    status: readString(json, 'status'),
    appEnv: readString(json, 'app_env'),
    demoMode: readBool(json, 'demo_mode'),
    databaseMode: readString(json, 'database_mode'),
    serverTime: readUtc(json, 'server_time'),
  );

  final String status;
  final String appEnv;
  final bool demoMode;
  final String databaseMode;
  final DateTime serverTime;
}
