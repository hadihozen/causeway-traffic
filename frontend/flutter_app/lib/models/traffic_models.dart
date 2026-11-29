// The answers of the /traffic routes (contract MD9-7), written by hand from
// the API schemas. Every enumerated value stays a String (MD9-3); every
// nullable number stays null and is never replaced by 0 (MD9-6).
//
// Trap T8: in these answers `paired_checkpoint` is an OBJECT (PairedCheckpoint).

import 'package:causeway_traffic/core/json_read.dart';

/// PairedCheckpoint (3 keys).
class PairedCheckpoint {
  const PairedCheckpoint({
    required this.id,
    required this.code,
    required this.name,
  });

  factory PairedCheckpoint.fromJson(Map<String, dynamic> json) =>
      PairedCheckpoint(
        id: readInt(json, 'id'),
        code: readString(json, 'code'),
        name: readString(json, 'name'),
      );

  final int id;
  final String code;
  final String name;
}

/// CheckpointResponse (9 keys).
class CheckpointInfo {
  const CheckpointInfo({
    required this.id,
    required this.code,
    required this.name,
    required this.countryCode,
    required this.crossing,
    required this.latitude,
    required this.longitude,
    required this.hasCameraCoverage,
    required this.pairedCheckpoint,
  });

  factory CheckpointInfo.fromJson(Map<String, dynamic> json) => CheckpointInfo(
    id: readInt(json, 'id'),
    code: readString(json, 'code'),
    name: readString(json, 'name'),
    countryCode: readString(json, 'country_code'),
    crossing: readString(json, 'crossing'),
    latitude: readDouble(json, 'latitude'),
    longitude: readDouble(json, 'longitude'),
    hasCameraCoverage: readBool(json, 'has_camera_coverage'),
    pairedCheckpoint: _mapOrNull(
      json,
      'paired_checkpoint',
      PairedCheckpoint.fromJson,
    ),
  );

  final int id;
  final String code;
  final String name;
  final String countryCode;
  final String crossing;
  final double latitude;
  final double longitude;
  final bool hasCameraCoverage;
  final PairedCheckpoint? pairedCheckpoint;
}

/// CheckpointListResponse (1 keys).
class CheckpointList {
  const CheckpointList({required this.checkpoints});

  factory CheckpointList.fromJson(Map<String, dynamic> json) => CheckpointList(
    checkpoints: readList(json, 'checkpoints', CheckpointInfo.fromJson),
  );

  final List<CheckpointInfo> checkpoints;
}

/// LevelRule (4 keys).
class LevelRule {
  const LevelRule({
    required this.rule,
    required this.servingModelVersion,
    required this.trainingDataSource,
    required this.note,
  });

  factory LevelRule.fromJson(Map<String, dynamic> json) => LevelRule(
    rule: readString(json, 'rule'),
    servingModelVersion: readStringOrNull(json, 'serving_model_version'),
    trainingDataSource: readStringOrNull(json, 'training_data_source'),
    note: readString(json, 'note'),
  );

  final String rule;
  final String? servingModelVersion;
  final String? trainingDataSource;
  final String note;
}

/// VehicleCounts (5 keys).
class VehicleCounts {
  const VehicleCounts({
    required this.car,
    required this.motorcycle,
    required this.bus,
    required this.heavyVehicle,
    required this.total,
  });

  factory VehicleCounts.fromJson(Map<String, dynamic> json) => VehicleCounts(
    car: readInt(json, 'car'),
    motorcycle: readInt(json, 'motorcycle'),
    bus: readInt(json, 'bus'),
    heavyVehicle: readInt(json, 'heavy_vehicle'),
    total: readInt(json, 'total'),
  );

  final int car;
  final int motorcycle;
  final int bus;
  final int heavyVehicle;
  final int total;
}

/// TypeShares (4 keys).
class TypeShares {
  const TypeShares({
    required this.car,
    required this.motorcycle,
    required this.bus,
    required this.heavyVehicle,
  });

  factory TypeShares.fromJson(Map<String, dynamic> json) => TypeShares(
    car: readDouble(json, 'car'),
    motorcycle: readDouble(json, 'motorcycle'),
    bus: readDouble(json, 'bus'),
    heavyVehicle: readDouble(json, 'heavy_vehicle'),
  );

  final double car;
  final double motorcycle;
  final double bus;
  final double heavyVehicle;
}

