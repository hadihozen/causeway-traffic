import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// The bottom navigation of the five main screens (contract NV9-3).
class AppShell extends ConsumerWidget {
  const AppShell({super.key, required this.navigationShell});

  final StatefulNavigationShell navigationShell;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      body: navigationShell,
      bottomNavigationBar: NavigationBar(
        selectedIndex: navigationShell.currentIndex,
        onDestinationSelected: (index) {
          final sameTab = index == navigationShell.currentIndex;
          // RP10-9: a second tap on the selected tab opens the first
          // screen of that tab. While a report is being sent that would
          // remove the report screen and lose the server's answer, so
          // the tap does nothing until the answer is there. A change to
          // ANOTHER tab is still allowed: the report screen stays alive
          // under it.
          if (sameTab && ref.read(reportSendingProvider)) {
            return;
          }
          navigationShell.goBranch(index, initialLocation: sameTab);
        },
        destinations: const [
          NavigationDestination(
            key: Key('nav.home'),
            icon: Icon(Icons.home_outlined),
            selectedIcon: Icon(Icons.home),
            label: 'Home',
          ),
          NavigationDestination(
            key: Key('nav.map'),
            icon: Icon(Icons.map_outlined),
            selectedIcon: Icon(Icons.map),
            label: 'Map',
          ),
          NavigationDestination(
            key: Key('nav.planner'),
            icon: Icon(Icons.route_outlined),
            selectedIcon: Icon(Icons.route),
            label: 'Planner',
          ),
          NavigationDestination(
            key: Key('nav.analytics'),
            icon: Icon(Icons.bar_chart_outlined),
            selectedIcon: Icon(Icons.bar_chart),
            label: 'Analytics',
          ),
          NavigationDestination(
            key: Key('nav.settings'),
            icon: Icon(Icons.settings_outlined),
            selectedIcon: Icon(Icons.settings),
            label: 'Settings',
          ),
        ],
      ),
    );
  }
}
