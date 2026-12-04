import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

// Sign in with e-mail and password (contract AT9-3, AT9-4).
//
// The password lives only in its text field controller, which is disposed
// with the screen. It is passed straight to the session controller and is
// never stored, logged or copied anywhere else (AU9-12). There is no
// "forgot password" control: the API has no such route (design R33).

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final TextEditingController _email = TextEditingController();
  final TextEditingController _password = TextEditingController();

  String? _emailError;
  String? _passwordError;
  bool _running = false;
  AppError? _error;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final emailError = _email.text.trim().isEmpty
        ? 'Enter your e-mail address.'
        : null;
    final passwordError = _password.text.isEmpty
        ? 'Enter your password.'
        : null;
    setState(() {
      _emailError = emailError;
      _passwordError = passwordError;
      _error = null;
    });
    if (emailError != null || passwordError != null) {
      return;
    }
    setState(() => _running = true);
    try {
      await ref
          .read(sessionProvider.notifier)
          .login(email: _email.text, password: _password.text);
      if (!mounted) return;
      // The redirect opens the next screen.
      setState(() => _running = false);
    } catch (error) {
      if (!mounted) return;
      // The password stays in its field so the user can correct it.
      setState(() {
        _running = false;
        _error = asAppError(error);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final error = _error;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Sign in'),
        leading: BackButton(onPressed: () => context.go(AppRoutes.welcome)),
      ),
      body: SafeArea(
        child: ListView(
          // Centred, at most 520 wide on tablets and desktop.
          padding: formPadding(context, 24),
          children: [
            TextField(
              key: const Key('login.email'),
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
              key: const Key('login.password'),
              controller: _password,
              enabled: !_running,
              obscureText: true,
              autocorrect: false,
              enableSuggestions: false,
              textInputAction: TextInputAction.done,
              onSubmitted: (_) {
                if (!_running) {
                  unawaited(_submit());
                }
              },
              decoration: InputDecoration(
                labelText: 'Password',
                errorText: _passwordError,
              ),
            ),
            const SizedBox(height: 24),
            FilledButton(
              key: const Key('login.submit'),
              onPressed: _running ? null : _submit,
              child: const Text('Sign in'),
            ),
            if (_running) ...[
              const SizedBox(height: 16),
              const Center(
                child: CircularProgressIndicator(key: Key('login.progress')),
              ),
            ],
            if (error != null) ...[
              const SizedBox(height: 16),
              Text(
                error.userMessage,
                key: const Key('login.error'),
                softWrap: true,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
            const SizedBox(height: 12),
            TextButton(
              key: const Key('login.toRegister'),
              onPressed: _running ? null : () => context.go(AppRoutes.register),
              child: const Text('Create an account instead'),
            ),
          ],
        ),
      ),
    );
  }
}
