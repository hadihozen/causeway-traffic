// The answers of the seven /analytics routes (contract MD9-7, MD9-8).
//
// Trap T16: the answer's `kind` uses underscores (peak_hours) while the URL
// paths use hyphens (peak-hours). Trap T4: a figure can have rows but no
// mean; the nulls say so, the app never fills them.

import 'package:causeway_traffic/core/json_read.dart';
import 'package:causeway_traffic/models/traffic_models.dart';

/// The seven analytics views. This is the only Dart enum of the models; it is
/// chosen in the app and never parsed from an answer (MD9-8).
enum AnalyticsKind {
  daily('daily', 'Daily'),
  weekly('weekly', 'Weekly'),
  monthly('monthly', 'Monthly'),
  peakHours('peak-hours', 'Peak hours'),
  checkpointComparison('checkpoint-comparison', 'Checkpoint comparison'),
  weatherImpact('weather-impact', 'Weather impact'),
  holidayImpact('holiday-impact', 'Holiday impact');

  const AnalyticsKind(this.path, this.label);

  /// The URL path segment after /analytics/ (hyphens, trap T16).
  final String path;

  /// The text in the kind selector.
  final String label;
}

/// LevelCounts (4 keys).
class LevelCounts {
  const LevelCounts({
    required this.low,
    required this.moderate,
    required this.high,
    required this.severe,
  });

  factory LevelCounts.fromJson(Map<String, dynamic> json) => LevelCounts(
    low: readInt(json, 'low'),
    moderate: readInt(json, 'moderate'),
    high: readInt(json, 'high'),
    severe: readInt(json, 'severe'),
  );

  final int low;
  final int moderate;
  final int high;
  final int severe;
}

/// LevelShares (4 keys).
class LevelShares {
  const LevelShares({
    required this.low,
    required this.moderate,
    required this.high,
    required this.severe,
  });

  factory LevelShares.fromJson(Map<String, dynamic> json) => LevelShares(
    low: readDouble(json, 'low'),
    moderate: readDouble(json, 'moderate'),
    high: readDouble(json, 'high'),
    severe: readDouble(json, 'severe'),
  );

  final double low;
  final double moderate;
  final double high;
  final double severe;
}

/// Figure (14 keys).
class AnalyticsFigure {
  const AnalyticsFigure({
    required this.key,
    required this.firstDate,
    required this.lastDate,
    required this.recordRows,
    required this.buckets,
    required this.completeBuckets,
    required this.distinctDates,
    required this.enoughData,
    required this.meanVehicleCount,
    required this.levelBuckets,
    required this.levelCounts,
    required this.levelShares,
    required this.meanCongestionScore,
    required this.levelUnavailable,
  });

  factory AnalyticsFigure.fromJson(Map<String, dynamic> json) =>
      AnalyticsFigure(
        key: readString(json, 'key'),
        firstDate: readString(json, 'first_date'),
        lastDate: readString(json, 'last_date'),
        recordRows: readInt(json, 'record_rows'),
        buckets: readInt(json, 'buckets'),
        completeBuckets: readInt(json, 'complete_buckets'),
        distinctDates: readInt(json, 'distinct_dates'),
        enoughData: readBool(json, 'enough_data'),
        meanVehicleCount: readDoubleOrNull(json, 'mean_vehicle_count'),
        levelBuckets: readInt(json, 'level_buckets'),
        levelCounts: _mapOrNull(json, 'level_counts', LevelCounts.fromJson),
        levelShares: _mapOrNull(json, 'level_shares', LevelShares.fromJson),
        meanCongestionScore: readDoubleOrNull(json, 'mean_congestion_score'),
        levelUnavailable: readIntMap(json, 'level_unavailable'),
      );

  final String key;
  final String firstDate;
  final String lastDate;
  final int recordRows;
  final int buckets;
  final int completeBuckets;
  final int distinctDates;
  final bool enoughData;
  final double? meanVehicleCount;
  final int levelBuckets;
  final LevelCounts? levelCounts;
  final LevelShares? levelShares;
  final double? meanCongestionScore;
  final Map<String, int> levelUnavailable;
}

