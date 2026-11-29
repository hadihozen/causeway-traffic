import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/models/observation_models.dart';
import 'package:causeway_traffic/services/api_client.dart';

/// What the server answered to one sent report (Phase 10 contract RP10-10,
/// RP10-12).
class SentReport {
  const SentReport({required this.report, required this.created});

  /// The stored report, exactly as the server returned it.
  final WaitReport report;

  /// True when the server stored a NEW report (status 201). False when it
  /// answered 200: the same report was already stored and nothing new was
  /// saved.
  final bool created;
}

/// POST /observations (Phase 10 contract RP10-8). A personal answer: never
/// cached, never queued, never sent again by the app itself.
class ObservationsApi {
  ObservationsApi(this._client);

  final ApiClient _client;

  /// Sends one waiting-time report. Needs a sign-in (a guest is enough).
  Future<SentReport> send(WaitReportRequest request) async {
    final answer = await _client.postJsonWithStatus(
      '/observations',
      body: request.toJson(),
      auth: AuthMode.required,
    );
    final body = answer.body;
    final report = parseAnswer(body, WaitReport.fromJson);
    return SentReport(report: report, created: answer.statusCode == 201);
  }
}
