import 'package:causeway_traffic/core/texts.dart';
import 'package:flutter/material.dart';

/// 'Label: 22 Nov 2026, 00:20 SGT', with ' (old data)' for an old answer
/// (UI9-2, UI9-7).
class TimestampLine extends StatelessWidget {
  const TimestampLine({
    super.key,
    required this.label,
    required this.time,
    this.isOld = false,
  });

  final String label;
  final DateTime time;
  final bool isOld;

  @override
  Widget build(BuildContext context) {
    final style = Theme.of(context).textTheme.bodySmall;
    return Text(
      AppTexts.timestamp(label, time, isOld: isOld),
      softWrap: true,
      style: isOld ? style?.copyWith(fontWeight: FontWeight.bold) : style,
    );
  }
}
