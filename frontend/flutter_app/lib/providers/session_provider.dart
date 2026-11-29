import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/services/auth_api.dart';
import 'package:causeway_traffic/services/auth_events.dart';
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

// The sign-in state of the app (contract AU9-10, AU9-11). The router sends
// the user to the right screen from this state (NV9-4).

/// Why the user is signed out (the welcome screen says it).
enum SignOutReason { none, loggedOut, sessionEnded, guestLost }

sealed class SessionState {
  const SessionState();
}

/// The app has not yet read the stored tokens.
final class SessionUnknown extends SessionState {
  const SessionUnknown();
}

final class SignedOut extends SessionState {
  const SignedOut([this.reason = SignOutReason.none]);

  final SignOutReason reason;
}

final class SignedIn extends SessionState {
  const SignedIn({
    required this.isGuest,
    this.user,
    this.needsOnboarding = false,
  });

  final bool isGuest;

  /// Null when /auth/me could not be reached at start.
  final UserProfile? user;
  final bool needsOnboarding;

  SignedIn copyWith({UserProfile? user, bool? needsOnboarding}) => SignedIn(
    isGuest: isGuest,
    user: user ?? this.user,
    needsOnboarding: needsOnboarding ?? this.needsOnboarding,
  );
}

class SessionController extends Notifier<SessionState> {
  @override
  SessionState build() {
    final events = ref.watch(authEventsProvider);
    final subscription = events.stream.listen(_onAuthEvent);
    ref.onDispose(() => unawaited(subscription.cancel()));
    unawaited(Future<void>.microtask(restore));
    return const SessionUnknown();
  }

  /// Reads the stored tokens and checks them with GET /auth/me. Never
  /// throws, so the state never stays SessionUnknown.
  Future<void> restore() async {
    final tokens = ref.read(tokenStorageProvider);
    final auth = ref.read(authApiProvider);
    final stored = await tokens.load();
    if (!ref.mounted) return;
    if (stored == null) {
      state = const SignedOut();
      return;
    }
    try {
      final user = await auth.me();
      if (!ref.mounted) return;
      state = SignedIn(isGuest: user.isGuest, user: user);
    } catch (error) {
      if (!ref.mounted) return;
      if (asAppError(error).code == 'invalid_refresh_token') {
        _signOutAfterRefusedRefresh();
        return;
      }
      // Offline start: signed in with old answers, the profile unknown.
      state = SignedIn(isGuest: stored.kind == AccountKind.guest);
    }
  }

  /// Creates a NEW guest account (only on the user's tap, C9-7).
  Future<void> startGuest() async {
    final auth = ref.read(authApiProvider);
    final tokens = ref.read(tokenStorageProvider);
    try {
      final pair = await auth.createGuest();
      await tokens.save(pair, AccountKind.guest);
    } catch (error) {
      throw asAppError(error);
    }
    final session = tokens.generation;
    if (!ref.mounted) return;
    final user = await _meOrNull(auth);
    if (!ref.mounted) return;
    _checkSameSession(tokens, session);
    state = SignedIn(isGuest: true, user: user, needsOnboarding: true);
  }

  /// Signs in with e-mail and password. The password is only passed on to
  /// the API; it is never kept (AU9-12).
  Future<void> login({required String email, required String password}) async {
    final auth = ref.read(authApiProvider);
    final users = ref.read(usersApiProvider);
    final tokens = ref.read(tokenStorageProvider);
    try {
      final pair = await auth.login(email: email.trim(), password: password);
      await tokens.save(pair, AccountKind.registered);
    } catch (error) {
      throw asAppError(error);
    }
    final session = tokens.generation;
    if (!ref.mounted) return;
    final user = await _meOrNull(auth);
    if (!ref.mounted) return;
    _checkSameSession(tokens, session);
    var onboardingCompleted = true;
    try {
      final preferences = await users.getPreferences();
      onboardingCompleted = preferences.onboardingCompleted;
    } catch (error) {
      // Unknown: onboarding is not asked again.
      _onRefusedDuringSignIn(error);
    }
    if (!ref.mounted) return;
    _checkSameSession(tokens, session);
    state = SignedIn(
      isGuest: false,
      user: user,
      needsOnboarding: !onboardingCompleted,
    );
  }

