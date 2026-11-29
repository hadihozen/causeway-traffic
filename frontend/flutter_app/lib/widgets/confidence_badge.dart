import 'package:causeway_traffic/core/texts.dart';
import 'package:flutter/material.dart';

/// The API's confidence level of a figure, as text in an outlined box
/// (UI9-1).
class ConfidenceBadge extends StatelessWidget {
  const ConfidenceBadge({super.key, required this.level});

  final String level;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        border: Border.all(color: colors.outline),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Text(AppTexts.confidence(level), softWrap: true),
    );
  }
}
