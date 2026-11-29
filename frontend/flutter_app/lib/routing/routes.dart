/// Every path of the app (contract NV9-1). Paths are case-sensitive.
abstract final class AppRoutes {
  static const String splash = '/splash';
  static const String welcome = '/welcome';
  static const String login = '/login';
  static const String register = '/register';
  static const String onboarding = '/onboarding';
  static const String home = '/home';
  static const String map = '/map';
  static const String planner = '/planner';
  static const String plannerHistory = '/planner/history';
  static const String analytics = '/analytics';
  static const String settings = '/settings';
  static const String settingsPreferences = '/settings/preferences';
  static const String settingsAlerts = '/settings/alerts';
  static const String settingsAbout = '/settings/about';
  static const String settingsReport = '/settings/report';
  static String checkpoint(String code) => '/checkpoint/$code';
  static String plan(int planId) => '/planner/plan/$planId';
}
