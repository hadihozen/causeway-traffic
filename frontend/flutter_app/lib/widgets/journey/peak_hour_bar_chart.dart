// The day-part chart of the Analytics tab (docs/ui_simplify_proposal.md,
// section 2.3.5): the five bands of the Singapore day over the past 28
// days.
//
// The chart draws the API's numbers as they are and keeps the rules of
// weekly_waiting_time_chart.dart: one unit per chart, no bar for a missing
// value (a grey marker with words instead), a hollow bar for a figure that
// rests on few reports, the zero mark for a real value of 0 (a share of 0,
// or an average of 0 minutes in the minutes chart). The band the
// API names as the busiest is marked; the app does not pick it.
//
// The bands carry the owner's 12-hour labels ('4PM-9PM', core/labels.dart).
// Under the bars a label stands on two lines ('4PM-' above '9PM') and is
// scaled to its room: it is never cut and never runs into the next one.

import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/widgets/journey/weekly_waiting_time_chart.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

/// "Peak Hours" (key `waits.dayparts`).
///
/// Basis `observed_waits`: per band two bars, one per checkpoint, the
/// average waiting time. Basis `level_fallback`: per band one bar, the
/// share of the MEASURED 5-minute camera periods at Heavy or Severe.
class PeakHourBarChart extends StatelessWidget {
  const PeakHourBarChart({super.key, required this.analytics});

  final JourneyAnalytics analytics;

  /// The band the API names as the busiest for the basis of this answer;
  /// null when it names none (see [waitsBusiestBand]).
  static String? busiestBand(JourneyAnalytics analytics) =>
      waitsBusiestBand(analytics);

  /// The label of a band under the bars, on two lines: '4PM-' above '9PM'.
  /// The same words as [bandLabel]; only the line break is added.
  static String axisLabel(String bandCode) =>
      bandLabel(bandCode).replaceFirst('-', '-\n');

  /// The line under the chart that names the busiest band, or says why
  /// none is named. The tallest bar and this line can differ: the API
  /// names a band only when both checkpoints have enough reports.
  static String busiestCaption(JourneyAnalytics analytics) {
    final band = busiestBand(analytics);
    if (band != null) {
      return '${AppTexts.waitsBusiestLabel}: ${bandLabel(band)}';
    }
    if (waitsShowMinutes(analytics)) {
      return AppTexts.waitsNoBusiest(synthetic: waitsIsSynthetic(analytics));
    }
    // 'No levels yet', 'No Heavy or Severe periods' or 'Not enough data'.
    return '${AppTexts.waitsBusiestLabel}: '
        '${waitsNoLevelBusiestWords(analytics)}';
  }

  /// What a touch on the bar of band `bandIndex` and leg `legIndex` says
  /// (basis `observed_waits`): '4PM-9PM: Woodlands 28.0 min (140
  /// reports)', or '4PM-9PM: Woodlands, No reports'.
  static String observedTip(
    JourneyAnalytics analytics,
    int bandIndex,
    int legIndex,
  ) {
    final group = analytics.dayParts[bandIndex];
    final code = analytics.legs[legIndex].checkpointCode;
    final figure = waitsFigureOf(group, code);
    return AppTexts.waitsTipObserved(
      bandLabel(group.groupKey),
      checkpointShortLabel(code),
      minutes: figure?.meanWaitMinutes,
      observationCount: figure?.observationCount ?? 0,
      lowSample: figure?.lowSample ?? true,
      synthetic: waitsIsSynthetic(analytics),
    );
  }

  /// What a touch on the bar or the marker of band `bandIndex` says (basis
  /// `level_fallback`): '4PM-9PM: 62% of 1,200 measured 5-minute periods
  /// (of 1,620)', or '4PM-9PM: Not enough data (12 periods)'.
  static String shareTip(JourneyAnalytics analytics, int bandIndex) {
    final group = analytics.levelFallback.dayParts[bandIndex];
    return AppTexts.waitsTipShare(
      bandLabel(group.groupKey),
      share: group.highOrSevereShare,
      levelBuckets: group.levelBuckets,
      windowBuckets: group.windowBuckets,
    );
  }

