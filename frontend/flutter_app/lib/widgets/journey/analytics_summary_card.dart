// The three summary cards of the Analytics tab
// (docs/ui_simplify_proposal.md, section 2.3.1): Today, 7 days, Busiest
// period.
//
// Each card is a view of API fields. The app adds nothing and averages
// nothing: the figure for both sides is the API's sum of the two checkpoint
// averages, and a percentage is the API share printed as a whole percent.
// A missing figure is words, never 0. A percentage always stands with its
// number of measured camera periods.

import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/journey/weekly_waiting_time_chart.dart';
import 'package:flutter/material.dart';

/// What one summary card shows.
@immutable
class AnalyticsSummaryData {
  const AnalyticsSummaryData({
    required this.label,
    required this.value,
    required this.small,
    required this.muted,
    required this.isMinutes,
    this.isWords = false,
  });

  /// "Today": the API's figure for both sides today. When the answer has no
  /// such figure (or its basis is `level_fallback`) the card takes its
  /// congestion form: the share of today's measured camera periods at Heavy
  /// or Severe.
  ///
  /// [otherDay] is null while the answer's day is the current Singapore
  /// date. Otherwise it is the day of the answer ('Tue 8 Dec'), and the
  /// label names it in place of the word "today".
  factory AnalyticsSummaryData.today(
    JourneyAnalytics analytics, {
    String? otherDay,
  }) => _group(
    analytics,
    waits: analytics.today,
    levels: analytics.levelFallback.today,
    waitLabel: AppTexts.waitsTodayLabel(day: otherDay),
    levelLabel: AppTexts.waitsTodayLevelLabel(day: otherDay),
  );

  /// "7 days": as [AnalyticsSummaryData.today], for the whole daily
  /// window.
  factory AnalyticsSummaryData.week(JourneyAnalytics analytics) => _group(
    analytics,
    waits: analytics.week,
    levels: analytics.levelFallback.week,
    waitLabel: AppTexts.waitsWeekLabel,
    levelLabel: AppTexts.waitsWeekLevelLabel,
  );

  /// "Busiest period": the band the API names for the basis of the answer.
  /// The app does not pick a band. Without one the card says so in words.
  factory AnalyticsSummaryData.busiest(JourneyAnalytics analytics) {
    final observed = analytics.displayBasis == DisplayBases.observedWaits;
    final band = waitsBusiestBand(analytics);
    if (band != null) {
      return AnalyticsSummaryData(
        label: AppTexts.waitsBusiestLabel,
        value: bandLabel(band),
        // The bands are hours of the Singapore day over the pattern window.
        small: AppTexts.waitsDayPartsCaption,
        muted: false,
        isMinutes: false,
      );
    }
    return AnalyticsSummaryData(
      label: AppTexts.waitsBusiestLabel,
      // Level basis: 'No levels yet', 'No Heavy or Severe periods' (bands
      // were measured and none had such a period) or 'Not enough data'.
      value: observed
          ? AppTexts.notEnoughData
          : waitsNoLevelBusiestWords(analytics),
      small: null,
      muted: true,
      isMinutes: false,
      isWords: true,
    );
  }

  static bool _noLevelRule(JourneyAnalytics analytics) =>
      analytics.levelFallback.levelRule.rule == LevelRules.noServingForecaster;

  /// The low-sample mark of a figure for both sides: 'few reports: BSI 4',
  /// or 'few reports: Woodlands 20, BSI 20' when both sides have too few.
  /// Each count is the API's count of that checkpoint in this group; the
  /// app adds nothing.
  static String fewWords(JourneyAnalytics analytics, JourneyWaitGroup waits) =>
      AppTexts.waitsFewLegs([
        for (final leg in waits.legs)
          if (leg.lowSample)
            (checkpointShortLabel(leg.checkpointCode), leg.observationCount),
      ], synthetic: isSyntheticSource(analytics.dataSource));

  static AnalyticsSummaryData _group(
    JourneyAnalytics analytics, {
    required JourneyWaitGroup waits,
    required JourneyLevelGroup levels,
    required String waitLabel,
    required String levelLabel,
  }) {
    final synthetic = isSyntheticSource(analytics.dataSource);
    final combined = waits.combinedMeanWaitMinutes;
    if (analytics.displayBasis == DisplayBases.observedWaits &&
        combined != null) {
      // The observed form. "Both sides" is the API's sum of two averages:
      // no report measured a whole journey.
      return AnalyticsSummaryData(
        label: waitLabel,
        value: formatMinutes(combined),
        // The mark of few reports names the checkpoint that has too few,
        // with its own count: the count of both sides together can be
        // large while one side has almost none.
        small: waits.lowSample
            ? fewWords(analytics, waits)
            : AppTexts.waitsSumOfTwo(
                waits.observationCount,
                synthetic: synthetic,
              ),
        muted: waits.lowSample,
        isMinutes: true,
      );
    }
    // The congestion form: never minutes, never a score.
    if (_noLevelRule(analytics)) {
      return AnalyticsSummaryData(
        label: levelLabel,
        value: AppTexts.waitsNoLevels,
        small: null,
        muted: true,
        isMinutes: false,
        isWords: true,
      );
    }
    final share = levels.highOrSevereShare;
    if (share == null) {
      return AnalyticsSummaryData(
        label: levelLabel,
        value: AppTexts.notEnoughData,
        small: AppTexts.waitsPeriods(levels.levelBuckets),
        muted: true,
        isMinutes: false,
        isWords: true,
      );
    }
    return AnalyticsSummaryData(
      label: levelLabel,
      value: AppTexts.waitsPercent(share),
      // Every percentage stands next to its number of measured periods.
      small: AppTexts.waitsOfPeriods(levels.levelBuckets),
      muted: false,
      isMinutes: false,
    );
  }

