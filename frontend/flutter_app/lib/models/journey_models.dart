// The answers of the /journey routes for one journey (two checkpoints of one
// crossing, one direction, one vehicle) and the JourneyPlanRequest body
// (docs/ui_simplify_proposal.md, sections 3.2 to 3.4 and 5.4).
//
// Honesty rules these models carry:
//   - waiting minutes are null whenever the API gives none (a level is never
//     turned into minutes, and null is never 0);
//   - the stored waits are car waits: for another vehicle the API sends null
//     minutes with the reason 'travel_mode_not_modelled';
//   - what was measured is stated only by JourneyMeasured. A horizon is a
//     model value, also the horizon 0;
//   - the totals come from the API. The app adds nothing.

import 'package:causeway_traffic/core/json_read.dart';
import 'package:causeway_traffic/models/prediction_models.dart';

/// JourneyMeasured (4 keys).
class JourneyMeasured {
  const JourneyMeasured({
    required this.congestionLevel,
    required this.levelIsProvisional,
    required this.levelUnavailableReason,
    required this.observedAt,
  });

  factory JourneyMeasured.fromJson(Map<String, dynamic> json) =>
      JourneyMeasured(
        congestionLevel: readStringOrNull(json, 'congestion_level'),
        levelIsProvisional: readBool(json, 'level_is_provisional'),
        levelUnavailableReason: readStringOrNull(
          json,
          'level_unavailable_reason',
        ),
        observedAt: readUtcOrNull(json, 'observed_at'),
      );

  /// The level the cameras gave. For a checkpoint without cameras it is the
  /// copy of the paired Singapore checkpoint: an estimate, not a measurement.
  final String? congestionLevel;
  final bool levelIsProvisional;
  final String? levelUnavailableReason;

  /// The end of the camera window the level rests on.
  final DateTime? observedAt;
}

/// JourneyHorizon (8 keys).
class JourneyHorizon {
  const JourneyHorizon({
    required this.horizonMinutes,
    required this.targetTime,
    required this.congestionLevel,
    required this.predictedWaitMinutes,
    required this.waitLowerMinutes,
    required this.waitUpperMinutes,
    required this.waitUnavailableReason,
    required this.confidenceLevel,
  });

  factory JourneyHorizon.fromJson(Map<String, dynamic> json) => JourneyHorizon(
    horizonMinutes: readInt(json, 'horizon_minutes'),
    targetTime: readUtc(json, 'target_time'),
    congestionLevel: readStringOrNull(json, 'congestion_level'),
    predictedWaitMinutes: readDoubleOrNull(json, 'predicted_wait_minutes'),
    waitLowerMinutes: readDoubleOrNull(json, 'wait_lower_minutes'),
    waitUpperMinutes: readDoubleOrNull(json, 'wait_upper_minutes'),
    waitUnavailableReason: readStringOrNull(json, 'wait_unavailable_reason'),
    confidenceLevel: readString(json, 'confidence_level'),
  );

  /// 0, 30, 60 or 120.
  final int horizonMinutes;
  final DateTime targetTime;
  final String? congestionLevel;

  /// A model estimate of the car waiting time; null when none is given.
  final double? predictedWaitMinutes;
  final double? waitLowerMinutes;
  final double? waitUpperMinutes;

  /// Null exactly when minutes are given.
  final String? waitUnavailableReason;
  final String confidenceLevel;
}

/// JourneyLeg (12 keys).
class JourneyLeg {
  const JourneyLeg({
    required this.position,
    required this.checkpointCode,
    required this.checkpointName,
    required this.countryCode,
    required this.hasCameraCoverage,
    required this.isPairedEstimate,
    required this.sourceCheckpoint,
    required this.measured,
    required this.forecastStatus,
    required this.forecastGeneratedAt,
    required this.forecastAgeSeconds,
    required this.horizons,
  });

