import 'package:flutter/material.dart';

// Colour tokens of the glass design system (docs/ui_redesign_proposal.md,
// section 2). Screens read these through AppPalette.of(context), never as
// raw hex values, so dark and light mode stay in step.

/// The fixed brand accents (the same in dark and light mode).
abstract final class AppAccents {
  static const Color blue = Color(0xFF4D8DFF);
  static const Color cyan = Color(0xFF38D9E8);
  static const Color purple = Color(0xFF8B7CFF);

  /// The gradient of primary buttons, the active tab and key indicators.
  static const LinearGradient primary = LinearGradient(
    colors: [blue, purple],
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
  );
}

/// The colours that differ between dark and light mode.
@immutable
class AppPalette extends ThemeExtension<AppPalette> {
  const AppPalette({
    required this.background,
    required this.surface,
    required this.text,
    required this.textMuted,
    required this.glassFill,
    required this.glassFillStrong,
    required this.glassBorder,
    required this.shadow,
    required this.glowA,
    required this.glowB,
  });

  static const AppPalette dark = AppPalette(
    background: Color(0xFF07111F),
    surface: Color(0xFF101D30),
    text: Color(0xFFF5F7FA),
    textMuted: Color(0xFFA6B3C5),
    glassFill: Color(0x12FFFFFF), // white 7%
    glassFillStrong: Color(0xB3101D30), // surface 70%, for bars and sheets
    glassBorder: Color(0x1FFFFFFF), // white 12%
    shadow: Color(0x33000000),
    glowA: Color(0x404D8DFF),
    glowB: Color(0x338B7CFF),
  );

  static const AppPalette light = AppPalette(
    background: Color(0xFFEEF3FA),
    surface: Color(0xFFFFFFFF),
    text: Color(0xFF0B1A2E),
    textMuted: Color(0xFF4A5B72),
    glassFill: Color(0x99FFFFFF), // white 60%
    glassFillStrong: Color(0xD9FFFFFF),
    glassBorder: Color(0x260B1A2E),
    shadow: Color(0x1A0B1A2E),
    glowA: Color(0x334D8DFF),
    glowB: Color(0x2638D9E8),
  );

  final Color background;
  final Color surface;
  final Color text;
  final Color textMuted;
  final Color glassFill;
  final Color glassFillStrong;
  final Color glassBorder;
  final Color shadow;
  final Color glowA;
  final Color glowB;

  /// The palette of the current theme (dark when none is set).
  static AppPalette of(BuildContext context) =>
      Theme.of(context).extension<AppPalette>() ?? dark;

  @override
  AppPalette copyWith() => this;

  @override
  AppPalette lerp(ThemeExtension<AppPalette>? other, double t) {
    if (other is! AppPalette) return this;
    Color l(Color a, Color b) => Color.lerp(a, b, t)!;
    return AppPalette(
      background: l(background, other.background),
      surface: l(surface, other.surface),
      text: l(text, other.text),
      textMuted: l(textMuted, other.textMuted),
      glassFill: l(glassFill, other.glassFill),
      glassFillStrong: l(glassFillStrong, other.glassFillStrong),
      glassBorder: l(glassBorder, other.glassBorder),
      shadow: l(shadow, other.shadow),
      glowA: l(glowA, other.glowA),
      glowB: l(glowB, other.glowB),
    );
  }
}
