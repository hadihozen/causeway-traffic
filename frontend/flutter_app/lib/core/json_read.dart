// Helpers that read one value from a decoded JSON object (contract MD9-4).
//
// Each helper throws FormatException('<key>: <problem>') when the value has
// the wrong type. A missing key is an error for a non-null value and null
// for a nullable value. Unknown keys are ignored by the models.

final RegExp _zoneAtEnd = RegExp(r'(Z|z|[+-]\d{2}(:?\d{2})?)$');

Never _wrong(String key, String problem) =>
    throw FormatException('$key: $problem');

Object _required(Map<String, dynamic> j, String key) {
  final Object? value = j[key];
  if (value == null) {
    _wrong(key, j.containsKey(key) ? 'is null' : 'is missing');
  }
  return value;
}

String readString(Map<String, dynamic> j, String key) {
  final value = _required(j, key);
  if (value is! String) {
    _wrong(key, 'is not a string');
  }
  return value;
}

String? readStringOrNull(Map<String, dynamic> j, String key) {
  final Object? value = j[key];
  if (value == null) {
    return null;
  }
  if (value is! String) {
    _wrong(key, 'is not a string');
  }
  return value;
}

/// Accepts a JSON integer only.
int readInt(Map<String, dynamic> j, String key) {
  final value = _required(j, key);
  if (value is! int) {
    _wrong(key, 'is not an integer');
  }
  return value;
}

int? readIntOrNull(Map<String, dynamic> j, String key) {
  final Object? value = j[key];
  if (value == null) {
    return null;
  }
  if (value is! int) {
    _wrong(key, 'is not an integer');
  }
  return value;
}

/// Accepts any JSON number.
double readDouble(Map<String, dynamic> j, String key) {
  final value = _required(j, key);
  if (value is! num) {
    _wrong(key, 'is not a number');
  }
  return value.toDouble();
}

double? readDoubleOrNull(Map<String, dynamic> j, String key) {
  final Object? value = j[key];
  if (value == null) {
    return null;
  }
  if (value is! num) {
    _wrong(key, 'is not a number');
  }
  return value.toDouble();
}

bool readBool(Map<String, dynamic> j, String key) {
  final value = _required(j, key);
  if (value is! bool) {
    _wrong(key, 'is not a boolean');
  }
  return value;
}

bool? readBoolOrNull(Map<String, dynamic> j, String key) {
  final Object? value = j[key];
  if (value == null) {
    return null;
  }
  if (value is! bool) {
    _wrong(key, 'is not a boolean');
  }
  return value;
}

DateTime _parseUtc(String key, Object value) {
  if (value is! String) {
    _wrong(key, 'is not a date-time string');
  }
  if (!_zoneAtEnd.hasMatch(value)) {
    _wrong(key, 'has no time zone');
  }
  final parsed = DateTime.tryParse(value);
  if (parsed == null) {
    _wrong(key, 'is not a valid date-time');
  }
  return parsed.toUtc();
}

/// A date-time with a zone ('...Z' or '+08:00'), returned in UTC. A value
/// without a zone is refused.
DateTime readUtc(Map<String, dynamic> j, String key) =>
    _parseUtc(key, _required(j, key));

DateTime? readUtcOrNull(Map<String, dynamic> j, String key) {
  final Object? value = j[key];
  if (value == null) {
    return null;
  }
  return _parseUtc(key, value);
}

Map<String, dynamic> readMap(Map<String, dynamic> j, String key) {
  final value = _required(j, key);
  if (value is! Map<String, dynamic>) {
    _wrong(key, 'is not an object');
  }
  return value;
}

Map<String, dynamic>? readMapOrNull(Map<String, dynamic> j, String key) {
  final Object? value = j[key];
  if (value == null) {
    return null;
  }
  if (value is! Map<String, dynamic>) {
    _wrong(key, 'is not an object');
  }
  return value;
}

List<Object?> _list(Map<String, dynamic> j, String key) {
  final value = _required(j, key);
  if (value is! List<Object?>) {
    _wrong(key, 'is not a list');
  }
  return value;
}

List<T> readList<T>(
  Map<String, dynamic> j,
  String key,
  T Function(Map<String, dynamic>) parse,
) {
  final result = <T>[];
  for (final item in _list(j, key)) {
    if (item is! Map<String, dynamic>) {
      _wrong(key, 'holds an item that is not an object');
    }
    result.add(parse(item));
  }
  return result;
}

List<String> readStringList(Map<String, dynamic> j, String key) {
  final result = <String>[];
  for (final item in _list(j, key)) {
    if (item is! String) {
      _wrong(key, 'holds an item that is not a string');
    }
    result.add(item);
  }
  return result;
}

List<int>? readIntListOrNull(Map<String, dynamic> j, String key) {
  if (j[key] == null) {
    return null;
  }
  final result = <int>[];
  for (final item in _list(j, key)) {
    if (item is! int) {
      _wrong(key, 'holds an item that is not an integer');
    }
    result.add(item);
  }
  return result;
}

/// An object whose values are all JSON integers, kept in the API's order
/// (used for the analytics 'level_unavailable' counts).
Map<String, int> readIntMap(Map<String, dynamic> j, String key) {
  final value = readMap(j, key);
  final result = <String, int>{};
  for (final entry in value.entries) {
    final Object? count = entry.value;
    if (count is! int) {
      _wrong('$key.${entry.key}', 'is not an integer');
    }
    result[entry.key] = count;
  }
  return result;
}

/// A list of [x, y] points, each a list of exactly two numbers (for
/// example a camera region outline in fractions of the frame).
List<List<double>> readPointList(Map<String, dynamic> j, String key) {
  final points = <List<double>>[];
  for (final item in _list(j, key)) {
    if (item is! List || item.length != 2) {
      _wrong(key, 'holds an item that is not an [x, y] point');
    }
    final x = item[0];
    final y = item[1];
    if (x is! num || y is! num) {
      _wrong(key, 'holds a point that is not two numbers');
    }
    points.add([x.toDouble(), y.toDouble()]);
  }
  return points;
}
