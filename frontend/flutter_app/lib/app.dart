import 'dart:async';

import 'package:causeway_traffic/config/app_info.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/theme_mode_provider.dart';
import 'package:causeway_traffic/routing/app_router.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

/// The app (contract 4.10, AP9-1).
class CausewayApp extends ConsumerStatefulWidget {
  const CausewayApp({super.key});

  @override
  ConsumerState<CausewayApp> createState() => _CausewayAppState();
}

class _CausewayAppState extends ConsumerState<CausewayApp> {
  @override
  void initState() {
    super.initState();
    unawaited(_initNotifications());
  }

  /// Initialises local notifications once. On a failure alerts simply do
  /// not show; the app keeps working.
  Future<void> _initNotifications() async {
    try {
      await ref
          .read(localNotifierProvider)
          .initialize(onTap: _openNotification);
    } catch (_) {
      // Ignored on purpose (AP9-1).
    }
  }

  /// A tapped notification opens its checkpoint over Home (NT9-7). The
  /// plugin calls this only while the app is running.
  void _openNotification(String payload) {
    if (!mounted) return;
    if (payload.startsWith('/checkpoint/')) {
      final router = ref.read(routerProvider);
      // AP9-1a: a tap for the checkpoint already on top opens nothing new.
      if (router.state.matchedLocation == payload) return;
      unawaited(router.push<void>(payload));
    }
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp.router(
      title: kAppName,
      theme: buildAppTheme(brightness: Brightness.light),
      darkTheme: buildAppTheme(),
      themeMode: ref.watch(themeModeProvider),
      themeAnimationDuration: AppMotion.base,
      routerConfig: ref.watch(routerProvider),
      debugShowCheckedModeBanner: false,
      // The glass background is drawn once under every route.
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
        child: AppBackground(child: child ?? const SizedBox.shrink()),
      ),
    );
  }
}

/// Shown instead of the app when API_BASE_URL is not a valid address
/// (CF9-2a: for example plain http to a host that is not local).
class ConfigErrorApp extends StatelessWidget {
  const ConfigErrorApp({super.key, required this.value});

  final String value;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: kAppName,
      debugShowCheckedModeBanner: false,
      home: Scaffold(
        body: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Center(
              child: Text(
                'The API address is not valid: $value',
                softWrap: true,
                textAlign: TextAlign.center,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
