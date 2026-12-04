import 'dart:ui' as ui;

import 'package:causeway_traffic/core/theme.dart';
import 'package:flutter/material.dart';

// The glass components of the design system (docs/ui_redesign_proposal.md,
// section 3). Real blur (BackdropFilter) is used only where content moves
// behind the surface (bars, map overlays, sheets); cards over the fixed
// background get the same look without the cost of a blur per card.

/// The deep-navy (or light) gradient with two soft colour glows, drawn once
/// under every route by MaterialApp.builder.
class AppBackground extends StatelessWidget {
  const AppBackground({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [p.background, Color.lerp(p.background, p.surface, 0.55)!],
        ),
      ),
      child: Stack(
        children: [
          Positioned(
            top: -140,
            right: -100,
            child: _Glow(color: p.glowA, size: 380),
          ),
          Positioned(
            bottom: -160,
            left: -120,
            child: _Glow(color: p.glowB, size: 420),
          ),
          Positioned.fill(child: child),
        ],
      ),
    );
  }
}

class _Glow extends StatelessWidget {
  const _Glow({required this.color, required this.size});

  final Color color;
  final double size;

  @override
  Widget build(BuildContext context) {
    return IgnorePointer(
      child: Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          gradient: RadialGradient(colors: [color, color.withValues(alpha: 0)]),
        ),
      ),
    );
  }
}

/// A translucent card: fill, thin border, soft shadow, radius 20. With
/// [blur] true it also blurs what is behind it (use only over moving
/// content). With [onTap] it lifts slightly on press and hover.
class GlassCard extends StatefulWidget {
  const GlassCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(AppSpace.lg),
    this.margin = const EdgeInsets.symmetric(vertical: 6),
    this.onTap,
    this.blur = false,
    this.strong = false,
    this.radius = AppRadius.md,
    this.accent,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final EdgeInsetsGeometry margin;
  final VoidCallback? onTap;
  final bool blur;

  /// A more opaque fill (bars, sheets, panels over a map).
  final bool strong;
  final double radius;

  /// An optional colour for a thin top edge (for example the level colour).
  final Color? accent;

  @override
  State<GlassCard> createState() => _GlassCardState();
}

class _GlassCardState extends State<GlassCard> {
  bool _hover = false;
  bool _pressed = false;

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    final radius = BorderRadius.circular(widget.radius);
    final tappable = widget.onTap != null;
    final lifted = tappable && (_hover || _pressed);
    final reduceMotion = MediaQuery.maybeDisableAnimationsOf(context) ?? false;

    Widget surface = AnimatedContainer(
      duration: reduceMotion ? Duration.zero : AppMotion.fast,
      decoration: BoxDecoration(
        color: widget.strong ? p.glassFillStrong : p.glassFill,
        borderRadius: radius,
        border: Border.all(
          color: lifted
              ? AppAccents.blue.withValues(alpha: 0.45)
              : p.glassBorder,
        ),
      ),
      child: Stack(
        children: [
          if (widget.accent != null)
            Positioned(
              left: 0,
              right: 0,
              top: 0,
              height: 3,
              child: ColoredBox(color: widget.accent!),
            ),
          Padding(padding: widget.padding, child: widget.child),
        ],
      ),
    );

    if (widget.blur) {
      surface = BackdropFilter(
        filter: ui.ImageFilter.blur(sigmaX: 18, sigmaY: 18),
        child: surface,
      );
    }
    surface = ClipRRect(borderRadius: radius, child: surface);

    if (tappable) {
      surface = Material(
        type: MaterialType.transparency,
        child: InkWell(
          borderRadius: radius,
          onTap: widget.onTap,
          onHover: (h) => setState(() => _hover = h),
          onHighlightChanged: (h) => setState(() => _pressed = h),
          child: surface,
        ),
      );
    }

