// Hand-written test doubles (contract 9.2). Nothing here opens a socket,
// touches the phone's real storage or shows a real notification (TST9-1).

import 'dart:async';
import 'dart:collection';
import 'dart:convert';
import 'dart:typed_data';

import 'package:causeway_traffic/core/clock.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/services/key_value_store.dart';
import 'package:causeway_traffic/services/local_notifier.dart';
import 'package:causeway_traffic/services/secure_store.dart';
import 'package:dio/dio.dart';

/// A clock that only moves when the test moves it.
class FakeClock implements Clock {
  FakeClock(this.now);

  DateTime now;

  void advance(Duration by) {
    now = now.add(by);
  }

  @override
  DateTime nowUtc() => now.toUtc();
}

/// SecureStore in memory. `writeOrder` lists the keys in the order they
/// were written (to check that the refresh token is written first).
class MemorySecureStore implements SecureStore {
  final Map<String, String> values = {};
  final List<String> writeOrder = [];

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async {
    values[key] = value;
    writeOrder.add(key);
  }

  @override
  Future<void> delete(String key) async {
    values.remove(key);
  }
}

/// KeyValueStore in memory (stands in for shared_preferences).
class MemoryKeyValueStore implements KeyValueStore {
  final Map<String, String> values = {};

  @override
  Future<String?> getString(String key) async => values[key];

  @override
  Future<void> setString(String key, String value) async {
    values[key] = value;
  }

  @override
  Future<void> remove(String key) async {
    values.remove(key);
  }
}

/// LocalNotifier that records what would be shown.
class FakeLocalNotifier implements LocalNotifier {
  FakeLocalNotifier({this.permitted = false, this.grantOnRequest = true});

  /// The answer of isPermitted().
  bool permitted;

  /// The answer of requestPermission(); sets `permitted` when true.
  bool grantOnRequest;

  int requestCount = 0;
  int initializeCount = 0;
  final List<({int id, String title, String body, String payload})> shown = [];

  /// The onTap callback given to initialize (null before it is called).
  void Function(String payload)? onTap;

  @override
  Future<void> initialize({
    required void Function(String payload) onTap,
  }) async {
    initializeCount++;
    this.onTap = onTap;
  }

  @override
  Future<bool> isPermitted() async => permitted;

  @override
  Future<bool> requestPermission() async {
    requestCount++;
    if (grantOnRequest) {
      permitted = true;
    }
    return grantOnRequest;
  }

  @override
  Future<void> show({
    required int id,
    required String title,
    required String body,
    required String payload,
  }) async {
    shown.add((id: id, title: title, body: body, payload: payload));
  }
}

/// A SessionController that starts in a given state: no restore, no event
/// subscription. Its other methods are the real ones.
class FakeSessionController extends SessionController {
  FakeSessionController(this.initial);

  final SessionState initial;

  @override
  SessionState build() => initial;
}

class _FakeReply {
  _FakeReply({
    required this.status,
    required this.body,
    required this.delay,
    required this.headers,
    this.fails = false,
    this.gate,
  });

  final int status;
  final Object? body;
  final Duration delay;
  final Map<String, String> headers;
  final bool fails;

  /// When given, the reply is held back until the test completes it.
  final Completer<void>? gate;
}

/// An HTTP adapter for dio that answers from a queue of made-up replies
/// (TST9-1: no network). Replies are queued per METHOD + path, where path is
/// the part after /api/v1 without the query (for example 'GET',
/// '/traffic/current'). Each request takes the oldest reply of its queue.
class FakeHttpAdapter implements HttpClientAdapter {
  /// Every request in the order it reached the adapter.
  final List<RequestOptions> requests = [];

  final Map<String, Queue<_FakeReply>> _queues = {};

  /// Queues one reply. Body rules: jsonBody null -> an EMPTY body (0 bytes)
  /// with content-type application/json; a String -> sent raw as UTF-8
  /// with content-type text/plain; any other value -> jsonEncode(jsonBody)
  /// with content-type application/json. `headers` (lower-case names) are
  /// added and override these.
  ///
  /// `gate`: the request is recorded at once, but its answer is held back
  /// until the test calls gate.complete(). A test that needs "this happens
  /// while the request is on its way" uses a gate, never a real waiting
  /// time: the order is then the same on a fast and on a busy PC.
  void reply(
    String method,
    String path,
    int status,
    Object? jsonBody, {
    Duration delay = Duration.zero,
    Map<String, String> headers = const {},
    Completer<void>? gate,
  }) {
    _queue(method, path).add(
      _FakeReply(
        status: status,
        body: jsonBody,
        delay: delay,
        headers: headers,
        gate: gate,
      ),
    );
  }

  /// Queues a connection failure (DioException.connectionError).
  void fail(String method, String path, {Duration delay = Duration.zero}) {
    _queue(method, path).add(
      _FakeReply(
        status: 0,
        body: null,
        delay: delay,
        headers: const {},
        fails: true,
      ),
    );
  }

  /// The requests made for METHOD + path.
  List<RequestOptions> requestsFor(String method, String path) =>
      requests.where((r) => r.method == method && pathOf(r) == path).toList();

  /// The path of a request after /api/v1, without the query.
  static String pathOf(RequestOptions options) {
    final path = options.uri.path;
    const prefix = '/api/v1';
    return path.startsWith(prefix) ? path.substring(prefix.length) : path;
  }

  Queue<_FakeReply> _queue(String method, String path) =>
      _queues.putIfAbsent('${method.toUpperCase()} $path', Queue.new);

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    if (requestStream != null) {
      await requestStream.drain<void>();
    }
    final key = '${options.method.toUpperCase()} ${pathOf(options)}';
    final queue = _queues[key];
    if (queue == null || queue.isEmpty) {
      throw StateError('FakeHttpAdapter: no reply queued for $key');
    }
    final reply = queue.removeFirst();
    final gate = reply.gate;
    if (gate != null) {
      await gate.future;
    }
    if (reply.delay > Duration.zero) {
      await Future<void>.delayed(reply.delay);
    }
    if (reply.fails) {
      throw DioException.connectionError(
        requestOptions: options,
        reason: 'made-up connection failure (FakeHttpAdapter)',
      );
    }
    final Uint8List bytes;
    final String contentType;
    final body = reply.body;
    if (body == null) {
      bytes = Uint8List(0);
      contentType = 'application/json';
    } else if (body is String) {
      bytes = Uint8List.fromList(utf8.encode(body));
      contentType = 'text/plain; charset=utf-8';
    } else {
      bytes = Uint8List.fromList(utf8.encode(jsonEncode(body)));
      contentType = 'application/json';
    }
    final headers = <String, List<String>>{
      'content-type': [contentType],
      'content-length': ['${bytes.length}'],
      for (final entry in reply.headers.entries) entry.key: [entry.value],
    };
    return ResponseBody.fromBytes(bytes, reply.status, headers: headers);
  }

  @override
  void close({bool force = false}) {}
}
