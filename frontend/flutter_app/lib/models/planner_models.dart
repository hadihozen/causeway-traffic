// The answers of the /planner routes and the PlanRequest body (contract MD9-7,
// MD9-9). The planner never estimates the total journey time.

import 'package:causeway_traffic/core/json_read.dart';

/// The body of POST /planner/recommend (MD9-9). Every key is always sent;
/// nulls are sent explicitly (trap T15).
class PlanRequest {
  const PlanRequest({
    required this.direction,
    this.departureTime,
    this.checkpointCodes,
    this.preferredCheckpointCode,
    this.compareLaterHours = 0,
  });

  final String direction;

  /// The time the traveller expects to REACH the checkpoint; null = now.
  final DateTime? departureTime;

  /// Null = the API default (the checkpoints of the side you leave from).
  final List<String>? checkpointCodes;
  final String? preferredCheckpointCode;

  /// 0 to 3, sent as a JSON integer.
  final int compareLaterHours;

  Map<String, Object?> toJson() => {
    'direction': direction,
    'departure_time': departureTime?.toUtc().toIso8601String(),
    'checkpoint_codes': checkpointCodes,
    'preferred_checkpoint_code': preferredCheckpointCode,
    'compare_later_hours': compareLaterHours,
  };
}

/// Recommendation (16 keys).
class Recommendation {
  const Recommendation({
    required this.checkpointCode,
    required this.checkpointName,
    required this.departureAt,
    required this.congestionLevel,
    required this.confidenceLevel,
    required this.predictedWaitMinutes,
    required this.waitUnavailableReason,
    required this.estimateBasis,
    required this.method,
    required this.modelType,
    required this.modelVersion,
    required this.modelVersionId,
    required this.isPairedEstimate,
    required this.sourceCheckpoint,
    required this.isPatternEstimate,
    required this.patternNote,
  });

  factory Recommendation.fromJson(Map<String, dynamic> json) => Recommendation(
    checkpointCode: readString(json, 'checkpoint_code'),
    checkpointName: readString(json, 'checkpoint_name'),
    departureAt: readUtc(json, 'departure_at'),
    congestionLevel: readString(json, 'congestion_level'),
    confidenceLevel: readString(json, 'confidence_level'),
    predictedWaitMinutes: readDoubleOrNull(json, 'predicted_wait_minutes'),
    waitUnavailableReason: readStringOrNull(json, 'wait_unavailable_reason'),
    estimateBasis: readString(json, 'estimate_basis'),
    method: readString(json, 'method'),
    modelType: readString(json, 'model_type'),
    modelVersion: readString(json, 'model_version'),
    modelVersionId: readInt(json, 'model_version_id'),
    isPairedEstimate: readBool(json, 'is_paired_estimate'),
    sourceCheckpoint: readStringOrNull(json, 'source_checkpoint'),
    isPatternEstimate: readBool(json, 'is_pattern_estimate'),
    patternNote: readStringOrNull(json, 'pattern_note'),
  );

  final String checkpointCode;
  final String checkpointName;
  final DateTime departureAt;
  final String congestionLevel;
  final String confidenceLevel;
  final double? predictedWaitMinutes;
  final String? waitUnavailableReason;
  final String estimateBasis;
  final String method;
  final String modelType;
  final String modelVersion;
  final int modelVersionId;
  final bool isPairedEstimate;
  final String? sourceCheckpoint;
  final bool isPatternEstimate;
  final String? patternNote;
}

/// PlanOption (32 keys).
class PlanOption {
  const PlanOption({
    required this.locationCode,
    required this.departureAt,
    required this.isRecommended,
    required this.rank,
    required this.reason,
    required this.estimateBasis,
    required this.method,
    required this.modelVersionId,
    required this.confidenceLevel,
    required this.congestionLevel,
    required this.predictedWaitMinutes,
    required this.waitUnavailableReason,
    required this.isSavingReference,
    required this.isPairedEstimate,
    required this.sourceLocationId,
    required this.sourceLocationCode,
    required this.predictionResultId,
    required this.generatedAt,
    required this.targetTime,
    required this.horizonMinutes,
    required this.offsetMinutes,
    required this.dayType,
    required this.hourOfDay,
    required this.lowCount,
    required this.moderateCount,
    required this.highCount,
    required this.severeCount,
    required this.sampleCount,
    required this.distinctDates,
    required this.isFallback,
    required this.waitSampleCount,
    required this.waitIsFallback,
  });

