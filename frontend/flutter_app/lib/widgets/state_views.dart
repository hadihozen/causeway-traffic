import 'package:causeway_traffic/core/app_error.dart';
import 'package:flutter/material.dart';

/// A request is running and nothing can be shown yet (SCR9-1).
class LoadingState extends StatelessWidget {
  const LoadingState({super.key});

  @override
  Widget build(BuildContext context) {
    return const Padding(
      key: Key('state.loading'),
      padding: EdgeInsets.all(24),
      child: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            CircularProgressIndicator(),
            SizedBox(height: 12),
            Text('Loading...'),
          ],
        ),
      ),
    );
  }
}

/// A request failed and nothing can be shown (SCR9-2). Shows the error's
/// user message only, never the backend message or a stack trace (AE9-5).
class ErrorState extends StatelessWidget {
  const ErrorState({super.key, required this.error, this.onRetry});

  final AppError error;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    final retry = onRetry;
    return Padding(
      key: const Key('state.error'),
      padding: const EdgeInsets.all(24),
      child: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              Icons.error_outline,
              color: Theme.of(context).colorScheme.error,
            ),
            const SizedBox(height: 8),
            Text(
              error.userMessage,
              softWrap: true,
              textAlign: TextAlign.center,
            ),
            if (retry != null) ...[
              const SizedBox(height: 12),
              FilledButton(
                key: const Key('state.retry'),
                onPressed: retry,
                child: const Text('Try again'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// A normal answer with nothing to list (for example no stored plans).
class EmptyState extends StatelessWidget {
  const EmptyState({super.key, required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    return Padding(
      key: const Key('state.empty'),
      padding: const EdgeInsets.all(24),
      child: Center(
        child: Text(message, softWrap: true, textAlign: TextAlign.center),
      ),
    );
  }
}