  /// The words of the grey marker of band `bandIndex` in the basis
  /// `observed_waits`: one line per checkpoint without reports in that
  /// band. Null when both checkpoints have reports.
  static String? observedMissing(JourneyAnalytics analytics, int bandIndex) {
    final group = analytics.dayParts[bandIndex];
    final lines = <String>[
      for (var leg = 0; leg < analytics.legs.length; leg++)
        if (waitsFigureOf(
              group,
              analytics.legs[leg].checkpointCode,
            )?.meanWaitMinutes ==
            null)
          observedTip(analytics, bandIndex, leg),
    ];
    return lines.isEmpty ? null : lines.join('\n');
  }

  /// The legs of band `bandIndex` whose average is exactly 0 minutes
  /// (basis `observed_waits`). Such a bar has no height: it is a real
  /// value, not a missing one.
  static List<int> observedZeroLegs(JourneyAnalytics analytics, int bandIndex) {
    final group = analytics.dayParts[bandIndex];
    return [
      for (var leg = 0; leg < analytics.legs.length; leg++)
        if (waitsFigureOf(
              group,
              analytics.legs[leg].checkpointCode,
            )?.meanWaitMinutes ==
            0)
          leg,
    ];
  }

  /// The words of the zero mark of band `bandIndex` in the basis
  /// `observed_waits`: one line per checkpoint whose average in that band
  /// is 0 minutes ('12AM-5AM: Woodlands 0.0 min (31 reports)'). Null when
  /// no average is 0.
  static String? observedZero(JourneyAnalytics analytics, int bandIndex) {
    final legs = observedZeroLegs(analytics, bandIndex);
    return legs.isEmpty
        ? null
        : [for (final leg in legs) observedTip(analytics, bandIndex, leg)]
              .join('\n');
  }

  /// The words of the grey marker of band `bandIndex` on the axis (basis
  /// `observed_waits`). A band has one place for a marker: when one
  /// checkpoint has no report and the other an average of 0 minutes, the
  /// grey marker says both lines, so the 0 can still be read.
  static String? observedMarkerWords(
    JourneyAnalytics analytics,
    int bandIndex,
  ) {
    final missing = observedMissing(analytics, bandIndex);
    final zero = observedZero(analytics, bandIndex);
    return missing != null && zero != null ? '$missing\n$zero' : missing;
  }

  @override
  Widget build(BuildContext context) {
    final minutes = waitsShowMinutes(analytics);
    final source = checkpointShortLabel(
      analytics.levelFallback.sourceCheckpoint,
    );
    final t = Theme.of(context).textTheme;
    return WaitsChartCard(
      title: AppTexts.waitsDayPartsTitle,
      titleKey: const Key('waits.dayparts.title'),
      subtitle: minutes ? null : AppTexts.waitsShareSubtitle(source),
      children: [
        ...minutes ? _observed(context) : _fallback(context),
        const SizedBox(height: AppSpace.sm),
        Text(
          busiestCaption(analytics),
          key: const Key('waits.dayparts.busiest'),
          softWrap: true,
          style: t.bodySmall,
        ),
        Text(
          AppTexts.waitsDayPartsCaption,
          key: const Key('waits.dayparts.caption'),
          softWrap: true,
          style: t.bodySmall,
        ),
      ],
    );
  }

  // ---------------------------------------------------------- minutes

