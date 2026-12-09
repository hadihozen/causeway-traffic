import 'package:causeway_traffic/features/analytics/analytics_screen.dart';
import 'package:causeway_traffic/features/analytics/waiting_analytics_screen.dart';
import 'package:causeway_traffic/features/authentication/login_screen.dart';
import 'package:causeway_traffic/features/authentication/register_screen.dart';
import 'package:causeway_traffic/features/authentication/welcome_screen.dart';
import 'package:causeway_traffic/features/home/home_screen.dart';
import 'package:causeway_traffic/features/map/map_screen.dart';
import 'package:causeway_traffic/features/notifications/alert_settings_screen.dart';
import 'package:causeway_traffic/features/observations/report_screen.dart';
import 'package:causeway_traffic/features/onboarding/onboarding_screen.dart';
import 'package:causeway_traffic/features/overview/overview_screen.dart';
import 'package:causeway_traffic/features/planner/journey_planner_screen.dart';
import 'package:causeway_traffic/features/planner/plan_detail_screen.dart';
import 'package:causeway_traffic/features/planner/plan_history_screen.dart';
import 'package:causeway_traffic/features/planner/planner_screen.dart';
import 'package:causeway_traffic/features/predictions/predictions_screen.dart';
import 'package:causeway_traffic/features/settings/about_screen.dart';
import 'package:causeway_traffic/features/settings/settings_screen.dart';
import 'package:causeway_traffic/features/traffic/checkpoint_detail_screen.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/providers/ui_providers.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/routing/splash_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

// The navigation of the app (contract section 5). This is the only file
// that imports the feature screens (FL9-3).

/// The auth redirect (NV9-4): where a user in this session state may be.
/// Returns null to stay on `location`.
String? appRedirect(SessionState session, String location) {
  if (session is SessionUnknown) {
    return location == AppRoutes.splash ? null : AppRoutes.splash;
  }
  const open = {AppRoutes.welcome, AppRoutes.login, AppRoutes.register};
  if (session is SignedOut) {
    return open.contains(location) ? null : AppRoutes.welcome;
  }
  final signedIn = session as SignedIn;
  if (signedIn.needsOnboarding) {
    return location == AppRoutes.onboarding ? null : AppRoutes.onboarding;
  }
  if (location == AppRoutes.splash ||
      location == AppRoutes.welcome ||
      location == AppRoutes.login ||
      location == AppRoutes.onboarding) {
    return AppRoutes.home;
  }
  if (location == AppRoutes.register && !signedIn.isGuest) {
    return AppRoutes.home;
  }
  return null;
}

final routerProvider = Provider<GoRouter>((ref) {
  final router = buildRouter(ref);
  ref.onDispose(router.dispose);
  return router;
});

/// Builds the router. It runs the redirect again each time the session
/// state changes (refreshListenable).
GoRouter buildRouter(Ref ref) {
  final sessionChanges = ValueNotifier<int>(0);
  ref.listen<SessionState>(sessionProvider, (_, _) => sessionChanges.value++);
  ref.onDispose(sessionChanges.dispose);

  return GoRouter(
    initialLocation: ref.read(initialLocationProvider),
    refreshListenable: sessionChanges,
    redirect: (context, state) =>
        appRedirect(ref.read(sessionProvider), state.matchedLocation),
    errorBuilder: (context, state) => const _PageNotFound(),
    routes: [
      GoRoute(
        path: AppRoutes.splash,
        builder: (context, state) => const SplashScreen(),
      ),
      GoRoute(
        path: AppRoutes.welcome,
        builder: (context, state) => const WelcomeScreen(),
      ),
      GoRoute(
        path: AppRoutes.login,
        builder: (context, state) => const LoginScreen(),
      ),
      GoRoute(
        path: AppRoutes.register,
        builder: (context, state) => const RegisterScreen(),
      ),
      GoRoute(
        path: AppRoutes.onboarding,
        builder: (context, state) => const OnboardingScreen(),
      ),
      GoRoute(
        path: '/checkpoint/:code',
        builder: (context, state) =>
            CheckpointDetailScreen(code: state.pathParameters['code']!),
      ),
      // Three pages pushed from Home, above the shell (no bottom bar): the
      // Home tab stays below them. Their only top-bar control is the back
      // arrow.
      GoRoute(
        path: AppRoutes.map,
        builder: (context, state) => const MapScreen(),
      ),
      GoRoute(
        path: AppRoutes.predictions,
        builder: (context, state) => const PredictionsScreen(),
      ),
      GoRoute(
        path: AppRoutes.overview,
        builder: (context, state) => const OverviewScreen(),
      ),
      StatefulShellRoute.indexedStack(
        builder: (context, state, navigationShell) =>
            AppShell(navigationShell: navigationShell),
        branches: [
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: AppRoutes.home,
                builder: (context, state) => const HomeScreen(),
              ),
            ],
          ),
          // Branch 1: the waiting-time analytics of the chosen journey.
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: AppRoutes.analytics,
                builder: (context, state) => const WaitingAnalyticsScreen(),
              ),
            ],
          ),
          // Branch 2: the journey planner, with the stored plans and the
          // old planner form ("Compare both crossings") as child pages.
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: AppRoutes.planner,
                builder: (context, state) => const JourneyPlannerScreen(),
                routes: [
                  GoRoute(
                    path: 'history',
                    builder: (context, state) => const PlanHistoryScreen(),
                  ),
                  GoRoute(
                    path: 'plan/:planId',
                    builder: (context, state) => PlanDetailScreen(
                      planIdText: state.pathParameters['planId']!,
                    ),
                  ),
                  GoRoute(
                    path: 'compare',
                    builder: (context, state) => const PlannerScreen(),
                  ),
                ],
              ),
            ],
          ),
          // Branch 3 (kSettingsBranch): the Profile tab; the account
          // button of the top bar opens it too.
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: AppRoutes.settings,
                builder: (context, state) => const SettingsScreen(),
                routes: [
                  GoRoute(
                    path: 'preferences',
                    builder: (context, state) =>
                        const OnboardingScreen(editMode: true),
                  ),
                  GoRoute(
                    path: 'alerts',
                    builder: (context, state) => const AlertSettingsScreen(),
                  ),
                  GoRoute(
                    path: 'about',
                    builder: (context, state) => const AboutScreen(),
                  ),
                  // Phase 10 (contract RP10-2): the one report screen.
                  GoRoute(
                    path: 'report',
                    builder: (context, state) => const ReportScreen(),
                  ),
                  // The old analytics screen with all seven kinds.
                  GoRoute(
                    path: 'advanced-analytics',
                    builder: (context, state) => const AnalyticsScreen(),
                  ),
                ],
              ),
            ],
          ),
        ],
      ),
    ],
  );
}

/// The page of an unknown path (NV9-2).
class _PageNotFound extends StatelessWidget {
  const _PageNotFound();

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text('Page not found.'),
            const SizedBox(height: 12),
            FilledButton(
              onPressed: () => context.go(AppRoutes.home),
              child: const Text('Go to home'),
            ),
          ],
        ),
      ),
    );
  }
}
