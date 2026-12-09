// The answer of GET /journey/analytics (docs/ui_simplify_proposal.md,
// sections 3.5 and 5.4): observed waiting times of one journey, with the
// camera-level block that is shown where no waiting times exist.
//
// Honesty rules these models carry:
//   - every mean, sum, share and "busiest" value comes from the API. The app
//     adds nothing and averages nothing;
//   - a waiting-time figure is null when its count is 0 (never 0 minutes);
//   - a share is a share of the 5-minute periods the cameras measured
//     (`levelBuckets`), not of the clock time, and it is not a waiting time;
//   - the congestion score is not in this answer.

import 'package:causeway_traffic/core/json_read.dart';
import 'package:causeway_traffic/models/traffic_models.dart';

/// JourneyAnalyticsLeg (5 keys).
class JourneyAnalyticsLeg {
  const JourneyAnalyticsLeg({
    required this.position,
    required this.checkpointCode,
    required this.checkpointName,
    required this.countryCode,
    required this.hasCameraCoverage,
  });

  factory JourneyAnalyticsLeg.fromJson(Map<String, dynamic> json) =>
      JourneyAnalyticsLeg(
        position: readInt(json, 'position'),
        checkpointCode: readString(json, 'checkpoint_code'),
        checkpointName: readString(json, 'checkpoint_name'),
        countryCode: readString(json, 'country_code'),
        hasCameraCoverage: readBool(json, 'has_camera_coverage'),
      );

  final int position;
  final String checkpointCode;
  final String checkpointName;
  final String countryCode;
  final bool hasCameraCoverage;
}

/// WaitFigure (6 keys).
class WaitFigure {
  const WaitFigure({
    required this.checkpointCode,
    required this.meanWaitMinutes,
    required this.minWaitMinutes,
    required this.maxWaitMinutes,
    required this.observationCount,
    required this.lowSample,
  });

  factory WaitFigure.fromJson(Map<String, dynamic> json) => WaitFigure(
    checkpointCode: readString(json, 'checkpoint_code'),
    meanWaitMinutes: readDoubleOrNull(json, 'mean_wait_minutes'),
    minWaitMinutes: readDoubleOrNull(json, 'min_wait_minutes'),
    maxWaitMinutes: readDoubleOrNull(json, 'max_wait_minutes'),
    observationCount: readInt(json, 'observation_count'),
    lowSample: readBool(json, 'low_sample'),
  );

  final String checkpointCode;

  /// Null exactly when the count is 0.
  final double? meanWaitMinutes;
  final double? minWaitMinutes;
  final double? maxWaitMinutes;
  final int observationCount;

  /// The count is below the API's `min_observations`.
  final bool lowSample;
}

/// JourneyWaitGroup (10 keys).
class JourneyWaitGroup {
  const JourneyWaitGroup({
    required this.groupKey,
    required this.startHour,
    required this.endHour,
    required this.legs,
    required this.combinedMeanWaitMinutes,
    required this.combinedUnavailableReason,
    required this.minWaitMinutes,
    required this.maxWaitMinutes,
    required this.observationCount,
    required this.lowSample,
  });

  factory JourneyWaitGroup.fromJson(Map<String, dynamic> json) =>
      JourneyWaitGroup(
        groupKey: readString(json, 'group_key'),
        startHour: readIntOrNull(json, 'start_hour'),
        endHour: readIntOrNull(json, 'end_hour'),
        legs: readList(json, 'legs', WaitFigure.fromJson),
        combinedMeanWaitMinutes: readDoubleOrNull(
          json,
          'combined_mean_wait_minutes',
        ),
        combinedUnavailableReason: readStringOrNull(
          json,
          'combined_unavailable_reason',
        ),
        minWaitMinutes: readDoubleOrNull(json, 'min_wait_minutes'),
        maxWaitMinutes: readDoubleOrNull(json, 'max_wait_minutes'),
        observationCount: readInt(json, 'observation_count'),
        lowSample: readBool(json, 'low_sample'),
      );

  /// 'today', 'week', a date ('2026-12-03') or a band code ('16_21').
  final String groupKey;

