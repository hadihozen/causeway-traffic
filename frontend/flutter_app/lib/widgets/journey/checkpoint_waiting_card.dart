import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:flutter/material.dart';

/// What one checkpoint card shows (docs/ui_simplify_proposal.md, section
/// 2.2.1). It is a view of API fields: nothing is added, averaged or
/// converted here.
///
/// The large figure is, in this order: the waiting minutes when the API
/// gives them; else the congestion level as a pill; else [emptyFigure] in
/// words. A missing wait is never 0 and never a dash, and a level is never
/// turned into minutes.
@immutable
class WaitingCardData {
  const WaitingCardData({
    required this.checkpointCode,
    required this.title,
    required this.minutes,
    required this.level,
    required this.emptyFigure,
    required this.badgeLevel,
    required this.badge,
    required this.subLine,
    required this.provisional,
    required this.timeLine,
  });

  /// The Home variant: one leg of GET /journey/estimate. The minutes are
  /// those of horizon 0 (a model estimate); the level is the measured level
  /// of the `measured` block.
  ///
  /// The word "Measured" is used only for the level the cameras gave at a
  /// checkpoint with cameras. A checkpoint without cameras reads "Estimate"
  /// and "From <source> hh:mm" only while its level is the copy of the
  /// level the source's cameras measured. When that level is missing and
  /// the card falls back to the level of the forecast (horizon 0), it reads
  /// "Forecast, estimate" and "Forecast made hh:mm": a model level is never
  /// shown as a copied camera level.
  ///
  /// With [now] given, a time that is not on today's Singapore date is
  /// printed with its day, so an old time never reads as one of today.
  factory WaitingCardData.fromLeg(
    JourneyLeg leg, {
    required String travelMode,
    DateTime? now,
  }) {
    final horizonNow = _horizonNow(leg);
    final isCar = travelMode == TravelModes.car;
    final paired = leg.isPairedEstimate || !leg.hasCameraCoverage;
    final measuredLevel = leg.measured.congestionLevel;
    final observedAt = leg.measured.observedAt;
    final generatedAt = leg.forecastGeneratedAt;
    // The stored waits are car waits: a car value is never shown for
    // another vehicle, whatever the answer holds.
    final minutes = isCar ? horizonNow?.predictedWaitMinutes : null;
    final level = measuredLevel ?? horizonNow?.congestionLevel;
    final levelIsMeasured = measuredLevel != null;
    final title = checkpointLabel(leg.checkpointCode);
    // A value of the model is on the card: minutes, or the level of the
    // forecast where the cameras gave none.
    final showsModelValue =
        minutes != null || (!levelIsMeasured && level != null);

    // The time line. The time of a measured level is given in every state
    // that has it.
    String? timeLine;
    if (paired) {
      final source = leg.sourceCheckpoint;
      final sourceName = source == null ? null : checkpointShortLabel(source);
      if (levelIsMeasured && observedAt != null) {
        // The copy of a level the source's cameras measured, with its time.
        timeLine = sourceName == null
            ? AppTexts.cardFromSingaporeSide(observedAt, now: now)
            : AppTexts.cardFromSource(sourceName, observedAt, now: now);
      } else if (showsModelValue && generatedAt != null) {
        // A model value: the time of the forecast, never "From <source>
        // hh:mm" (the camera rows of that time gave no level).
        timeLine = AppTexts.forecastMade(generatedAt, now: now);
      } else if (levelIsMeasured || showsModelValue) {
        // A value whose time the answer does not give: no time line.
        timeLine = null;
      } else if (observedAt != null) {
        // Nothing to show, but the source has camera rows.
        timeLine = AppTexts.cardSourceCameraDataAt(
          sourceName,
          observedAt,
          now: now,
        );
      } else {
        timeLine = AppTexts.cardNoRecentCamera;
      }
    } else if (observedAt != null) {
      timeLine = levelIsMeasured
          ? AppTexts.cardLevelMeasured(observedAt, now: now)
          : AppTexts.cardCameraDataAt(observedAt, now: now);
    } else if ((minutes != null || level != null) && generatedAt != null) {
      timeLine = AppTexts.forecastMade(generatedAt, now: now);
    } else {
      timeLine = AppTexts.cardNoRecentCamera;
    }

    final provisional = levelIsMeasured && leg.measured.levelIsProvisional;

    if (minutes != null) {
      // Minutes available. The level goes into the badge.
      return WaitingCardData(
        checkpointCode: leg.checkpointCode,
        title: title,
        minutes: minutes,
        level: null,
        emptyFigure: AppTexts.cardNoData,
        // Only a level the cameras gave stands next to the minutes as a
        // chip. A model level is shown in the chart, where it is labelled.
        badgeLevel: paired ? null : measuredLevel,
        badge: paired ? AppTexts.cardEstimate : null,
        subLine: AppTexts.cardModelEstimate(horizonNow!.confidenceLevel),
        provisional: provisional,
        timeLine: timeLine,
      );
    }
    if (level != null) {
      // Level fallback: the level is the large figure.
      final String badge;
      final String subLine;
      if (paired) {
        // "Estimate": the copy of a measured level. "Forecast, estimate":
        // the copy of a level of the model.
        badge = levelIsMeasured
            ? AppTexts.cardEstimate
            : AppTexts.cardForecastEstimate;
        subLine = AppTexts.cardNoEstimateYet;
      } else {
        badge = levelIsMeasured ? AppTexts.cardMeasured : AppTexts.cardForecast;
        subLine = isCar
            ? AppTexts.cardWaitNoEstimate
            : AppTexts.cardWaitCarsOnly;
      }
      return WaitingCardData(
        checkpointCode: leg.checkpointCode,
        title: title,
        minutes: null,
        level: level,
        emptyFigure: AppTexts.cardNoData,
        badgeLevel: null,
        badge: badge,
        subLine: subLine,
        provisional: provisional,
        timeLine: timeLine,
      );
    }
    // Unavailable: neither minutes nor a level.
    return WaitingCardData(
      checkpointCode: leg.checkpointCode,
      title: title,
      minutes: null,
      level: null,
      emptyFigure: AppTexts.cardNoData,
      badgeLevel: null,
      badge: null,
      subLine: AppTexts.noLevel(leg.measured.levelUnavailableReason),
      provisional: false,
      timeLine: timeLine,
    );
  }

