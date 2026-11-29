import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:flutter/material.dart';

/// A congestion level as a coloured box WITH its text, so the colour is
/// never the only carrier of the meaning (UI9-1).
class LevelChip extends StatelessWidget {
  const LevelChip({super.key, required this.level});

  final String? level;

  @override
  Widget build(BuildContext context) {
    final text = AppTexts.levelChip(level);
    return Semantics(
      label: text,
      excludeSemantics: true,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
        decoration: BoxDecoration(
          color: levelColor(level),
          borderRadius: BorderRadius.circular(16),
        ),
        child: Text(
          text,
          softWrap: true,
          style: TextStyle(
            color: onLevelColor(level),
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
    );
  }
}
