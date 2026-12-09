import 'package:causeway_traffic/core/theme.dart';
import 'package:flutter/material.dart';

/// A labelled dropdown in the glass look: the label sits on the border, the
/// chosen text fills the width and the menu opens as an overlay.
///
/// The whole box opens the menu: the label, the border and the padding
/// too, not only the line of the chosen text. The box is at least 44 dp
/// high.
///
/// No text is cut. A label, a chosen value or a menu item that is wider
/// than its place (a large system font on a narrow phone) is drawn smaller
/// on one line; it is never shortened with dots.
///
/// The opened menu has the colour of a glass card on the app background
/// ([menuColorOf]) and the corners of a card ([menuRadius]), in the light
/// and in the dark theme.
///
/// No text field is built (a text field holds a `Scrollable` of its own, and
/// the main list of a screen must stay its first `Scrollable`). A value that
/// is not among [items] is shown as it is and can be replaced by a choice.
class GlassDropdown<T> extends StatefulWidget {
  const GlassDropdown({
    super.key,
    required this.label,
    required this.value,
    required this.items,
    required this.onChanged,
  });

  final String label;
  final T value;

  /// The choices: the value and the text shown for it.
  final List<(T, String)> items;
  final ValueChanged<T> onChanged;

  /// The corner radius of the opened menu: the radius of a card.
  static const double menuRadius = AppRadius.md;

  /// The space around the chosen text. It lies inside the button, so a tap
  /// on it opens the menu. Tight on the sides (the outlined border adds
  /// 4 dp of its own): two dropdowns stand side by side on a 320 dp phone
  /// and "Woodlands" must still fit.
  static const EdgeInsets buttonPadding = EdgeInsets.fromLTRB(6, 10, 0, 10);

  /// The colour of the opened menu: what a glass card looks like on the
  /// app background, as an opaque colour (a menu lies over other content,
  /// so it cannot be translucent).
  static Color menuColorOf(BuildContext context) {
    final p = AppPalette.of(context);
    return Color.alphaBlend(p.glassFill, p.background);
  }

  @override
  State<GlassDropdown<T>> createState() => _GlassDropdownState<T>();
}

class _GlassDropdownState<T> extends State<GlassDropdown<T>> {
  /// A place inside the button. A tap on the border of the box, which lies
  /// outside the button, is handed to the button from here.
  final GlobalKey _insideButton = GlobalKey();

  void _openMenu() {
    final inside = _insideButton.currentContext;
    if (inside != null) {
      Actions.maybeInvoke(inside, const ActivateIntent());
    }
  }

  /// One line that is never cut: where it is too wide it is drawn smaller.
  static Widget _oneLine(String text, {TextStyle? style}) => FittedBox(
    fit: BoxFit.scaleDown,
    alignment: AlignmentDirectional.centerStart,
    child: Text(text, maxLines: 1, softWrap: false, style: style),
  );

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    final style = Theme.of(context).textTheme.bodyLarge;
    final known = widget.items.any((item) => item.$1 == widget.value);
    return Semantics(
      label: widget.label,
      child: GestureDetector(
        // The few pixels of the box that the button does not cover (the
        // border). A tap on the button itself is taken by the button.
        behavior: HitTestBehavior.opaque,
        excludeFromSemantics: true,
        onTap: _openMenu,
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 44),
          child: InputDecorator(
            decoration: InputDecoration(
              label: _oneLine(widget.label),
              isDense: true,
              // The padding is the button's (buttonPadding), so that it
              // belongs to the tap area.
              contentPadding: EdgeInsets.zero,
            ),
            child: DropdownButtonHideUnderline(
              child: DropdownButton<T>(
                value: known ? widget.value : null,
                hint: KeyedSubtree(
                  key: _insideButton,
                  child: _oneLine('${widget.value}', style: style),
                ),
                isExpanded: true,
                isDense: true,
                padding: GlassDropdown.buttonPadding,
                style: style,
                iconSize: 18,
                iconEnabledColor: p.textMuted,
                dropdownColor: GlassDropdown.menuColorOf(context),
                borderRadius: BorderRadius.circular(GlassDropdown.menuRadius),
                items: [
                  for (final (itemValue, text) in widget.items)
                    DropdownMenuItem<T>(
                      value: itemValue,
                      child: _oneLine(text),
                    ),
                ],
                onChanged: (chosen) {
                  if (chosen != null) {
                    widget.onChanged(chosen);
                  }
                },
              ),
            ),
          ),
        ),
      ),
    );
  }
}
