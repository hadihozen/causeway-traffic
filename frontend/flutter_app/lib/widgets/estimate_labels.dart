import 'package:causeway_traffic/core/texts.dart';
import 'package:flutter/material.dart';

/// An icon followed by one text that wraps. Works inside a bounded column
/// and, without wrapping, inside an unbounded row.
class IconTextLine extends StatelessWidget {
  const IconTextLine({
    super.key,
    required this.icon,
    required this.text,
    this.color,
    this.style,
  });

  final IconData icon;
  final String text;
  final Color? color;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final label = Text(text, softWrap: true, style: style);
        return Row(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, size: 18, color: color),
            const SizedBox(width: 6),
            if (constraints.hasBoundedWidth) Flexible(child: label) else label,
          ],
        );
      },
    );
  }
}

/// The label of a value copied from the Singapore checkpoint for a
/// Malaysian checkpoint without cameras. Call sites pass the API field as it
/// is (never `?? ''`).
class PairedEstimateLabel extends StatelessWidget {
  const PairedEstimateLabel({super.key, required this.sourceCheckpoint});

  final String? sourceCheckpoint;

  @override
  Widget build(BuildContext context) {
    final source = sourceCheckpoint;
    final text = (source == null || source.isEmpty)
        ? AppTexts.pairedEstimateNoSource
        : AppTexts.pairedEstimate(source);
    return IconTextLine(icon: Icons.link, text: text);
  }
}

/// The label of a level that comes from the provisional detector
/// thresholds.
class ProvisionalLabel extends StatelessWidget {
  const ProvisionalLabel({super.key});

  @override
  Widget build(BuildContext context) {
    return const IconTextLine(
      icon: Icons.info_outline,
      text: AppTexts.provisionalLevel,
    );
  }
}

/// The label of a plan built from past traffic patterns, with the API's
/// pattern note when it gives one.
class PatternLabel extends StatelessWidget {
  const PatternLabel({super.key, this.patternNote});

  final String? patternNote;

  @override
  Widget build(BuildContext context) {
    final note = patternNote;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        const IconTextLine(icon: Icons.history, text: AppTexts.patternBased),
        if (note != null) Text(note, softWrap: true),
      ],
    );
  }
}