  /// Bands only.
  final int? startHour;
  final int? endHour;

  /// Exactly two, in travel order.
  final List<WaitFigure> legs;

  /// The sum of the two legs' means, worked out by the server. It is a sum
  /// of two averages, not an average of journeys.
  final double? combinedMeanWaitMinutes;

  /// 'no_observations', 'one_side_missing' or null.
  final String? combinedUnavailableReason;

  /// The smallest single observed wait among both legs: one report at one
  /// checkpoint, not a total.
  final double? minWaitMinutes;

  /// The largest single observed wait among both legs.
  final double? maxWaitMinutes;

  /// Both legs together.
  final int observationCount;

  /// True when either leg has fewer than `min_observations` waits.
  final bool lowSample;
}

/// JourneyBusiest (3 keys).
class JourneyBusiest {
  const JourneyBusiest({
    required this.bandCode,
    required this.combinedMeanWaitMinutes,
    required this.unavailableReason,
  });

  factory JourneyBusiest.fromJson(Map<String, dynamic> json) => JourneyBusiest(
    bandCode: readStringOrNull(json, 'band_code'),
    combinedMeanWaitMinutes: readDoubleOrNull(
      json,
      'combined_mean_wait_minutes',
    ),
    unavailableReason: readStringOrNull(json, 'unavailable_reason'),
  );

  /// Null: no band has enough waits on both sides.
  final String? bandCode;
  final double? combinedMeanWaitMinutes;
  final String? unavailableReason;
}

/// CheckpointWaitFigure (8 keys).
class CheckpointWaitFigure {
  const CheckpointWaitFigure({
    required this.checkpointCode,
    required this.checkpointName,
    required this.countryCode,
    required this.meanWaitMinutes,
    required this.minWaitMinutes,
    required this.maxWaitMinutes,
    required this.observationCount,
    required this.lowSample,
  });

  factory CheckpointWaitFigure.fromJson(Map<String, dynamic> json) =>
      CheckpointWaitFigure(
        checkpointCode: readString(json, 'checkpoint_code'),
        checkpointName: readString(json, 'checkpoint_name'),
        countryCode: readString(json, 'country_code'),
        meanWaitMinutes: readDoubleOrNull(json, 'mean_wait_minutes'),
        minWaitMinutes: readDoubleOrNull(json, 'min_wait_minutes'),
        maxWaitMinutes: readDoubleOrNull(json, 'max_wait_minutes'),
        observationCount: readInt(json, 'observation_count'),
        lowSample: readBool(json, 'low_sample'),
      );

  final String checkpointCode;
  final String checkpointName;
  final String countryCode;
  final double? meanWaitMinutes;
  final double? minWaitMinutes;
  final double? maxWaitMinutes;
  final int observationCount;
  final bool lowSample;
}

/// JourneyLevelGroup (6 keys).
class JourneyLevelGroup {
  const JourneyLevelGroup({
    required this.groupKey,
    required this.startHour,
    required this.endHour,
    required this.highOrSevereShare,
    required this.levelBuckets,
    required this.windowBuckets,
  });

  factory JourneyLevelGroup.fromJson(Map<String, dynamic> json) =>
      JourneyLevelGroup(
        groupKey: readString(json, 'group_key'),
        startHour: readIntOrNull(json, 'start_hour'),
        endHour: readIntOrNull(json, 'end_hour'),
        highOrSevereShare: readDoubleOrNull(json, 'high_or_severe_share'),
        levelBuckets: readInt(json, 'level_buckets'),
        windowBuckets: readInt(json, 'window_buckets'),
      );

  final String groupKey;
  final int? startHour;
  final int? endHour;

  /// 0 to 1: the share of the MEASURED 5-minute periods at HIGH or SEVERE.
  /// Null when too few periods were measured.
  final double? highOrSevereShare;

  /// The 5-minute periods for which the cameras gave a level.
  final int levelBuckets;

  /// The 5-minute periods the group's window holds up to the request time.
  final int windowBuckets;
}

