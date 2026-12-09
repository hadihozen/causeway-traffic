import 'package:shared_preferences/shared_preferences.dart';

/// Plain (not encrypted) key-value storage on the phone (contract CA9-2).
/// It holds the last-good-answer cache of public answers and display
/// choices that are not personal data (the theme, the journey selection of
/// vehicle, direction and crossing): never a token, a password or personal
/// data.
abstract interface class KeyValueStore {
  Future<String?> getString(String key);
  Future<void> setString(String key, String value);
  Future<void> remove(String key);
}

/// KeyValueStore on shared_preferences (the legacy SharedPreferences API;
/// the instance is made once in main()).
class SharedPrefsStore implements KeyValueStore {
  SharedPrefsStore(this._prefs);

  final SharedPreferences _prefs;

  @override
  Future<String?> getString(String key) async => _prefs.getString(key);

  @override
  Future<void> setString(String key, String value) async {
    await _prefs.setString(key, value);
  }

  @override
  Future<void> remove(String key) async {
    await _prefs.remove(key);
  }
}
