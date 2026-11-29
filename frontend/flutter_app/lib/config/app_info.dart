// Fixed facts about the app itself (contract SC9-3, SC9-4, CF9-1).

/// The Android application id. It is also sent to OpenStreetMap in the
/// User-Agent of every map tile request.
const String kAppId = 'fyp.causeway.causeway_traffic';

/// The name shown on the phone and in the app bars.
const String kAppName = 'Causeway Traffic';

/// The API origin (scheme, host and port, no path). It is chosen at build
/// time with --dart-define=API_BASE_URL=... The default is the owner's API on
/// the PC, seen from the Android emulator (10.0.2.2 is the PC).
const String kApiBaseUrlDefine = String.fromEnvironment(
  'API_BASE_URL',
  defaultValue: 'http://10.0.2.2:8000',
);
