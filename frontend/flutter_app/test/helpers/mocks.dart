// mocktail mocks of the nine endpoint classes (contract 9.2, TST9-3; the
// eighth, ObservationsApi, came with Phase 10 and the ninth, JourneyApi,
// with the simple screens).

import 'dart:async';

import 'package:causeway_traffic/core/fetched.dart';
import 'package:causeway_traffic/models/analytics_models.dart';
import 'package:causeway_traffic/models/auth_models.dart';
import 'package:causeway_traffic/models/health_models.dart';
import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:causeway_traffic/models/observation_models.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:causeway_traffic/models/prediction_models.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/services/analytics_api.dart';
import 'package:causeway_traffic/services/auth_api.dart';
import 'package:causeway_traffic/services/health_api.dart';
import 'package:causeway_traffic/services/journey_api.dart';
import 'package:causeway_traffic/services/observations_api.dart';
import 'package:causeway_traffic/services/planner_api.dart';
import 'package:causeway_traffic/services/predictions_api.dart';
import 'package:causeway_traffic/services/traffic_api.dart';
import 'package:causeway_traffic/services/users_api.dart';
import 'package:flutter_riverpod/misc.dart';
import 'package:mocktail/mocktail.dart';

import 'samples.dart';

class MockAuthApi extends Mock implements AuthApi {}

class MockUsersApi extends Mock implements UsersApi {}

class MockHealthApi extends Mock implements HealthApi {}

class MockTrafficApi extends Mock implements TrafficApi {}

class MockPredictionsApi extends Mock implements PredictionsApi {}

class MockPlannerApi extends Mock implements PlannerApi {}

class MockAnalyticsApi extends Mock implements AnalyticsApi {}

class MockObservationsApi extends Mock implements ObservationsApi {}

class MockJourneyApi extends Mock implements JourneyApi {}

/// Fallback values for any() (call in setUpAll of every file that uses
/// any() or creates a TestApis).
void registerFallbacks() {
  registerFallbackValue(const PlanRequest(direction: 'SG_TO_MY'));
  registerFallbackValue(AnalyticsKind.daily);
  // A MADE-UP request, used only as the fallback of any().
  registerFallbackValue(
    const JourneyPlanRequest(
      crossing: 'CAUSEWAY',
      direction: 'SG_TO_MY',
      travelMode: 'car',
      departureTime: null,
    ),
  );
  // A MADE-UP request, used only as the fallback of any().
  registerFallbackValue(
    WaitReportRequest(
      checkpoint: 'WOODLANDS',
      direction: 'SG_TO_MY',
      travelMode: 'car',
      joinedAt: DateTime.utc(2026, 11, 21, 16),
      waitMinutes: 0,
    ),
  );
  registerFallbackValue(
    const Preferences(
      commuterType: null,
      usualDirection: null,
      preferredCheckpointCode: null,
      usualTravelPeriod: null,
      onboardingCompleted: false,
      updatedAt: null,
    ),
  );
  registerFallbackValue(
    const NotificationSettings(
      highCongestionEnabled: false,
      waitThresholdEnabled: false,
      waitThresholdMinutes: null,
      weatherEnabled: false,
      holidaySurgeEnabled: false,
      updatedAt: null,
    ),
  );
}

/// The nine mocks and the overrides that put them into a ProviderScope.
///
/// The constructor calls stubAllPending() and then stubDefaults(). A test
/// adds its own stubs AFTER creating the TestApis (a later `when` wins).
/// Create it only after setUpAll(registerFallbacks) has run.
class TestApis {
  TestApis() {
    stubAllPending();
    stubDefaults();
  }

  final MockAuthApi auth = MockAuthApi();
  final MockUsersApi users = MockUsersApi();
  final MockHealthApi health = MockHealthApi();
  final MockTrafficApi traffic = MockTrafficApi();
  final MockPredictionsApi predictions = MockPredictionsApi();
  final MockPlannerApi planner = MockPlannerApi();
  final MockAnalyticsApi analytics = MockAnalyticsApi();
  final MockObservationsApi observations = MockObservationsApi();
  final MockJourneyApi journey = MockJourneyApi();

  /// Overrides of the nine endpoint providers with the mocks above.
  List<Override> get overrides => [
    authApiProvider.overrideWithValue(auth),
    usersApiProvider.overrideWithValue(users),
    healthApiProvider.overrideWithValue(health),
    trafficApiProvider.overrideWithValue(traffic),
    predictionsApiProvider.overrideWithValue(predictions),
    plannerApiProvider.overrideWithValue(planner),
    analyticsApiProvider.overrideWithValue(analytics),
    observationsApiProvider.overrideWithValue(observations),
    journeyApiProvider.overrideWithValue(journey),
  ];

