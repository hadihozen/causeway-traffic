// The known values of the API's enumerations (contract MD9-10).
//
// The models keep every enumerated value as text, so a value that is not
// listed here still parses (trap T6). These constants only name the values
// the app reacts to.

abstract final class Directions {
  static const String sgToMy = 'SG_TO_MY';
  static const String myToSg = 'MY_TO_SG';
  static const List<String> all = [sgToMy, myToSg];
}

abstract final class CongestionLevels {
  static const String low = 'LOW';
  static const String moderate = 'MODERATE';
  static const String high = 'HIGH';
  static const String severe = 'SEVERE';
}

abstract final class ConfidenceLevels {
  static const String high = 'HIGH';
  static const String medium = 'MEDIUM';
  static const String low = 'LOW';
  static const String unavailable = 'UNAVAILABLE';
}

abstract final class DataSources {
  static const String real = 'real';
  static const String synthetic = 'synthetic';
}

abstract final class TrafficStatuses {
  static const String ok = 'ok';
  static const String incomplete = 'incomplete';
  static const String noRecentData = 'no_recent_data';
  static const String noConfirmedRegion = 'no_confirmed_region';
  static const String noCamera = 'no_camera';
}

abstract final class PredictionStatuses {
  static const String ok = 'ok';
  static const String stale = 'stale';
  static const String noForecastYet = 'no_forecast_yet';
}

abstract final class PlanStatuses {
  static const String ok = 'ok';
  static const String noEstimate = 'no_estimate';
}

abstract final class EstimateBases {
  static const String forecast = 'forecast';
  static const String historicalPattern = 'historical_pattern';
}

abstract final class LevelRules {
  static const String servingForecaster = 'serving_forecaster';
  static const String provisionalDetector = 'provisional_detector';
  static const String noServingForecaster = 'no_serving_forecaster';
}

/// How the sender of a waiting-time report travelled (ObservationCreate
/// and ObservationResponse, travel_mode). 'mixed' is not a value here: it
/// belongs to the field counts, which the app never sends.
abstract final class TravelModes {
  static const String car = 'car';
  static const String motorcycle = 'motorcycle';
  static const String bus = 'bus';
  static const String other = 'other';
  static const List<String> all = [car, motorcycle, bus, other];
}

/// The two crossings (Crossing of the /journey routes). A crossing names a
/// pair of checkpoints: one on the Singapore side, one on the Malaysian side.
abstract final class Crossings {
  static const String causeway = 'CAUSEWAY';
  static const String secondLink = 'SECOND_LINK';
  static const List<String> all = [causeway, secondLink];
}

/// The vehicles the journey screens offer (JourneyTravelMode of the
/// /journey routes). 'other' is not offered there.
const List<String> kJourneyTravelModes = [
  TravelModes.car,
  TravelModes.motorcycle,
  TravelModes.bus,
];

/// Why a leg of a journey answer has no waiting minutes
/// (JourneyWaitUnavailableReason).
abstract final class JourneyWaitReasons {
  static const String notEnoughMeasuredData = 'not_enough_measured_data';
  static const String pairedEstimate = 'paired_estimate';
  static const String noUsableForecast = 'no_usable_forecast';
  static const String travelModeNotModelled = 'travel_mode_not_modelled';
}

/// Why a journey answer has no total (JourneyTotalUnavailableReason).
abstract final class JourneyTotalReasons {
  static const String legUnavailable = 'leg_unavailable';
  static const String travelModeNotModelled = 'travel_mode_not_modelled';
  static const String malaysianSideNoEstimate = 'malaysian_side_no_estimate';
  static const String notEnoughMeasuredData = 'not_enough_measured_data';
}

/// Why a journey plan marks no departure
/// (JourneyRecommendationUnavailableReason).
abstract final class JourneyRecommendationReasons {
  static const String noEstimate = 'no_estimate';
  static const String rankedByCarWait = 'ranked_by_car_wait';
}

/// What the marked departure of a plan rests on (RankedBy).
abstract final class RankedByValues {
  static const String waitingTime = 'waiting_time';
  static const String congestionLevel = 'congestion_level';
}

/// Which form the journey analytics take (JourneyAnalyticsResponse,
/// display_basis).
abstract final class DisplayBases {
  static const String observedWaits = 'observed_waits';
  static const String levelFallback = 'level_fallback';
}

/// The state of one weather entry (JourneyWeather, status).
abstract final class WeatherStatuses {
  static const String ok = 'ok';
  static const String stale = 'stale';
  static const String unavailable = 'unavailable';
}

/// Why the level block names no busiest band (JourneyLevelBusiest,
/// unavailable_reason).
abstract final class LevelBusiestReasons {
  static const String notEnoughData = 'not_enough_data';
  static const String noLevelRule = 'no_level_rule';

  /// Bands were measured, and none has a Heavy or Severe share above 0.
  static const String noHighOrSeverePeriods = 'no_high_or_severe_periods';
}

/// The check status of a stored report (ObservationResponse,
/// quality_status). A new report is never 'rejected': only a person can
/// reject one, later.
abstract final class ReportStatuses {
  static const String pending = 'pending';
  static const String accepted = 'accepted';
  static const String flagged = 'flagged';
  static const String rejected = 'rejected';
}

/// The value of HealthResponse.database_mode the app reacts to. The API
/// refuses every write when its database mode is 'demo' (the other values
/// are 'real' and 'test').
abstract final class DatabaseModes {
  static const String demo = 'demo';
}

/// The role of an account (UserResponse, role). A guest has the role
/// 'user'.
abstract final class Roles {
  static const String user = 'user';
  static const String fieldSurveyor = 'field_surveyor';
  static const String admin = 'admin';
}

/// The four checkpoints, in the API's order.
const List<String> kCheckpointCodes = [
  'WOODLANDS',
  'TUAS',
  'JB_CIQ',
  'SECOND_LINK',
];

/// The checkpoints the planner compares by default: those of the side you
/// leave from (api 2.6).
const Map<String, List<String>> kDepartureCheckpoints = {
  'SG_TO_MY': ['WOODLANDS', 'TUAS'],
  'MY_TO_SG': ['JB_CIQ', 'SECOND_LINK'],
};

/// True for an answer of the demonstration API (synthetic data).
bool isSyntheticSource(String dataSource) =>
    dataSource == DataSources.synthetic;