/// PairAnalytics (12 keys).
class PairAnalytics {
  const PairAnalytics({
    required this.checkpointCode,
    required this.checkpointName,
    required this.direction,
    required this.isPairedEstimate,
    required this.sourceCheckpoint,
    required this.pairedCheckpoint,
    required this.regionsConfirmed,
    required this.status,
    required this.weatherArea,
    required this.peakHours,
    required this.peakMeasure,
    required this.figures,
  });

  factory PairAnalytics.fromJson(Map<String, dynamic> json) => PairAnalytics(
    checkpointCode: readString(json, 'checkpoint_code'),
    checkpointName: readString(json, 'checkpoint_name'),
    direction: readString(json, 'direction'),
    isPairedEstimate: readBool(json, 'is_paired_estimate'),
    sourceCheckpoint: readStringOrNull(json, 'source_checkpoint'),
    pairedCheckpoint: readStringOrNull(json, 'paired_checkpoint'),
    regionsConfirmed: readInt(json, 'regions_confirmed'),
    status: readString(json, 'status'),
    weatherArea: readStringOrNull(json, 'weather_area'),
    peakHours: readIntListOrNull(json, 'peak_hours'),
    peakMeasure: readStringOrNull(json, 'peak_measure'),
    figures: readList(json, 'figures', AnalyticsFigure.fromJson),
  );

  final String checkpointCode;
  final String checkpointName;
  final String direction;
  final bool isPairedEstimate;
  final String? sourceCheckpoint;
  final String? pairedCheckpoint;
  final int regionsConfirmed;
  final String status;
  final String? weatherArea;
  final List<int>? peakHours;
  final String? peakMeasure;
  final List<AnalyticsFigure> figures;
}

/// AnalyticsResponse (14 keys).
class AnalyticsAnswer {
  const AnalyticsAnswer({
    required this.kind,
    required this.retrievedAt,
    required this.timezone,
    required this.startDate,
    required this.endDate,
    required this.bucketSeconds,
    required this.minBucketsPerFigure,
    required this.dataSource,
    required this.notice,
    required this.levelRule,
    required this.scoreNote,
    required this.waitNote,
    required this.groupingNote,
    required this.pairs,
  });

  factory AnalyticsAnswer.fromJson(Map<String, dynamic> json) =>
      AnalyticsAnswer(
        kind: readString(json, 'kind'),
        retrievedAt: readUtc(json, 'retrieved_at'),
        timezone: readString(json, 'timezone'),
        startDate: readString(json, 'start_date'),
        endDate: readString(json, 'end_date'),
        bucketSeconds: readInt(json, 'bucket_seconds'),
        minBucketsPerFigure: readInt(json, 'min_buckets_per_figure'),
        dataSource: readString(json, 'data_source'),
        notice: readStringOrNull(json, 'notice'),
        levelRule: LevelRule.fromJson(readMap(json, 'level_rule')),
        scoreNote: readString(json, 'score_note'),
        waitNote: readString(json, 'wait_note'),
        groupingNote: readString(json, 'grouping_note'),
        pairs: readList(json, 'pairs', PairAnalytics.fromJson),
      );

  final String kind;
  final DateTime retrievedAt;
  final String timezone;
  final String startDate;
  final String endDate;
  final int bucketSeconds;
  final int minBucketsPerFigure;
  final String dataSource;
  final String? notice;
  final LevelRule levelRule;
  final String scoreNote;
  final String waitNote;
  final String groupingNote;
  final List<PairAnalytics> pairs;
}

T? _mapOrNull<T>(
  Map<String, dynamic> json,
  String key,
  T Function(Map<String, dynamic>) parse,
) {
  final value = readMapOrNull(json, key);
  return value == null ? null : parse(value);
}