  /// Stubs EVERY method of the nine mocks (any arguments) with a future
  /// that never completes, so a screen that calls an endpoint the test did
  /// not stub waits instead of throwing.
  void stubAllPending() {
    // AuthApi
    when(() => auth.createGuest()).thenAnswer((_) => _pending<TokenPair>());
    when(
      () => auth.login(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    ).thenAnswer((_) => _pending<TokenPair>());
    when(
      () => auth.register(
        email: any(named: 'email'),
        password: any(named: 'password'),
        displayName: any(named: 'displayName'),
      ),
    ).thenAnswer((_) => _pending<TokenPair>());
    when(() => auth.me()).thenAnswer((_) => _pending<UserProfile>());
    when(() => auth.logout(any())).thenAnswer((_) => _pending<void>());

    // UsersApi
    when(() => users.getProfile()).thenAnswer((_) => _pending<UserProfile>());
    when(() => users.updateDisplayName(any()))
        .thenAnswer((_) => _pending<UserProfile>());
    when(() => users.getPreferences())
        .thenAnswer((_) => _pending<Preferences>());
    when(() => users.putPreferences(any()))
        .thenAnswer((_) => _pending<Preferences>());
    when(() => users.getNotificationSettings())
        .thenAnswer((_) => _pending<NotificationSettings>());
    when(() => users.putNotificationSettings(any()))
        .thenAnswer((_) => _pending<NotificationSettings>());

    // HealthApi
    when(() => health.health()).thenAnswer((_) => _pending<HealthInfo>());

    // TrafficApi
    when(() => traffic.checkpoints())
        .thenAnswer((_) => _pending<Fetched<CheckpointList>>());
    when(() => traffic.current())
        .thenAnswer((_) => _pending<Fetched<TrafficCurrent>>());
    when(() => traffic.checkpoint(any()))
        .thenAnswer((_) => _pending<Fetched<CheckpointTrafficAnswer>>());
    when(() => traffic.history(any(), hours: any(named: 'hours')))
        .thenAnswer((_) => _pending<Fetched<TrafficHistory>>());
    when(() => traffic.images(any(), perCamera: any(named: 'perCamera')))
        .thenAnswer((_) => _pending<CheckpointImages>());

    // PredictionsApi
    when(() => predictions.current())
        .thenAnswer((_) => _pending<Fetched<PredictionsCurrent>>());
    when(() => predictions.checkpoint(any()))
        .thenAnswer((_) => _pending<Fetched<CheckpointPredictionsAnswer>>());

    // PlannerApi
    when(() => planner.recommend(any()))
        .thenAnswer((_) => _pending<Fetched<PlanAnswer>>());
    when(
      () => planner.history(
        limit: any(named: 'limit'),
        beforeId: any(named: 'beforeId'),
      ),
    ).thenAnswer((_) => _pending<PlanHistoryPage>());
    when(() => planner.plan(any())).thenAnswer((_) => _pending<PlanAnswer>());

    // AnalyticsApi
    when(
      () => analytics.fetch(
        any(),
        checkpoint: any(named: 'checkpoint'),
        direction: any(named: 'direction'),
      ),
    ).thenAnswer((_) => _pending<Fetched<AnalyticsAnswer>>());

    // ObservationsApi
    when(() => observations.send(any()))
        .thenAnswer((_) => _pending<SentReport>());

    // JourneyApi
    when(
      () => journey.estimate(
        crossing: any(named: 'crossing'),
        direction: any(named: 'direction'),
        travelMode: any(named: 'travelMode'),
      ),
    ).thenAnswer((_) => _pending<Fetched<JourneyEstimate>>());
    when(() => journey.context())
        .thenAnswer((_) => _pending<Fetched<JourneyContext>>());
    when(() => journey.plan(any()))
        .thenAnswer((_) => _pending<Fetched<JourneyPlan>>());
    when(
      () => journey.analytics(
        crossing: any(named: 'crossing'),
        direction: any(named: 'direction'),
        travelMode: any(named: 'travelMode'),
      ),
    ).thenAnswer((_) => _pending<Fetched<JourneyAnalytics>>());
  }

  /// Stubs health() with EMPTY_TEST_DB__health, and getPreferences() and
  /// getNotificationSettings() with the EMPTY defaults. Every other call
  /// stays pending.
  void stubDefaults() {
    when(() => health.health()).thenAnswer(
      (_) async => HealthInfo.fromJson(sampleBody('EMPTY_TEST_DB__health')),
    );
    when(() => users.getPreferences()).thenAnswer(
      (_) async =>
          Preferences.fromJson(sampleBody('EMPTY_TEST_DB__users_preferences')),
    );
    when(() => users.getNotificationSettings()).thenAnswer(
      (_) async => NotificationSettings.fromJson(
        sampleBody('EMPTY_TEST_DB__users_notification_settings'),
      ),
    );
  }

  static Future<T> _pending<T>() => Completer<T>().future;
}
