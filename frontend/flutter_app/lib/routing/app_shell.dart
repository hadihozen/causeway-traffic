import 'dart:ui' as ui;

import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/providers/theme_mode_provider.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// One main tab of the shell.
class _Tab {
  const _Tab(this.key, this.label, this.icon, this.selectedIcon);

  final String key;
  final String label;
  final IconData icon;
  final IconData selectedIcon;
}

/// The five tabs, in branch order (app_router.dart). Branch 5 (Settings) is
/// not a tab: the avatar button of the top bar opens it.
const List<_Tab> _tabs = [
  _Tab(
    'nav.home',
    'Dashboard',
    Icons.space_dashboard_outlined,
    Icons.space_dashboard,
  ),
  _Tab('nav.map', 'Live traffic', Icons.sensors_outlined, Icons.sensors),
  _Tab(
    'nav.predictions',
    'Predictions',
    Icons.insights_outlined,
    Icons.insights,
  ),
  _Tab('nav.planner', 'Planner', Icons.route_outlined, Icons.route),
  _Tab('nav.analytics', 'Analytics', Icons.bar_chart_outlined, Icons.bar_chart),
];

/// The index of the Settings branch.
const int kSettingsBranch = 5;

/// The navigation of the main screens (contract NV9-3), responsive:
/// a glass bottom bar on phones, a side rail on tablets and a full side bar
/// on wide screens.
class AppShell extends ConsumerWidget {
  const AppShell({super.key, required this.navigationShell});

  final StatefulNavigationShell navigationShell;

  void _select(WidgetRef ref, int index) {
    final sameTab = index == navigationShell.currentIndex;
    // RP10-9: a second tap on the selected tab opens the first screen of
    // that tab. While a report is being sent that would remove the report
    // screen and lose the server's answer, so the tap does nothing until
    // the answer is there. A change to ANOTHER tab is still allowed.
    if (sameTab && ref.read(reportSendingProvider)) {
      return;
    }
    navigationShell.goBranch(index, initialLocation: sameTab);
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final width = MediaQuery.sizeOf(context).width;
    final current = navigationShell.currentIndex;
    // Settings is shown with no tab selected.
    final selected = current < _tabs.length ? current : null;

    if (width < AppBreakpoints.tablet) {
      return Scaffold(
        // Not extendBody: the bar never covers a button at the end of a
        // screen (for example the report form's Send).
        extendBody: false,
        body: navigationShell,
        bottomNavigationBar: _GlassBottomBar(
          selected: selected,
          onSelect: (i) => _select(ref, i),
        ),
      );
    }

    final extended = width >= AppBreakpoints.desktop;
    final p = AppPalette.of(context);
    return Scaffold(
      body: Row(
        children: [
          SafeArea(
            right: false,
            child: Padding(
              padding: const EdgeInsets.all(AppSpace.md),
              child: GlassCard(
                margin: EdgeInsets.zero,
                padding: const EdgeInsets.symmetric(vertical: AppSpace.md),
                strong: true,
                child: NavigationRail(
                  extended: extended,
                  minExtendedWidth: 220,
                  selectedIndex: selected,
                  onDestinationSelected: (i) => _select(ref, i),
                  labelType: extended
                      ? NavigationRailLabelType.none
                      : NavigationRailLabelType.all,
                  leading: Padding(
                    padding: const EdgeInsets.only(bottom: AppSpace.lg),
                    child: _Brand(showName: extended),
                  ),
                  destinations: [
                    for (final t in _tabs)
                      NavigationRailDestination(
                        icon: Icon(t.icon, key: Key(t.key), color: p.textMuted),
                        selectedIcon: Icon(t.selectedIcon, color: p.text),
                        label: Text(t.label),
                      ),
                  ],
                ),
              ),
            ),
          ),
          Expanded(child: navigationShell),
        ],
      ),
    );
  }
}

/// The phone bottom bar: blurred glass over the scrolling content.
class _GlassBottomBar extends StatelessWidget {
  const _GlassBottomBar({required this.selected, required this.onSelect});

