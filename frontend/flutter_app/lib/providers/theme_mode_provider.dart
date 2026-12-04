import 'dart:async';

import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

/// The key of the saved theme choice in the plain key-value store. It is a
/// display setting only (system / dark / light), never personal data.
const String kThemeModeKey = 'ui.theme_mode';

/// The theme the user picked. Dark until a choice is read or made.
final themeModeProvider = NotifierProvider<ThemeModeSetting, ThemeMode>(
  ThemeModeSetting.new,
);

class ThemeModeSetting extends Notifier<ThemeMode> {
  @override
  ThemeMode build() {
    unawaited(_load());
    return ThemeMode.dark;
  }

  Future<void> _load() async {
    try {
      final saved = await ref
          .read(keyValueStoreProvider)
          .getString(kThemeModeKey);
      final mode = _parse(saved);
      if (mode != null && mode != state) state = mode;
    } catch (_) {
      // No saved choice can be read: keep the default.
    }
  }

  Future<void> set(ThemeMode mode) async {
    state = mode;
    try {
      await ref.read(keyValueStoreProvider).setString(kThemeModeKey, mode.name);
    } catch (_) {
      // The choice still applies for this run.
    }
  }

  /// Dark <-> light; from "system" it goes to the opposite of what shows.
  Future<void> toggle(Brightness shown) =>
      set(shown == Brightness.dark ? ThemeMode.light : ThemeMode.dark);

  static ThemeMode? _parse(String? text) {
    for (final m in ThemeMode.values) {
      if (m.name == text) return m;
    }
    return null;
  }
}
