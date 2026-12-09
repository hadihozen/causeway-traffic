// The checkpoint comparison of the Analytics tab
// (docs/ui_simplify_proposal.md, section 2.3.4): horizontal bars, one per
// checkpoint, for the past 7 days.
//
// Every bar ends with words (its value and its count), so the bars are
// drawn with plain widgets, not with a chart canvas: the words are real
// text. The rules of weekly_waiting_time_chart.dart hold here too: one
// unit per chart, NO bar for a missing value (words instead, never a zero
// bar), a hollow bar for a figure that rests on few reports. The length of
// a bar is a drawing scale only; every number shown comes from the API.

import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/widgets/journey/weekly_waiting_time_chart.dart';
import 'package:flutter/material.dart';

/// "Checkpoint Comparison" (key `waits.comparison`).
///
/// Basis `observed_waits`: four bars, the average waiting time of each
/// checkpoint for the chosen direction and vehicle. Basis `level_fallback`:
/// two bars, the Singapore checkpoints, the share of the MEASURED 5-minute
/// camera periods at Heavy or Severe. The Malaysian checkpoints have no
/// cameras.
class CheckpointComparisonChart extends StatelessWidget {
  const CheckpointComparisonChart({super.key, required this.analytics});

  final JourneyAnalytics analytics;

  /// The words at the end of the bar of one checkpoint (basis
  /// `observed_waits`): '22.5 min (636 reports)', '22.5 min, few reports
  /// (12)' or 'No reports'.
  static String observedValue(
    CheckpointWaitFigure figure, {
    required bool synthetic,
  }) {
    final mean = figure.meanWaitMinutes;
    if (mean == null) {
      return AppTexts.waitsNone(synthetic: synthetic);
    }
    if (figure.lowSample) {
      return '${formatMinutes(mean)}, '
          '${AppTexts.waitsFew(figure.observationCount, synthetic: synthetic)}';
    }
    return AppTexts.waitsMinutesCount(
      mean,
      figure.observationCount,
      synthetic: synthetic,
    );
  }

  /// The words at the end of the bar of one checkpoint (basis
  /// `level_fallback`): '31% of 1,500 periods' or 'Not enough data (12
  /// periods)'. The percentage always stands with its measured periods.
  static String shareValue(JourneyLevelCheckpoint figure) {
    final share = figure.highOrSevereShare;
    return share == null
        ? AppTexts.waitsNotEnoughData(figure.levelBuckets)
        : '${AppTexts.waitsPercent(share)} '
              '${AppTexts.waitsOfPeriods(figure.levelBuckets)}';
  }

  /// What a touch on the row of one checkpoint says (basis
  /// `observed_waits`): 'Past 7 days: Woodlands 22.5 min (636 reports)'.
  static String observedTip(
    CheckpointWaitFigure figure, {
    required bool synthetic,
  }) => AppTexts.waitsTipObserved(
    AppTexts.waitsComparisonCaption,
    checkpointShortLabel(figure.checkpointCode),
    minutes: figure.meanWaitMinutes,
    observationCount: figure.observationCount,
    lowSample: figure.lowSample,
    synthetic: synthetic,
  );

  /// What a touch on the row of one checkpoint says (basis
  /// `level_fallback`): 'Woodlands: 31% of 1,500 measured 5-minute periods
  /// (of 1,897)'.
  static String shareTip(JourneyLevelCheckpoint figure) =>
      AppTexts.waitsTipShare(
        checkpointShortLabel(figure.checkpointCode),
        share: figure.highOrSevereShare,
        levelBuckets: figure.levelBuckets,
        windowBuckets: figure.windowBuckets,
      );

  @override
  Widget build(BuildContext context) {
    final minutes = waitsShowMinutes(analytics);
    final t = Theme.of(context).textTheme;
    final cameras = [
      for (final figure in analytics.levelFallback.checkpointComparison)
        checkpointShortLabel(figure.checkpointCode),
    ].join(' and ');
    return WaitsChartCard(
      title: AppTexts.waitsComparisonTitle,
      titleKey: const Key('waits.comparison.title'),
      subtitle: minutes ? null : AppTexts.waitsShareSubtitle(cameras),
      children: [
        ...minutes ? _observed(context) : _fallback(context),
        const SizedBox(height: AppSpace.sm),
        Text(
          AppTexts.waitsComparisonCaption,
          key: const Key('waits.comparison.caption'),
          softWrap: true,
          style: t.bodySmall,
        ),
        if (!minutes)
          Text(
            AppTexts.waitsNoCamerasCaption,
            key: const Key('waits.comparison.noCameras'),
            softWrap: true,
            style: t.bodySmall,
          ),
      ],
    );
  }