  factory JourneyLeg.fromJson(Map<String, dynamic> json) => JourneyLeg(
    position: readInt(json, 'position'),
    checkpointCode: readString(json, 'checkpoint_code'),
    checkpointName: readString(json, 'checkpoint_name'),
    countryCode: readString(json, 'country_code'),
    hasCameraCoverage: readBool(json, 'has_camera_coverage'),
    isPairedEstimate: readBool(json, 'is_paired_estimate'),
    sourceCheckpoint: readStringOrNull(json, 'source_checkpoint'),
    measured: JourneyMeasured.fromJson(readMap(json, 'measured')),
    forecastStatus: readString(json, 'forecast_status'),
    forecastGeneratedAt: readUtcOrNull(json, 'forecast_generated_at'),
    forecastAgeSeconds: readIntOrNull(json, 'forecast_age_seconds'),
    horizons: readList(json, 'horizons', JourneyHorizon.fromJson),
  );

  /// 1 or 2, in travel order.
  final int position;
  final String checkpointCode;
  final String checkpointName;
  final String countryCode;
  final bool hasCameraCoverage;
  final bool isPairedEstimate;

  /// The camera checkpoint the level is copied from; null for a camera
  /// checkpoint.
  final String? sourceCheckpoint;
  final JourneyMeasured measured;

  /// 'ok', 'stale' or 'no_forecast_yet'.
  final String forecastStatus;
  final DateTime? forecastGeneratedAt;
  final int? forecastAgeSeconds;

  /// Four entries when the forecast is 'ok', else empty.
  final List<JourneyHorizon> horizons;
}

/// JourneyTotal (3 keys).
class JourneyTotal {
  const JourneyTotal({
    required this.horizonMinutes,
    required this.totalWaitMinutes,
    required this.totalUnavailableReason,
  });

  factory JourneyTotal.fromJson(Map<String, dynamic> json) => JourneyTotal(
    horizonMinutes: readInt(json, 'horizon_minutes'),
    totalWaitMinutes: readDoubleOrNull(json, 'total_wait_minutes'),
    totalUnavailableReason: readStringOrNull(json, 'total_unavailable_reason'),
  );

  final int horizonMinutes;

  /// The sum of the two legs, worked out by the server; null when a leg has
  /// no minutes.
  final double? totalWaitMinutes;

  /// Null exactly when the total is given.
  final String? totalUnavailableReason;
}

/// JourneyEstimateResponse (12 keys).
class JourneyEstimate {
  const JourneyEstimate({
    required this.retrievedAt,
    required this.forecastMaxAgeSeconds,
    required this.measuredMaxAgeSeconds,
    required this.dataSource,
    required this.crossing,
    required this.direction,
    required this.travelMode,
    required this.modelledTravelMode,
    required this.servingModel,
    required this.legs,
    required this.totals,
    required this.notice,
  });

  factory JourneyEstimate.fromJson(Map<String, dynamic> json) =>
      JourneyEstimate(
        retrievedAt: readUtc(json, 'retrieved_at'),
        forecastMaxAgeSeconds: readInt(json, 'forecast_max_age_seconds'),
        measuredMaxAgeSeconds: readInt(json, 'measured_max_age_seconds'),
        dataSource: readString(json, 'data_source'),
        crossing: readString(json, 'crossing'),
        direction: readString(json, 'direction'),
        travelMode: readString(json, 'travel_mode'),
        modelledTravelMode: readString(json, 'modelled_travel_mode'),
        servingModel: _mapOrNull(json, 'serving_model', ServingModel.fromJson),
        legs: readList(json, 'legs', JourneyLeg.fromJson),
        totals: readList(json, 'totals', JourneyTotal.fromJson),
        notice: readStringOrNull(json, 'notice'),
      );

  final DateTime retrievedAt;
  final int forecastMaxAgeSeconds;
  final int measuredMaxAgeSeconds;
  final String dataSource;

  /// The selection this answer is for. A screen shows the answer only when
  /// these three equal its current selection.
  final String crossing;
  final String direction;
  final String travelMode;

  /// The vehicle the stored waits refer to ('car').
  final String modelledTravelMode;
  final ServingModel? servingModel;

  /// Exactly two, in travel order.
  final List<JourneyLeg> legs;

