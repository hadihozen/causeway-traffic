import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

// The first screen of a signed-out user (contract AT9-1, AT9-2). A guest
// account is created only when the user taps "Continue as guest" (C9-7).
// After a sign-in the router moves on by itself (NV9-4).

class WelcomeScreen extends ConsumerWidget {
  const WelcomeScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(sessionProvider);
    final message = _signOutMessage(session);
    return Scaffold(
      appBar: AppBar(title: const Text('Causeway Traffic')),
      body: SafeArea(
        child: PageWidth(maxWidth: 520, child: _WelcomeBody(message: message)),
      ),
    );
  }
}

/// The text that says why the user is signed out, or null for none.
String? _signOutMessage(SessionState session) {
  if (session is! SignedOut) {
    return null;
  }
  switch (session.reason) {
    case SignOutReason.guestLost:
      return AppTexts.guestLostMessage;
    case SignOutReason.sessionEnded:
      return AppTexts.sessionEndedMessage;
    case SignOutReason.loggedOut:
      return AppTexts.loggedOutMessage;
    case SignOutReason.none:
      return null;
  }
}

/// The buttons and texts. It keeps the "guest account is being created"
/// state, so the buttons can be disabled while that request runs.
class _WelcomeBody extends ConsumerStatefulWidget {
  const _WelcomeBody({required this.message});

  final String? message;

  @override
  ConsumerState<_WelcomeBody> createState() => _WelcomeBodyState();
}

class _WelcomeBodyState extends ConsumerState<_WelcomeBody> {
  bool _running = false;
  AppError? _error;

  Future<void> _continueAsGuest() async {
    setState(() {
      _running = true;
      _error = null;
    });
    try {
      await ref.read(sessionProvider.notifier).startGuest();
      if (!mounted) return;
      // The redirect opens the onboarding screen; nothing else to do here.
      setState(() => _running = false);
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _running = false;
        _error = asAppError(error);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final message = widget.message;
    final error = _error;
    final textTheme = Theme.of(context).textTheme;
    return ListView(
      padding: const EdgeInsets.all(24),
      children: [
        const Center(
          child: GradientIcon(icon: Icons.traffic_rounded, size: 72),
        ),
        const SizedBox(height: 16),
        Text(
          'Causeway AI',
          textAlign: TextAlign.center,
          style: textTheme.headlineMedium,
        ),
        const SizedBox(height: 4),
        Text(
          'Traffic intelligence for the Johor-Singapore checkpoints',
          textAlign: TextAlign.center,
          softWrap: true,
          style: textTheme.bodyMedium?.copyWith(
            color: AppPalette.of(context).textMuted,
          ),
        ),
        const SizedBox(height: 20),
        GlassCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Congestion estimates for the Woodlands and Tuas crossings '
                'between Singapore and Johor.',
                softWrap: true,
                style: textTheme.titleMedium,
              ),
              const SizedBox(height: 12),
              const _Feature(
                icon: Icons.sensors,
                text: 'Levels measured from LTA traffic cameras',
              ),
              const _Feature(
                icon: Icons.auto_awesome,
                text: 'AI forecasts up to two hours ahead',
              ),
              const _Feature(
                icon: Icons.route,
                text: 'Compare crossings before you leave',
              ),
            ],
          ),
        ),
        if (message != null) ...[
          const SizedBox(height: 16),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Text(
                message,
                key: const Key('welcome.message'),
                softWrap: true,
              ),
            ),
          ),
        ],
        const SizedBox(height: 24),
        FilledButton(
          key: const Key('welcome.guest'),
          onPressed: _running ? null : _continueAsGuest,
          child: const Text('Continue as guest'),
        ),
        const SizedBox(height: 12),
        OutlinedButton(
          key: const Key('welcome.login'),
          onPressed: _running ? null : () => context.go(AppRoutes.login),
          child: const Text('Sign in'),
        ),
        const SizedBox(height: 12),
        OutlinedButton(
          key: const Key('welcome.register'),
          onPressed: _running ? null : () => context.go(AppRoutes.register),
          child: const Text('Create account'),
        ),
        if (_running) ...[
          const SizedBox(height: 16),
          const Center(
            child: CircularProgressIndicator(key: Key('welcome.progress')),
          ),
        ],
        if (error != null) ...[
          const SizedBox(height: 16),
          Text(
            error.userMessage,
            key: const Key('welcome.error'),
            softWrap: true,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        ],
        const SizedBox(height: 24),
        Text(AppTexts.guestLimits, softWrap: true, style: textTheme.bodySmall),
      ],
    );
  }
}

class _Feature extends StatelessWidget {
  const _Feature({required this.icon, required this.text});

  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        children: [
          Icon(icon, size: 18, color: AppAccents.cyan),
          const SizedBox(width: 10),
          Expanded(child: Text(text, softWrap: true)),
        ],
      ),
    );
  }
}
