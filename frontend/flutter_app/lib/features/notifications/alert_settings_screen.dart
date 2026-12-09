import 'dart:async';

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/features/notifications/permission_flow.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/providers/user_settings_providers.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

// The alert switches (contract ST9-5 to ST9-8, NT9-2, NT9-3). They are read
// from and saved to the server (GET/PUT /users/notification-settings); the
// app keeps no copy. Alerts are local notifications raised by the app only
// while Home is open (NT9-6); the limits are shown on this screen.

/// The four switches of the screen.
enum _AlertSwitch { highCongestion, waitThreshold, weather, holiday }

const String _thresholdMessage =
    'Enter a whole number of minutes from 1 to 600.';

class AlertSettingsScreen extends ConsumerStatefulWidget {
  const AlertSettingsScreen({super.key});

  @override
  ConsumerState<AlertSettingsScreen> createState() =>
      _AlertSettingsScreenState();
}

class _AlertSettingsScreenState extends ConsumerState<AlertSettingsScreen>
    with WidgetsBindingObserver {
  final TextEditingController _threshold = TextEditingController();

  bool _highCongestion = false;
  bool _waitThreshold = false;
  bool _weather = false;
  bool _holiday = false;

  /// True once the controls were filled from the server's answer. The
  /// user's changes are never overwritten after that.
  bool _prefilled = false;

  /// Whether Android allows notifications; null until known.
  bool? _permitted;

  /// True after the user turned a switch on and the permission was refused.
  bool _blocked = false;

  /// True while the permission question is open.
  bool _asking = false;
  bool _saving = false;
  String? _thresholdError;
  AppError? _saveError;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(_checkPermission());
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _threshold.dispose();
    super.dispose();
  }

  /// ST9-7a: the user may allow notifications in the phone's settings and
  /// come back; the permission line is checked again then.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && !_asking) {
      unawaited(_checkPermission());
    }
  }

  Future<void> _checkPermission() async {
    bool permitted;
    try {
      permitted = await ref.read(localNotifierProvider).isPermitted();
    } catch (_) {
      permitted = false;
    }
    if (!mounted) return;
    setState(() {
      _permitted = permitted;
      if (permitted) {
        _blocked = false;
      }
    });
  }

  /// Fills the controls once. Called in build before the controls exist, so
  /// setting the text of the threshold field here notifies no widget.
  void _prefill(NotificationSettings value) {
    if (_prefilled) return;
    _prefilled = true;
    _highCongestion = value.highCongestionEnabled;
    _waitThreshold = value.waitThresholdEnabled;
    _weather = value.weatherEnabled;
    _holiday = value.holidaySurgeEnabled;
    final minutes = value.waitThresholdMinutes;
    _threshold.text = minutes == null ? '' : '$minutes';
  }

  void _set(_AlertSwitch which, bool on) {
    switch (which) {
      case _AlertSwitch.highCongestion:
        _highCongestion = on;
      case _AlertSwitch.waitThreshold:
        _waitThreshold = on;
      case _AlertSwitch.weather:
        _weather = on;
      case _AlertSwitch.holiday:
        _holiday = on;
    }
  }

  /// Turning a switch on first asks for the notification permission; it is
  /// saved only by Save. Turning a switch off asks nothing (ST9-7).
  Future<void> _onSwitch(_AlertSwitch which, bool on) async {
    if (!on) {
      setState(() => _set(which, false));
      return;
    }
    setState(() => _asking = true);
    final allowed = await ensureNotificationPermission(
      ref.read(localNotifierProvider),
    );
    if (!mounted) return;
    setState(() {
      _asking = false;
      if (allowed) {
        _permitted = true;
        _blocked = false;
        _set(which, true);
      } else {
        _permitted = false;
        _blocked = true;
      }
    });
  }

  Future<void> _save() async {
    final text = _threshold.text.trim();
    int? minutes;
    var valid = true;
    if (text.isNotEmpty) {
      minutes = int.tryParse(text);
      if (minutes == null || minutes < 1 || minutes > 600) {
        valid = false;
      }
    }
    if (_waitThreshold && minutes == null) {
      valid = false;
    }
    if (!valid) {
      setState(() {
        _thresholdError = _thresholdMessage;
        _saveError = null;
      });
      return;
    }
    setState(() {
      _thresholdError = null;
      _saveError = null;
      _saving = true;
    });
    // A switched-off wait alert keeps its number.
    final value = NotificationSettings(
      highCongestionEnabled: _highCongestion,
      waitThresholdEnabled: _waitThreshold,
      waitThresholdMinutes: minutes,
      weatherEnabled: _weather,
      holidaySurgeEnabled: _holiday,
      updatedAt: null,
    );
    try {
      await ref.read(notificationSettingsProvider.notifier).save(value);
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _saveError = asAppError(error);
      });
      return;
    }
    if (!mounted) return;
    setState(() => _saving = false);
    ScaffoldMessenger.of(context)
        .showSnackBar(const SnackBar(content: Text('Alert settings saved.')));
  }

  @override
  Widget build(BuildContext context) {
    final settings = ref.watch(notificationSettingsProvider);
    final List<Widget> content;
    if (settings.hasError && !settings.isLoading) {
      content = [
        ErrorState(
          error: asAppError(settings.error!),
          onRetry: () => ref.invalidate(notificationSettingsProvider),
        ),
      ];
    } else if (settings.hasValue && !settings.hasError) {
      _prefill(settings.value!);
      content = _controls(context);
    } else {
      content = const [LoadingState()];
    }
    final permitted = _permitted;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Alerts'),
        actions: const [AppTopActions()],
      ),
      body: ListView(
        padding: const EdgeInsets.symmetric(vertical: 16),
        children: [
          if (permitted != null)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16),
              child: Text(
                permitted
                    ? 'Notifications on this phone: allowed'
                    : 'Notifications on this phone: not allowed yet',
                key: const Key('alerts.permission'),
                softWrap: true,
              ),
            ),
          // At the top, so it is seen right after the refused permission.
          if (_blocked)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
              child: Text(
                AppTexts.permissionBlocked,
                key: const Key('alerts.blocked'),
                softWrap: true,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ),
          const SizedBox(height: 8),
          ...content,
        ],
      ),
    );
  }

  List<Widget> _controls(BuildContext context) {
    final busy = _asking || _saving;
    final errorColor = Theme.of(context).colorScheme.error;
    final saveError = _saveError;
    final thresholdError = _thresholdError;
    return [
      _switchTile(
        key: const Key('alerts.highCongestion'),
        which: _AlertSwitch.highCongestion,
        value: _highCongestion,
        busy: busy,
        title: 'High congestion alert',
        subtitle:
            'When the 30- or 60-minute forecast for your checkpoint is Heavy '
            'or Severe.',
      ),
      _switchTile(
        key: const Key('alerts.waitThreshold'),
        which: _AlertSwitch.waitThreshold,
        value: _waitThreshold,
        busy: busy,
        title: 'Waiting time alert',
        subtitle:
            'When the 30- or 60-minute forecast of the car waiting time at '
            'your checkpoint reaches your number. No measured waiting times '
            'exist yet, so this alert cannot fire on real data today.',
      ),
      Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16),
        child: TextField(
          key: const Key('alerts.thresholdMinutes'),
          controller: _threshold,
          enabled: !_saving,
          keyboardType: TextInputType.number,
          inputFormatters: [FilteringTextInputFormatter.digitsOnly],
          decoration: InputDecoration(
            // A label widget on two lines: the plain labelText was cut off
            // with '...' on a phone screen.
            label: const Text(
              'Alert at this waiting time or more (minutes, 1 to 600)',
              softWrap: true,
              maxLines: 2,
            ),
            error: thresholdError == null
                ? null
                : Text(
                    thresholdError,
                    key: const Key('alerts.thresholdError'),
                    softWrap: true,
                    style: TextStyle(color: errorColor),
                  ),
          ),
        ),
      ),
      const SizedBox(height: 8),
      _switchTile(
        key: const Key('alerts.weather'),
        which: _AlertSwitch.weather,
        value: _weather,
        busy: busy,
        title: 'Weather alert',
        subtitle: AppTexts.notAvailableAlert,
      ),
      _switchTile(
        key: const Key('alerts.holiday'),
        which: _AlertSwitch.holiday,
        value: _holiday,
        busy: busy,
        title: 'Holiday surge alert',
        subtitle: AppTexts.notAvailableAlert,
      ),
      Padding(
        padding: const EdgeInsets.all(16),
        child: Text(
          AppTexts.alertLimits,
          key: const Key('alerts.limits'),
          softWrap: true,
          style: Theme.of(context).textTheme.bodySmall,
        ),
      ),
      Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16),
        child: FilledButton(
          key: const Key('alerts.save'),
          onPressed: busy ? null : _save,
          child: const Text('Save'),
        ),
      ),
      if (saveError != null)
        Padding(
          padding: const EdgeInsets.all(16),
          child: Text(
            saveError.userMessage,
            key: const Key('alerts.error'),
            softWrap: true,
            style: TextStyle(color: errorColor),
          ),
        ),
    ];
  }

  Widget _switchTile({
    required Key key,
    required _AlertSwitch which,
    required bool value,
    required bool busy,
    required String title,
    required String subtitle,
  }) {
    return SwitchListTile(
      key: key,
      value: value,
      onChanged: busy ? null : (on) => _onSwitch(which, on),
      title: Text(title),
      subtitle: Text(subtitle, softWrap: true),
    );
  }
}