  /// Exactly four: horizons 0, 30, 60, 120.
  final List<JourneyTotal> totals;
  final String? notice;
}

/// JourneyWeather (9 keys).
class JourneyWeather {
  const JourneyWeather({
    required this.areaCode,
    required this.countryCode,
    required this.status,
    required this.validAt,
    required this.ageSeconds,
    required this.temperatureC,
    required this.weatherCode,
    required this.condition,
    required this.source,
  });

  factory JourneyWeather.fromJson(Map<String, dynamic> json) => JourneyWeather(
    areaCode: readString(json, 'area_code'),
    countryCode: readString(json, 'country_code'),
    status: readString(json, 'status'),
    validAt: readUtcOrNull(json, 'valid_at'),
    ageSeconds: readIntOrNull(json, 'age_seconds'),
    temperatureC: readDoubleOrNull(json, 'temperature_c'),
    weatherCode: readIntOrNull(json, 'weather_code'),
    condition: readStringOrNull(json, 'condition'),
    source: readStringOrNull(json, 'source'),
  );

  /// 'SG' or 'JB'.
  final String areaCode;
  final String countryCode;

  /// 'ok', 'stale' or 'unavailable'. For 'unavailable' every value below is
  /// null.
  final String status;

  /// The time the values are valid for. It is a model value of the weather
  /// provider for the area, not a measurement at the checkpoint.
  final DateTime? validAt;
  final int? ageSeconds;
  final double? temperatureC;
  final int? weatherCode;
  final String? condition;
  final String? source;
}

/// JourneyHoliday (6 keys).
class JourneyHoliday {
  const JourneyHoliday({
    required this.countryCode,
    required this.isPublicHoliday,
    required this.holidayNames,
    required this.sources,
    required this.isSchoolHoliday,
    required this.schoolHolidayNames,
  });

  factory JourneyHoliday.fromJson(Map<String, dynamic> json) => JourneyHoliday(
    countryCode: readString(json, 'country_code'),
    isPublicHoliday: readBoolOrNull(json, 'is_public_holiday'),
    holidayNames: readStringList(json, 'holiday_names'),
    sources: readStringList(json, 'sources'),
    isSchoolHoliday: readBoolOrNull(json, 'is_school_holiday'),
    schoolHolidayNames: readStringList(json, 'school_holiday_names'),
  );

  /// 'SG' or 'MY'. The Malaysian entry is Johor's calendar.
  final String countryCode;

  /// Null: the calendar of this year is not loaded (unknown, not "no").
  final bool? isPublicHoliday;
  final List<String> holidayNames;
  final List<String> sources;

  /// Null: the school calendar of this year is not loaded.
  final bool? isSchoolHoliday;
  final List<String> schoolHolidayNames;
}

/// JourneyContextResponse (8 keys).
class JourneyContext {
  const JourneyContext({
    required this.retrievedAt,
    required this.dataSource,
    required this.timezone,
    required this.localDate,
    required this.weatherMaxAgeSeconds,
    required this.weatherUnavailableAfterSeconds,
    required this.weather,
    required this.holidays,
  });

  factory JourneyContext.fromJson(Map<String, dynamic> json) => JourneyContext(
    retrievedAt: readUtc(json, 'retrieved_at'),
    dataSource: readString(json, 'data_source'),
    timezone: readString(json, 'timezone'),
    localDate: readString(json, 'local_date'),
    weatherMaxAgeSeconds: readInt(json, 'weather_max_age_seconds'),
    weatherUnavailableAfterSeconds: readInt(
      json,
      'weather_unavailable_after_seconds',
    ),
    weather: readList(json, 'weather', JourneyWeather.fromJson),
    holidays: readList(json, 'holidays', JourneyHoliday.fromJson),
  );

  final DateTime retrievedAt;
  final String dataSource;
  final String timezone;

  /// The Singapore date of the request, 'YYYY-MM-DD'. Kept as text: the app
  /// does no date arithmetic on it.
  final String localDate;
  final int weatherMaxAgeSeconds;
  final int weatherUnavailableAfterSeconds;