  /// Creates an account. A guest is upgraded in place (same data, api 2.2).
  Future<void> register({
    required String email,
    required String password,
    String? displayName,
  }) async {
    final auth = ref.read(authApiProvider);
    final tokens = ref.read(tokenStorageProvider);
    final current = state;
    final wasGuest = current is SignedIn && current.isGuest;
    final name = displayName?.trim();
    try {
      final pair = await auth.register(
        email: email.trim(),
        password: password,
        displayName: (name == null || name.isEmpty) ? null : name,
      );
      await tokens.save(pair, AccountKind.registered);
    } catch (error) {
      throw asAppError(error);
    }
    final session = tokens.generation;
    if (!ref.mounted) return;
    final user = await _meOrNull(auth);
    if (!ref.mounted) return;
    _checkSameSession(tokens, session);
    state = SignedIn(isGuest: false, user: user, needsOnboarding: !wasGuest);
  }

  /// AU9-11a: after an offline start the profile is unknown (user null).
  /// Reads it again with GET /auth/me; an error keeps it unknown.
  Future<void> refreshProfile() async {
    final current = state;
    if (current is! SignedIn || current.user != null) return;
    final tokens = ref.read(tokenStorageProvider);
    final session = tokens.generation;
    final user = await _meOrNull(ref.read(authApiProvider));
    if (!ref.mounted || user == null) return;
    final now = state;
    if (now is! SignedIn || tokens.generation != session) return;
    state = now.copyWith(user: user);
  }

  /// Logs out: waits for a running refresh, revokes the refresh token on
  /// the server (errors ignored) and removes the tokens from the phone. The
  /// response cache is kept: it holds public answers only (CA9-1).
  Future<void> logout() async {
    final client = ref.read(apiClientProvider);
    final auth = ref.read(authApiProvider);
    final tokens = ref.read(tokenStorageProvider);
    await client.refreshIdle();
    if (!ref.mounted) return;
    final refreshToken = tokens.current?.refreshToken;
    if (refreshToken != null) {
      try {
        await auth.logout(refreshToken);
      } catch (_) {
        // Ignored: the tokens are removed from the phone anyway.
      }
    }
    await tokens.clear();
    if (!ref.mounted) return;
    state = const SignedOut(SignOutReason.loggedOut);
  }

  /// Keeps a profile the API just returned (for example after
  /// PUT /users/profile).
  void updateProfile(UserProfile user) {
    final current = state;
    if (current is SignedIn) {
      state = current.copyWith(user: user);
    }
  }

  void markOnboardingDone() {
    final current = state;
    if (current is SignedIn) {
      state = current.copyWith(needsOnboarding: false);
    }
  }

  /// AU9-11a: a sign-in method never ends in SignedIn when the session it
  /// saved was ended meanwhile (a refused refresh, a logout or another
  /// sign-in changed the session number). It then throws, so the screen
  /// shows that the session ended.
  void _checkSameSession(TokenStorage tokens, int session) {
    if (tokens.generation != session || tokens.current == null) {
      throw const AppError(
        kind: AppErrorKind.api,
        code: 'invalid_refresh_token',
        statusCode: 401,
      );
    }
  }

  void _onAuthEvent(AuthEvent event) {
    if (!ref.mounted) return;
    if (event == AuthEvent.refreshRefused) {
      _signOutAfterRefusedRefresh();
    }
  }

  void _signOutAfterRefusedRefresh() {
    final tokens = ref.read(tokenStorageProvider);
    if (state is SignedOut) {
      // A sign-in is between its save and SignedIn (AU9-11a): its refused
      // tokens are removed; the state and its reason stay as they are.
      if (tokens.current != null) {
        unawaited(tokens.clear());
      }
      return;
    }
    final wasGuest = tokens.current?.kind == AccountKind.guest;
    unawaited(tokens.clear());
    state = SignedOut(
      wasGuest ? SignOutReason.guestLost : SignOutReason.sessionEnded,
    );
  }

  Future<UserProfile?> _meOrNull(AuthApi auth) async {
    try {
      return await auth.me();
    } catch (error) {
      _onRefusedDuringSignIn(error);
      return null;
    }
  }

  /// A refused refresh seen by the caller itself ends the session at once,
  /// without waiting for the event (AU9-11a).
  void _onRefusedDuringSignIn(Object error) {
    if (asAppError(error).code == 'invalid_refresh_token') {
      _signOutAfterRefusedRefresh();
    }
  }
}

final sessionProvider = NotifierProvider<SessionController, SessionState>(
  SessionController.new,
);