/// PairedEstimate (8 keys).
class PairedEstimate {
  const PairedEstimate({
    required this.basis,
    required this.sourceCheckpoint,
    required this.congestionLevel,
    required this.levelIsProvisional,
    required this.levelUnavailableReason,
    required this.thresholdsVersion,
    required this.observedTo,
    required this.confidence,
  });

  factory PairedEstimate.fromJson(Map<String, dynamic> json) => PairedEstimate(
    basis: readString(json, 'basis'),
    sourceCheckpoint: readString(json, 'source_checkpoint'),
    congestionLevel: readStringOrNull(json, 'congestion_level'),
    levelIsProvisional: readBool(json, 'level_is_provisional'),
    levelUnavailableReason: readStringOrNull(json, 'level_unavailable_reason'),
    thresholdsVersion: readStringOrNull(json, 'thresholds_version'),
    observedTo: readUtcOrNull(json, 'observed_to'),
    confidence: readString(json, 'confidence'),
  );

  final String basis;
  final String sourceCheckpoint;
  final String? congestionLevel;
  final bool levelIsProvisional;
  final String? levelUnavailableReason;
  final String? thresholdsVersion;
  final DateTime? observedTo;
  final String confidence;
}

/// RegionReading (13 keys).
class RegionReading {
  const RegionReading({
    required this.regionName,
    required this.cameraId,
    required this.observedAt,
    required this.imageId,
    required this.counts,
    required this.vehicleDensity,
    required this.medianSpacing,
    required this.isSaturated,
    required this.congestionScore,
    required this.meanDetectionConfidence,
    required this.detectorVersion,
    required this.detectorStatus,
    required this.detectorAccuracy,
  });

  factory RegionReading.fromJson(Map<String, dynamic> json) => RegionReading(
    regionName: readString(json, 'region_name'),
    cameraId: readString(json, 'camera_id'),
    observedAt: readUtc(json, 'observed_at'),
    imageId: readIntOrNull(json, 'image_id'),
    counts: VehicleCounts.fromJson(readMap(json, 'counts')),
    vehicleDensity: readDouble(json, 'vehicle_density'),
    medianSpacing: readDoubleOrNull(json, 'median_spacing'),
    isSaturated: readBool(json, 'is_saturated'),
    congestionScore: readDoubleOrNull(json, 'congestion_score'),
    meanDetectionConfidence: readDoubleOrNull(
      json,
      'mean_detection_confidence',
    ),
    detectorVersion: readStringOrNull(json, 'detector_version'),
    detectorStatus: readStringOrNull(json, 'detector_status'),
    detectorAccuracy: readStringOrNull(json, 'detector_accuracy'),
  );

  final String regionName;
  final String cameraId;
  final DateTime observedAt;
  final int? imageId;
  final VehicleCounts counts;
  final double vehicleDensity;
  final double? medianSpacing;
  final bool isSaturated;
  final double? congestionScore;
  final double? meanDetectionConfidence;
  final String? detectorVersion;
  final String? detectorStatus;
  final String? detectorAccuracy;
}

/// DirectionTraffic (24 keys).
class DirectionTraffic {
  const DirectionTraffic({
    required this.direction,
    required this.status,
    required this.regionsConfirmed,
    required this.regionsUnconfirmed,
    required this.regionsReporting,
    required this.observedFrom,
    required this.observedTo,
    required this.counts,
    required this.typeShares,
    required this.countsAreLowerBound,
    required this.vehicleDensity,
    required this.medianSpacing,
    required this.saturatedFraction,
    required this.meanDetectionConfidence,
    required this.congestionScore,
    required this.congestionLevel,
    required this.levelIsProvisional,
    required this.levelUnavailableReason,
    required this.detectorVersion,
    required this.detectorStatus,
    required this.detectorAccuracy,
    required this.thresholdsVersion,
    required this.pairedEstimate,
    required this.regions,
  });

