import 'package:causeway_traffic/app.dart';
import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/config/app_info.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/services/key_value_store.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Starts the app (contract 4.10). The API address comes from
/// --dart-define=API_BASE_URL=...; the app holds no secret and no key.
Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final ApiConfig config;
  try {
    config = ApiConfig.fromEnvironment();
  } on FormatException {
    runApp(const ConfigErrorApp(value: kApiBaseUrlDefine));
    return;
  }
  final prefs = await SharedPreferences.getInstance();
  runApp(
    ProviderScope(
      retry: noAutomaticRetry,
      overrides: [
        apiConfigProvider.overrideWithValue(config),
        keyValueStoreProvider.overrideWithValue(SharedPrefsStore(prefs)),
      ],
      child: const CausewayApp(),
    ),
  );
}
