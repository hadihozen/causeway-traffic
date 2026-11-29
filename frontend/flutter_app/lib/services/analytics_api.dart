import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/models/analytics_models.dart';
import 'package:causeway_traffic/services/api_client.dart';

/// The seven /analytics routes (contract 4.7). Public answers, cached, with
/// a longer receive timeout. The API's default date ranges are used (C9-19).
class AnalyticsApi {
  AnalyticsApi(this._client);

  final ApiClient _client;

  Future<Fetched<AnalyticsAnswer>> fetch(
    AnalyticsKind kind, {
    String? checkpoint,
    String? direction,
  }) => _client.getCached(
    '/analytics/${kind.path}',
    query: <String, Object?>{'checkpoint': checkpoint, 'direction': direction},
    parse: AnalyticsAnswer.fromJson,
    receiveTimeout: ApiTimeouts.analyticsReceive,
  );
}