  factory DirectionTraffic.fromJson(Map<String, dynamic> json) =>
      DirectionTraffic(
        direction: readString(json, 'direction'),
        status: readString(json, 'status'),
        regionsConfirmed: readInt(json, 'regions_confirmed'),
        regionsUnconfirmed: readInt(json, 'regions_unconfirmed'),
        regionsReporting: readInt(json, 'regions_reporting'),
        observedFrom: readUtcOrNull(json, 'observed_from'),
        observedTo: readUtcOrNull(json, 'observed_to'),
        counts: _mapOrNull(json, 'counts', VehicleCounts.fromJson),
        typeShares: _mapOrNull(json, 'type_shares', TypeShares.fromJson),
        countsAreLowerBound: readBoolOrNull(json, 'counts_are_lower_bound'),
        vehicleDensity: readDoubleOrNull(json, 'vehicle_density'),
        medianSpacing: readDoubleOrNull(json, 'median_spacing'),
        saturatedFraction: readDoubleOrNull(json, 'saturated_fraction'),
        meanDetectionConfidence: readDoubleOrNull(
          json,
          'mean_detection_confidence',
        ),
        congestionScore: readDoubleOrNull(json, 'congestion_score'),
        congestionLevel: readStringOrNull(json, 'congestion_level'),
        levelIsProvisional: readBool(json, 'level_is_provisional'),
        levelUnavailableReason: readStringOrNull(
          json,
          'level_unavailable_reason',
        ),
        detectorVersion: readStringOrNull(json, 'detector_version'),
        detectorStatus: readStringOrNull(json, 'detector_status'),
        detectorAccuracy: readStringOrNull(json, 'detector_accuracy'),
        thresholdsVersion: readStringOrNull(json, 'thresholds_version'),
        pairedEstimate: _mapOrNull(
          json,
          'paired_estimate',
          PairedEstimate.fromJson,
        ),
        regions: readList(json, 'regions', RegionReading.fromJson),
      );

  final String direction;
  final String status;
  final int regionsConfirmed;
  final int regionsUnconfirmed;
  final int regionsReporting;
  final DateTime? observedFrom;
  final DateTime? observedTo;
  final VehicleCounts? counts;
  final TypeShares? typeShares;
  final bool? countsAreLowerBound;
  final double? vehicleDensity;
  final double? medianSpacing;
  final double? saturatedFraction;
  final double? meanDetectionConfidence;
  final double? congestionScore;
  final String? congestionLevel;
  final bool levelIsProvisional;
  final String? levelUnavailableReason;
  final String? detectorVersion;
  final String? detectorStatus;
  final String? detectorAccuracy;
  final String? thresholdsVersion;
  final PairedEstimate? pairedEstimate;
  final List<RegionReading> regions;
}

/// CheckpointTraffic (5 keys).
class CheckpointTraffic {
  const CheckpointTraffic({
    required this.checkpointCode,
    required this.checkpointName,
    required this.hasCameraCoverage,
    required this.pairedCheckpoint,
    required this.directions,
  });

  factory CheckpointTraffic.fromJson(Map<String, dynamic> json) =>
      CheckpointTraffic(
        checkpointCode: readString(json, 'checkpoint_code'),
        checkpointName: readString(json, 'checkpoint_name'),
        hasCameraCoverage: readBool(json, 'has_camera_coverage'),
        pairedCheckpoint: _mapOrNull(
          json,
          'paired_checkpoint',
          PairedCheckpoint.fromJson,
        ),
        directions: readList(json, 'directions', DirectionTraffic.fromJson),
      );

  final String checkpointCode;
  final String checkpointName;
  final bool hasCameraCoverage;
  final PairedCheckpoint? pairedCheckpoint;
  final List<DirectionTraffic> directions;
}

/// TrafficCurrentResponse (5 keys).
class TrafficCurrent {
  const TrafficCurrent({
    required this.retrievedAt,
    required this.maxAgeSeconds,
    required this.dataSource,
    required this.checkpoints,
    required this.levelRule,
  });

  factory TrafficCurrent.fromJson(Map<String, dynamic> json) => TrafficCurrent(
    retrievedAt: readUtc(json, 'retrieved_at'),
    maxAgeSeconds: readInt(json, 'max_age_seconds'),
    dataSource: readString(json, 'data_source'),
    checkpoints: readList(json, 'checkpoints', CheckpointTraffic.fromJson),
    levelRule: LevelRule.fromJson(readMap(json, 'level_rule')),
  );

  final DateTime retrievedAt;
  final int maxAgeSeconds;
  final String dataSource;
  final List<CheckpointTraffic> checkpoints;
  final LevelRule levelRule;
}

/// CheckpointTrafficResponse (5 keys).
class CheckpointTrafficAnswer {
  const CheckpointTrafficAnswer({
    required this.retrievedAt,
    required this.maxAgeSeconds,
    required this.dataSource,
    required this.checkpoint,
    required this.levelRule,
  });