  final String label;

  /// The large line: minutes, a percentage, a band or words.
  final String value;

  /// The small line under the value: what the value rests on. Null: none.
  final String? small;

  /// True for a figure that rests on few reports and for a missing figure:
  /// the value is drawn in the muted colour.
  final bool muted;

  /// True when [value] is a waiting time in minutes.
  final bool isMinutes;

  /// True when [value] is words in place of a figure ('Not enough data',
  /// 'No levels yet', 'No Heavy or Severe periods'). Words are drawn on as
  /// many lines as they need in a smaller bold type, so they stay readable
  /// on a narrow card; a figure or a band stays on one line.
  final bool isWords;
}

/// One summary card: a label, a value and a small line. A value that is
/// a figure or a band stands on one line; a value that is words wraps.
///
/// Keys: [keyPrefix] on the card (for example `waits.summary.today`) and,
/// inside it, `.label`, `.value` and `.small`. Do not pass a second `key`
/// with the same text.
class AnalyticsSummaryCard extends StatelessWidget {
  const AnalyticsSummaryCard({
    super.key,
    required this.keyPrefix,
    required this.data,
  });

  final String keyPrefix;
  final AnalyticsSummaryData data;

  /// The type size of a value that is words (see
  /// [AnalyticsSummaryData.isWords]).
  static const double wordsFontSize = 12;

  /// The largest font scale of the phone a words value follows.
  static const double wordsMaxTextScale = 1.3;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    final small = data.small;
    final card = GlassCard(
      padding: const EdgeInsets.all(AppSpace.md),
      margin: EdgeInsets.zero,
      child: ConstrainedBox(
        // 104 dp with the padding of the card.
        constraints: const BoxConstraints(minHeight: 80),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              data.label,
              key: Key('$keyPrefix.label'),
              softWrap: true,
              style: t.bodySmall,
            ),
            const SizedBox(height: 2),
            if (data.isWords)
              // Words in place of a figure: wrapped at the spaces on as
              // many lines as they need, never cut and never scaled down
              // to a size nobody can read. They follow the font size of
              // the phone up to [wordsMaxTextScale], so that a single word
              // still fits the narrowest card.
              MediaQuery.withClampedTextScaling(
                maxScaleFactor: wordsMaxTextScale,
                child: Text(
                  data.value,
                  key: Key('$keyPrefix.value'),
                  softWrap: true,
                  style: t.titleMedium?.copyWith(
                    fontSize: wordsFontSize,
                    height: 1.25,
                    fontWeight: FontWeight.w700,
                    color: data.muted ? p.textMuted : null,
                  ),
                ),
              )
            else
              // One line: a long figure is scaled down, never cut.
              FittedBox(
                fit: BoxFit.scaleDown,
                alignment: Alignment.centerLeft,
                child: Text(
                  data.value,
                  key: Key('$keyPrefix.value'),
                  maxLines: 1,
                  style: t.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: data.muted ? p.textMuted : null,
                  ),
                ),
              ),
            if (small != null) ...[
              const SizedBox(height: 2),
              // Not cut: the number of reports or periods must stay
              // readable.
              Text(
                small,
                key: Key('$keyPrefix.small'),
                softWrap: true,
                style: t.bodySmall,
              ),
            ],
          ],
        ),
      ),
    );
    // The card carries the key keyPrefix exactly once.
    return key == Key(keyPrefix)
        ? card
        : KeyedSubtree(key: Key(keyPrefix), child: card);
  }
}

/// The row of the three summary cards. On a narrow screen (below 308 dp of
/// row width, a 340 dp phone) the cards stand in two rows: Today and
/// 7 days, then Busiest.
class AnalyticsSummaryRow extends StatelessWidget {
  const AnalyticsSummaryRow({
    super.key,
    required this.analytics,
    this.otherDay,
  });

  final JourneyAnalytics analytics;

  /// The day of the answer when it is not the current Singapore date
  /// ('Tue 8 Dec'); null otherwise. See [AnalyticsSummaryData.today].
  final String? otherDay;

  /// Below this row width the three cards wrap to two rows.
  static const double wrapBelow = 308;

  @override
  Widget build(BuildContext context) {
    final today = AnalyticsSummaryCard(
      keyPrefix: 'waits.summary.today',
      data: AnalyticsSummaryData.today(analytics, otherDay: otherDay),
    );
    final week = AnalyticsSummaryCard(
      keyPrefix: 'waits.summary.week',
      data: AnalyticsSummaryData.week(analytics),
    );
    final busiest = AnalyticsSummaryCard(
      keyPrefix: 'waits.summary.busiest',
      data: AnalyticsSummaryData.busiest(analytics),
    );
    const gap = SizedBox(width: AppSpace.sm, height: AppSpace.sm);
    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth < wrapBelow) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: [
              IntrinsicHeight(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Expanded(child: today),
                    gap,
                    Expanded(child: week),
                  ],
                ),
              ),
              gap,
              busiest,
            ],
          );
        }
        return IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Expanded(child: today),
              gap,
              Expanded(child: week),
              gap,
              Expanded(child: busiest),
            ],
          ),
        );
      },
    );
  }
}
