import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:causeway_traffic/services/api_client.dart';

/// The /planner routes (contract 4.7). Personal answers: never cached.
class PlannerApi {
  PlannerApi(this._client);

  final ApiClient _client;

  /// POST /planner/recommend. Always a live answer; receivedAt is the clock
  /// time it arrived.
  Future<Fetched<PlanAnswer>> recommend(PlanRequest request) async {
    final body = await _client.postJson(
      '/planner/recommend',
      body: request.toJson(),
      auth: AuthMode.required,
    );
    final answer = parseAnswer(body, PlanAnswer.fromJson);
    return Fetched(data: answer, receivedAt: _client.clock.nowUtc());
  }

  /// GET /planner/history, newest first. Stop paging on an empty page or a
  /// null cursor (trap T9).
  Future<PlanHistoryPage> history({int limit = 20, int? beforeId}) async {
    final body = await _client.getJson(
      '/planner/history',
      query: <String, Object?>{'limit': limit, 'before_id': beforeId},
      auth: AuthMode.required,
    );
    return parseAnswer(body, PlanHistoryPage.fromJson);
  }

  /// GET /planner/{planId}: a stored plan of this account.
  Future<PlanAnswer> plan(int planId) async {
    final body = await _client.getJson(
      '/planner/$planId',
      auth: AuthMode.required,
    );
    return parseAnswer(body, PlanAnswer.fromJson);
  }
}
