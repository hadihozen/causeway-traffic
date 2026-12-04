import 'package:causeway_traffic/core/json_read.dart';

// GET /traffic/images/{image_id}/detections (UI redesign, decision D3): the
// vehicle boxes the worker stored for one frame. Every coordinate is a
// fraction of the frame (0 to 1). The app only draws them; it never changes
// or adds a box.

/// DetectionBox (6 keys): one detected vehicle.
class DetectionBox {
  const DetectionBox({
    required this.x1,
    required this.y1,
    required this.x2,
    required this.y2,
    required this.vehicleType,
    required this.confidence,
  });

  factory DetectionBox.fromJson(Map<String, dynamic> json) => DetectionBox(
    x1: readDouble(json, 'x1'),
    y1: readDouble(json, 'y1'),
    x2: readDouble(json, 'x2'),
    y2: readDouble(json, 'y2'),
    vehicleType: readString(json, 'vehicle_type'),
    confidence: readDouble(json, 'confidence'),
  );

  final double x1;
  final double y1;
  final double x2;
  final double y2;
  final String vehicleType;
  final double confidence;
}

/// RegionDetections (6 keys): the boxes counted in one camera region.
class RegionDetections {
  const RegionDetections({
    required this.regionName,
    required this.direction,
    required this.isConfirmed,
    required this.polygon,
    required this.vehicleCount,
    required this.boxes,
  });

  factory RegionDetections.fromJson(Map<String, dynamic> json) =>
      RegionDetections(
        regionName: readString(json, 'region_name'),
        direction: readString(json, 'direction'),
        isConfirmed: readBool(json, 'is_confirmed'),
        polygon: readPointList(json, 'polygon'),
        vehicleCount: readInt(json, 'vehicle_count'),
        boxes: readList(json, 'boxes', DetectionBox.fromJson),
      );

  final String regionName;
  final String direction;
  final bool isConfirmed;
  final List<List<double>> polygon;
  final int vehicleCount;
  final List<DetectionBox> boxes;
}

/// ImageDetectionsResponse (7 keys): all stored detections of one frame.
class ImageDetections {
  const ImageDetections({
    required this.imageId,
    required this.capturedAt,
    required this.width,
    required this.height,
    required this.detectorVersion,
    required this.analysed,
    required this.regions,
  });

  factory ImageDetections.fromJson(Map<String, dynamic> json) =>
      ImageDetections(
        imageId: readInt(json, 'image_id'),
        capturedAt: readUtc(json, 'captured_at'),
        width: readInt(json, 'width'),
        height: readInt(json, 'height'),
        detectorVersion: readStringOrNull(json, 'detector_version'),
        analysed: readBool(json, 'analysed'),
        regions: readList(json, 'regions', RegionDetections.fromJson),
      );

  final int imageId;
  final DateTime capturedAt;
  final int width;
  final int height;
  final String? detectorVersion;
  final bool analysed;
  final List<RegionDetections> regions;

  int get boxCount => regions.fold(0, (n, r) => n + r.boxes.length);
}