  List<Widget> _observed(BuildContext context) {
    final p = AppPalette.of(context);
    final synthetic = waitsIsSynthetic(analytics);
    final bands = analytics.dayParts;
    final legCount = analytics.legs.length;

    // For each band, the legs that have a bar, in the order of the bars.
    // A touch gives the index of a bar; this list gives its leg.
    final legsOfBars = <List<int>>[];
    // The largest mean drawn; null while there is no bar.
    double? largest;
    var anyHollow = false;
    var anyMissing = false;
    // An average of exactly 0 minutes: the bar has no height, so the zero
    // mark stands on the axis (the API value is kept, nothing is drawn up).
    var anyZero = false;
    final groups = <BarChartGroupData>[];
    for (var band = 0; band < bands.length; band++) {
      final rods = <BarChartRodData>[];
      final legs = <int>[];
      for (var leg = 0; leg < legCount; leg++) {
        final figure = waitsFigureOf(
          bands[band],
          analytics.legs[leg].checkpointCode,
        );
        final mean = figure?.meanWaitMinutes;
        if (mean == null) {
          // No report in this band: NO bar, never a zero bar.
          anyMissing = true;
          continue;
        }
        final color = waitsLegColor(leg);
        final hollow = figure!.lowSample;
        anyHollow = anyHollow || hollow;
        if (largest == null || mean > largest) {
          largest = mean;
        }
        anyZero = anyZero || mean == 0;
        legs.add(leg);
        rods.add(
          BarChartRodData(
            toY: mean,
            // A hollow bar: the figure rests on few reports.
            color: hollow ? Colors.transparent : color,
            borderSide: hollow
                ? BorderSide(color: color, width: 2)
                : BorderSide.none,
            width: 12,
            borderRadius: BorderRadius.circular(3),
          ),
        );
      }
      legsOfBars.add(legs);
      groups.add(BarChartGroupData(x: band, barsSpace: 4, barRods: rods));
    }

    // The axis ends at a tick at or above the largest mean: the top grid
    // line is labelled and no bar stands above it.
    final scale = waitsMinutesScale(largest);
    final chart = BarChart(
      BarChartData(
        // Every band gets the same room, with or without a bar.
        alignment: BarChartAlignment.spaceAround,
        minY: 0,
        maxY: scale.max,
        gridData: waitsGrid(context, interval: scale.step),
        borderData: FlBorderData(show: false),
        barTouchData: BarTouchData(
          touchTooltipData: BarTouchTooltipData(
            getTooltipColor: (_) => p.surface,
            maxContentWidth: 220,
            fitInsideHorizontally: true,
            fitInsideVertically: true,
            getTooltipItem: (group, _, _, rodIndex) => BarTooltipItem(
              observedTip(analytics, group.x, legsOfBars[group.x][rodIndex]),
              waitsTipStyle(context),
            ),
          ),
        ),
        barGroups: groups,
        titlesData: FlTitlesData(
          topTitles: const AxisTitles(),
          rightTitles: const AxisTitles(),
          leftTitles: waitsMinutesAxis(context, step: scale.step),
          bottomTitles: AxisTitles(
            sideTitles: SideTitles(
              showTitles: true,
              reservedSize: _labelHeight,
              getTitlesWidget: (value, meta) => _bandLabel(
                value,
                meta,
                bands.length,
                (band) => bands[band].groupKey,
                (band) => observedMarkerWords(analytics, band),
                (band) => observedZero(analytics, band),
                // The line of the mark has the colour of the checkpoint
                // whose average is 0; a neutral colour when both are 0.
                zeroColor: (band) {
                  final legs = observedZeroLegs(analytics, band);
                  return legs.length == 1
                      ? waitsLegColor(legs.single)
                      : p.textMuted;
                },
              ),
            ),
          ),
        ),
      ),
    );

    return [
      const WaitsAxisUnit(unit: kWaitsMinutesUnit),
      Semantics(
        label: [
          for (var band = 0; band < bands.length; band++)
            for (var leg = 0; leg < legCount; leg++)
              observedTip(analytics, band, leg),
        ].join('. '),
        child: ExcludeSemantics(
          child: SizedBox(
            key: const Key('waits.dayparts.chart'),
            height: _chartHeight,
            child: chart,
          ),
        ),
      ),
      WaitsLegend(
        key: const Key('waits.dayparts.legend'),
        items: [
          for (var leg = 0; leg < legCount; leg++)
            WaitsLegendItem(
              mark: WaitsLegendMark.bar,
              color: waitsLegColor(leg),
              text: checkpointShortLabel(analytics.legs[leg].checkpointCode),
            ),
          if (anyHollow)
            WaitsLegendItem(
              mark: WaitsLegendMark.hollow,
              text: waitsFewWord(synthetic: synthetic),
            ),
          if (anyZero)
            WaitsLegendItem(
              mark: WaitsLegendMark.zero,
              color: p.textMuted,
              text: AppTexts.waitsZeroMinutesLegend,
            ),
          if (anyMissing)
            WaitsLegendItem(
              mark: WaitsLegendMark.missing,
              text: AppTexts.waitsNone(synthetic: synthetic),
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
          key: const Key('waits.dayparts.none'),
          softWrap: true,
        ),
      ];
    }
    final p = AppPalette.of(context);
    final bands = analytics.levelFallback.dayParts;
    final anyMissing = bands.any((band) => band.highOrSevereShare == null);
    final anyZero = bands.any((band) => band.highOrSevereShare == 0);

    final chart = BarChart(
      BarChartData(
        // Every band gets the same room, with or without a bar.
        alignment: BarChartAlignment.spaceAround,
        minY: 0,
        // The API share runs from 0 to 1; the axis prints it as 0 to 100.
        maxY: 1,
        gridData: waitsGrid(context, interval: 0.25),
        borderData: FlBorderData(show: false),
        barTouchData: BarTouchData(
          touchTooltipData: BarTouchTooltipData(
            getTooltipColor: (_) => p.surface,
            maxContentWidth: 220,
            fitInsideHorizontally: true,
            fitInsideVertically: true,
            getTooltipItem: (group, _, _, _) => BarTooltipItem(
              shareTip(analytics, group.x),
              waitsTipStyle(context),
            ),
          ),
        ),
        barGroups: [
          for (var band = 0; band < bands.length; band++)
            BarChartGroupData(
              x: band,
              barRods: [
                // Too few measured periods: NO bar, never a zero bar. A
                // real share of 0 keeps the API value: its bar has no
                // height, and the zero mark stands on the axis.
                if (bands[band].highOrSevereShare != null)
                  BarChartRodData(
                    toY: bands[band].highOrSevereShare!,
                    color: waitsShareColor(),
                    width: 18,
                    borderRadius: BorderRadius.circular(3),
                  ),
              ],
            ),
        ],
        titlesData: FlTitlesData(
          topTitles: const AxisTitles(),
          rightTitles: const AxisTitles(),
          leftTitles: waitsShareAxis(context),
          bottomTitles: AxisTitles(
            sideTitles: SideTitles(
              showTitles: true,
              reservedSize: _labelHeight,
              getTitlesWidget: (value, meta) => _bandLabel(
                value,
                meta,
                bands.length,
                (band) => bands[band].groupKey,
                (band) => bands[band].highOrSevereShare == null
                    ? shareTip(analytics, band)
                    : null,
                (band) => bands[band].highOrSevereShare == 0
                    ? shareTip(analytics, band)
                    : null,
              ),
            ),
          ),
        ),
      ),
    );

    return [
      const WaitsAxisUnit(unit: kWaitsPercentUnit),
      Semantics(
        label: [
          for (var band = 0; band < bands.length; band++)
            shareTip(analytics, band),
        ].join('. '),
        child: ExcludeSemantics(
          child: SizedBox(
            key: const Key('waits.dayparts.chart'),
            height: _chartHeight,
            child: chart,
          ),
        ),
      ),
      if (anyMissing || anyZero)
        WaitsLegend(
          key: const Key('waits.dayparts.legend'),
          items: [
            if (anyZero)
              const WaitsLegendItem(
                mark: WaitsLegendMark.zero,
                text: AppTexts.waitsZeroShareLegend,
              ),
            if (anyMissing)
              const WaitsLegendItem(
                mark: WaitsLegendMark.missing,
                text: AppTexts.notEnoughData,
              ),
          ],
        ),
    ];
  }

  /// The height kept for the labels under the bars: the slot of the
  /// marker (18), two lines of the band label and the frame of the
  /// highlighted band.
  static const double _labelHeight = 58;

  /// The height of the chart with its labels. The two-line labels need 14
  /// dp more than one-line labels did; the bars keep their height.
  static const double _chartHeight = kWaitsChartHeight + 14;

  /// The label of one band under the chart ('4PM-' above '9PM'), marked
  /// when the API names it as the busiest, with the grey marker when
  /// `missing` gives words for it and the zero mark when `zero` does.
  Widget _bandLabel(
    double value,
    TitleMeta meta,
    int count,
    String Function(int band) codeOf,
    String? Function(int band) missing,
    String? Function(int band)? zero, {
    Color? Function(int band)? zeroColor,
  }) {
    final index = value.round();
    if (index < 0 || index >= count || (value - index).abs() > 0.01) {
      return const SizedBox.shrink();
    }
    final code = codeOf(index);
    final busiest = code == busiestBand(analytics);
    return SideTitleWidget(
      meta: meta,
      space: 2,
      child: WaitsAxisLabel(
        key: busiest ? const Key('waits.dayparts.highlight') : null,
        label: axisLabel(code),
        missing: missing(index),
        zero: zero?.call(index),
        zeroColor: zeroColor?.call(index),
        highlight: busiest,
        maxWidth: waitsLabelRoom(meta, count),
      ),
    );
  }
}