  /// Exactly two: SG, then JB.
  final List<JourneyWeather> weather;

  /// Exactly two: SG, then MY (Johor).
  final List<JourneyHoliday> holidays;
}

/// The body of POST /journey/plan. Every key is always sent; a null time is
/// sent as null and means "now".
class JourneyPlanRequest {
  const JourneyPlanRequest({
    required this.crossing,
    required this.direction,
    required this.travelMode,
    this.departureTime,
  });

  final String crossing;
  final String direction;
  final String travelMode;

  /// The time the traveller reaches the FIRST checkpoint; null = now.
  final DateTime? departureTime;

  Map<String, Object?> toJson() => {
    'crossing': crossing,
    'direction': direction,
    'travel_mode': travelMode,
    'departure_time': departureTime?.toUtc().toIso8601String(),
  };
}

/// JourneyPlanLeg (17 keys).
class JourneyPlanLeg {
  const JourneyPlanLeg({
    required this.position,
    required this.checkpointCode,
    required this.checkpointName,
    required this.countryCode,
    required this.isPairedEstimate,
    required this.sourceCheckpoint,
    required this.congestionLevel,
    required this.predictedWaitMinutes,
    required this.waitUnavailableReason,
    required this.confidenceLevel,
    required this.unavailableReason,
    required this.forecastGeneratedAt,
    required this.sampleCount,
    required this.distinctDates,
    required this.isFallback,
    required this.waitSampleCount,
    required this.waitIsFallback,
  });

  factory JourneyPlanLeg.fromJson(Map<String, dynamic> json) => JourneyPlanLeg(
    position: readInt(json, 'position'),
    checkpointCode: readString(json, 'checkpoint_code'),
    checkpointName: readString(json, 'checkpoint_name'),
    countryCode: readString(json, 'country_code'),
    isPairedEstimate: readBool(json, 'is_paired_estimate'),
    sourceCheckpoint: readStringOrNull(json, 'source_checkpoint'),
    congestionLevel: readStringOrNull(json, 'congestion_level'),
    predictedWaitMinutes: readDoubleOrNull(json, 'predicted_wait_minutes'),
    waitUnavailableReason: readStringOrNull(json, 'wait_unavailable_reason'),
    confidenceLevel: readString(json, 'confidence_level'),
    unavailableReason: readStringOrNull(json, 'unavailable_reason'),
    forecastGeneratedAt: readUtcOrNull(json, 'forecast_generated_at'),
    sampleCount: readIntOrNull(json, 'sample_count'),
    distinctDates: readIntOrNull(json, 'distinct_dates'),
    isFallback: readBoolOrNull(json, 'is_fallback'),
    waitSampleCount: readIntOrNull(json, 'wait_sample_count'),
    waitIsFallback: readBoolOrNull(json, 'wait_is_fallback'),
  );

  final int position;
  final String checkpointCode;
  final String checkpointName;
  final String countryCode;
  final bool isPairedEstimate;
  final String? sourceCheckpoint;
  final String? congestionLevel;

  /// Forecast basis: the stored forecast's minutes. Pattern basis: the
  /// median of past car reports. Never a measurement of this journey.
  final double? predictedWaitMinutes;
  final String? waitUnavailableReason;
  final String confidenceLevel;

  /// Why this option cannot be used at all; null for a usable option.
  final String? unavailableReason;

  /// Forecast option: when the forecast was made. Null for a pattern option.
  final DateTime? forecastGeneratedAt;

  /// Pattern option: the past 5-minute periods behind the level.
  final int? sampleCount;

  /// Pattern option: the past days behind the level.
  final int? distinctDates;
  final bool? isFallback;

  /// Pattern option with minutes: the past reports behind the median.
  final int? waitSampleCount;
  final bool? waitIsFallback;
}

/// JourneyDeparture (7 keys).
class JourneyDeparture {
  const JourneyDeparture({
    required this.departureAt,
    required this.isRequestedTime,
    required this.estimateBasis,
    required this.legs,
    required this.totalWaitMinutes,
    required this.totalUnavailableReason,
    required this.isRecommended,
  });

