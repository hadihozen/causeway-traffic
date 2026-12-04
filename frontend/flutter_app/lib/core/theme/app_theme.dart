import 'package:causeway_traffic/core/theme/app_colors.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

/// Spacing, radius and motion tokens (4-point grid).
abstract final class AppSpace {
  static const double xs = 4;
  static const double sm = 8;
  static const double md = 12;
  static const double lg = 16;
  static const double xl = 24;
  static const double xxl = 32;
}

abstract final class AppRadius {
  static const double sm = 12;
  static const double md = 20;
  static const double lg = 28;
}

abstract final class AppMotion {
  static const Duration fast = Duration(milliseconds: 150);
  static const Duration base = Duration(milliseconds: 250);
  static const Duration slow = Duration(milliseconds: 400);
  static const Curve curve = Curves.easeOutCubic;
}

/// Screen-width breakpoints of the responsive layout.
abstract final class AppBreakpoints {
  /// Below this: phone layout (bottom bar).
  static const double tablet = 600;

  /// From this: desktop layout (full side bar, wider grids).
  static const double desktop = 1024;
}

/// The bundled font (assets/fonts/inter, SIL OFL 1.1).
const String kAppFontFamily = 'Inter';

/// The app's theme. Dark is the default look; light uses the same tokens.
ThemeData buildAppTheme({Brightness brightness = Brightness.dark}) {
  final isDark = brightness == Brightness.dark;
  final palette = isDark ? AppPalette.dark : AppPalette.light;
  final scheme =
      ColorScheme.fromSeed(
        seedColor: AppAccents.blue,
        brightness: brightness,
      ).copyWith(
        primary: AppAccents.blue,
        onPrimary: Colors.white,
        secondary: AppAccents.cyan,
        tertiary: AppAccents.purple,
        surface: palette.surface,
        onSurface: palette.text,
        onSurfaceVariant: palette.textMuted,
        outline: palette.glassBorder,
        outlineVariant: palette.glassBorder,
        error: isDark ? const Color(0xFFFF6B78) : const Color(0xFFC62838),
      );

  final base = ThemeData(
    useMaterial3: true,
    brightness: brightness,
    colorScheme: scheme,
    fontFamily: kAppFontFamily,
  );
  final text = base.textTheme
      .apply(bodyColor: palette.text, displayColor: palette.text)
      .copyWith(
        headlineMedium: base.textTheme.headlineMedium?.copyWith(
          fontWeight: FontWeight.w700,
          letterSpacing: -0.5,
          color: palette.text,
        ),
        headlineSmall: base.textTheme.headlineSmall?.copyWith(
          fontWeight: FontWeight.w700,
          letterSpacing: -0.3,
          color: palette.text,
        ),
        titleLarge: base.textTheme.titleLarge?.copyWith(
          fontWeight: FontWeight.w600,
          color: palette.text,
        ),
        titleMedium: base.textTheme.titleMedium?.copyWith(
          fontWeight: FontWeight.w600,
          color: palette.text,
        ),
        titleSmall: base.textTheme.titleSmall?.copyWith(
          fontWeight: FontWeight.w600,
          color: palette.text,
        ),
        bodySmall: base.textTheme.bodySmall?.copyWith(color: palette.textMuted),
        labelSmall: base.textTheme.labelSmall?.copyWith(
          color: palette.textMuted,
        ),
      );

  final roundedMd = RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(AppRadius.md),
    side: BorderSide(color: palette.glassBorder),
  );

  return base.copyWith(
    // Transparent: AppBackground (drawn once under every route) shows through.
    scaffoldBackgroundColor: Colors.transparent,
    canvasColor: palette.surface,
    textTheme: text,
    extensions: [palette],
    appBarTheme: AppBarTheme(
      backgroundColor: Colors.transparent,
      surfaceTintColor: Colors.transparent,
      foregroundColor: palette.text,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleTextStyle: text.titleLarge,
      // Status bar icons that stay readable on each background.
      systemOverlayStyle: isDark
          ? SystemUiOverlayStyle.light
          : SystemUiOverlayStyle.dark,
    ),
    cardTheme: CardThemeData(
      color: palette.glassFill,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      shape: roundedMd,
      margin: const EdgeInsets.symmetric(vertical: AppSpace.sm / 2 + 2),
      clipBehavior: Clip.antiAlias,
    ),
    dividerTheme: DividerThemeData(color: palette.glassBorder, space: 24),
    listTileTheme: ListTileThemeData(
      iconColor: palette.textMuted,
      textColor: palette.text,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.sm),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: AppAccents.blue,
        foregroundColor: Colors.white,
        minimumSize: const Size(48, 48),
        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppRadius.sm),
        ),
        textStyle: const TextStyle(
          fontFamily: kAppFontFamily,
          fontWeight: FontWeight.w600,
        ),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: palette.text,
        minimumSize: const Size(48, 48),
        side: BorderSide(color: palette.glassBorder),
        backgroundColor: palette.glassFill,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppRadius.sm),
        ),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        foregroundColor: isDark ? AppAccents.cyan : AppAccents.blue,
        minimumSize: const Size(48, 44),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: palette.glassFill,
      labelStyle: TextStyle(color: palette.textMuted),
      hintStyle: TextStyle(color: palette.textMuted),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppRadius.sm),
        borderSide: BorderSide(color: palette.glassBorder),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppRadius.sm),
        borderSide: BorderSide(color: palette.glassBorder),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppRadius.sm),
        borderSide: const BorderSide(color: AppAccents.blue, width: 1.5),
      ),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: palette.glassFill,
      selectedColor: AppAccents.blue.withValues(alpha: 0.28),
      side: BorderSide(color: palette.glassBorder),
      labelStyle: TextStyle(color: palette.text, fontFamily: kAppFontFamily),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.sm),
      ),
    ),
    segmentedButtonTheme: SegmentedButtonThemeData(
      style: ButtonStyle(
        side: WidgetStatePropertyAll(BorderSide(color: palette.glassBorder)),
        backgroundColor: WidgetStateProperty.resolveWith(
          (s) => s.contains(WidgetState.selected)
              ? AppAccents.blue.withValues(alpha: 0.30)
              : palette.glassFill,
        ),
        foregroundColor: WidgetStatePropertyAll(palette.text),
      ),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: palette.surface,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
        side: BorderSide(color: palette.glassBorder),
      ),
    ),
    bottomSheetTheme: BottomSheetThemeData(
      backgroundColor: palette.surface,
      surfaceTintColor: Colors.transparent,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(AppRadius.lg)),
      ),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: palette.surface,
      contentTextStyle: TextStyle(
        color: palette.text,
        fontFamily: kAppFontFamily,
      ),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.sm),
        side: BorderSide(color: palette.glassBorder),
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: Colors.transparent,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      indicatorColor: AppAccents.blue.withValues(alpha: 0.28),
      labelTextStyle: WidgetStatePropertyAll(
        TextStyle(
          fontFamily: kAppFontFamily,
          fontSize: 11.5,
          fontWeight: FontWeight.w600,
          color: palette.text,
        ),
      ),
    ),
    navigationRailTheme: NavigationRailThemeData(
      backgroundColor: Colors.transparent,
      indicatorColor: AppAccents.blue.withValues(alpha: 0.28),
      selectedLabelTextStyle: TextStyle(
        fontFamily: kAppFontFamily,
        fontWeight: FontWeight.w600,
        color: palette.text,
      ),
      unselectedLabelTextStyle: TextStyle(
        fontFamily: kAppFontFamily,
        color: palette.textMuted,
      ),
    ),
    progressIndicatorTheme: const ProgressIndicatorThemeData(
      color: AppAccents.cyan,
    ),
    pageTransitionsTheme: const PageTransitionsTheme(
      builders: {
        TargetPlatform.android: FadeForwardsPageTransitionsBuilder(),
        TargetPlatform.iOS: FadeForwardsPageTransitionsBuilder(),
        TargetPlatform.windows: FadeForwardsPageTransitionsBuilder(),
        TargetPlatform.linux: FadeForwardsPageTransitionsBuilder(),
        TargetPlatform.macOS: FadeForwardsPageTransitionsBuilder(),
      },
    ),
  );
}
