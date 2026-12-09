// The answer of the journey planner (docs/ui_simplify_proposal.md, sections
// 2.4, 2.4.1 and 3.4): the two checkpoints at the requested time, the total
// and the table of the four departures.
//
// Rules this file keeps:
// - Every figure comes from the API answer. Nothing is added, averaged or
//   converted here; a missing value is words, never 0 and never a dash; a
//   level is never turned into minutes.
// - A planner leg is never a measurement: it reads "Forecast" or "Usual
//   pattern".
// - The stored waits are car waits. For another vehicle no minutes and no
//   total are shown, whatever the answer holds, no "Best time" that rests on
//   car minutes is marked, and there is no link to the stored plan (its page
//   prints car minutes).
// - The caption under the table comes from `ranked_by`,
//   `plan_checkpoint_code` and `recommendation_unavailable_reason`; the two
//   notes under it are the API's own texts, unchanged. They stand in one
//   row, "About this estimate", that is folded until the user opens it.

import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/journey/checkpoint_waiting_card.dart';
import 'package:causeway_traffic/widgets/journey/total_waiting_time_card.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

/// True when the answer is for a car: only then its minutes are shown.
bool _isCar(JourneyPlan plan) => plan.travelMode == TravelModes.car;

/// True when a departure the API marks may be shown as "Best time". For a
/// vehicle other than the car a mark that rests on car minutes is never
/// shown; a mark that rests on the congestion level is (levels come from
/// camera counts of all vehicles).
bool _markAllowed(JourneyPlan plan) =>
    _isCar(plan) || plan.rankedBy == RankedByValues.congestionLevel;

/// True when the answer is for another vehicle and its order rests on car
/// minutes. The API never sends this; the screen still refuses it.
bool _rankedByCarWait(JourneyPlan plan) =>
    !_isCar(plan) && plan.rankedBy == RankedByValues.waitingTime;

/// The answer of POST /journey/plan below the form: blocks 5 to 7 of the
/// Planner screen.
///
/// Keys: `trip.noEstimate`, `trip.for`, `trip.leg.<CODE>` (with `.title`,
/// `.figure`, `.badge`, `.sub`, `.time`), `trip.total` (with `.value`,
/// `.reason`), `trip.later`, the rows `trip.dep.<n>` (with `.time`,
/// `.basis`, `.first`, `.second`, `.total` and, on the marked row, `.best`),
/// `trip.best`, and the row `trip.notes` that, once opened, holds
/// `trip.patternNote` and `trip.journeyNote`.
class JourneyPlanView extends StatelessWidget {
  const JourneyPlanView({super.key, required this.plan, required this.now});

  final JourneyPlan plan;

  /// The clock time of the screen: it decides whether a departure is
  /// "today" (Singapore date) and whether a "Forecast made" time carries
  /// its day.
  final DateTime now;

  /// True for an answer of the demonstration API: the screen then pins the
  /// demonstration notice.
  static bool isDemoAnswer(JourneyPlan plan) =>
      isSyntheticSource(plan.dataSource);

