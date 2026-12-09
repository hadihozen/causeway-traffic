/// Every path of the app (contract NV9-1). Paths are case-sensitive.
abstract final class AppRoutes {
  static const String splash = '/splash';
  static const String welcome = '/welcome';
  static const String login = '/login';
  static const String register = '/register';
  static const String onboarding = '/onboarding';
  static const String home = '/home';

  /// The Live traffic page, pushed from Home (the path is kept from the old
  /// Map tab).
  static const String map = '/map';

  /// The detailed predictions page, pushed from Home.
  static const String predictions = '/predictions';

  /// The old dashboard with all four checkpoints, pushed from Home.
  static const String overview = '/overview';
  static const String planner = '/planner';
  static const String plannerHistory = '/planner/history';

  /// The old planner form (compare Woodlands and Tuas), under the Planner tab.
  static const String plannerCompare = '/planner/compare';
  static const String analytics = '/analytics';
  static const String settings = '/settings';
  static const String settingsPreferences = '/settings/preferences';
  static const String settingsAlerts = '/settings/alerts';
  static const String settingsAbout = '/settings/about';
  static const String settingsReport = '/settings/report';

  /// The old analytics screen with all seven kinds, under the Profile tab.
  static const String settingsAdvancedAnalytics =
      '/settings/advanced-analytics';
  static String checkpoint(String code) => '/checkpoint/$code';
  static String plan(int planId) => '/planner/plan/$planId';
}
