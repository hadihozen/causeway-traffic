// A JSON object that remembers which of its keys were read (Phase 10
// contract FC10-10). Test code only: nothing in lib/ uses it.
//
// The models ignore keys they do not know. That is right for the app, but
// it also hides a renamed key that may be null: the app would read null for
// ever and show "not enough measured data yet". Wrapping a saved API answer
// in a RecordingMap before it goes through the app's own fromJson shows
// every key of the answer that no model asked for.

import 'dart:collection';

/// A read-only copy of a decoded JSON object. Nested objects, also inside
/// lists, are wrapped too, and every wrapper is added to [all].
class RecordingMap extends MapBase<String, dynamic> {
  RecordingMap(Map<String, dynamic> source, this.path, this.all) {
    for (final entry in source.entries) {
      _inner[entry.key] = _wrap(entry.value, '$path.${entry.key}');
    }
    all.add(this);
  }

  final Map<String, dynamic> _inner = <String, dynamic>{};

  /// Where this object sits in the answer, for example
  /// 'body.checkpoints[].directions[]'.
  final String path;

  /// Every wrapper made for one answer (the root and all nested objects).
  final List<RecordingMap> all;

  /// The keys that were asked for with `map[key]`.
  final Set<String> read = <String>{};

  dynamic _wrap(dynamic value, String where) {
    if (value is Map<String, dynamic>) {
      return RecordingMap(value, where, all);
    }
    if (value is List) {
      return <dynamic>[for (final item in value) _wrap(item, '$where[]')];
    }
    return value;
  }

  @override
  dynamic operator [](Object? key) {
    if (key is String) {
      read.add(key);
    }
    return _inner[key];
  }

  // Asking whether a key exists is not reading its value.
  @override
  bool containsKey(Object? key) => _inner.containsKey(key);

  @override
  Iterable<String> get keys => _inner.keys;

  @override
  void operator []=(String key, dynamic value) =>
      throw UnsupportedError('a RecordingMap is read-only');

  @override
  void clear() => throw UnsupportedError('a RecordingMap is read-only');

  @override
  dynamic remove(Object? key) =>
      throw UnsupportedError('a RecordingMap is read-only');
}

/// Parses [body] with [parse] and returns every key of the answer that no
/// model read, as a path such as 'body.checkpoints[].brand_new_field'.
///
/// A FormatException of the parser (a refused answer) is passed on.
Set<String> unreadKeys(
  Map<String, dynamic> body,
  Object Function(Map<String, dynamic>) parse,
) {
  final all = <RecordingMap>[];
  final root = RecordingMap(body, 'body', all);
  parse(root);
  final unread = <String>{};
  for (final map in all) {
    for (final key in map.keys) {
      if (!map.read.contains(key)) {
        unread.add('${map.path}.$key');
      }
    }
  }
  return unread;
}
