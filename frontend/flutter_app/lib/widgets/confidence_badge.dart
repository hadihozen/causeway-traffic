import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:flutter/material.dart';

/// The API's confidence level of a figure, as text in an outlined pill
/// (UI9-1). The level is the backend's calibrated word; no percentage.
class ConfidenceBadge extends StatelessWidget {
  const ConfidenceBadge({super.key, required this.level});

  final String level;

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    return Container(
      margin: const EdgeInsets.symmetric(vertical: 2),
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
      decoration: BoxDecoration(
        color: p.glassFill,
        border: Border.all(color: p.glassBorder),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          ExcludeSemantics(
            child: Icon(Icons.verified_outlined, size: 14, color: p.textMuted),
          ),
          const SizedBox(width: 5),
          Flexible(
            child: Text(
              AppTexts.confidence(level),
              softWrap: true,
              style: TextStyle(fontSize: 12.5, color: p.text),
            ),
          ),
        ],
      ),
    );
  }
}