  /// The Planner variant: one leg of a departure of POST /journey/plan. The
  /// basis sits on the departure, not on the leg, so it is passed in.
  ///
  /// A planner leg is never a measurement: it is the nearest stored
  /// forecast, or the usual pattern for that day and hour. This factory
  /// never produces the word "Measured" and never a "measured hh:mm" line.
  ///
  /// [synthetic] is true for an answer of the demonstration API: a count of
  /// generated values is then not called "reports".
  ///
  /// With [now] given, a forecast made on another Singapore day than [now]
  /// carries its day ('Forecast made 6 Dec, 09:12').
  factory WaitingCardData.fromPlanLeg(
    JourneyPlanLeg leg, {
    required String travelMode,
    required String estimateBasis,
    bool synthetic = false,
    DateTime? now,
  }) {
    final isCar = travelMode == TravelModes.car;
    final pattern = estimateBasis == EstimateBases.historicalPattern;
    final minutes = isCar ? leg.predictedWaitMinutes : null;
    final unusable = leg.unavailableReason;

    final String subLine;
    if (minutes != null) {
      if (pattern) {
        final reports = leg.waitSampleCount;
        subLine = reports == null
            ? AppTexts.cardTypicalWaitNoCount
            : AppTexts.cardTypicalWait(
                reports,
                isFallback: leg.waitIsFallback ?? false,
                synthetic: synthetic,
              );
      } else {
        subLine = AppTexts.cardModelEstimate(leg.confidenceLevel);
      }
    } else if (unusable != null) {
      subLine = AppTexts.cardUnusable(unusable);
    } else if (leg.isPairedEstimate) {
      final source = leg.sourceCheckpoint;
      subLine = source == null
          ? AppTexts.cardNoEstimateYet
          : AppTexts.cardCopiedFrom(checkpointShortLabel(source));
    } else {
      subLine = isCar ? AppTexts.cardWaitNoEstimate : AppTexts.cardWaitCarsOnly;
    }

    String? timeLine;
    if (pattern) {
      final days = leg.distinctDates;
      timeLine = days == null ? null : AppTexts.cardFromPastDays(days);
    } else {
      final generatedAt = leg.forecastGeneratedAt;
      timeLine = generatedAt == null
          ? null
          : AppTexts.forecastMade(generatedAt, now: now);
    }

    return WaitingCardData(
      checkpointCode: leg.checkpointCode,
      title: checkpointLabel(leg.checkpointCode),
      minutes: minutes,
      level: minutes == null ? leg.congestionLevel : null,
      emptyFigure: AppTexts.cardNoEstimate,
      badgeLevel: null,
      badge: AppTexts.cardBasisBadge(
        estimateBasis,
        paired: leg.isPairedEstimate,
      ),
      subLine: subLine,
      provisional: false,
      timeLine: timeLine,
    );
  }

  final String checkpointCode;

  /// The long checkpoint name.
  final String title;

  /// The large figure when the API gives minutes.
  final double? minutes;

  /// The large figure (a pill) when there are no minutes and a level exists.
  final String? level;

  /// The large figure in words when there is neither: "No data" or "No
  /// estimate".
  final String emptyFigure;

  /// The badge as a level chip (next to minutes): the level that goes with
  /// the minutes.
  final String? badgeLevel;

  /// The badge as a word: "Measured", "Estimate", "Forecast", "Usual
  /// pattern" and so on. Null: no word badge.
  final String? badge;

  /// The one sub line. It wraps; it is never cut.
  final String subLine;

  /// The measured level comes from provisional thresholds: the provisional
  /// label is shown under the sub line.
  final bool provisional;

  /// The time line; null when the answer gives no time to show.
  final String? timeLine;