    return Padding(
      padding: widget.margin,
      child: AnimatedScale(
        scale: _pressed && !reduceMotion ? 0.985 : 1,
        duration: AppMotion.fast,
        child: AnimatedContainer(
          duration: reduceMotion ? Duration.zero : AppMotion.base,
          curve: AppMotion.curve,
          transform: Matrix4.translationValues(0, lifted ? -2 : 0, 0),
          decoration: BoxDecoration(
            borderRadius: radius,
            boxShadow: [
              BoxShadow(
                color: p.shadow,
                blurRadius: lifted ? 36 : 28,
                offset: const Offset(0, 8),
              ),
            ],
          ),
          child: surface,
        ),
      ),
    );
  }
}

/// A section title with an optional trailing widget (for example a link).
class SectionHeader extends StatelessWidget {
  const SectionHeader({
    super.key,
    required this.title,
    this.subtitle,
    this.trailing,
    this.icon,
  });

  final String title;
  final String? subtitle;
  final Widget? trailing;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Padding(
      padding: const EdgeInsets.only(top: AppSpace.lg, bottom: AppSpace.sm),
      child: Row(
        children: [
          if (icon != null) ...[
            GradientIcon(icon: icon!),
            const SizedBox(width: AppSpace.sm),
          ],
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: t.titleMedium, softWrap: true),
                if (subtitle != null)
                  Text(subtitle!, style: t.bodySmall, softWrap: true),
              ],
            ),
          ),
          ?trailing,
        ],
      ),
    );
  }
}

/// A small icon in a gradient rounded square.
class GradientIcon extends StatelessWidget {
  const GradientIcon({super.key, required this.icon, this.size = 32});

  final IconData icon;
  final double size;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        gradient: AppAccents.primary,
        borderRadius: BorderRadius.circular(size * 0.32),
      ),
      child: Icon(icon, size: size * 0.56, color: Colors.white),
    );
  }
}

/// The primary action: a gradient button with a press animation.
class GradientButton extends StatelessWidget {
  const GradientButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.icon,
    this.expand = false,
  });

  final String label;
  final VoidCallback? onPressed;
  final IconData? icon;
  final bool expand;

  @override
  Widget build(BuildContext context) {
    final enabled = onPressed != null;
    final radius = BorderRadius.circular(AppRadius.sm);
    final content = Row(
      mainAxisSize: expand ? MainAxisSize.max : MainAxisSize.min,
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        if (icon != null) ...[
          Icon(icon, size: 20, color: Colors.white),
          const SizedBox(width: AppSpace.sm),
        ],
        Flexible(
          child: Text(
            label,
            softWrap: true,
            textAlign: TextAlign.center,
            style: const TextStyle(
              color: Colors.white,
              fontWeight: FontWeight.w600,
              fontFamily: kAppFontFamily,
            ),
          ),
        ),
      ],
    );
    return Semantics(
      button: true,
      enabled: enabled,
      child: Opacity(
        opacity: enabled ? 1 : 0.5,
        child: DecoratedBox(
          decoration: BoxDecoration(
            gradient: AppAccents.primary,
            borderRadius: radius,
            boxShadow: [
              BoxShadow(
                color: AppAccents.blue.withValues(alpha: 0.35),
                blurRadius: 18,
                offset: const Offset(0, 6),
              ),
            ],
          ),
          child: Material(
            type: MaterialType.transparency,
            child: InkWell(
              borderRadius: radius,
              onTap: onPressed,
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: 48),
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 20,
                    vertical: 12,
                  ),
                  child: content,
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// A round translucent icon button (top bar, map controls).
class GlassIconButton extends StatelessWidget {
  const GlassIconButton({
    super.key,
    required this.icon,
    required this.tooltip,
    required this.onPressed,
    this.child,
  });

  final IconData icon;
  final String tooltip;
  final VoidCallback? onPressed;

  /// Shown instead of the icon (for example an avatar letter).
  final Widget? child;

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    return Tooltip(
      message: tooltip,
      child: Material(
        color: p.glassFill,
        shape: CircleBorder(side: BorderSide(color: p.glassBorder)),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onPressed,
          child: SizedBox(
            width: 44,
            height: 44,
            child: Center(child: child ?? Icon(icon, size: 21, color: p.text)),
          ),
        ),
      ),
    );
  }
}

/// A single figure with a label (a metric tile).
class MetricTile extends StatelessWidget {
  const MetricTile({
    super.key,
    required this.label,
    required this.value,
    this.icon,
    this.caption,
  });

  final String label;
  final String value;
  final IconData? icon;
  final String? caption;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    return GlassCard(
      margin: EdgeInsets.zero,
      padding: const EdgeInsets.all(AppSpace.md + 2),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              if (icon != null) ...[
                Icon(icon, size: 16, color: p.textMuted),
                const SizedBox(width: 6),
              ],
              Expanded(
                child: Text(
                  label,
                  style: t.labelMedium?.copyWith(color: p.textMuted),
                  softWrap: true,
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Text(value, style: t.titleMedium, softWrap: true),
          if (caption != null)
            Text(caption!, style: t.bodySmall, softWrap: true),
        ],
      ),
    );
  }
}