  factory PlanOption.fromJson(Map<String, dynamic> json) => PlanOption(
    locationCode: readString(json, 'location_code'),
    departureAt: readUtc(json, 'departure_at'),
    isRecommended: readBool(json, 'is_recommended'),
    rank: readIntOrNull(json, 'rank'),
    reason: readStringOrNull(json, 'reason'),
    estimateBasis: readString(json, 'estimate_basis'),
    method: readStringOrNull(json, 'method'),
    modelVersionId: readIntOrNull(json, 'model_version_id'),
    confidenceLevel: readString(json, 'confidence_level'),
    congestionLevel: readStringOrNull(json, 'congestion_level'),
    predictedWaitMinutes: readDoubleOrNull(json, 'predicted_wait_minutes'),
    waitUnavailableReason: readStringOrNull(json, 'wait_unavailable_reason'),
    isSavingReference: readBool(json, 'is_saving_reference'),
    isPairedEstimate: readBool(json, 'is_paired_estimate'),
    sourceLocationId: readIntOrNull(json, 'source_location_id'),
    sourceLocationCode: readStringOrNull(json, 'source_location_code'),
    predictionResultId: readIntOrNull(json, 'prediction_result_id'),
    generatedAt: readUtcOrNull(json, 'generated_at'),
    targetTime: readUtcOrNull(json, 'target_time'),
    horizonMinutes: readIntOrNull(json, 'horizon_minutes'),
    offsetMinutes: readDoubleOrNull(json, 'offset_minutes'),
    dayType: readStringOrNull(json, 'day_type'),
    hourOfDay: readIntOrNull(json, 'hour_of_day'),
    lowCount: readIntOrNull(json, 'low_count'),
    moderateCount: readIntOrNull(json, 'moderate_count'),
    highCount: readIntOrNull(json, 'high_count'),
    severeCount: readIntOrNull(json, 'severe_count'),
    sampleCount: readIntOrNull(json, 'sample_count'),
    distinctDates: readIntOrNull(json, 'distinct_dates'),
    isFallback: readBoolOrNull(json, 'is_fallback'),
    waitSampleCount: readIntOrNull(json, 'wait_sample_count'),
    waitIsFallback: readBoolOrNull(json, 'wait_is_fallback'),
  );

  final String locationCode;
  final DateTime departureAt;
  final bool isRecommended;
  final int? rank;
  final String? reason;
  final String estimateBasis;
  final String? method;
  final int? modelVersionId;
  final String confidenceLevel;
  final String? congestionLevel;
  final double? predictedWaitMinutes;
  final String? waitUnavailableReason;
  final bool isSavingReference;
  final bool isPairedEstimate;
  final int? sourceLocationId;
  final String? sourceLocationCode;
  final int? predictionResultId;
  final DateTime? generatedAt;
  final DateTime? targetTime;
  final int? horizonMinutes;
  final double? offsetMinutes;
  final String? dayType;
  final int? hourOfDay;
  final int? lowCount;
  final int? moderateCount;
  final int? highCount;
  final int? severeCount;
  final int? sampleCount;
  final int? distinctDates;
  final bool? isFallback;
  final int? waitSampleCount;
  final bool? waitIsFallback;
}

/// PlanResponse (18 keys).
class PlanAnswer {
  const PlanAnswer({
    required this.status,
    required this.planId,
    required this.createdAt,
    required this.direction,
    required this.requestedDepartureAt,
    required this.preferredCheckpoint,
    required this.recommendation,
    required this.alternatives,
    required this.rankedBy,
    required this.isTie,
    required this.checkpointWaitSavingMinutes,
    required this.waitSavingUnavailableReason,
    required this.totalJourneyTimeEstimated,
    required this.journeyTimeNote,
    required this.patternNote,
    required this.explanation,
    required this.dataSource,
    required this.notice,
  });

  factory PlanAnswer.fromJson(Map<String, dynamic> json) => PlanAnswer(
    status: readString(json, 'status'),
    planId: readIntOrNull(json, 'plan_id'),
    createdAt: readUtcOrNull(json, 'created_at'),
    direction: readString(json, 'direction'),
    requestedDepartureAt: readUtc(json, 'requested_departure_at'),
    preferredCheckpoint: readStringOrNull(json, 'preferred_checkpoint'),
    recommendation: _mapOrNull(json, 'recommendation', Recommendation.fromJson),
    alternatives: readList(json, 'alternatives', PlanOption.fromJson),
    rankedBy: readStringOrNull(json, 'ranked_by'),
    isTie: readBool(json, 'is_tie'),
    checkpointWaitSavingMinutes: readDoubleOrNull(
      json,
      'checkpoint_wait_saving_minutes',
    ),
    waitSavingUnavailableReason: readStringOrNull(
      json,
      'wait_saving_unavailable_reason',
    ),
    totalJourneyTimeEstimated: readBool(json, 'total_journey_time_estimated'),
    journeyTimeNote: readString(json, 'journey_time_note'),
    patternNote: readStringOrNull(json, 'pattern_note'),
    explanation: readString(json, 'explanation'),
    dataSource: readString(json, 'data_source'),
    notice: readStringOrNull(json, 'notice'),
  );

