import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:flutter/material.dart';

/// The total waiting time of both checkpoints (docs/ui_simplify_proposal.md,
/// section 2.2.2). The total comes from the API: the app adds nothing. When
/// the API gives no total the card reads "Not available" with the reason,
/// never 0.
///
/// The card never says "journey time": the drive between the checkpoints is
/// not estimated.
///
/// Keys: [keyPrefix] on the card (for example `home.total`) and, inside it,
/// `.value` and `.reason`. Do not pass a second `key` with the same text.
class TotalWaitingTimeCard extends StatelessWidget {
  const TotalWaitingTimeCard({
    super.key,
    required this.keyPrefix,
    required this.minutes,
    required this.reason,
  });

  final String keyPrefix;

  /// `total_wait_minutes` of the API; null when no total is given.
  final double? minutes;

  /// `total_unavailable_reason` of the API; null exactly when the total is
  /// given.
  final String? reason;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final total = minutes;
    final card = GlassCard(
      padding: const EdgeInsets.all(AppSpace.md),
      margin: EdgeInsets.zero,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(AppTexts.totalTitle, softWrap: true, style: t.titleSmall),
          Text(
            total == null ? AppTexts.notAvailable : formatMinutes(total),
            key: Key('$keyPrefix.value'),
            softWrap: true,
            style: t.titleLarge?.copyWith(fontWeight: FontWeight.w700),
          ),
          Text(
            total == null
                ? AppTexts.totalReason(reason)
                : AppTexts.totalBothCheckpoints,
            key: Key('$keyPrefix.reason'),
            // The reason is never cut: it says why there is no total.
            softWrap: true,
            style: t.bodySmall,
          ),
        ],
      ),
    );
    // The card carries the key keyPrefix exactly once.
    return key == Key(keyPrefix)
        ? card
        : KeyedSubtree(key: Key(keyPrefix), child: card);
  }
}
