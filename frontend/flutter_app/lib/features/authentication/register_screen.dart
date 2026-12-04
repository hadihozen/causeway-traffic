import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

// Create an account (contract AT9-5, AT9-6). A guest who creates an account
// keeps the same data: the server upgrades the guest account in place.
//
// The password lives only in its text field controller, which is disposed
// with the screen; it is never stored, logged or copied (AU9-12).

/// A simple e-mail shape check; the server checks the address again.
final RegExp _emailShape = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');

class RegisterScreen extends ConsumerStatefulWidget {
  const RegisterScreen({super.key});

  @override
  ConsumerState<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends ConsumerState<RegisterScreen> {
  final TextEditingController _email = TextEditingController();
  final TextEditingController _password = TextEditingController();
  final TextEditingController _displayName = TextEditingController();

  String? _emailError;
  String? _passwordError;
  String? _nameError;
  bool _running = false;
  AppError? _error;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    _displayName.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final emailError = _emailShape.hasMatch(_email.text.trim())
        ? null
        : 'Enter a valid e-mail address.';
    // The length as typed, counted in characters like the server does.
    final passwordLength = _password.text.runes.length;
    final passwordError = (passwordLength < 8 || passwordLength > 128)
        ? 'The password needs 8 to 128 characters.'
        : null;
    final nameError = _displayName.text.trim().runes.length > 80
        ? 'The name can have at most 80 characters.'
        : null;
    setState(() {
      _emailError = emailError;
      _passwordError = passwordError;
      _nameError = nameError;
      _error = null;
    });
    if (emailError != null || passwordError != null || nameError != null) {
      return;
    }
    setState(() => _running = true);
    try {
      // The session controller trims the e-mail and the name and sends a
      // null name when it is empty.
      await ref
          .read(sessionProvider.notifier)
          .register(
            email: _email.text,
            password: _password.text,
            displayName: _displayName.text,
          );
      if (!mounted) return;
      setState(() => _running = false);
      // A guest reaches this screen with context.push from Settings. The
      // router's redirect only sees the location under a pushed screen, so
      // it would leave the user here. Going to Home lets the redirect
      // decide: Home for a former guest, onboarding for a new account
      // (integration note I9-1 in the contract).
      context.go(AppRoutes.home);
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
    final session = ref.watch(sessionProvider);
    final isGuest = session is SignedIn && session.isGuest;
    final error = _error;
    return Scaffold(
      appBar: AppBar(
        // Two lines, so the long guest title is never cut off.
        title: Text(
          isGuest
              ? 'Keep your guest data: create an account'
              : 'Create account',
          maxLines: 2,
          softWrap: true,
        ),
        leading: BackButton(
          onPressed: () =>
              context.go(isGuest ? AppRoutes.settings : AppRoutes.welcome),
        ),
      ),
      body: SafeArea(
        child: ListView(
          // Centred, at most 520 wide on tablets and desktop.
          padding: formPadding(context, 24),
          children: [
            if (isGuest) ...[
              const Text(
                'Your preferences, alert settings and stored plans stay with '
                'the new account.',
                softWrap: true,
              ),
              const SizedBox(height: 16),
            ],
            TextField(
              key: const Key('register.email'),
              controller: _email,
              enabled: !_running,
              keyboardType: TextInputType.emailAddress,
              autocorrect: false,
              textInputAction: TextInputAction.next,
              decoration: InputDecoration(
                labelText: 'E-mail',
                errorText: _emailError,
              ),
            ),
            const SizedBox(height: 16),
            TextField(
              key: const Key('register.password'),
              controller: _password,
              enabled: !_running,
              obscureText: true,
              autocorrect: false,
              enableSuggestions: false,
              textInputAction: TextInputAction.next,
              decoration: InputDecoration(
                labelText: 'Password (8 to 128 characters)',
                errorText: _passwordError,
              ),
            ),
            const SizedBox(height: 16),
            TextField(
              key: const Key('register.displayName'),
              controller: _displayName,
              enabled: !_running,
              textInputAction: TextInputAction.done,
              onSubmitted: (_) {
                if (!_running) {
                  unawaited(_submit());
                }
              },
              decoration: InputDecoration(
                labelText: 'Name to show (optional)',
                errorText: _nameError,
              ),
            ),
            const SizedBox(height: 24),
            FilledButton(
              key: const Key('register.submit'),
              onPressed: _running ? null : _submit,
              child: const Text('Create account'),
            ),
            if (_running) ...[
              const SizedBox(height: 16),
              const Center(
                child: CircularProgressIndicator(key: Key('register.progress')),
              ),
            ],
            if (error != null) ...[
              const SizedBox(height: 16),
              Text(
                error.userMessage,
                key: const Key('register.error'),
                softWrap: true,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
