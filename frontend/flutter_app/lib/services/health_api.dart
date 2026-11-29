import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/health_models.dart';
import 'package:causeway_traffic/services/api_client.dart';

/// GET /health (contract 4.7). Not cached.
class HealthApi {
  HealthApi(this._client);

  final ApiClient _client;

  Future<HealthInfo> health() async {
    final body = await _client.getJson('/health');
    return parseAnswer(body, HealthInfo.fromJson);
  }
}