  // ---------------------------------------------------------- minutes

  List<Widget> _observed(BuildContext context) {
    final synthetic = waitsIsSynthetic(analytics);
    final figures = analytics.checkpointComparison;
    // The drawing scale: the longest bar is the largest API mean. No
    // figure on the screen is worked out from it.
    var longest = 0.0;
    var anyHollow = false;
    for (final figure in figures) {
      final mean = figure.meanWaitMinutes;
      if (mean != null) {
        if (mean > longest) {
          longest = mean;
        }
        anyHollow = anyHollow || figure.lowSample;
      }
    }
    return [
      for (final figure in figures)
        _Row(
          code: figure.checkpointCode,
          value: observedValue(figure, synthetic: synthetic),
          tip: observedTip(figure, synthetic: synthetic),
          // No report: NO bar, never a zero bar.
          length: figure.meanWaitMinutes == null
              ? null
              : (longest > 0 ? figure.meanWaitMinutes! / longest : 0),
          color: AppAccents.blue,
          hollow: figure.lowSample,
          muted: figure.meanWaitMinutes == null || figure.lowSample,
          track: false,
        ),
      if (anyHollow)
        WaitsLegend(
          key: const Key('waits.comparison.legend'),
          items: [
            WaitsLegendItem(
              mark: WaitsLegendMark.hollow,
              text: waitsFewWord(synthetic: synthetic),
            ),
          ],
        ),
    ];
  }

  // ----------------------------------------------------------- shares

  List<Widget> _fallback(BuildContext context) {
    if (waitsNoLevelRule(analytics)) {
      // No rule gives a level: there is no share to draw.
      return [
        Text(
          AppTexts.waitsNoLevels,
          key: const Key('waits.comparison.none'),
          softWrap: true,
        ),
      ];
    }
    return [
      for (final figure in analytics.levelFallback.checkpointComparison)
        _Row(
          code: figure.checkpointCode,
          value: shareValue(figure),
          tip: shareTip(figure),
          // Too few measured periods: NO bar. Otherwise the API share
          // itself (0 to 1) is the length of the bar.
          length: figure.highOrSevereShare,
          color: waitsShareColor(),
          hollow: false,
          muted: figure.highOrSevereShare == null,
          track: true,
        ),
    ];
  }
}

/// One checkpoint: its short name, the words of its figure and its bar.
class _Row extends StatelessWidget {
  const _Row({
    required this.code,
    required this.value,
    required this.tip,
    required this.length,
    required this.color,
    required this.hollow,
    required this.muted,
    required this.track,
  });

  final String code;
  final String value;
  final String tip;

  /// The length of the bar as a part of the full width (0 to 1); null: no
  /// bar is drawn.
  final double? length;
  final Color color;
  final bool hollow;
  final bool muted;

  /// A faint full-width line behind the bar (a share has a fixed end at
  /// 100; minutes have none).
  final bool track;

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    final t = Theme.of(context).textTheme;
    final part = length;
    return Tooltip(
      message: tip,
      triggerMode: TooltipTriggerMode.tap,
      showDuration: const Duration(seconds: 4),
      child: Padding(
        key: Key('waits.comparison.$code'),
        padding: const EdgeInsets.symmetric(vertical: AppSpace.xs),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(checkpointShortLabel(code), style: t.titleSmall),
                const SizedBox(width: AppSpace.sm),
                Expanded(
                  child: Text(
                    value,
                    key: Key('waits.comparison.$code.value'),
                    softWrap: true,
                    textAlign: TextAlign.end,
                    style: muted
                        ? t.bodyMedium?.copyWith(color: p.textMuted)
                        : t.bodyMedium,
                  ),
                ),
              ],
            ),
            if (part != null) ...[
              const SizedBox(height: 4),
              LayoutBuilder(
                builder: (context, constraints) {
                  final full = constraints.maxWidth;
                  // A value of 0.0 is a real value: it still gets a thin
                  // bar, unlike a missing value.
                  final width = (full * part.clamp(0.0, 1.0)).clamp(3.0, full);
                  return Stack(
                    children: [
                      if (track)
                        Container(
                          width: full,
                          height: 10,
                          decoration: BoxDecoration(
                            color: p.glassBorder,
                            borderRadius: BorderRadius.circular(5),
                          ),
                        ),
                      Container(
                        key: Key('waits.comparison.$code.bar'),
                        width: width,
                        height: 10,
                        decoration: BoxDecoration(
                          color: hollow ? null : color,
                          border: hollow
                              ? Border.all(color: color, width: 2)
                              : null,
                          borderRadius: BorderRadius.circular(5),
                        ),
                      ),
                    ],
                  );
                },
              ),
            ],
          ],
        ),
      ),
    );
  }
}
