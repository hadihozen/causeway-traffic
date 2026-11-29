import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/services/api_client.dart';

/// The /predictions routes (contract 4.7). Public answers, cached.
class PredictionsApi {
  PredictionsApi(this._client);

  final ApiClient _client;

  Future<Fetched<PredictionsCurrent>> current() => _client.getCached(
    '/predictions/current',
    parse: PredictionsCurrent.fromJson,
  );

  Future<Fetched<CheckpointPredictionsAnswer>> checkpoint(String code) =>
      _client.getCached(
        '/predictions/${Uri.encodeComponent(code)}',
        parse: CheckpointPredictionsAnswer.fromJson,
      );
}