  final int? selected;
  final ValueChanged<int> onSelect;

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpace.md,
        0,
        AppSpace.md,
        AppSpace.md,
      ),
      child: SafeArea(
        top: false,
        child: ClipRRect(
          borderRadius: BorderRadius.circular(AppRadius.lg),
          child: BackdropFilter(
            filter: ui.ImageFilter.blur(sigmaX: 20, sigmaY: 20),
            child: DecoratedBox(
              decoration: BoxDecoration(
                color: p.glassFillStrong,
                borderRadius: BorderRadius.circular(AppRadius.lg),
                border: Border.all(color: p.glassBorder),
              ),
              child: NavigationBar(
                height: 68,
                selectedIndex: selected ?? 0,
                indicatorColor: selected == null
                    ? Colors.transparent
                    : AppAccents.blue.withValues(alpha: 0.28),
                labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
                onDestinationSelected: onSelect,
                destinations: [
                  for (final t in _tabs)
                    NavigationDestination(
                      key: Key(t.key),
                      icon: Icon(t.icon, color: p.textMuted),
                      // On Settings (no tab) nothing looks selected.
                      selectedIcon: selected == null
                          ? Icon(t.icon, color: p.textMuted)
                          : Icon(t.selectedIcon, color: p.text),
                      label: t.label,
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// The logo mark and name.
class _Brand extends StatelessWidget {
  const _Brand({required this.showName});

  final bool showName;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        const GradientIcon(icon: Icons.traffic_rounded, size: 36),
        if (showName) ...[
          const SizedBox(width: AppSpace.md),
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Causeway AI', style: t.titleMedium),
              Text('Traffic intelligence', style: t.bodySmall),
            ],
          ),
        ],
      ],
    );
  }
}

/// The actions at the right of every main screen's top bar: alerts,
/// light/dark toggle and the account button (opens Settings).
class AppTopActions extends ConsumerWidget {
  const AppTopActions({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final brightness = Theme.of(context).brightness;
    final session = ref.watch(sessionProvider);
    final name = session is SignedIn ? session.user?.displayName?.trim() : null;
    final initial = session is SignedIn && session.isGuest
        ? 'G'
        : (name != null && name.isNotEmpty)
        ? name.characters.first.toUpperCase()
        : '?';
    return Padding(
      padding: const EdgeInsets.only(right: AppSpace.sm),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          GlassIconButton(
            key: const Key('nav.alerts'),
            icon: Icons.notifications_none_rounded,
            tooltip: 'Alerts',
            onPressed: () => context.go(AppRoutes.settingsAlerts),
          ),
          const SizedBox(width: AppSpace.sm),
          GlassIconButton(
            key: const Key('nav.theme'),
            icon: brightness == Brightness.dark
                ? Icons.light_mode_outlined
                : Icons.dark_mode_outlined,
            tooltip: brightness == Brightness.dark
                ? 'Switch to light mode'
                : 'Switch to dark mode',
            onPressed: () =>
                ref.read(themeModeProvider.notifier).toggle(brightness),
          ),
          const SizedBox(width: AppSpace.sm),
          GlassIconButton(
            key: const Key('nav.settings'),
            icon: Icons.person_outline,
            tooltip: 'Profile and settings',
            onPressed: () {
              // The same behaviour as the old Settings tab (RP10-9): from
              // another tab it returns to the Settings stack as it was;
              // on Settings a second press opens its first screen, unless
              // a report is being sent.
              final shell = StatefulNavigationShell.maybeOf(context);
              if (shell == null) {
                context.go(AppRoutes.settings);
                return;
              }
              final sameTab = shell.currentIndex == kSettingsBranch;
              if (sameTab && ref.read(reportSendingProvider)) {
                return;
              }
              shell.goBranch(kSettingsBranch, initialLocation: sameTab);
            },
            child: DecoratedBox(
              decoration: const BoxDecoration(
                gradient: AppAccents.primary,
                shape: BoxShape.circle,
              ),
              child: SizedBox(
                width: 34,
                height: 34,
                child: Center(
                  child: Text(
                    initial,
                    style: const TextStyle(
                      color: Colors.white,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
