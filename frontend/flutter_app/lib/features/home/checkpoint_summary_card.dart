import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/confidence_badge.dart';
import 'package:causeway_traffic/widgets/counts_confidence_line.dart';
import 'package:causeway_traffic/widgets/checkpoint_map.dart';
import 'package:causeway_traffic/widgets/estimate_labels.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:causeway_traffic/widgets/level_chip.dart';
import 'package:causeway_traffic/widgets/timestamp_line.dart';
import 'package:causeway_traffic/widgets/wait_text.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

/// One checkpoint on the Home dashboard (contract HM9-3 to HM9-5): what the
/// cameras measured now and the 30-minute forecast, per direction. Every
/// value is the API's value, unchanged (HM9-6). Tap to open the detail.
class CheckpointSummaryCard extends StatelessWidget {
  const CheckpointSummaryCard({
    super.key,
    required this.code,
    required this.name,
    this.traffic,
    this.predictions,
    this.trafficIsOld = false,
    this.predictionsIsOld = false,
  }) : assert(
         traffic != null || predictions != null,
         'A card needs the traffic or the predictions of its checkpoint.',
       );

  final String code;
  final String name;

  /// This checkpoint in GET /traffic/current (null when that call failed).
  final CheckpointTraffic? traffic;

  /// This checkpoint in GET /predictions/current (null when that failed).
  final CheckpointPredictions? predictions;
  final bool trafficIsOld;
  final bool predictionsIsOld;

  bool get _hasNoCamera =>
      traffic?.hasCameraCoverage == false ||
      predictions?.hasCameraCoverage == false;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = AppPalette.of(context);
    final worst = worstLevel(traffic);
    void open() => context.push(AppRoutes.checkpoint(code));
    return GlassCard(
      key: Key('home.card.$code'),
      onTap: open,
      accent: levelColor(worst),
      padding: const EdgeInsets.fromLTRB(16, 18, 16, 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(name, softWrap: true, style: t.titleMedium),
                    Text(code, style: t.bodySmall),
                  ],
                ),
              ),
              Icon(
                _hasNoCamera ? Icons.link : Icons.videocam_outlined,
                size: 18,
                color: p.textMuted,
                semanticLabel: _hasNoCamera ? 'No camera' : 'Camera',
              ),
            ],
          ),
          if (_hasNoCamera)
            PairedEstimateLabel(
              sourceCheckpoint:
                  traffic?.pairedCheckpoint?.code ??
                  predictions?.pairedCheckpoint,
            ),
          for (final direction in Directions.all)
            _DirectionSection(
              key: Key('home.dir.$code.$direction'),
              direction: direction,
              traffic: _trafficOf(direction),
              predictions: _predictionsOf(direction),
              trafficIsOld: trafficIsOld,
              predictionsIsOld: predictionsIsOld,
            ),
          Align(
            alignment: Alignment.centerRight,
            child: TextButton.icon(
              key: Key('home.details.$code'),
              onPressed: open,
              icon: const Icon(Icons.arrow_forward_rounded, size: 18),
              label: const Text('View details'),
              iconAlignment: IconAlignment.end,
            ),
          ),
        ],
      ),
    );
  }

  DirectionTraffic? _trafficOf(String direction) {
    for (final item in traffic?.directions ?? const <DirectionTraffic>[]) {
      if (item.direction == direction) {
        return item;
      }
    }
    return null;
  }

  DirectionPredictions? _predictionsOf(String direction) {
    for (final item
        in predictions?.directions ?? const <DirectionPredictions>[]) {
      if (item.direction == direction) {
        return item;
      }
    }
    return null;
  }
}

/// One direction of a card: "Measured now" and "Forecast".
class _DirectionSection extends StatelessWidget {
  const _DirectionSection({
    super.key,
    required this.direction,
    required this.traffic,
    required this.predictions,
    required this.trafficIsOld,
    required this.predictionsIsOld,
  });

  final String direction;
  final DirectionTraffic? traffic;
  final DirectionPredictions? predictions;
  final bool trafficIsOld;
  final bool predictionsIsOld;

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    final measured = traffic;
    final forecast = predictions;
    final p = AppPalette.of(context);
    return Container(
      margin: const EdgeInsets.only(top: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: p.glassFill,
        borderRadius: BorderRadius.circular(AppRadius.sm),
        border: Border.all(color: p.glassBorder),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                direction == Directions.sgToMy
                    ? Icons.north_west_rounded
                    : Icons.south_east_rounded,
                size: 16,
                color: AppAccents.cyan,
              ),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  directionLabel(direction),
                  style: textTheme.titleSmall,
                  softWrap: true,
                ),
              ),
            ],
          ),
          if (measured != null) ...[
            const SizedBox(height: 6),
            Text(
              'Measured now',
              style: textTheme.labelMedium?.copyWith(color: p.textMuted),
            ),
            ..._measuredNow(measured, trafficIsOld),
          ],
          if (forecast != null) ...[
            const SizedBox(height: 8),
            Text(
              'Forecast',
              style: textTheme.labelMedium?.copyWith(color: p.textMuted),
            ),
            ..._forecast(forecast, predictionsIsOld),
          ],
        ],
      ),
    );
  }
}

