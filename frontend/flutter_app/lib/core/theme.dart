import 'package:flutter/material.dart';

// The app's look (contract TF9-7). A colour is never the only carrier of a
// meaning: every level is also written as text (UI9-1).

/// Material 3 theme with a teal seed colour.
ThemeData buildAppTheme() => ThemeData(
  useMaterial3: true,
  colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF00695C)),
);

/// The background colour of a congestion level.
Color levelColor(String? level) {
  switch (level) {
    case 'LOW':
      return const Color(0xFF2E7D32);
    case 'MODERATE':
      return const Color(0xFFF9A825);
    case 'HIGH':
      return const Color(0xFFEF6C00);
    case 'SEVERE':
      return const Color(0xFFC62828);
    default:
      return const Color(0xFF757575);
  }
}

/// The text colour on top of levelColor(level).
Color onLevelColor(String? level) =>
    level == 'MODERATE' ? Colors.black : Colors.white;