  /// The departure of the requested time (the first of the four), or null
  /// when the answer lists none.
  static JourneyDeparture? requestedDeparture(JourneyPlan plan) {
    for (final departure in plan.departures) {
      if (departure.isRequestedTime) {
        return departure;
      }
    }
    return plan.departures.isEmpty ? null : plan.departures.first;
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final requested = requestedDeparture(plan);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        if (plan.planStatus == PlanStatuses.noEstimate) ...[
          const _NoEstimateLine(),
          const SizedBox(height: AppSpace.sm),
        ],
        Text(
          AppTexts.tripFor(plan.requestedDepartureAt, now: now),
          key: const Key('trip.for'),
          softWrap: true,
          style: t.titleMedium,
        ),
        const SizedBox(height: AppSpace.sm),
        if (requested != null) ...[
          _legCards(requested),
          const SizedBox(height: AppSpace.sm),
          _total(requested),
          const SizedBox(height: AppSpace.md),
        ],
        _later(context),
      ],
    );
  }

  /// The two checkpoints at the requested time, side by side, in the order
  /// the API lists them (travel order).
  Widget _legCards(JourneyDeparture requested) {
    final synthetic = isDemoAnswer(plan);
    // Both cards are as high as the higher one.
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final (index, leg) in requested.legs.indexed) ...[
            if (index > 0) const SizedBox(width: AppSpace.md),
            Expanded(
              child: CheckpointWaitingCard(
                keyPrefix: 'trip.leg.${leg.checkpointCode}',
                data: WaitingCardData.fromPlanLeg(
                  leg,
                  travelMode: plan.travelMode,
                  estimateBasis: requested.estimateBasis,
                  synthetic: synthetic,
                  now: now,
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }

  /// The total of the requested time, as the API gives it.
  Widget _total(JourneyDeparture requested) {
    final isCar = _isCar(plan);
    return TotalWaitingTimeCard(
      keyPrefix: 'trip.total',
      minutes: isCar ? requested.totalWaitMinutes : null,
      reason:
          requested.totalUnavailableReason ??
          (isCar ? null : JourneyTotalReasons.travelModeNotModelled),
    );
  }

  /// The table of the four departures with its caption and the API's notes.
  Widget _later(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    final departures = plan.departures;
    final caption = _caption();
    // The column titles: the two checkpoints in travel order.
    final firstLegs = departures.isEmpty
        ? const <JourneyPlanLeg>[]
        : departures.first.legs;
    return GlassCard(
      key: const Key('trip.later'),
      // A little narrower at the sides: on a 320 dp phone the four cells of
      // a line need the room.
      padding: const EdgeInsets.symmetric(
        horizontal: 10,
        vertical: AppSpace.md,
      ),
      margin: EdgeInsets.zero,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(AppTexts.tripLater, softWrap: true, style: t.titleSmall),
          const SizedBox(height: AppSpace.sm),
          _DepartureCells(
            first: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(AppTexts.tripColumnTime, softWrap: true),
                Text(AppTexts.tripColumnBasis, softWrap: true),
              ],
            ),
            others: [
              _CellText(
                firstLegs.isEmpty
                    ? ''
                    : checkpointShortLabel(firstLegs[0].checkpointCode),
                textKey: const Key('trip.later.col1'),
              ),
              _CellText(
                firstLegs.length < 2
                    ? ''
                    : checkpointShortLabel(firstLegs[1].checkpointCode),
                textKey: const Key('trip.later.col2'),
              ),
              const _CellText(AppTexts.tripColumnTotal),
            ],
            style: t.labelSmall?.copyWith(color: p.textMuted, letterSpacing: 0),
          ),
          for (final (n, departure) in departures.indexed) ...[
            Divider(height: 1, thickness: 1, color: p.glassBorder),
            _row(context, n, departure),
          ],
          if (caption != null) ...[
            const SizedBox(height: AppSpace.sm),
            Text(
              caption,
              key: const Key('trip.best'),
              softWrap: true,
              style: t.bodySmall?.copyWith(fontWeight: FontWeight.w600),
            ),
          ],
          const SizedBox(height: AppSpace.xs),
          _EstimateNotes(
            // Keyed by the answer: every new answer shows the row folded.
            key: ObjectKey(plan),
            patternNote: plan.patternNote,
            journeyNote: plan.journeyTimeNote,
          ),
        ],
      ),
    );
  }

  /// The caption under the table, or null for no caption.
  String? _caption() {
    if (_rankedByCarWait(plan)) {
      // Another vehicle, and the order rests on car minutes: no departure
      // is marked, whatever the answer holds.
      return AppTexts.tripBestCaption(
        rankedBy: null,
        unavailableReason: JourneyRecommendationReasons.rankedByCarWait,
        planCheckpointCode: plan.planCheckpointCode,
      );
    }
    return AppTexts.tripBestCaption(
      rankedBy: plan.rankedBy,
      unavailableReason: plan.recommendationUnavailableReason,
      planCheckpointCode: plan.planCheckpointCode,
    );
  }

  /// One departure: its time and basis, both checkpoints and the total.
  Widget _row(BuildContext context, int n, JourneyDeparture departure) {
    final t = Theme.of(context).textTheme;
    final legs = departure.legs;
    final best = departure.isRecommended && _markAllowed(plan);
    final total = _isCar(plan) ? departure.totalWaitMinutes : null;
    return MergeSemantics(
      key: Key('trip.dep.$n'),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: AppSpace.sm),
        child: _DepartureCells(
          first: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                AppTexts.tripTime(departure.departureAt, now: now),
                key: Key('trip.dep.$n.time'),
                softWrap: true,
                style: t.bodyMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
              Text(
                AppTexts.tripBasis(departure.estimateBasis),
                key: Key('trip.dep.$n.basis'),
                softWrap: true,
              ),
              if (best) ...[
                const SizedBox(height: AppSpace.xs),
                _BestMark(key: Key('trip.dep.$n.best')),
              ],
            ],
          ),
          others: [
            _CellText(
              _legCell(legs.isEmpty ? null : legs[0]),
              textKey: Key('trip.dep.$n.first'),
            ),
            _CellText(
              _legCell(legs.length < 2 ? null : legs[1]),
              textKey: Key('trip.dep.$n.second'),
            ),
            _CellText(
              total == null ? AppTexts.notAvailable : formatMinutes(total),
              textKey: Key('trip.dep.$n.total'),
            ),
          ],
          style: t.bodySmall,
        ),
      ),
    );
  }

  /// One checkpoint of one departure: minutes if given (car only), else the
  /// level word, else "No estimate".
  String _legCell(JourneyPlanLeg? leg) {
    if (leg == null) {
      return AppTexts.cardNoEstimate;
    }
    final minutes = _isCar(plan) ? leg.predictedWaitMinutes : null;
    if (minutes != null) {
      return formatMinutes(minutes);
    }
    final level = leg.congestionLevel;
    return level == null ? AppTexts.cardNoEstimate : levelLabel(level);
  }
}