/// HM9-4: what the cameras measured (or the paired estimate).
List<Widget> _measuredNow(DirectionTraffic d, bool isOld) {
  final pe = d.pairedEstimate;
  if (pe != null) {
    final level = pe.congestionLevel;
    final observedTo = pe.observedTo;
    return [
      if (level != null) ...[
        _ChipLine(level: level),
        if (pe.levelIsProvisional) const ProvisionalLabel(),
      ] else
        Text(AppTexts.noLevel(pe.levelUnavailableReason), softWrap: true),
      ConfidenceBadge(level: pe.confidence),
      if (observedTo != null)
        TimestampLine(
          label: 'Observed at ${pe.sourceCheckpoint}',
          time: observedTo,
          isOld: isOld,
        ),
    ];
  }

  final level = d.congestionLevel;
  final counts = d.counts;
  final observedTo = d.observedTo;
  return [
    if (level != null) ...[
      _ChipLine(level: level),
      if (d.levelIsProvisional) const ProvisionalLabel(),
    ] else
      Text(AppTexts.noLevel(d.levelUnavailableReason), softWrap: true),
    if (counts != null)
      Text(
        AppTexts.vehicles(
          counts.total,
          lowerBound: d.countsAreLowerBound == true,
        ),
      )
    else
      Text(trafficStatusText(d.status), softWrap: true),
    if (observedTo != null)
      TimestampLine(label: 'Observed', time: observedTo, isOld: isOld),
    if (counts != null || level != null)
      CountsConfidenceLine(
        detectorStatus: d.detectorStatus,
        detectorAccuracy: d.detectorAccuracy,
      ),
  ];
}

/// HM9-5: the forecast of one direction (the 30-minute step when given).
List<Widget> _forecast(DirectionPredictions dp, bool isOld) {
  switch (dp.status) {
    case PredictionStatuses.noForecastYet:
      return const [Text(AppTexts.noForecastYet, softWrap: true)];
    case PredictionStatuses.stale:
      return [Text(AppTexts.staleForecast(dp.generatedAt), softWrap: true)];
    case PredictionStatuses.ok:
      break;
    default:
      return [Text(AppTexts.forecastStatus(dp.status), softWrap: true)];
  }

  final horizon = _shownHorizon(dp.horizons);
  if (horizon == null) {
    return [Text(AppTexts.forecastStatus(dp.status), softWrap: true)];
  }
  final level = horizon.congestionLevel;
  final generatedAt = dp.generatedAt;
  return [
    Text(horizonLabel(horizon.horizonMinutes)),
    if (level != null)
      _ChipLine(level: level)
    else
      Text(AppTexts.noLevel(null), softWrap: true),
    ConfidenceBadge(level: horizon.confidenceLevel),
    WaitText(
      minutes: horizon.predictedWaitMinutes,
      lower: horizon.waitLowerMinutes,
      upper: horizon.waitUpperMinutes,
      unavailableReason: horizon.waitUnavailableReason,
    ),
    if (dp.isPairedEstimate)
      PairedEstimateLabel(sourceCheckpoint: dp.sourceCheckpoint),
    TimestampLine(label: 'For', time: horizon.targetTime, isOld: isOld),
    if (generatedAt != null)
      TimestampLine(label: 'Forecast made', time: generatedAt, isOld: isOld),
  ];
}

/// The 30-minute step, else the first forecast step, else the first step.
/// It only selects one of the API's steps.
HorizonPrediction? _shownHorizon(List<HorizonPrediction> horizons) {
  if (horizons.isEmpty) {
    return null;
  }
  for (final h in horizons) {
    if (h.horizonMinutes == 30) {
      return h;
    }
  }
  for (final h in horizons) {
    if (!h.isObservation) {
      return h;
    }
  }
  return horizons.first;
}

/// A level chip with a little space around it.
class _ChipLine extends StatelessWidget {
  const _ChipLine({required this.level});

  final String level;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: LevelChip(level: level),
    );
  }
}