  factory CheckpointTrafficAnswer.fromJson(Map<String, dynamic> json) =>
      CheckpointTrafficAnswer(
        retrievedAt: readUtc(json, 'retrieved_at'),
        maxAgeSeconds: readInt(json, 'max_age_seconds'),
        dataSource: readString(json, 'data_source'),
        checkpoint: CheckpointTraffic.fromJson(readMap(json, 'checkpoint')),
        levelRule: LevelRule.fromJson(readMap(json, 'level_rule')),
      );

  final DateTime retrievedAt;
  final int maxAgeSeconds;
  final String dataSource;
  final CheckpointTraffic checkpoint;
  final LevelRule levelRule;
}

/// HistoryBucket (17 keys).
class HistoryBucket {
  const HistoryBucket({
    required this.bucketStart,
    required this.bucketEnd,
    required this.isComplete,
    required this.regionsReporting,
    required this.counts,
    required this.vehicleDensity,
    required this.medianSpacing,
    required this.saturatedFraction,
    required this.meanDetectionConfidence,
    required this.congestionScore,
    required this.congestionLevel,
    required this.levelIsProvisional,
    required this.levelUnavailableReason,
    required this.detectorVersion,
    required this.detectorStatus,
    required this.detectorAccuracy,
    required this.thresholdsVersion,
  });

  factory HistoryBucket.fromJson(Map<String, dynamic> json) => HistoryBucket(
    bucketStart: readUtc(json, 'bucket_start'),
    bucketEnd: readUtc(json, 'bucket_end'),
    isComplete: readBool(json, 'is_complete'),
    regionsReporting: readInt(json, 'regions_reporting'),
    counts: _mapOrNull(json, 'counts', VehicleCounts.fromJson),
    vehicleDensity: readDoubleOrNull(json, 'vehicle_density'),
    medianSpacing: readDoubleOrNull(json, 'median_spacing'),
    saturatedFraction: readDoubleOrNull(json, 'saturated_fraction'),
    meanDetectionConfidence: readDoubleOrNull(
      json,
      'mean_detection_confidence',
    ),
    congestionScore: readDoubleOrNull(json, 'congestion_score'),
    congestionLevel: readStringOrNull(json, 'congestion_level'),
    levelIsProvisional: readBool(json, 'level_is_provisional'),
    levelUnavailableReason: readStringOrNull(json, 'level_unavailable_reason'),
    detectorVersion: readStringOrNull(json, 'detector_version'),
    detectorStatus: readStringOrNull(json, 'detector_status'),
    detectorAccuracy: readStringOrNull(json, 'detector_accuracy'),
    thresholdsVersion: readStringOrNull(json, 'thresholds_version'),
  );

  final DateTime bucketStart;
  final DateTime bucketEnd;
  final bool isComplete;
  final int regionsReporting;
  final VehicleCounts? counts;
  final double? vehicleDensity;
  final double? medianSpacing;
  final double? saturatedFraction;
  final double? meanDetectionConfidence;
  final double? congestionScore;
  final String? congestionLevel;
  final bool levelIsProvisional;
  final String? levelUnavailableReason;
  final String? detectorVersion;
  final String? detectorStatus;
  final String? detectorAccuracy;
  final String? thresholdsVersion;
}

/// DirectionHistory (5 keys).
class DirectionHistory {
  const DirectionHistory({
    required this.direction,
    required this.status,
    required this.regionsConfirmed,
    required this.regionsUnconfirmed,
    required this.buckets,
  });

  factory DirectionHistory.fromJson(Map<String, dynamic> json) =>
      DirectionHistory(
        direction: readString(json, 'direction'),
        status: readString(json, 'status'),
        regionsConfirmed: readInt(json, 'regions_confirmed'),
        regionsUnconfirmed: readInt(json, 'regions_unconfirmed'),
        buckets: readList(json, 'buckets', HistoryBucket.fromJson),
      );

  final String direction;
  final String status;
  final int regionsConfirmed;
  final int regionsUnconfirmed;
  final List<HistoryBucket> buckets;
}

/// CheckpointHistoryResponse (11 keys).
class TrafficHistory {
  const TrafficHistory({
    required this.checkpointCode,
    required this.checkpointName,
    required this.hasCameraCoverage,
    required this.pairedCheckpoint,
    required this.retrievedAt,
    required this.windowStart,
    required this.windowEnd,
    required this.bucketSeconds,
    required this.dataSource,
    required this.directions,
    required this.levelRule,
  });

