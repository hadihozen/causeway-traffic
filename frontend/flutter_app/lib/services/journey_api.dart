import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/services/api_client.dart';

/// The four /journey routes (docs/ui_simplify_proposal.md, section 3): one
/// journey is two checkpoints of one crossing, one direction and one
/// vehicle.
///
/// The three GET answers are public and cached. The cache key holds the
/// query, so each selection has its own saved answer. The plan is a
/// personal answer: it needs the token and is never cached.
class JourneyApi {
  JourneyApi(this._client);

  final ApiClient _client;

  /// GET /journey/estimate: both checkpoints now and at +30, +60 and +120
  /// minutes, with the totals worked out by the server.
  Future<Fetched<JourneyEstimate>> estimate({
    required String crossing,
    required String direction,
    required String travelMode,
  }) => _client.getCached(
    '/journey/estimate',
    query: <String, Object?>{
      'crossing': crossing,
      'direction': direction,
      'travel_mode': travelMode,
    },
    parse: JourneyEstimate.fromJson,
  );

  /// GET /journey/context: the weather now and the holidays of today.
  Future<Fetched<JourneyContext>> context() =>
      _client.getCached('/journey/context', parse: JourneyContext.fromJson);

  /// POST /journey/plan. Always a live answer; receivedAt is the clock time
  /// it arrived. The server stores the plan (as a car plan).
  Future<Fetched<JourneyPlan>> plan(JourneyPlanRequest request) async {
    final body = await _client.postJson(
      '/journey/plan',
      body: request.toJson(),
      auth: AuthMode.required,
    );
    final answer = parseAnswer(body, JourneyPlan.fromJson);
    return Fetched(data: answer, receivedAt: _client.clock.nowUtc());
  }

  /// GET /journey/analytics: observed waiting times of the journey with the
  /// camera-level block. It can take longer, like the /analytics routes.
  Future<Fetched<JourneyAnalytics>> analytics({
    required String crossing,
    required String direction,
    required String travelMode,
  }) => _client.getCached(
    '/journey/analytics',
    query: <String, Object?>{
      'crossing': crossing,
      'direction': direction,
      'travel_mode': travelMode,
    },
    parse: JourneyAnalytics.fromJson,
    receiveTimeout: ApiTimeouts.analyticsReceive,
  );
}
