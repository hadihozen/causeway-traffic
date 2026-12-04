import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:flutter/material.dart';

/// A congestion level as a coloured pill WITH its word and an icon, so the
/// colour is never the only carrier of the meaning (UI9-1).
class LevelChip extends StatelessWidget {
  const LevelChip({super.key, required this.level, this.large = false});

  final String? level;

  /// A bigger pill for the main figure of a card.
  final bool large;

  @override
  Widget build(BuildContext context) {
    final text = AppTexts.levelChip(level);
    final fg = onLevelColor(level);
    return Semantics(
      label: text,
      excludeSemantics: true,
      child: Container(
        padding: EdgeInsets.symmetric(
          horizontal: large ? 14 : 10,
          vertical: large ? 7 : 4,
        ),
        decoration: BoxDecoration(
          color: levelColor(level),
          borderRadius: BorderRadius.circular(999),
          boxShadow: [
            BoxShadow(
              color: levelColor(level).withValues(alpha: 0.35),
              blurRadius: 12,
            ),
          ],
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(levelIcon(level), size: large ? 18 : 15, color: fg),
            const SizedBox(width: 6),
            Flexible(
              child: Text(
                text,
                softWrap: true,
                style: TextStyle(
                  color: fg,
                  fontWeight: FontWeight.w700,
                  fontSize: large ? 15 : 13,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