/// JourneyLevelBusiest (3 keys).
class JourneyLevelBusiest {
  const JourneyLevelBusiest({
    required this.bandCode,
    required this.highOrSevereShare,
    required this.unavailableReason,
  });

  factory JourneyLevelBusiest.fromJson(Map<String, dynamic> json) =>
      JourneyLevelBusiest(
        bandCode: readStringOrNull(json, 'band_code'),
        highOrSevereShare: readDoubleOrNull(json, 'high_or_severe_share'),
        unavailableReason: readStringOrNull(json, 'unavailable_reason'),
      );

  final String? bandCode;
  final double? highOrSevereShare;

  /// 'not_enough_data', 'no_level_rule' or null.
  final String? unavailableReason;
}

/// JourneyLevelCheckpoint (5 keys).
class JourneyLevelCheckpoint {
  const JourneyLevelCheckpoint({
    required this.checkpointCode,
    required this.checkpointName,
    required this.highOrSevereShare,
    required this.levelBuckets,
    required this.windowBuckets,
  });

  factory JourneyLevelCheckpoint.fromJson(Map<String, dynamic> json) =>
      JourneyLevelCheckpoint(
        checkpointCode: readString(json, 'checkpoint_code'),
        checkpointName: readString(json, 'checkpoint_name'),
        highOrSevereShare: readDoubleOrNull(json, 'high_or_severe_share'),
        levelBuckets: readInt(json, 'level_buckets'),
        windowBuckets: readInt(json, 'window_buckets'),
      );

  final String checkpointCode;
  final String checkpointName;
  final double? highOrSevereShare;
  final int levelBuckets;
  final int windowBuckets;
}

/// JourneyLevelFallback (11 keys).
class JourneyLevelFallback {
  const JourneyLevelFallback({
    required this.sourceCheckpoint,
    required this.minBuckets,
    required this.levelRule,
    required this.latestBucketAt,
    required this.today,
    required this.week,
    required this.daily,
    required this.dayParts,
    required this.busiestPeriod,
    required this.checkpointComparison,
    required this.note,
  });

  factory JourneyLevelFallback.fromJson(Map<String, dynamic> json) =>
      JourneyLevelFallback(
        sourceCheckpoint: readString(json, 'source_checkpoint'),
        minBuckets: readInt(json, 'min_buckets'),
        levelRule: LevelRule.fromJson(readMap(json, 'level_rule')),
        latestBucketAt: readUtcOrNull(json, 'latest_bucket_at'),
        today: JourneyLevelGroup.fromJson(readMap(json, 'today')),
        week: JourneyLevelGroup.fromJson(readMap(json, 'week')),
        daily: readList(json, 'daily', JourneyLevelGroup.fromJson),
        dayParts: readList(json, 'day_parts', JourneyLevelGroup.fromJson),
        // One line on purpose: the Phase 10 field check
        // (scripts/p10_fields/dart_keys.py) cannot follow a nested read that
        // the formatter splits over lines.
        // dart format off
        busiestPeriod: JourneyLevelBusiest.fromJson(readMap(json, 'busiest_period')),
        // dart format on
        checkpointComparison: readList(
          json,
          'checkpoint_comparison',
          JourneyLevelCheckpoint.fromJson,
        ),
        note: readString(json, 'note'),
      );

  /// The camera checkpoint of the crossing: 'WOODLANDS' or 'TUAS'.
  final String sourceCheckpoint;
  final int minBuckets;

  /// Which rule gave the levels, or that no rule serves.
  final LevelRule levelRule;

  /// The start of the newest 5-minute period with camera rows.
  final DateTime? latestBucketAt;
  final JourneyLevelGroup today;
  final JourneyLevelGroup week;

  /// Exactly seven, oldest first.
  final List<JourneyLevelGroup> daily;

  /// Exactly five, in band order.
  final List<JourneyLevelGroup> dayParts;
  final JourneyLevelBusiest busiestPeriod;

  /// Exactly two: WOODLANDS, TUAS.
  final List<JourneyLevelCheckpoint> checkpointComparison;
  final String note;
}

