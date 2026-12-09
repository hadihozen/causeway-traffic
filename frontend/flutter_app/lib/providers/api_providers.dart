import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/services/analytics_api.dart';
import 'package:causeway_traffic/services/auth_api.dart';
import 'package:causeway_traffic/services/health_api.dart';
import 'package:causeway_traffic/services/journey_api.dart';
import 'package:causeway_traffic/services/observations_api.dart';
import 'package:causeway_traffic/services/planner_api.dart';
import 'package:causeway_traffic/services/predictions_api.dart';
import 'package:causeway_traffic/services/traffic_api.dart';
import 'package:causeway_traffic/services/users_api.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

// One provider per endpoint class (contract 4.8). Every screen gets its data
// through these providers, which the widget tests replace with mocks.

final authApiProvider = Provider<AuthApi>(
  (ref) => AuthApi(ref.watch(apiClientProvider)),
);

final usersApiProvider = Provider<UsersApi>(
  (ref) => UsersApi(ref.watch(apiClientProvider)),
);

final healthApiProvider = Provider<HealthApi>(
  (ref) => HealthApi(ref.watch(apiClientProvider)),
);

final trafficApiProvider = Provider<TrafficApi>(
  (ref) => TrafficApi(ref.watch(apiClientProvider)),
);

final predictionsApiProvider = Provider<PredictionsApi>(
  (ref) => PredictionsApi(ref.watch(apiClientProvider)),
);

final plannerApiProvider = Provider<PlannerApi>(
  (ref) => PlannerApi(ref.watch(apiClientProvider)),
);

final analyticsApiProvider = Provider<AnalyticsApi>(
  (ref) => AnalyticsApi(ref.watch(apiClientProvider)),
);

final observationsApiProvider = Provider<ObservationsApi>(
  (ref) => ObservationsApi(ref.watch(apiClientProvider)),
);

final journeyApiProvider = Provider<JourneyApi>(
  (ref) => JourneyApi(ref.watch(apiClientProvider)),
);