  static JourneyHorizon? _horizonNow(JourneyLeg leg) {
    for (final horizon in leg.horizons) {
      if (horizon.horizonMinutes == 0) {
        return horizon;
      }
    }
    return null;
  }
}

/// A congestion level as a LARGE figure: a pill filled with the level
/// colour, with the level's icon and word in the dark text colour made for
/// that fill. Level-coloured text on a card is never used: it does not reach
/// the contrast the design system asks for on the light theme.
///
/// The level word stays on one line. Where the pill is too narrow for it
/// (half a 320 dp phone and "Moderate"), the word is drawn smaller; it is
/// never broken in the middle and never cut.
class LevelFigure extends StatelessWidget {
  const LevelFigure({super.key, required this.level});

  final String level;

  @override
  Widget build(BuildContext context) {
    final fg = onLevelColor(level);
    return Semantics(
      label: AppTexts.levelChip(level),
      excludeSemantics: true,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
        decoration: BoxDecoration(
          color: levelColor(level),
          borderRadius: BorderRadius.circular(999),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(levelIcon(level), size: 20, color: fg),
            const SizedBox(width: 6),
            Flexible(
              child: FittedBox(
                fit: BoxFit.scaleDown,
                alignment: AlignmentDirectional.centerStart,
                child: Text(
                  levelLabel(level),
                  maxLines: 1,
                  softWrap: false,
                  style: TextStyle(
                    color: fg,
                    fontWeight: FontWeight.w700,
                    fontSize: 18,
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// The provisional label of a card: the icon and the text of the shared
/// `ProvisionalLabel` (lib/widgets/estimate_labels.dart).
///
/// That widget cannot be used here: it is built with a LayoutBuilder, and
/// the two cards of a journey stand in a row of equal height
/// (IntrinsicHeight), which a LayoutBuilder does not support. With it a
/// provisional level would break the layout of both cards. A card always
/// has a bounded width, so the text simply wraps.
class _ProvisionalLine extends StatelessWidget {
  const _ProvisionalLine({super.key, required this.style});

  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 1, right: 4),
          child: Icon(Icons.info_outline, size: 14, color: style?.color),
        ),
        Flexible(
          child: Text(AppTexts.provisionalLevel, softWrap: true, style: style),
        ),
      ],
    );
  }
}

/// One checkpoint of a journey: its waiting minutes, or its congestion level
/// when no minutes exist, with what the figure rests on and its time.
///
/// No line of the card is cut: the name, the sub line and the time line
/// wrap, so the time of a measurement and words such as "Unavailable" are
/// always readable, also on half a 320 dp phone. The card grows instead.
///
/// Keys: [keyPrefix] on the card (for example `home.leg.WOODLANDS`) and,
/// inside it, `.title`, `.figure`, `.badge`, `.sub` and `.time`. Do not pass
/// a second `key` with the same text.
class CheckpointWaitingCard extends StatelessWidget {
  const CheckpointWaitingCard({
    super.key,
    required this.keyPrefix,
    required this.data,
    this.onTap,
  });

  final String keyPrefix;
  final WaitingCardData data;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final timeLine = data.timeLine;
    final card = GlassCard(
      padding: const EdgeInsets.all(AppSpace.md),
      margin: EdgeInsets.zero,
      onTap: onTap,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            data.title,
            key: Key('$keyPrefix.title'),
            softWrap: true,
            style: t.titleSmall,
          ),
          const SizedBox(height: 6),
          Wrap(
            spacing: 6,
            runSpacing: 4,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [_figure(t), ?_badge(context)],
          ),
          const SizedBox(height: 6),
          Text(
            data.subLine,
            key: Key('$keyPrefix.sub'),
            softWrap: true,
            style: t.bodySmall,
          ),
          if (data.provisional)
            _ProvisionalLine(
              key: Key('$keyPrefix.provisional'),
              style: t.bodySmall,
            ),
          if (timeLine != null)
            Text(
              timeLine,
              key: Key('$keyPrefix.time'),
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

  Widget _figure(TextTheme t) {
    final minutes = data.minutes;
    final level = data.level;
    final key = Key('$keyPrefix.figure');
    if (minutes != null) {
      return Text(
        formatMinutes(minutes),
        key: key,
        softWrap: true,
        style: t.titleLarge?.copyWith(fontWeight: FontWeight.w700),
      );
    }
    if (level != null) {
      return LevelFigure(key: key, level: level);
    }
    return Text(
      data.emptyFigure,
      key: key,
      softWrap: true,
      style: t.titleMedium,
    );
  }

  Widget? _badge(BuildContext context) {
    final key = Key('$keyPrefix.badge');
    final level = data.badgeLevel;
    if (level != null) {
      return LevelChip(key: key, level: level);
    }
    final word = data.badge;
    if (word == null) {
      return null;
    }
    final p = AppPalette.of(context);
    return Container(
      key: key,
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: p.glassFill,
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: p.glassBorder),
      ),
      child: Text(
        word,
        softWrap: true,
        style: Theme.of(context).textTheme.labelSmall
            ?.copyWith(color: p.text, fontWeight: FontWeight.w600),
      ),
    );
  }
}
