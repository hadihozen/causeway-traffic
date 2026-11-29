import 'dart:convert';

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/services/key_value_store.dart';

/// One cached answer and the time the phone received it.
class CachedJson {
  const CachedJson({required this.body, required this.receivedAt});

  final Map<String, dynamic> body;
  final DateTime receivedAt;
}

/// The last good answer of each public request (contract CA9-1 to CA9-4).
///
/// It lets a screen show the last answer, clearly marked as old, when the
/// network fails. Only public answers are stored (no token, no personal
/// data). The key holds the API origin, so an answer of one API is never
/// shown for another.
class ResponseCache {
  ResponseCache(this._store, {this.maxEntries = 40});

  static const String prefix = 'cache.v1.';
  static const String indexKey = 'cache.v1.index';

  final KeyValueStore _store;

  /// At most this many answers are kept (P); the oldest go first.
  final int maxEntries;

  /// put and remove run one at a time through this chain, so two calls
  /// started together never lose an index update.
  Future<void> _chain = Future<void>.value();

  /// Key = `<originText>|<path>` plus `?<query>` with the query entries
  /// sorted by name (entries whose value is null are not sent, so they are
  /// not part of the key).
  static String keyFor(
    ApiConfig config,
    String path,
    Map<String, Object?>? query,
  ) {
    final entries =
        (query ?? const <String, Object?>{}).entries
            .where((entry) => entry.value != null)
            .toList()
          ..sort((a, b) => a.key.compareTo(b.key));
    final text = entries
        .map(
          (entry) =>
              '${Uri.encodeQueryComponent(entry.key)}='
              '${Uri.encodeQueryComponent('${entry.value}')}',
        )
        .join('&');
    return '${config.originText}|$path${text.isEmpty ? '' : '?$text'}';
  }

  Future<void> put(String key, Map<String, dynamic> body, DateTime receivedAt) {
    return _serial(() async {
      await _store.setString(
        prefix + key,
        jsonEncode({
          'received_at': receivedAt.toUtc().toIso8601String(),
          'body': body,
        }),
      );
      final index = await _readIndex();
      index.remove(key);
      index.add(key);
      while (index.length > maxEntries) {
        final oldest = index.removeAt(0);
        await _store.remove(prefix + oldest);
      }
      await _writeIndex(index);
    });
  }

  /// The cached answer, or null when there is none. A corrupt entry is
  /// removed and treated as absent.
  Future<CachedJson?> get(String key) async {
    final text = await _store.getString(prefix + key);
    if (text == null) {
      return null;
    }
    final entry = _decode(text);
    if (entry == null) {
      await remove(key);
      return null;
    }
    return entry;
  }

  Future<void> remove(String key) {
    return _serial(() async {
      await _store.remove(prefix + key);
      final index = await _readIndex();
      if (index.remove(key)) {
        await _writeIndex(index);
      }
    });
  }

  Future<void> _serial(Future<void> Function() action) {
    final next = _chain.then((_) => action());
    _chain = next.then((_) {}, onError: (Object _) {});
    return next;
  }

  Future<List<String>> _readIndex() async {
    final text = await _store.getString(indexKey);
    if (text == null) {
      return <String>[];
    }
    try {
      final Object? decoded = jsonDecode(text);
      if (decoded is List<Object?>) {
        return decoded.whereType<String>().toList();
      }
    } on FormatException {
      // A broken index starts again empty.
    }
    return <String>[];
  }

  Future<void> _writeIndex(List<String> index) =>
      _store.setString(indexKey, jsonEncode(index));

  static CachedJson? _decode(String text) {
    try {
      final Object? decoded = jsonDecode(text);
      if (decoded is! Map<String, dynamic>) {
        return null;
      }
      final Object? receivedText = decoded['received_at'];
      final Object? body = decoded['body'];
      if (receivedText is! String || body is! Map<String, dynamic>) {
        return null;
      }
      if (!receivedText.endsWith('Z')) {
        return null;
      }
      final receivedAt = DateTime.tryParse(receivedText);
      if (receivedAt == null) {
        return null;
      }
      return CachedJson(body: body, receivedAt: receivedAt.toUtc());
    } on FormatException {
      return null;
    }
  }
}
