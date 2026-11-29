import 'package:causeway_traffic/core/texts.dart';
import 'package:flutter/material.dart';

/// Every waiting time on screen (UI9-3). A null wait reads
/// 'Waiting time: not enough measured data yet...', never 0 or a dash.
class WaitText extends StatelessWidget {
  const WaitText({
    super.key,
    required this.minutes,
    this.lower,
    this.upper,
    this.unavailableReason,
  });

  final double? minutes;
  final double? lower;
  final double? upper;
  final String? unavailableReason;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          AppTexts.wait(
            minutes: minutes,
            lower: lower,
            upper: upper,
            unavailableReason: unavailableReason,
          ),
          softWrap: true,
        ),
        if (minutes != null) const Text(AppTexts.waitScope, softWrap: true),
      ],
    );
  }
}

/// The waiting-time saving of a plan, or why it is not given (WT9-2).
/// Shows nothing when the API gives neither.
class SavingText extends StatelessWidget {
  const SavingText({super.key, required this.minutes, this.unavailableReason});

  final double? minutes;
  final String? unavailableReason;

  @override
  Widget build(BuildContext context) {
    final text = AppTexts.saving(
      minutes: minutes,
      unavailableReason: unavailableReason,
    );
    if (text == null) {
      return const SizedBox.shrink();
    }
    return Text(text, softWrap: true);
  }
}
