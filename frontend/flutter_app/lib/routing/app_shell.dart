import 'dart:ui' as ui;

import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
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

/// The four tabs, in branch order (app_router.dart): the tab index equals
/// the branch index. Live traffic, the detailed predictions and the page
/// with all four checkpoints are pushed pages, opened from Home.
const List<_Tab> _tabs = [
  _Tab('nav.home', AppTexts.navHome, Icons.home_outlined, Icons.home),
  _Tab(
    'nav.analytics',
    AppTexts.navAnalytics,
    Icons.bar_chart_outlined,
    Icons.bar_chart,
  ),
  _Tab('nav.planner', AppTexts.navPlanner, Icons.route_outlined, Icons.route),
  _Tab('nav.profile', AppTexts.navProfile, Icons.person_outline, Icons.person),
];

/// The index of the Settings branch: the Profile tab. The avatar button of
/// the top bar opens the same branch.
const int kSettingsBranch = 3;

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
    // Every branch is a tab, so a tab is always selected.
    final selected = navigationShell.currentIndex;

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

  final int selected;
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
                selectedIndex: selected,
                indicatorColor: AppAccents.blue.withValues(alpha: 0.28),
                labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
                onDestinationSelected: onSelect,
                destinations: [
                  for (final t in _tabs)
                    NavigationDestination(
                      key: Key(t.key),
                      icon: Icon(t.icon, color: p.textMuted),
                      selectedIcon: Icon(t.selectedIcon, color: p.text),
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

/// The actions at the right of the top bar of the four tab screens and
/// their child pages: alerts and the account button (opens Profile). The
/// theme is changed in Profile only. The pushed top-level pages (/map,
/// /predictions, /overview) do not show these actions: outside the shell
/// they could remove a report screen that still waits for its answer.
class AppTopActions extends ConsumerWidget {
  const AppTopActions({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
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
            onPressed: () {
              // RP10-9: going to the alert settings resets the Profile
              // branch. While a report is being sent that would remove the
              // report screen and lose the server's answer, so the bell
              // does nothing until the answer is there.
              if (ref.read(reportSendingProvider)) {
                return;
              }
              context.go(AppRoutes.settingsAlerts);
            },
          ),
          const SizedBox(width: AppSpace.sm),
          GlassIconButton(
            key: const Key('nav.settings'),
            icon: Icons.person_outline,
            tooltip: 'Profile and settings',
            onPressed: () {
              // The same behaviour as the Profile tab (RP10-9): from
              // another tab it returns to the Profile stack as it was;
              // on Profile a second press opens its first screen, unless
              // a report is being sent.
              final shell = StatefulNavigationShell.maybeOf(context);
              if (shell == null) {
                // A safety net: no screen outside the shell shows this
                // button. While a report is being sent the report screen
                // is kept on top, so its answer is not lost.
                context.go(
                  ref.read(reportSendingProvider)
                      ? AppRoutes.settingsReport
                      : AppRoutes.settings,
                );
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