  final String status;
  final int? planId;
  final DateTime? createdAt;
  final String direction;
  final DateTime requestedDepartureAt;
  final String? preferredCheckpoint;
  final Recommendation? recommendation;
  final List<PlanOption> alternatives;
  final String? rankedBy;
  final bool isTie;
  final double? checkpointWaitSavingMinutes;
  final String? waitSavingUnavailableReason;
  final bool totalJourneyTimeEstimated;
  final String journeyTimeNote;
  final String? patternNote;
  final String explanation;
  final String dataSource;
  final String? notice;
}

/// PlanSummary (23 keys).
class PlanSummary {
  const PlanSummary({
    required this.planId,
    required this.createdAt,
    required this.direction,
    required this.requestedDepartureAt,
    required this.checkpointCode,
    required this.departureAt,
    required this.congestionLevel,
    required this.confidenceLevel,
    required this.predictedWaitMinutes,
    required this.waitUnavailableReason,
    required this.checkpointWaitSavingMinutes,
    required this.waitSavingUnavailableReason,
    required this.totalJourneyTimeEstimated,
    required this.journeyTimeNote,
    required this.estimateBasis,
    required this.method,
    required this.modelType,
    required this.modelVersion,
    required this.isPairedEstimate,
    required this.patternNote,
    required this.explanation,
    required this.dataSource,
    required this.notice,
  });

  factory PlanSummary.fromJson(Map<String, dynamic> json) => PlanSummary(
    planId: readInt(json, 'plan_id'),
    createdAt: readUtc(json, 'created_at'),
    direction: readString(json, 'direction'),
    requestedDepartureAt: readUtc(json, 'requested_departure_at'),
    checkpointCode: readString(json, 'checkpoint_code'),
    departureAt: readUtc(json, 'departure_at'),
    congestionLevel: readStringOrNull(json, 'congestion_level'),
    confidenceLevel: readString(json, 'confidence_level'),
    predictedWaitMinutes: readDoubleOrNull(json, 'predicted_wait_minutes'),
    waitUnavailableReason: readStringOrNull(json, 'wait_unavailable_reason'),
    checkpointWaitSavingMinutes: readDoubleOrNull(
      json,
      'checkpoint_wait_saving_minutes',
    ),
    waitSavingUnavailableReason: readStringOrNull(
      json,
      'wait_saving_unavailable_reason',
    ),
    totalJourneyTimeEstimated: readBool(json, 'total_journey_time_estimated'),
    journeyTimeNote: readString(json, 'journey_time_note'),
    estimateBasis: readString(json, 'estimate_basis'),
    method: readString(json, 'method'),
    modelType: readString(json, 'model_type'),
    modelVersion: readString(json, 'model_version'),
    isPairedEstimate: readBool(json, 'is_paired_estimate'),
    patternNote: readStringOrNull(json, 'pattern_note'),
    explanation: readString(json, 'explanation'),
    dataSource: readString(json, 'data_source'),
    notice: readStringOrNull(json, 'notice'),
  );

  final int planId;
  final DateTime createdAt;
  final String direction;
  final DateTime requestedDepartureAt;
  final String checkpointCode;
  final DateTime departureAt;
  final String? congestionLevel;
  final String confidenceLevel;
  final double? predictedWaitMinutes;
  final String? waitUnavailableReason;
  final double? checkpointWaitSavingMinutes;
  final String? waitSavingUnavailableReason;
  final bool totalJourneyTimeEstimated;
  final String journeyTimeNote;
  final String estimateBasis;
  final String method;
  final String modelType;
  final String modelVersion;
  final bool isPairedEstimate;
  final String? patternNote;
  final String explanation;
  final String dataSource;
  final String? notice;
}

/// PlanHistoryResponse (2 keys).
class PlanHistoryPage {
  const PlanHistoryPage({required this.items, required this.nextBeforeId});

  factory PlanHistoryPage.fromJson(Map<String, dynamic> json) =>
      PlanHistoryPage(
        items: readList(json, 'items', PlanSummary.fromJson),
        nextBeforeId: readIntOrNull(json, 'next_before_id'),
      );

  final List<PlanSummary> items;
  final int? nextBeforeId;
}

T? _mapOrNull<T>(
  Map<String, dynamic> json,
  String key,
  T Function(Map<String, dynamic>) parse,
) {
  final value = readMapOrNull(json, key);
  return value == null ? null : parse(value);
}
