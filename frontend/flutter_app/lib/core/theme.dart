// The app's look (contract TF9-7), now the glass design system in
// core/theme/ (docs/ui_redesign_proposal.md). A colour is never the only
// carrier of a meaning: every level is also written as text and shown with
// an icon (UI9-1).
export 'package:causeway_traffic/core/theme/app_colors.dart';
export 'package:causeway_traffic/core/theme/app_theme.dart';

import 'package:flutter/material.dart';

/// Congestion level colours (green, yellow, orange, red; grey = unknown).
/// A level is always also written as a word and an icon (UI9-1).
Color levelColor(String? level) {
  switch (level) {
    case 'LOW':
      return const Color(0xFF2FBF71);
    case 'MODERATE':
      return const Color(0xFFF5C542);
    case 'HIGH':
      return const Color(0xFFFF8A3D);
    case 'SEVERE':
      return const Color(0xFFFF4D5E);
    default:
      return const Color(0xFF7D8BA0);
  }
}

/// The text colour on top of levelColor(level). Deep navy on every level:
/// at least 4.5:1 (WCAG AA) on all five colours, where white fails on the
/// yellow, orange, green and red.
Color onLevelColor(String? level) => const Color(0xFF07111F);

/// The icon that goes with a level, so colour is never alone.
IconData levelIcon(String? level) => switch (level) {
  'LOW' => Icons.check_circle_outline,
  'MODERATE' => Icons.remove_circle_outline,
  'HIGH' => Icons.warning_amber_rounded,
  'SEVERE' => Icons.error_outline,
  _ => Icons.help_outline,
};
