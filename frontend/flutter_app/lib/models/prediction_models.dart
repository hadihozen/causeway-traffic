// The answers of the /predictions routes (contract MD9-7).
//
// Trap T8: here `paired_checkpoint` is a plain checkpoint CODE (a String),
// unlike the /traffic answers. Trap T10: horizon 0 is an observation, not a
// forecast (`isObservation` true).

import 'package:causeway_traffic/core/json_read.dart';

/// ServingModel (5 keys).
class ServingModel {
  const ServingModel({
    required this.modelType,
    required this.version,
    required this.trainingDataSource,
    required this.trainingDataStart,
    required this.trainingDataEnd,
  });

  factory ServingModel.fromJson(Map<String, dynamic> json) => ServingModel(
    modelType: readString(json, 'model_type'),
    version: readString(json, 'version'),
    trainingDataSource: readString(json, 'training_data_source'),
    trainingDataStart: readUtcOrNull(json, 'training_data_start'),
    trainingDataEnd: readUtcOrNull(json, 'training_data_end'),
  );

  final String modelType;
  final String version;
  final String trainingDataSource;
  final DateTime? trainingDataStart;
  final DateTime? trainingDataEnd;
}

/// HorizonPrediction (15 keys).
class HorizonPrediction {
  const HorizonPrediction({
    required this.horizonMinutes,
    required this.targetTime,
    required this.isObservation,
    required this.congestionLevel,
    required this.trend,
    required this.predictedWaitMinutes,
    required this.waitLowerMinutes,
    required this.waitUpperMinutes,
    required this.waitUnavailableReason,
    required this.confidenceLevel,
    required this.confidenceBasis,
    required this.method,
    required this.modelType,
    required this.modelVersion,
    required this.dataSource,
  });

  factory HorizonPrediction.fromJson(Map<String, dynamic> json) =>
      HorizonPrediction(
        horizonMinutes: readInt(json, 'horizon_minutes'),
        targetTime: readUtc(json, 'target_time'),
        isObservation: readBool(json, 'is_observation'),
        congestionLevel: readStringOrNull(json, 'congestion_level'),
        trend: readStringOrNull(json, 'trend'),
        predictedWaitMinutes: readDoubleOrNull(json, 'predicted_wait_minutes'),
        waitLowerMinutes: readDoubleOrNull(json, 'wait_lower_minutes'),
        waitUpperMinutes: readDoubleOrNull(json, 'wait_upper_minutes'),
        waitUnavailableReason: readStringOrNull(
          json,
          'wait_unavailable_reason',
        ),
        confidenceLevel: readString(json, 'confidence_level'),
        confidenceBasis: readString(json, 'confidence_basis'),
        method: readString(json, 'method'),
        modelType: readString(json, 'model_type'),
        modelVersion: readString(json, 'model_version'),
        dataSource: readString(json, 'data_source'),
      );

  final int horizonMinutes;
  final DateTime targetTime;
  final bool isObservation;
  final String? congestionLevel;
  final String? trend;
  final double? predictedWaitMinutes;
  final double? waitLowerMinutes;
  final double? waitUpperMinutes;
  final String? waitUnavailableReason;
  final String confidenceLevel;
  final String confidenceBasis;
  final String method;
  final String modelType;
  final String modelVersion;
  final String dataSource;
}

/// DirectionPredictions (7 keys).
class DirectionPredictions {
  const DirectionPredictions({
    required this.direction,
    required this.status,
    required this.generatedAt,
    required this.ageSeconds,
    required this.isPairedEstimate,
    required this.sourceCheckpoint,
    required this.horizons,
  });

  factory DirectionPredictions.fromJson(Map<String, dynamic> json) =>
      DirectionPredictions(
        direction: readString(json, 'direction'),
        status: readString(json, 'status'),
        generatedAt: readUtcOrNull(json, 'generated_at'),
        ageSeconds: readIntOrNull(json, 'age_seconds'),
        isPairedEstimate: readBool(json, 'is_paired_estimate'),
        sourceCheckpoint: readStringOrNull(json, 'source_checkpoint'),
        horizons: readList(json, 'horizons', HorizonPrediction.fromJson),
      );

  final String direction;
  final String status;
  final DateTime? generatedAt;
  final int? ageSeconds;
  final bool isPairedEstimate;
  final String? sourceCheckpoint;
  final List<HorizonPrediction> horizons;
}

/// CheckpointPredictions (5 keys).
class CheckpointPredictions {
  const CheckpointPredictions({
    required this.checkpointCode,
    required this.checkpointName,
    required this.hasCameraCoverage,
    required this.pairedCheckpoint,
    required this.directions,
  });

  factory CheckpointPredictions.fromJson(Map<String, dynamic> json) =>
      CheckpointPredictions(
        checkpointCode: readString(json, 'checkpoint_code'),
        checkpointName: readString(json, 'checkpoint_name'),
        hasCameraCoverage: readBool(json, 'has_camera_coverage'),
        pairedCheckpoint: readStringOrNull(json, 'paired_checkpoint'),
        directions: readList(json, 'directions', DirectionPredictions.fromJson),
      );

  final String checkpointCode;
  final String checkpointName;
  final bool hasCameraCoverage;
  final String? pairedCheckpoint;
  final List<DirectionPredictions> directions;
}

/// PredictionsCurrentResponse (5 keys).
class PredictionsCurrent {
  const PredictionsCurrent({
    required this.retrievedAt,
    required this.maxAgeSeconds,
    required this.dataSource,
    required this.servingModel,
    required this.checkpoints,
  });

  factory PredictionsCurrent.fromJson(Map<String, dynamic> json) =>
      PredictionsCurrent(
        retrievedAt: readUtc(json, 'retrieved_at'),
        maxAgeSeconds: readInt(json, 'max_age_seconds'),
        dataSource: readString(json, 'data_source'),
        servingModel: _mapOrNull(json, 'serving_model', ServingModel.fromJson),
        checkpoints: readList(
          json,
          'checkpoints',
          CheckpointPredictions.fromJson,
        ),
      );

  final DateTime retrievedAt;
  final int maxAgeSeconds;
  final String dataSource;
  final ServingModel? servingModel;
  final List<CheckpointPredictions> checkpoints;
}

/// CheckpointPredictionsResponse (5 keys).
class CheckpointPredictionsAnswer {
  const CheckpointPredictionsAnswer({
    required this.retrievedAt,
    required this.maxAgeSeconds,
    required this.dataSource,
    required this.servingModel,
    required this.checkpoint,
  });

  factory CheckpointPredictionsAnswer.fromJson(Map<String, dynamic> json) =>
      CheckpointPredictionsAnswer(
        retrievedAt: readUtc(json, 'retrieved_at'),
        maxAgeSeconds: readInt(json, 'max_age_seconds'),
        dataSource: readString(json, 'data_source'),
        servingModel: _mapOrNull(json, 'serving_model', ServingModel.fromJson),
        checkpoint: CheckpointPredictions.fromJson(readMap(json, 'checkpoint')),
      );

  final DateTime retrievedAt;
  final int maxAgeSeconds;
  final String dataSource;
  final ServingModel? servingModel;
  final CheckpointPredictions checkpoint;
}

T? _mapOrNull<T>(
  Map<String, dynamic> json,
  String key,
  T Function(Map<String, dynamic>) parse,
) {
  final value = readMapOrNull(json, key);
  return value == null ? null : parse(value);
}
