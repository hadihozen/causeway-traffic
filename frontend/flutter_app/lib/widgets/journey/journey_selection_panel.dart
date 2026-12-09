import 'package:causeway_traffic/core/journey.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/widgets/glass/glass_dropdown.dart';
import 'package:flutter/material.dart';

/// The journey selection of Home, Planner and the "Change" sheet of
/// Analytics (docs/ui_simplify_proposal.md, section 2.1).
///
/// Expanded: four dropdowns in three rows (vehicle; direction; the two
/// checkpoints side by side) and, when the screen gives [actionLabel], one
/// button. Folded: one line that names the journey, with a "Change" button.
///
/// The panel holds no state. [value] is the screen's DRAFT; every choice is
/// handed to [onChanged]. The screen writes the draft to the shared
/// selection only when its button is pressed. The two checkpoint dropdowns
/// are one value, the crossing: choosing Woodlands sets BSI, choosing KSAB
/// sets Tuas, and so on.
///
/// The panel draws no card of its own. The screen puts it into its own card
/// (for example with the key `home.selection`).
class JourneySelectionPanel extends StatelessWidget {
  const JourneySelectionPanel({
    super.key,
    required this.value,
    required this.onChanged,
    required this.folded,
    this.onChange,
    this.actionLabel,
    this.onAction,
    this.busy = false,
  });

  /// The draft shown in the dropdowns (or named by the folded line).
  final JourneySelection value;
  final ValueChanged<JourneySelection> onChanged;

  /// True: the one-line summary with "Change".
  final bool folded;

  /// The "Change" button of the folded line. Null hides the button.
  final VoidCallback? onChange;

  /// The text of the button under the dropdowns. Null: no button.
  final String? actionLabel;
  final VoidCallback? onAction;

  /// A load is running: the button is disabled and shows a small spinner.
  final bool busy;

  @override
  Widget build(BuildContext context) =>
      folded ? _foldedLine(context) : _expanded(context);

  Widget _foldedLine(BuildContext context) {
    final change = onChange;
    return ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 44),
      child: Row(
        children: [
          Expanded(
            child: Text(
              AppTexts.journeySummary(
                travelMode: value.travelMode,
                direction: value.direction,
                crossing: value.crossing,
              ),
              key: const Key('journey.summary'),
              softWrap: true,
              style: Theme.of(context).textTheme.bodyMedium,
            ),
          ),
          if (change != null)
            TextButton(
              key: const Key('journey.change'),
              // The line stays 44 dp high: the button is as high as the line.
              style: TextButton.styleFrom(
                minimumSize: const Size(0, 44),
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              ),
              onPressed: change,
              child: const Text(AppTexts.journeyChange),
            ),
        ],
      ),
    );
  }

  Widget _expanded(BuildContext context) {
    final label = actionLabel;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        GlassDropdown<String>(
          key: const Key('journey.mode'),
          label: AppTexts.journeyVehicle,
          value: value.travelMode,
          items: [
            for (final mode in kJourneyTravelModes)
              (mode, travelModeLabel(mode)),
          ],
          onChanged: (mode) => onChanged(value.copyWith(travelMode: mode)),
        ),
        const SizedBox(height: AppSpace.md),
        GlassDropdown<String>(
          key: const Key('journey.direction'),
          label: AppTexts.journeyDirection,
          value: value.direction,
          items: [
            for (final direction in Directions.all)
              (direction, directionLabel(direction)),
          ],
          onChanged: (direction) =>
              onChanged(value.copyWith(direction: direction)),
        ),
        const SizedBox(height: AppSpace.md),
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: GlassDropdown<String>(
                key: const Key('journey.sg'),
                label: AppTexts.journeySgSide,
                value: sgCheckpointOf(value.crossing),
                items: [
                  for (final code in kSgCheckpointCodes)
                    (code, checkpointShortLabel(code)),
                ],
                onChanged: _chooseCheckpoint,
              ),
            ),
            const SizedBox(width: AppSpace.sm),
            Expanded(
              child: GlassDropdown<String>(
                key: const Key('journey.my'),
                label: AppTexts.journeyMySide,
                value: myCheckpointOf(value.crossing),
                items: [
                  for (final code in kMyCheckpointCodes)
                    (code, checkpointShortLabel(code)),
                ],
                onChanged: _chooseCheckpoint,
              ),
            ),
          ],
        ),
        if (label != null) ...[
          const SizedBox(height: AppSpace.md),
          FilledButton(
            key: const Key('journey.check'),
            // Never dead: with an unchanged draft the screen reloads. Only a
            // running load disables it.
            onPressed: busy ? null : onAction,
            child: Row(
              mainAxisSize: MainAxisSize.min,
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                if (busy) ...[
                  const SizedBox(
                    key: Key('journey.check.busy'),
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  ),
                  const SizedBox(width: AppSpace.sm),
                ],
                Flexible(
                  child: Text(
                    label,
                    softWrap: true,
                    textAlign: TextAlign.center,
                  ),
                ),
              ],
            ),
          ),
        ],
      ],
    );
  }

  /// One checkpoint was chosen: the crossing changes, and with it the
  /// checkpoint of the other side.
  void _chooseCheckpoint(String code) =>
      onChanged(value.copyWith(crossing: crossingOfCheckpoint(code)));
}