/// A shimmering placeholder block shown while content loads.
class SkeletonBox extends StatefulWidget {
  const SkeletonBox({
    super.key,
    this.height = 16,
    this.width = double.infinity,
    this.radius = 8,
  });

  final double height;
  final double width;
  final double radius;

  @override
  State<SkeletonBox> createState() => _SkeletonBoxState();
}

class _SkeletonBoxState extends State<SkeletonBox>
    with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1200),
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final reduce = MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    if (reduce) {
      _c.stop();
    } else if (!_c.isAnimating) {
      _c.repeat(reverse: true);
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    return AnimatedBuilder(
      animation: _c,
      builder: (context, _) => Container(
        height: widget.height,
        width: widget.width,
        decoration: BoxDecoration(
          color: Color.lerp(p.glassFill, p.glassBorder, _c.value),
          borderRadius: BorderRadius.circular(widget.radius),
        ),
      ),
    );
  }
}

/// A floating message at the bottom of the screen.
void showAppToast(BuildContext context, String message, {IconData? icon}) {
  final messenger = ScaffoldMessenger.maybeOf(context);
  if (messenger == null) return;
  messenger
    ..hideCurrentSnackBar()
    ..showSnackBar(
      SnackBar(
        content: Row(
          children: [
            Icon(icon ?? Icons.info_outline, size: 20, color: AppAccents.cyan),
            const SizedBox(width: AppSpace.md),
            Expanded(child: Text(message, softWrap: true)),
          ],
        ),
      ),
    );
}

/// Lays [children] out in as many equal columns as fit [minItemWidth]
/// (one column on phones), each child at full column width.
class ResponsiveGrid extends StatelessWidget {
  const ResponsiveGrid({
    super.key,
    required this.children,
    this.minItemWidth = 340,
    this.spacing = AppSpace.md,
    this.maxColumns = 4,
  });

  final List<Widget> children;
  final double minItemWidth;
  final double spacing;
  final int maxColumns;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final width = constraints.maxWidth;
        final columns = ((width + spacing) / (minItemWidth + spacing))
            .floor()
            .clamp(1, maxColumns);
        if (columns == 1) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: children,
          );
        }
        final itemWidth = (width - spacing * (columns - 1)) / columns;
        return Wrap(
          spacing: spacing,
          crossAxisAlignment: WrapCrossAlignment.start,
          children: [
            for (final c in children) SizedBox(width: itemWidth, child: c),
          ],
        );
      },
    );
  }
}

/// A centred, width-limited page body so wide screens do not stretch text.
class PageWidth extends StatelessWidget {
  const PageWidth({super.key, required this.child, this.maxWidth = 1280});

  final Widget child;
  final double maxWidth;

  @override
  Widget build(BuildContext context) {
    return Align(
      alignment: Alignment.topCenter,
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: maxWidth),
        child: child,
      ),
    );
  }
}

/// Padding that keeps a form at most [maxWidth] wide, centred.
EdgeInsets formPadding(
  BuildContext context,
  double base, {
  double maxWidth = 520,
}) {
  final width = MediaQuery.sizeOf(context).width;
  final side = width > maxWidth + base * 2 ? (width - maxWidth) / 2 : base;
  return EdgeInsets.fromLTRB(side, base, side, base);
}
