import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/services/secure_store.dart';

/// A guest account or a registered (e-mail) account.
enum AccountKind { guest, registered }

/// The sign-in tokens held in memory after they were read or saved.
class StoredTokens {
  const StoredTokens({
    required this.accessToken,
    required this.refreshToken,
    required this.kind,
  });

  final String accessToken;
  final String refreshToken;
  final AccountKind kind;

  @override
  String toString() => 'StoredTokens(${kind.name}, <hidden>)';
}

/// Keeps the tokens in the secure store and a copy in memory (contract
/// AU9-2, AU9-2a). The tokens never go anywhere else.
///
/// AU9-2b: with an `origin` (the app passes the API origin it talks to),
/// the origin is stored next to the tokens and `load` ignores tokens that
/// another API issued (or that carry no origin), so they are never sent to
/// a server that did not issue them. They are kept, not deleted: a build
/// pointed at the first API again can still use them; the next sign-in
/// here replaces them.
class TokenStorage {
  TokenStorage(this._store, {this.origin});

  static const String accessKey = 'auth.access_token';
  static const String refreshKey = 'auth.refresh_token';
  static const String kindKey = 'auth.account_kind'; // 'guest' or 'registered'
  static const String originKey = 'auth.api_origin';

  final SecureStore _store;

  /// The API origin these tokens are for (ApiConfig.originText), or null
  /// for no origin check.
  final String? origin;

  StoredTokens? _current;
  int _generation = 0;

  /// AU9-13: a session number. It goes up on every load, save and clear,
  /// but NOT on saveRefreshed (a refresh keeps the same session). A request
  /// sent in one session is never retried with the tokens of another.
  int get generation => _generation;

  /// Reads the three keys into memory; returns null unless all three are
  /// present and valid. Never throws (AU9-2a).
  Future<StoredTokens?> load() async {
    _generation++;
    try {
      final wanted = origin;
      if (wanted != null && await _store.read(originKey) != wanted) {
        // AU9-2b: tokens of another API (or of unknown origin) are not used.
        _current = null;
        return null;
      }
      final access = await _store.read(accessKey);
      final refresh = await _store.read(refreshKey);
      final kind = _kindFromText(await _store.read(kindKey));
      if (access == null ||
          access.isEmpty ||
          refresh == null ||
          refresh.isEmpty ||
          kind == null) {
        _current = null;
        return null;
      }
      final tokens = StoredTokens(
        accessToken: access,
        refreshToken: refresh,
        kind: kind,
      );
      _current = tokens;
      return tokens;
    } catch (_) {
      // The keystore could not read the values (for example after a backup
      // restore). They cannot be used, so they are removed.
      await _deleteAllIgnoringErrors();
      _current = null;
      return null;
    }
  }

  /// The in-memory copy (null before load, after clear, or when nothing is
  /// stored).
  StoredTokens? get current => _current;

  /// Writes refreshKey FIRST, then kindKey, then accessKey (trap T14), then
  /// memory. On a store failure it throws AppError(kind: storage, code:
  /// 'storage_error').
  Future<void> save(TokenPair pair, AccountKind kind) async {
    _generation++;
    await _writeAll(pair, kind);
    _current = StoredTokens(
      accessToken: pair.accessToken,
      refreshToken: pair.refreshToken,
      kind: kind,
    );
  }

  /// After a refresh: same order, keeps the kind of `current`. Does nothing
  /// when `current` is null (signed out meanwhile). A store failure: as save.
  Future<void> saveRefreshed(TokenPair pair) async {
    final before = _current;
    if (before == null) {
      return;
    }
    await _writeAll(pair, before.kind);
    if (_current == null) {
      // clear() ran while the values were being written: remove them again
      // so no token of a signed-out session stays on the phone.
      await _deleteAllIgnoringErrors();
      return;
    }
    _current = StoredTokens(
      accessToken: pair.accessToken,
      refreshToken: pair.refreshToken,
      kind: before.kind,
    );
  }

  /// Sets the memory copy to null FIRST (synchronously, before any await),
  /// then deletes the three keys; store failures are ignored. Never throws.
  Future<void> clear() async {
    _current = null;
    _generation++;
    await _deleteAllIgnoringErrors();
  }

  Future<void> _writeAll(TokenPair pair, AccountKind kind) async {
    try {
      final wanted = origin;
      if (wanted != null) {
        await _store.write(originKey, wanted);
      }
      await _store.write(refreshKey, pair.refreshToken);
      await _store.write(kindKey, kind.name);
      await _store.write(accessKey, pair.accessToken);
    } catch (_) {
      throw const AppError(kind: AppErrorKind.storage, code: 'storage_error');
    }
  }

  Future<void> _deleteAllIgnoringErrors() async {
    for (final key in const [accessKey, refreshKey, kindKey, originKey]) {
      try {
        await _store.delete(key);
      } catch (_) {
        // Ignored: nothing more can be done (AU9-2a).
      }
    }
  }

  static AccountKind? _kindFromText(String? text) {
    switch (text) {
      case 'guest':
        return AccountKind.guest;
      case 'registered':
        return AccountKind.registered;
      default:
        return null;
    }
  }
}