/// The API's two notes about the estimate (`pattern_note`, when there is
/// one, and `journey_time_note`), in one row that is folded at first and
/// opens in place. The texts are the API's own, word for word.
///
/// Keys: `trip.notes` (the row that is tapped) and, while it is open,
/// `trip.patternNote` and `trip.journeyNote`.
class _EstimateNotes extends StatefulWidget {
  const _EstimateNotes({
    super.key,
    required this.patternNote,
    required this.journeyNote,
  });

  final String? patternNote;
  final String journeyNote;

  @override
  State<_EstimateNotes> createState() => _EstimateNotesState();
}

class _EstimateNotesState extends State<_EstimateNotes> {
  bool _open = false;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    final patternNote = widget.patternNote;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        Semantics(
          button: true,
          expanded: _open,
          child: InkWell(
            key: const Key('trip.notes'),
            borderRadius: BorderRadius.circular(AppRadius.sm),
            onTap: () => setState(() => _open = !_open),
            child: ConstrainedBox(
              // A touch target of the usual height.
              constraints: const BoxConstraints(minHeight: 48),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      AppTexts.tripNotesTitle,
                      softWrap: true,
                      style: t.bodySmall?.copyWith(fontWeight: FontWeight.w600),
                    ),
                  ),
                  const SizedBox(width: AppSpace.sm),
                  Icon(
                    _open ? Icons.expand_less : Icons.expand_more,
                    size: 20,
                    color: p.textMuted,
                  ),
                ],
              ),
            ),
          ),
        ),
        if (_open) ...[
          if (patternNote != null) ...[
            Text(
              patternNote,
              key: const Key('trip.patternNote'),
              softWrap: true,
              style: t.bodySmall,
            ),
            const SizedBox(height: AppSpace.sm),
          ],
          Text(
            widget.journeyNote,
            key: const Key('trip.journeyNote'),
            softWrap: true,
            style: t.bodySmall,
          ),
        ],
      ],
    );
  }
}

