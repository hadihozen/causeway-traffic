import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/features/authentication/logout_dialog.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/health_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/providers/user_settings_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:causeway_traffic/providers/theme_mode_provider.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

// Settings (contract ST9-1 to ST9-4): the account, the display name, links
// to the travel preferences, the alerts, the waiting-time report (Phase 10,
// RP10-1) and the about page, the server the app talks to, and log out.
//
// Since the UI simplification of 9 December 2026 this screen is the Profile
// tab (title "Profile"). It also links to "Advanced analytics", the old
// analytics screen with the camera statistics.

class SettingsScreen extends ConsumerStatefulWidget {
  const SettingsScreen({super.key});

  @override
  ConsumerState<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends ConsumerState<SettingsScreen> {
  final TextEditingController _name = TextEditingController();

  /// True once the user typed in the name field; the field is then never
  /// overwritten by a profile that arrives later.
  bool _nameEdited = false;
  bool _nameFilled = false;
  bool _savingName = false;
  String? _nameLengthError;
  AppError? _nameError;
  bool _loggingOut = false;

  @override
  void initState() {
    super.initState();
    _fillName(ref.read(sessionProvider));
    // ST9-2a: after an offline start the profile is unknown; it is read
    // again here (the field is filled when it arrives).
    Future<void>.microtask(() {
      if (mounted) {
        unawaited(ref.read(sessionProvider.notifier).refreshProfile());
      }
    });
  }

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  /// Puts the profile's display name into the field once, when it is known.
  void _fillName(SessionState session) {
    if (_nameFilled || _nameEdited) return;
    final user = session is SignedIn ? session.user : null;
    if (user == null) return;
    _nameFilled = true;
    _name.text = user.displayName ?? '';
  }

  Future<void> _saveName() async {
    if (!_nameFilled && !_nameEdited) {
      // ST9-2a: the profile is unknown (offline start) and the field was
      // not edited: an empty field would clear the name on the server.
      setState(() {
        _nameLengthError =
            'Your profile has not loaded yet, so there is no name to save.';
        _nameError = null;
      });
      return;
    }
    final trimmed = _name.text.trim();
    if (trimmed.runes.length > 80) {
      setState(() {
        _nameLengthError = 'The name can have at most 80 characters.';
        _nameError = null;
      });
      return;
    }
    setState(() {
      _nameLengthError = null;
      _nameError = null;
      _savingName = true;
    });
    final UserProfile profile;
    try {
      profile = await ref
          .read(usersApiProvider)
          .updateDisplayName(trimmed.isEmpty ? null : trimmed);
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _savingName = false;
        _nameError = asAppError(error);
      });
      return;
    }
    if (!mounted) return;
    // The session keeps the saved profile, so other screens show it.
    ref.read(sessionProvider.notifier).updateProfile(profile);
    setState(() => _savingName = false);
    ScaffoldMessenger.of(context)
        .showSnackBar(const SnackBar(content: Text('Name saved.')));
  }

  Future<void> _logout(bool isGuest) async {
    final confirmed = await confirmLogout(context, isGuest: isGuest);
    if (!mounted || !confirmed) return;
    setState(() => _loggingOut = true);
    // logout() never throws: server errors are ignored and the tokens are
    // removed from the phone. The router then opens the welcome screen.
    await ref.read(sessionProvider.notifier).logout();
    if (!mounted) return;
    setState(() => _loggingOut = false);
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<SessionState>(sessionProvider, (previous, next) {
      _fillName(next);
    });
    final session = ref.watch(sessionProvider);
    final signedIn = session is SignedIn ? session : null;
    final isGuest = signedIn?.isGuest ?? false;
    final originText = ref.watch(apiConfigProvider).originText;
    final health = ref.watch(healthProvider);
    final nameError = _nameError;
    final serverMode = _serverModeText(health);
    return Scaffold(
      appBar: AppBar(
        title: const Text(AppTexts.navProfile),
        actions: const [AppTopActions()],
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
        children: [
          if (signedIn != null)
            ..._accountPart(context, signedIn.isGuest, signedIn.user),
          const SizedBox(height: 16),
          const _AppearanceSetting(),
          const SizedBox(height: 16),
          TextField(
            key: const Key('settings.displayName'),
            controller: _name,
            enabled: !_savingName,
            onChanged: (_) => _nameEdited = true,
            decoration: InputDecoration(
              labelText: 'Name to show (optional)',
              errorText: _nameLengthError,
            ),
          ),
          Align(
            alignment: Alignment.centerRight,
            child: TextButton(
              key: const Key('settings.saveName'),
              onPressed: _savingName ? null : _saveName,
              child: const Text('Save name'),
            ),
          ),
          if (nameError != null)
            Text(
              nameError.userMessage,
              key: const Key('settings.nameError'),
              softWrap: true,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          const Divider(),
          ListTile(
            key: const Key('settings.preferences'),
            leading: const Icon(Icons.tune),
            title: const Text('Travel preferences'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push(AppRoutes.settingsPreferences),
          ),
          ListTile(
            key: const Key('settings.alerts'),
            leading: const Icon(Icons.notifications_outlined),
            title: const Text('Alerts'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push(AppRoutes.settingsAlerts),
          ),
          // Phase 10 (contract RP10-1): the only way to the report screen.
          ListTile(
            key: const Key('settings.report'),
            leading: const Icon(Icons.timer_outlined),
            title: const Text('Report a waiting time'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push(AppRoutes.settingsReport),
          ),
          // The old analytics screen: the only place where the mean
          // congestion score can still be read.
          ListTile(
            key: const Key('settings.advancedAnalytics'),
            leading: const Icon(Icons.query_stats_outlined),
            title: const Text(AppTexts.advancedAnalyticsTitle),
            subtitle: const Text(AppTexts.advancedAnalyticsSubtitle),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push(AppRoutes.settingsAdvancedAnalytics),
          ),
          ListTile(
            key: const Key('settings.about'),
            leading: const Icon(Icons.info_outline),
            title: const Text('About and data sources'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push(AppRoutes.settingsAbout),
          ),
          const Divider(),
          Text(
            'Server: $originText',
            key: const Key('settings.server'),
            softWrap: true,
          ),
          // The '?' leaves the line out when there is nothing to show.
          ?serverMode,
          const SizedBox(height: 24),
          FilledButton(
            key: const Key('settings.logout'),
            onPressed: (signedIn == null || _loggingOut)
                ? null
                : () => _logout(isGuest),
            child: const Text('Log out'),
          ),
        ],
      ),
    );
  }

  List<Widget> _accountPart(
    BuildContext context,
    bool isGuest,
    UserProfile? user,
  ) {
    if (isGuest) {
      return [
        const Text('Guest account', key: Key('settings.accountKind')),
        const SizedBox(height: 8),
        const Text(AppTexts.guestLimits, softWrap: true),
        const SizedBox(height: 12),
        FilledButton(
          key: const Key('settings.upgrade'),
          onPressed: () => context.push(AppRoutes.register),
          child: const Text('Create an account (keeps your data)'),
        ),
      ];
    }
    final email = user?.email;
    return [
      Text(
        email == null ? 'Signed in' : 'Signed in as $email',
        key: const Key('settings.accountKind'),
        softWrap: true,
      ),
    ];
  }

  /// The server mode from GET /health; nothing while it loads. The value of
  /// a failed load is never shown (PV9-5).
  Widget? _serverModeText(AsyncValue<HealthInfo> health) {
    const key = Key('settings.serverMode');
    if (health.hasError && !health.isLoading) {
      // healthProvider is not retried by itself (PV9-2), so the user can
      // ask again once the server is back (integration note I9-3).
      return Row(
        children: [
          const Expanded(child: Text('Server not reachable.', key: key)),
          TextButton(
            key: const Key('settings.serverRetry'),
            onPressed: () => ref.invalidate(healthProvider),
            child: const Text('Check again'),
          ),
        ],
      );
    }
    if (health.hasValue && !health.hasError) {
      final info = health.value!;
      return Text(
        info.demoMode
            ? 'Server mode: demonstration (synthetic data)'
            : 'Server mode: ${info.appEnv}',
        key: key,
        softWrap: true,
      );
    }
    return null;
  }
}

/// Appearance: follow the phone, always dark, or always light.
class _AppearanceSetting extends ConsumerWidget {
  const _AppearanceSetting();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final mode = ref.watch(themeModeProvider);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Appearance', style: Theme.of(context).textTheme.titleSmall),
        const SizedBox(height: 8),
        SegmentedButton<ThemeMode>(
          key: const Key('settings.theme'),
          showSelectedIcon: false,
          segments: const [
            ButtonSegment(
              value: ThemeMode.system,
              icon: Icon(Icons.phone_android_outlined),
              label: Text('System'),
            ),
            ButtonSegment(
              value: ThemeMode.dark,
              icon: Icon(Icons.dark_mode_outlined),
              label: Text('Dark'),
            ),
            ButtonSegment(
              value: ThemeMode.light,
              icon: Icon(Icons.light_mode_outlined),
              label: Text('Light'),
            ),
          ],
          selected: {mode},
          onSelectionChanged: (s) =>
              ref.read(themeModeProvider.notifier).set(s.first),
        ),
      ],
    );
  }
}
