import 'dart:async';

/// Events of the sign-in machinery that the session must react to (AU9-3).
enum AuthEvent {
  /// The API refused the refresh token: the session cannot continue.
  refreshRefused,
}

/// A broadcast stream of AuthEvent, from the interceptor to the session.
class AuthEvents {
  final StreamController<AuthEvent> _controller =
      StreamController<AuthEvent>.broadcast();

  Stream<AuthEvent> get stream => _controller.stream;

  void emit(AuthEvent event) {
    if (!_controller.isClosed) {
      _controller.add(event);
    }
  }

  Future<void> dispose() => _controller.close();
}
