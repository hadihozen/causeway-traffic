import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// The phone's encrypted key store (contract AU9-1). Only the sign-in tokens
/// are kept here; tests use an in-memory store instead.
abstract interface class SecureStore {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);
}

/// SecureStore on flutter_secure_storage with its default Android options
/// (keys wrapped by the Android keystore).
class FlutterSecureStore implements SecureStore {
  const FlutterSecureStore([this._storage = const FlutterSecureStorage()]);

  final FlutterSecureStorage _storage;

  @override
  Future<String?> read(String key) => _storage.read(key: key);

  @override
  Future<void> write(String key, String value) =>
      _storage.write(key: key, value: value);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);
}
