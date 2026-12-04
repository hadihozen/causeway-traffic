import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/models/detection_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/services/api_client.dart';

/// The /traffic routes (contract 4.7). Public answers; all but the image
/// list go through the last-good-answer cache.
class TrafficApi {
  TrafficApi(this._client);

  final ApiClient _client;

  Future<Fetched<CheckpointList>> checkpoints() =>
      _client.getCached('/traffic/checkpoints', parse: CheckpointList.fromJson);

  Future<Fetched<TrafficCurrent>> current() =>
      _client.getCached('/traffic/current', parse: TrafficCurrent.fromJson);

  Future<Fetched<CheckpointTrafficAnswer>> checkpoint(String code) =>
      _client.getCached(
        '/traffic/${Uri.encodeComponent(code)}',
        parse: CheckpointTrafficAnswer.fromJson,
      );

  Future<Fetched<TrafficHistory>> history(String code, {int hours = 6}) =>
      _client.getCached(
        '/traffic/${Uri.encodeComponent(code)}/history',
        query: <String, Object?>{'hours': hours},
        parse: TrafficHistory.fromJson,
      );

  /// The newest stored frames per camera. Not cached (CA9-1).
  Future<CheckpointImages> images(String code, {int perCamera = 1}) async {
    final body = await _client.getJson(
      '/traffic/${Uri.encodeComponent(code)}/images',
      query: <String, Object?>{'per_camera': perCamera},
    );
    return parseAnswer(body, CheckpointImages.fromJson);
  }

  /// The vehicle boxes stored for one frame (UI redesign D3). Not cached:
  /// like the image list it belongs to one frame shown now.
  Future<ImageDetections> detections(int imageId) async {
    final body = await _client.getJson('/traffic/images/$imageId/detections');
    return parseAnswer(body, ImageDetections.fromJson);
  }
}
