// One planner answer, as the planner screen and the plan detail screen show
// it (contract PL9-5 to PL9-7).
//
// The app shows the API's answer as it is: its order, its rank, its texts.
// It never re-ranks the options, never works out a figure of its own and
// never shows a total journey time (the planner does not estimate one).
//
// The demonstration notice (UI9-6): since 25 November 2026 the two screens
// keep the notice fixed under their title bar (PinnedDemoNotice) and switch
// the one inside this view off (showDemoBanner: false). Both use
// PlanAnswerView.isDemoAnswer, so the rule lives in one place. The view
// still shows the notice by default: a new screen that forgets to pin it
// does not lose it.

import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:causeway_traffic/widgets/attribution_footer.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/confidence_badge.dart';
import 'package:causeway_traffic/widgets/estimate_labels.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:causeway_traffic/widgets/wait_text.dart';
import 'package:flutter/material.dart';

/// Shows one answer of POST /planner/recommend or GET /planner/{id}.
///
/// It is a plain Column with no scrolling of its own, so the screen that
/// uses it puts it inside its list.
class PlanAnswerView extends StatelessWidget {
  const PlanAnswerView({
    super.key,
    required this.answer,
    this.receivedAt,
    this.showDemoBanner = true,
  });

  final PlanAnswer answer;

  /// When the app received this answer (device clock). Null for a stored
  /// plan read back from the server.
  final DateTime? receivedAt;

  /// False when the screen shows the demonstration notice itself, fixed
  /// under its title bar: the view then builds no notice of its own.
  final bool showDemoBanner;

  /// True when [answer] is demonstration data: it has a notice or its data
  /// source is synthetic (UI9-6).
  static bool isDemoAnswer(PlanAnswer answer) =>
      answer.notice != null || isSyntheticSource(answer.dataSource);

  /// True when the answer is shown like a "no estimate" answer. An unknown
  /// status counts as "no estimate" when there is no recommendation.
  bool get _showsNoEstimate {
    if (answer.status == PlanStatuses.noEstimate) {
      return true;
    }
    if (answer.status == PlanStatuses.ok) {
      return false;
    }
    return answer.recommendation == null;
  }

  @override
  Widget build(BuildContext context) {
    final showsNotice = showDemoBanner && isDemoAnswer(answer);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        if (showsNotice) DemoBanner(notice: answer.notice),
        if (showsNotice) const SizedBox(height: 8),
        ...(_showsNoEstimate ? _noEstimateParts(context) : _okParts(context)),
        // The levels and patterns come from LTA camera rows; pattern day
        // types use the public-holiday calendar (PL9-11).
        const AttributionFooter(
          sources: [Attribution.lta, Attribution.holidays],
        ),
      ],
    );
  }

  List<Widget> _noEstimateParts(BuildContext context) {
    final received = receivedAt;
    return [
      Text(
        AppTexts.noEstimateTitle,
        key: const Key('plan.noEstimate'),
        softWrap: true,
        style: Theme.of(context).textTheme.titleLarge,
      ),
      const SizedBox(height: 4),
      const Text(AppTexts.noEstimateNormal, softWrap: true),
      const SizedBox(height: 8),
      if (received != null)
        TimestampLine(label: 'Answer received', time: received),
      TimestampLine(
        label: 'Arriving at the checkpoint',
        time: answer.requestedDepartureAt,
      ),
      const SizedBox(height: 8),
      ..._explanationParts(),
      const SizedBox(height: 12),
      ..._optionParts(context),
      const SizedBox(height: 8),
      _JourneyNote(text: answer.journeyTimeNote),
    ];
  }

  List<Widget> _okParts(BuildContext context) {
    final planId = answer.planId;
    final createdAt = answer.createdAt;
    final recommendation = answer.recommendation;
    final rankedBy = answer.rankedBy;
    final patternNote = answer.patternNote;
    // PL9-7a: the API sends pattern_note when ANY usable option is
    // pattern-based. The card shows it for a pattern recommendation;
    // otherwise it is shown once above the compared options.
    final showsNoteAboveOptions =
        patternNote != null &&
        recommendation?.estimateBasis != EstimateBases.historicalPattern;
    return [
      if (planId != null)
        Text(
          'Plan number $planId',
          key: const Key('plan.number'),
          softWrap: true,
          style: Theme.of(context).textTheme.titleMedium,
        ),
      if (createdAt != null)
        TimestampLine(label: 'Plan stored', time: createdAt),
      const SizedBox(height: 8),
      if (recommendation != null)
        _RecommendationCard(answer: answer, recommendation: recommendation),
      const SizedBox(height: 8),
      SavingText(
        key: const Key('plan.saving'),
        minutes: answer.checkpointWaitSavingMinutes,
        unavailableReason: answer.waitSavingUnavailableReason,
      ),
      if (rankedBy != null)
        Text('Options compared by: ${_rankedByText(rankedBy)}', softWrap: true),
      const SizedBox(height: 8),
      _JourneyNote(text: answer.journeyTimeNote),
      const SizedBox(height: 12),
      const _Heading(text: 'Why'),
      ..._explanationParts(),
      const SizedBox(height: 12),
      if (showsNoteAboveOptions)
        Text(
          'Some compared options are pattern-based. $patternNote',
          key: const Key('plan.patternNote'),
          softWrap: true,
        ),
      if (showsNoteAboveOptions) const SizedBox(height: 8),
      ..._optionParts(context),
    ];
  }

  /// The API's explanation, unchanged. Its clock times carry no zone
  /// (trap T2), so the note under it names the zone.
  List<Widget> _explanationParts() => [
    Text(
      answer.explanation,
      key: const Key('plan.explanation'),
      softWrap: true,
    ),
    const Text(AppTexts.explanationTimesNote, softWrap: true),
  ];

  List<Widget> _optionParts(BuildContext context) => [
    const _Heading(text: 'Compared options'),
    for (var index = 0; index < answer.alternatives.length; index++)
      _OptionRow(
        key: Key('plan.option.$index'),
        option: answer.alternatives[index],
      ),
  ];

  static String _rankedByText(String rankedBy) {
    switch (rankedBy) {
      case 'waiting_time':
        return 'waiting time';
      case 'congestion_level':
        return 'congestion level';
      default:
        return rankedBy;
    }
  }
}