  factory JourneyDeparture.fromJson(Map<String, dynamic> json) =>
      JourneyDeparture(
        departureAt: readUtc(json, 'departure_at'),
        isRequestedTime: readBool(json, 'is_requested_time'),
        estimateBasis: readString(json, 'estimate_basis'),
        legs: readList(json, 'legs', JourneyPlanLeg.fromJson),
        totalWaitMinutes: readDoubleOrNull(json, 'total_wait_minutes'),
        totalUnavailableReason: readStringOrNull(
          json,
          'total_unavailable_reason',
        ),
        isRecommended: readBool(json, 'is_recommended'),
      );

  final DateTime departureAt;
  final bool isRequestedTime;

  /// 'forecast' or 'historical_pattern'. It depends on the time only, so
  /// both legs share it.
  final String estimateBasis;

  /// Exactly two, in travel order.
  final List<JourneyPlanLeg> legs;
  final double? totalWaitMinutes;
  final String? totalUnavailableReason;
  final bool isRecommended;
}

/// JourneyPlanResponse (17 keys).
class JourneyPlan {
  const JourneyPlan({
    required this.retrievedAt,
    required this.dataSource,
    required this.crossing,
    required this.direction,
    required this.travelMode,
    required this.modelledTravelMode,
    required this.planStatus,
    required this.planId,
    required this.requestedDepartureAt,
    required this.recommendedDepartureAt,
    required this.rankedBy,
    required this.recommendationUnavailableReason,
    required this.planCheckpointCode,
    required this.departures,
    required this.journeyTimeNote,
    required this.patternNote,
    required this.notice,
  });

  factory JourneyPlan.fromJson(Map<String, dynamic> json) => JourneyPlan(
    retrievedAt: readUtc(json, 'retrieved_at'),
    dataSource: readString(json, 'data_source'),
    crossing: readString(json, 'crossing'),
    direction: readString(json, 'direction'),
    travelMode: readString(json, 'travel_mode'),
    modelledTravelMode: readString(json, 'modelled_travel_mode'),
    planStatus: readString(json, 'plan_status'),
    planId: readIntOrNull(json, 'plan_id'),
    requestedDepartureAt: readUtc(json, 'requested_departure_at'),
    recommendedDepartureAt: readUtcOrNull(json, 'recommended_departure_at'),
    rankedBy: readStringOrNull(json, 'ranked_by'),
    recommendationUnavailableReason: readStringOrNull(
      json,
      'recommendation_unavailable_reason',
    ),
    planCheckpointCode: readString(json, 'plan_checkpoint_code'),
    departures: readList(json, 'departures', JourneyDeparture.fromJson),
    journeyTimeNote: readString(json, 'journey_time_note'),
    patternNote: readStringOrNull(json, 'pattern_note'),
    notice: readStringOrNull(json, 'notice'),
  );

  final DateTime retrievedAt;
  final String dataSource;

  /// The selection this answer is for (see JourneyEstimate).
  final String crossing;
  final String direction;
  final String travelMode;
  final String modelledTravelMode;

  /// 'ok' or 'no_estimate'.
  final String planStatus;

  /// The stored plan; null for 'no_estimate' (nothing is stored).
  final int? planId;
  final DateTime requestedDepartureAt;
  final DateTime? recommendedDepartureAt;

  /// 'waiting_time' or 'congestion_level'; null exactly when no departure is
  /// marked.
  final String? rankedBy;
  final String? recommendationUnavailableReason;

  /// The camera checkpoint the plan is made and stored for.
  final String planCheckpointCode;

  /// Exactly four: the requested time and one, two and three hours later.
  final List<JourneyDeparture> departures;
  final String journeyTimeNote;
  final String? patternNote;
  final String? notice;
}

T? _mapOrNull<T>(
  Map<String, dynamic> json,
  String key,
  T Function(Map<String, dynamic>) parse,
) {
  final value = readMapOrNull(json, key);
  return value == null ? null : parse(value);
}
