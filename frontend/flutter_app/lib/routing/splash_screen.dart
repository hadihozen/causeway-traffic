import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:flutter/material.dart';

/// Shown while the app reads the stored sign-in (SessionUnknown, NV9-2).
class SplashScreen extends StatelessWidget {
  const SplashScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              'Causeway Traffic',
              style: Theme.of(context).textTheme.headlineSmall,
            ),
            const LoadingState(),
          ],
        ),
      ),
    );
  }
}