/// The 'Pattern: past ...' line of a pattern-based option, or null when the
/// API did not give every number it needs (PL9-7). For a fallback cell
/// (is_fallback true) the samples come from every day type, as the API's
/// explanation says (PL9-7b).
String? _patternLine(PlanOption option) {
  final hour = option.hourOfDay;
  final samples = option.sampleCount;
  final days = option.distinctDates;
  if (hour == null || samples == null || days == null) {
    return null;
  }
  final from = hour.toString().padLeft(2, '0');
  final to = (hour + 1).toString().padLeft(2, '0');
  final which = option.isFallback == true
      ? 'days of every type'
      : dayTypeLabel(option.dayType);
  return 'Pattern: past $which, $from:00 to $to:00 '
      'SGT, $samples five-minute periods on $days days';
}

/// The extra lines of a pattern-based option: why every day type was used
/// (is_fallback) and where its wait comes from (wait_is_fallback) (PL9-7b).
List<Widget> _patternFallbackParts(PlanOption option) => [
  if (option.isFallback == true)
    Text(
      'Too few past ${dayTypeLabel(option.dayType)} were stored for this '
      'hour, so every day type was used.',
      softWrap: true,
    ),
  if (option.waitIsFallback == true && option.predictedWaitMinutes != null)
    const Text(
      'The waiting time comes from past reports on all days at this hour.',
      softWrap: true,
    ),
];

/// The time lines of a forecast-based option (PL9-6, PL9-7c). The planner
/// can use the horizon-0 row: that is the class seen in the latest complete
/// 5-minute period, not a forecast, so it is never called one.
List<Widget> _forecastTimeParts(PlanOption? option, {required bool withBasis}) {
  final generatedAt = option?.generatedAt;
  final targetTime = option?.targetTime;
  if (option?.horizonMinutes == 0) {
    return [
      const Text(
        'Based on the latest observed 5-minute period (not a forecast)',
        softWrap: true,
      ),
      if (generatedAt != null) TimestampLine(label: 'Made', time: generatedAt),
      if (targetTime != null)
        TimestampLine(label: 'Observed period', time: targetTime),
    ];
  }
  return [
    if (withBasis) const Text('Based on a stored forecast', softWrap: true),
    if (generatedAt != null)
      TimestampLine(label: 'Forecast made', time: generatedAt),
    if (targetTime != null)
      TimestampLine(label: 'Forecast for', time: targetTime),
  ];
}