  factory TrafficHistory.fromJson(Map<String, dynamic> json) => TrafficHistory(
    checkpointCode: readString(json, 'checkpoint_code'),
    checkpointName: readString(json, 'checkpoint_name'),
    hasCameraCoverage: readBool(json, 'has_camera_coverage'),
    pairedCheckpoint: _mapOrNull(
      json,
      'paired_checkpoint',
      PairedCheckpoint.fromJson,
    ),
    retrievedAt: readUtc(json, 'retrieved_at'),
    windowStart: readUtc(json, 'window_start'),
    windowEnd: readUtc(json, 'window_end'),
    bucketSeconds: readInt(json, 'bucket_seconds'),
    dataSource: readString(json, 'data_source'),
    directions: readList(json, 'directions', DirectionHistory.fromJson),
    levelRule: LevelRule.fromJson(readMap(json, 'level_rule')),
  );

  final String checkpointCode;
  final String checkpointName;
  final bool hasCameraCoverage;
  final PairedCheckpoint? pairedCheckpoint;
  final DateTime retrievedAt;
  final DateTime windowStart;
  final DateTime windowEnd;
  final int bucketSeconds;
  final String dataSource;
  final List<DirectionHistory> directions;
  final LevelRule levelRule;
}

/// CameraImage (8 keys).
class CameraImage {
  const CameraImage({
    required this.id,
    required this.capturedAt,
    required this.fetchedAt,
    required this.width,
    required this.height,
    required this.fileSizeBytes,
    required this.status,
    required this.fileUrl,
  });

  factory CameraImage.fromJson(Map<String, dynamic> json) => CameraImage(
    id: readInt(json, 'id'),
    capturedAt: readUtc(json, 'captured_at'),
    fetchedAt: readUtc(json, 'fetched_at'),
    width: readInt(json, 'width'),
    height: readInt(json, 'height'),
    fileSizeBytes: readIntOrNull(json, 'file_size_bytes'),
    status: readString(json, 'status'),
    fileUrl: readString(json, 'file_url'),
  );

  final int id;
  final DateTime capturedAt;
  final DateTime fetchedAt;
  final int width;
  final int height;
  final int? fileSizeBytes;
  final String status;
  final String fileUrl;
}

/// CheckpointCamera (6 keys).
class CheckpointCamera {
  const CheckpointCamera({
    required this.cameraId,
    required this.description,
    required this.latitude,
    required this.longitude,
    required this.newestCapturedAt,
    required this.images,
  });

  factory CheckpointCamera.fromJson(Map<String, dynamic> json) =>
      CheckpointCamera(
        cameraId: readString(json, 'camera_id'),
        description: readString(json, 'description'),
        latitude: readDouble(json, 'latitude'),
        longitude: readDouble(json, 'longitude'),
        newestCapturedAt: readUtcOrNull(json, 'newest_captured_at'),
        images: readList(json, 'images', CameraImage.fromJson),
      );

  final String cameraId;
  final String description;
  final double latitude;
  final double longitude;
  final DateTime? newestCapturedAt;
  final List<CameraImage> images;
}

/// CheckpointImagesResponse (6 keys).
class CheckpointImages {
  const CheckpointImages({
    required this.checkpointCode,
    required this.checkpointName,
    required this.hasCameraCoverage,
    required this.pairedCheckpoint,
    required this.retrievedAt,
    required this.cameras,
  });

  factory CheckpointImages.fromJson(Map<String, dynamic> json) =>
      CheckpointImages(
        checkpointCode: readString(json, 'checkpoint_code'),
        checkpointName: readString(json, 'checkpoint_name'),
        hasCameraCoverage: readBool(json, 'has_camera_coverage'),
        pairedCheckpoint: _mapOrNull(
          json,
          'paired_checkpoint',
          PairedCheckpoint.fromJson,
        ),
        retrievedAt: readUtc(json, 'retrieved_at'),
        cameras: readList(json, 'cameras', CheckpointCamera.fromJson),
      );

  final String checkpointCode;
  final String checkpointName;
  final bool hasCameraCoverage;
  final PairedCheckpoint? pairedCheckpoint;
  final DateTime retrievedAt;
  final List<CheckpointCamera> cameras;
}

T? _mapOrNull<T>(
  Map<String, dynamic> json,
  String key,
  T Function(Map<String, dynamic>) parse,
) {
  final value = readMapOrNull(json, key);
  return value == null ? null : parse(value);
}