/// JourneyAnalyticsResponse (23 keys).
class JourneyAnalytics {
  const JourneyAnalytics({
    required this.retrievedAt,
    required this.dataSource,
    required this.timezone,
    required this.crossing,
    required this.direction,
    required this.travelMode,
    required this.displayBasis,
    required this.observationSources,
    required this.minObservations,
    required this.dailyStartDate,
    required this.dailyEndDate,
    required this.patternStartDate,
    required this.patternEndDate,
    required this.latestObservedAt,
    required this.legs,
    required this.today,
    required this.week,
    required this.daily,
    required this.dayParts,
    required this.busiestPeriod,
    required this.checkpointComparison,
    required this.levelFallback,
    required this.notice,
  });

  factory JourneyAnalytics.fromJson(Map<String, dynamic> json) =>
      JourneyAnalytics(
        retrievedAt: readUtc(json, 'retrieved_at'),
        dataSource: readString(json, 'data_source'),
        timezone: readString(json, 'timezone'),
        crossing: readString(json, 'crossing'),
        direction: readString(json, 'direction'),
        travelMode: readString(json, 'travel_mode'),
        displayBasis: readString(json, 'display_basis'),
        observationSources: readStringList(json, 'observation_sources'),
        minObservations: readInt(json, 'min_observations'),
        dailyStartDate: readString(json, 'daily_start_date'),
        dailyEndDate: readString(json, 'daily_end_date'),
        patternStartDate: readString(json, 'pattern_start_date'),
        patternEndDate: readString(json, 'pattern_end_date'),
        latestObservedAt: readUtcOrNull(json, 'latest_observed_at'),
        legs: readList(json, 'legs', JourneyAnalyticsLeg.fromJson),
        today: JourneyWaitGroup.fromJson(readMap(json, 'today')),
        week: JourneyWaitGroup.fromJson(readMap(json, 'week')),
        daily: readList(json, 'daily', JourneyWaitGroup.fromJson),
        dayParts: readList(json, 'day_parts', JourneyWaitGroup.fromJson),
        busiestPeriod: JourneyBusiest.fromJson(readMap(json, 'busiest_period')),
        checkpointComparison: readList(
          json,
          'checkpoint_comparison',
          CheckpointWaitFigure.fromJson,
        ),
        // One line on purpose: the Phase 10 field check
        // (scripts/p10_fields/dart_keys.py) cannot follow a nested read that
        // the formatter splits over lines.
        // dart format off
        levelFallback: JourneyLevelFallback.fromJson(readMap(json, 'level_fallback')),
        // dart format on
        notice: readStringOrNull(json, 'notice'),
      );

  final DateTime retrievedAt;
  final String dataSource;
  final String timezone;

  /// The selection this answer is for. A screen shows the answer only when
  /// these three equal its current selection.
  final String crossing;
  final String direction;
  final String travelMode;

  /// 'observed_waits' or 'level_fallback': which form the charts take.
  final String displayBasis;
  final List<String> observationSources;

  /// Below this count a figure is marked as resting on few reports.
  final int minObservations;

  /// Calendar dates ('YYYY-MM-DD', Singapore dates), kept as text: the app
  /// does no date arithmetic on them.
  final String dailyStartDate;
  final String dailyEndDate;
  final String patternStartDate;
  final String patternEndDate;

  /// The newest counted waiting time; null when there is none.
  final DateTime? latestObservedAt;

  /// Exactly two, in travel order.
  final List<JourneyAnalyticsLeg> legs;
  final JourneyWaitGroup today;
  final JourneyWaitGroup week;

  /// Exactly seven, oldest first.
  final List<JourneyWaitGroup> daily;

  /// Exactly five, in band order.
  final List<JourneyWaitGroup> dayParts;
  final JourneyBusiest busiestPeriod;

  /// Exactly four: WOODLANDS, TUAS, JB_CIQ, SECOND_LINK.
  final List<CheckpointWaitFigure> checkpointComparison;

  /// Always given, also when waiting times exist.
  final JourneyLevelFallback levelFallback;
  final String? notice;
}