/// The recommended checkpoint (PL9-6).
class _RecommendationCard extends StatelessWidget {
  const _RecommendationCard({
    required this.answer,
    required this.recommendation,
  });

  final PlanAnswer answer;
  final Recommendation recommendation;

  /// The option the API marked as recommended, if any.
  PlanOption? get _recommendedOption {
    for (final option in answer.alternatives) {
      if (option.isRecommended) {
        return option;
      }
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final r = recommendation;
    return Card(
      key: const Key('plan.recommendation'),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              'Recommended: ${r.checkpointName} (${r.checkpointCode})',
              softWrap: true,
              style: Theme.of(context).textTheme.titleMedium,
            ),
            TimestampLine(
              label: 'Arriving at the checkpoint',
              time: r.departureAt,
            ),
            const SizedBox(height: 6),
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: [
                LevelChip(level: r.congestionLevel),
                ConfidenceBadge(level: r.confidenceLevel),
              ],
            ),
            const SizedBox(height: 6),
            WaitText(
              minutes: r.predictedWaitMinutes,
              unavailableReason: r.waitUnavailableReason,
            ),
            const SizedBox(height: 6),
            ..._basisParts(),
            if (r.isPairedEstimate)
              PairedEstimateLabel(sourceCheckpoint: r.sourceCheckpoint),
            Text('Model: ${r.modelType}/${r.modelVersion}', softWrap: true),
          ],
        ),
      ),
    );
  }

  List<Widget> _basisParts() {
    final option = _recommendedOption;
    switch (recommendation.estimateBasis) {
      case EstimateBases.forecast:
        return _forecastTimeParts(option, withBasis: true);
      case EstimateBases.historicalPattern:
        final line = option == null ? null : _patternLine(option);
        return [
          PatternLabel(
            patternNote: answer.patternNote ?? recommendation.patternNote,
          ),
          if (line != null) Text(line, softWrap: true),
          if (option != null) ..._patternFallbackParts(option),
        ];
      default:
        return const [];
    }
  }
}

/// One compared option, in the API's order (PL9-7).
class _OptionRow extends StatelessWidget {
  const _OptionRow({super.key, required this.option});

  final PlanOption option;

  @override
  Widget build(BuildContext context) {
    final o = option;
    final rank = o.rank;
    final reason = o.reason;
    final title = rank == null ? o.locationCode : '#$rank ${o.locationCode}';
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              title,
              softWrap: true,
              style: Theme.of(context).textTheme.titleSmall,
            ),
            TimestampLine(label: 'Arriving', time: o.departureAt),
            if (reason != null)
              Text('Not usable: ${planReasonText(reason)}', softWrap: true)
            else
              ..._usableParts(),
          ],
        ),
      ),
    );
  }

  List<Widget> _usableParts() {
    final o = option;
    final isPattern = o.estimateBasis == EstimateBases.historicalPattern;
    final patternLine = isPattern ? _patternLine(o) : null;
    return [
      const SizedBox(height: 6),
      Wrap(
        spacing: 8,
        runSpacing: 6,
        children: [
          LevelChip(level: o.congestionLevel),
          ConfidenceBadge(level: o.confidenceLevel),
        ],
      ),
      const SizedBox(height: 6),
      WaitText(
        minutes: o.predictedWaitMinutes,
        unavailableReason: o.waitUnavailableReason,
      ),
      if (o.estimateBasis == EstimateBases.forecast)
        ..._forecastTimeParts(o, withBasis: false),
      // PL9-7a: every pattern-based option carries the pattern label, even
      // when the recommendation is forecast-based.
      if (isPattern) const PatternLabel(),
      if (patternLine != null) Text(patternLine, softWrap: true),
      if (isPattern) ..._patternFallbackParts(o),
      if (o.isPairedEstimate)
        PairedEstimateLabel(sourceCheckpoint: o.sourceLocationCode),
      if (o.isRecommended) const Text('Recommended', softWrap: true),
    ];
  }
}

/// The API's journey-time note: the planner does not estimate the total
/// journey time.
class _JourneyNote extends StatelessWidget {
  const _JourneyNote({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    return Text(text, key: const Key('plan.journeyNote'), softWrap: true);
  }
}

class _Heading extends StatelessWidget {
  const _Heading({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: Text(
        text,
        softWrap: true,
        style: Theme.of(context).textTheme.titleMedium,
      ),
    );
  }
}