/// The four cells of one table line: the time-and-basis cell and the three
/// value cells. Every line uses the same widths, so the values stand under
/// their column titles. The cells wrap; nothing scrolls sideways.
class _DepartureCells extends StatelessWidget {
  const _DepartureCells({
    required this.first,
    required this.others,
    required this.style,
  });

  final Widget first;
  final List<Widget> others;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    return DefaultTextStyle.merge(
      style: style,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(flex: 11, child: first),
          for (final cell in others) ...[
            const SizedBox(width: AppSpace.xs),
            Expanded(flex: 10, child: cell),
          ],
        ],
      ),
    );
  }
}

/// The text of one value cell. [textKey] is the key of the Text itself.
///
/// A text of several words wraps at its spaces. A single word (a level, a
/// short checkpoint name) is never broken in the middle: on a very narrow
/// cell it is drawn smaller instead.
class _CellText extends StatelessWidget {
  const _CellText(this.text, {this.textKey});

  final String text;
  final Key? textKey;

  @override
  Widget build(BuildContext context) {
    if (text.contains(' ')) {
      return Text(text, key: textKey, softWrap: true);
    }
    return FittedBox(
      fit: BoxFit.scaleDown,
      alignment: AlignmentDirectional.centerStart,
      child: Text(text, key: textKey, softWrap: false),
    );
  }
}

/// The mark of the departure the API recommends. It carries the words, so
/// the colour is never the only sign.
class _BestMark extends StatelessWidget {
  const _BestMark({super.key});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
      decoration: BoxDecoration(
        color: scheme.primary,
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        AppTexts.tripBestTime,
        softWrap: true,
        style: Theme.of(context).textTheme.labelSmall
            ?.copyWith(color: scheme.onPrimary, fontWeight: FontWeight.w700),
      ),
    );
  }
}

/// The line of an answer with `plan_status` `no_estimate`: nothing was
/// stored. The levels that exist are still shown below it.
class _NoEstimateLine extends StatelessWidget {
  const _NoEstimateLine();

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(Icons.info_outline, size: 18, color: p.textMuted),
        const SizedBox(width: AppSpace.sm),
        Expanded(
          child: Text(
            AppTexts.tripNoEstimate,
            key: const Key('trip.noEstimate'),
            softWrap: true,
            style: Theme.of(context).textTheme.bodyMedium,
          ),
        ),
      ],
    );
  }
}

/// The links under the answer (block 8 of the Planner screen).
///
/// With a stored car plan: "Full details" opens the stored plan. With a
/// stored plan of another vehicle: no such link (the stored plan page prints
/// car minutes); the line "Saved in My plans as a car plan." stands in its
/// place. "Compare both crossings" is always there, also when [plan] is
/// null (no answer on screen).
///
/// Keys: `trip.details`, `trip.savedAsCar`, `trip.compare`.
class JourneyPlanLinks extends StatelessWidget {
  const JourneyPlanLinks({super.key, required this.plan});

  /// The answer on screen, or null.
  final JourneyPlan? plan;

  @override
  Widget build(BuildContext context) {
    final shown = plan;
    final planId = shown?.planId;
    final isCar = shown != null && _isCar(shown);
    return Wrap(
      spacing: AppSpace.sm,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        if (planId != null && isCar)
          TextButton(
            key: const Key('trip.details'),
            onPressed: () => context.push(AppRoutes.plan(planId)),
            child: const Text(AppTexts.tripDetails),
          ),
        if (planId != null && !isCar)
          Text(
            AppTexts.tripSavedAsCar,
            key: const Key('trip.savedAsCar'),
            softWrap: true,
            style: Theme.of(context).textTheme.bodySmall,
          ),
        TextButton(
          key: const Key('trip.compare'),
          onPressed: () => context.push(AppRoutes.plannerCompare),
          child: const Text(AppTexts.tripCompare),
        ),
      ],
    );
  }
}
